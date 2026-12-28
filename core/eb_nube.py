"""Extracción de EasyBroker desde el servidor, por días.

Usa el mismo extractor que scripts/extraer_easybroker.py, pero todo lo que
importa vive en Supabase: registros en eb_paquete, ventanas terminadas en
eb_extraccion_ventanas, y sesión (cifrada), cupo y turno en eb_extraccion. Un
redeploy no pierde nada. La organización es la del renglón, nunca se deduce de
un correo.

Etapa 1: listas, operaciones, tareas pendientes e intereses.
Etapa 2: el historial.
Al terminar cada etapa se repiten sólo sus pasos de la migración.
"""
from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from core.eb_arranque import CupoAgotado, _es_cupo
from core.eb_extractor import SPECS, Almacen, Extractor, Spec
from core.eb_mcp_cliente import ClienteMCP, Credenciales, ErrorConector, SesionPerdida
from core.eb_migracion_job import DUENO_PROCESO, Db, Estado, ahora_iso, lanzar
from core.whatsapp_secrets import cifrado_disponible, cifrar_token, descifrar_token

log = logging.getLogger("broquer.eb_extraccion")
MEXICO = ZoneInfo("America/Mexico_City")
DESDE = date(2008, 1, 1)
LEASE = timedelta(minutes=10)
PAUSA = 1.5                    # segundos entre llamadas
ESPERA_CUPO = timedelta(hours=3)
MAX_FALLOS = 8

_TAREAS_PENDIENTES = dataclasses.replace(
    SPECS["tarea"], base={**SPECS["tarea"].base, "status": "pending"},
    divisores=[d for d in SPECS["tarea"].divisores if d[0] != "status"])

# (etapa, [(entidad, clave del manifiesto, spec o None si son las listas)], pasos que se repiten)
ETAPAS: list[tuple[str, list[tuple[str, str, Optional[Spec]]], tuple[str, ...]]] = [
    ("1", [("lista", "total", None), ("operacion", "total", SPECS["operacion"]),
           ("tarea", "pending", _TAREAS_PENDIENTES), ("interes", "total", SPECS["interes"])],
     ("tareas", "operaciones", "intereses", "listas")),
    ("2", [("evento", "total", SPECS["evento"])], ("historial",)),
]


class TurnoPerdido(RuntimeError):
    """La pausaron, o la lleva otro proceso."""


class Ocupada(RuntimeError):
    """La migración está corriendo: hay que esperar para repetir pasos."""


def huella(secreto: str) -> str:
    return hashlib.sha256(secreto.encode()).hexdigest()


class AlmacenNube(Almacen):
    """El almacén del extractor en memoria; ``vaciar`` lo pasa a Supabase."""

    def __init__(self, db: Db, org_id: str):
        super().__init__(":memory:")
        self.sb, self.org_id = db, org_id
        self._ventanas: dict[str, dict] = {}
        self._sesion_nueva = False

    async def cargar(self, fila: dict) -> None:
        if fila.get("sesion"):
            claro = descifrar_token(fila["sesion"])
            if claro:
                super().valor("oauth", json.loads(claro))
        for v in await self.sb.get("eb_extraccion_ventanas", {"org_id": f"eq.{self.org_id}", "select": "clave,total",
                                                              "order": "clave.asc"}, timeout=60):
            self.db.execute("insert or replace into hechas values (?,?,?)", (v["clave"], v["total"], ""))

    def marcar(self, clave: str, total: int) -> None:
        super().marcar(clave, total)
        self._ventanas[clave] = {"clave": clave, "total": total, "obtenido": None, "motivo": None}

    def faltante(self, clave, entidad, args, esperado, obtenido, motivo) -> None:
        # Queda anotada y no se vuelve a pedir en cada reanudación: gastaría el cupo.
        super().marcar(clave, esperado)
        super().faltante(clave, entidad, args, esperado, obtenido, motivo)
        self._ventanas[clave] = {"clave": clave, "total": esperado, "obtenido": obtenido, "motivo": motivo}

    def valor(self, clave: str, nuevo: Any = None) -> Any:
        if clave == "oauth" and nuevo is not None:
            self._sesion_nueva = True
        return super().valor(clave, nuevo)

    async def vaciar(self) -> None:
        """Primero la sesión y los registros; las ventanas al final: si se
        corta en medio, la ventana se repite en vez de darse por hecha."""
        if self._sesion_nueva:
            if not cifrado_disponible():
                raise RuntimeError("Falta la llave de cifrado: no se guarda la sesión de EasyBroker.")
            await self.sb.patch("eb_extraccion", {"org_id": f"eq.{self.org_id}"},
                                {"sesion": cifrar_token(json.dumps(super().valor("oauth")))})
            self._sesion_nueva = False
        filas = [{"org_id": self.org_id, "entidad": e, "eb_id": i, "payload": json.loads(p)}
                 for e, i, p in self.db.execute("select entidad, eb_id, payload from registros").fetchall()]
        for k in range(0, len(filas), 200):
            await self.sb.upsert("eb_paquete", filas[k:k + 200], conflict="org_id,entidad,eb_id",
                                 prefer="resolution=merge-duplicates,return=minimal", timeout=60)
        self.db.execute("delete from registros")
        if self._ventanas:
            await self.sb.upsert("eb_extraccion_ventanas",
                                 [{"org_id": self.org_id, **v} for v in self._ventanas.values()],
                                 conflict="org_id,clave", prefer="resolution=merge-duplicates,return=minimal")
            self._ventanas = {}


class Trabajo:
    def __init__(self, db: Db, fila: dict, *, cliente=None, dueno: str = DUENO_PROCESO,
                 ahora=lambda: datetime.now(timezone.utc), importar=lanzar):
        self.db, self.fila, self.dueno, self.ahora = db, fila, dueno, ahora
        self.org = fila["org_id"]
        self.al = AlmacenNube(db, self.org)
        self.cliente = cliente
        self.importar = importar
        self.dia = fila.get("dia")
        self.hoy = int(fila.get("llamadas_dia") or 0)
        self.total = int(fila.get("llamadas_total") or 0)
        self.fallos = int(fila.get("fallos") or 0)

    async def _turno(self, **datos) -> None:
        """Renueva el turno. Falla si la pausaron o si otro proceso la lleva."""
        ahora = self.ahora()
        filas = await self.db.patch(
            "eb_extraccion",
            {"org_id": f"eq.{self.org}", "estado": "eq.en_curso",
             "or": f'(lease_hasta.is.null,lease_hasta.lt."{ahora.isoformat()}",lease_dueno.eq.{self.dueno})'},
            {"lease_dueno": self.dueno, "lease_hasta": (ahora + LEASE).isoformat(),
             "actualizado_en": ahora.isoformat(), **datos},
            prefer="return=representation")
        if not filas:
            raise TurnoPerdido()

    async def _soltar(self, **datos) -> None:
        await self.db.patch("eb_extraccion", {"org_id": f"eq.{self.org}", "lease_dueno": f"eq.{self.dueno}"},
                            {"lease_dueno": None, "lease_hasta": None, "actualizado_en": ahora_iso(), **datos})

    async def llamar(self, herramienta: str, args: dict) -> dict:
        await self.al.vaciar()
        dia = self.ahora().astimezone(MEXICO).date().isoformat()
        if dia != self.dia:
            self.dia, self.hoy = dia, 0
        if self.hoy >= int(self.fila.get("tope_diario") or 900):
            raise CupoAgotado("tope propio del día")
        self.hoy += 1
        self.total += 1
        await self._turno(dia=self.dia, llamadas_dia=self.hoy, llamadas_total=self.total)
        try:
            r = await self.cliente.llamar(herramienta, args)
        except ErrorConector as e:
            if _es_cupo(e):
                raise CupoAgotado(str(e)) from e
            raise
        self.fallos = 0
        return r

    async def _entidad(self, x: Extractor, entidad: str, clave: str, spec: Optional[Spec], hasta: date) -> None:
        if self.al.hecha(f"entidad|{entidad}"):
            return
        if spec is None:
            total = await x.listas()
        else:
            total = await x.ventana(spec, {**spec.base, "_a": DESDE.isoformat(), "_b": hasta.isoformat(),
                                           **spec.fechas(DESDE, hasta)})
        await self.al.vaciar()
        await self.db.upsert("eb_paquete_manifiesto", [{"org_id": self.org, "entidad": entidad, "clave": clave,
                                                        "total": total}],
                             conflict="org_id,entidad,clave", prefer="resolution=merge-duplicates,return=minimal")
        self.al.marcar(f"entidad|{entidad}", total)
        await self.al.vaciar()

    async def _importar(self, pasos: tuple[str, ...]) -> None:
        if await self.db.get("eb_migracion", {"org_id": f"eq.{self.org}", "estado": "eq.en_curso", "select": "org_id"}):
            raise Ocupada()
        await Estado(self.db, self.org, self.dueno).crear_o_reanudar(self.fila["user_id"], reiniciar_pasos=pasos)
        self.importar(self.org, self.fila["user_id"])

    async def _todo(self) -> None:
        await self.al.cargar(self.fila)
        if self.cliente is None:
            self.cliente = ClienteMCP(Credenciales(self.al), pausa=PAUSA)
        hasta = self.fila.get("hasta")
        if not hasta:   # ayer: el día de hoy todavía está cambiando
            hasta = (self.ahora().astimezone(MEXICO).date() - timedelta(days=1)).isoformat()
            await self._turno(hasta=hasta)
        x = Extractor(self.llamar, self.al)
        for etapa, entidades, pasos in ETAPAS:
            if self.al.hecha(f"etapa|{etapa}"):
                continue
            if not x.agentes and not all(self.al.hecha(f"entidad|{e}") for e, _c, _s in entidades):
                await x.cargar_agentes()
            for entidad, clave, spec in entidades:
                await self._entidad(x, entidad, clave, spec, date.fromisoformat(hasta))
            await self._importar(pasos)
            self.al.marcar(f"etapa|{etapa}", 1)
            await self.al.vaciar()

    def _manana(self) -> str:
        m = self.ahora().astimezone(MEXICO).date() + timedelta(days=1)
        return datetime(m.year, m.month, m.day, 0, 15, tzinfo=MEXICO).astimezone(timezone.utc).isoformat()

    async def correr(self) -> str:
        """Avanza hasta agotar el día o terminar. Regresa cómo quedó."""
        try:
            await self._turno(espera_hasta=None)
        except TurnoPerdido:
            return "perdida"
        try:
            await self._todo()
            await self._soltar(estado="terminada", error=None, fallos=0, sesion=None)
            return "terminada"
        except TurnoPerdido:
            await self._soltar()   # si la pausaron, el turno sigue a nuestro nombre
            return "perdida"
        except CupoAgotado as e:
            propio = "tope propio" in str(e)
            await self._soltar(espera_hasta=self._manana() if propio else (self.ahora() + ESPERA_CUPO).isoformat(), fallos=0)
            return "cupo"
        except Ocupada:
            await self._soltar(espera_hasta=(self.ahora() + timedelta(minutes=5)).isoformat())
            return "ocupada"
        except SesionPerdida as e:
            await self._soltar(estado="error", error=str(e)[:300])
            return "error"
        except Exception as e:
            fallos = self.fallos + 1
            datos: dict = {"fallos": fallos, "error": f"{type(e).__name__}: {e}"[:300]}
            if fallos >= MAX_FALLOS:
                datos["estado"] = "error"
            else:
                datos["espera_hasta"] = (self.ahora() + timedelta(minutes=10 * fallos)).isoformat()
            await self._soltar(**datos)
            return "error" if fallos >= MAX_FALLOS else "fallo"
        finally:
            try:
                await self.al.vaciar()   # lo que ya se había leído (y la sesión renovada)
            except Exception as e:
                log.error("Extracción EasyBroker %s: no se guardó lo último: %s", self.org, e)
            if isinstance(self.cliente, ClienteMCP):
                await self.cliente.cerrar()
            self.al.db.close()


async def revisar(db: Db) -> None:
    ahora = datetime.now(timezone.utc)
    for fila in await db.get("eb_extraccion", {"estado": "eq.en_curso", "select": "*"}):
        espera = fila.get("espera_hasta")
        if espera and datetime.fromisoformat(str(espera).replace("Z", "+00:00")) > ahora:
            continue
        r = await Trabajo(db, fila, dueno=f"{DUENO_PROCESO}{uuid.uuid4().hex[:4]}").correr()
        if r != "perdida":
            log.warning("Extracción EasyBroker %s: %s", fila["org_id"], r)


async def ciclo() -> None:
    db, avisado = Db(), None
    while True:
        try:
            await revisar(db)
            avisado = None
        except Exception as e:
            if str(e) != avisado:   # p. ej. falta correr el SQL: una vez basta
                avisado = str(e)
                log.error("Falló la extracción de EasyBroker: %s", e)
        await asyncio.sleep(60)
