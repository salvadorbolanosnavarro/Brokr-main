"""Extracción completa de una cuenta de EasyBroker por su conector (MCP).

Lo que la API pública de EasyBroker no da (tareas, historial, operaciones,
intereses, conversaciones, listas, y la fecha de alta y el agente de cada
contacto) solo sale por el conector, que entrega 20-50 registros por página
y como mucho 5 páginas por búsqueda. Para traerlo TODO:

* Corte adaptativo: se busca por ventanas de fechas; si una ventana trae más
  de lo que se puede paginar, se parte a la mitad, y un solo día que no cabe
  se parte por otro filtro (estatus, agente, categoría...).
* Cuadre en cada corte: lo que suman las partes tiene que ser lo que dijo la
  ventana completa. Lo que no cuadra o no se pudo partir queda anotado como
  faltante, nunca se pierde en silencio.
* Almacén local (SQLite): cada registro por su id, cada ventana terminada y
  los totales de control. Si se corta, volver a correr retoma donde iba.

Nada de esto escribe en EasyBroker: solo lee.
"""
from __future__ import annotations

import asyncio
import json
import math
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable, Optional

Llamar = Callable[[str, dict], Awaitable[dict]]
MAX_PAGINAS = 5

ESTATUS_CONTACTO = ["Nuevo", "Activo", "Contactado", "Cerrado", "Futuro", "Descartado", "Basura",
                    "Sin estatus", "Propietario", "Agente", "Valuador", "Otros", "Juridico"]
ESTATUS_INTERES = ["interested", "might_interest", "first_visit", "didnt_like", "didnt_respond",
                   "will_think_it", "not_qualified", "high_price", "offered", "other"]
CATEGORIAS = ["Búsqueda de Propiedades", "Call", "Cita asignada a vendedor (Para recorrido físico)",
              "Cita de Apoyo", "Cita lograda por vendedor (Recorrido Físico)", "Email", "Meeting", "Oferta",
              "Rec. Físico (por Corredor/Propietario)", "Web Request", "WhatsApp"]
VISTAS_BUZON = ["agency", "unassigned", "archived", "blocked", "mine"]
VISTAS_CON_AGENTE = {"agency", "archived", "blocked"}


# ---------------------------------------------------------------- almacén

class Almacen:
    """SQLite local: registros por (entidad, eb_id), ventanas hechas,
    faltantes y totales de control (manifiesto)."""

    def __init__(self, ruta: str | Path):
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.ruta))
        try:
            self.ruta.chmod(0o600)
        except OSError:
            pass
        self.db.executescript("""
            create table if not exists registros (entidad text, eb_id text, payload text,
                primary key (entidad, eb_id));
            create table if not exists hechas (clave text primary key, total integer, en text);
            create table if not exists faltantes (clave text primary key, entidad text, args text,
                esperado integer, obtenido integer, motivo text);
            create table if not exists manifiesto (entidad text, clave text, total integer,
                primary key (entidad, clave));
            create table if not exists valores (clave text primary key, valor text);
        """)
        self.db.commit()

    # registros
    def guardar(self, entidad: str, regs: Iterable[tuple[str, dict]]) -> int:
        filas = [(entidad, str(i), json.dumps(p, ensure_ascii=False)) for i, p in regs]
        self.db.executemany("insert or replace into registros values (?,?,?)", filas)
        return len(filas)

    def payload(self, entidad: str, eb_id: str) -> Optional[dict]:
        r = self.db.execute("select payload from registros where entidad=? and eb_id=?", (entidad, str(eb_id))).fetchone()
        return json.loads(r[0]) if r else None

    def registros(self, entidad: str) -> Iterable[tuple[str, dict]]:
        for i, p in self.db.execute("select eb_id, payload from registros where entidad=? order by eb_id", (entidad,)):
            yield i, json.loads(p)

    def contar(self, entidad: str) -> int:
        return self.db.execute("select count(*) from registros where entidad=?", (entidad,)).fetchone()[0]

    # ventanas
    def hecha(self, clave: str) -> bool:
        return self.db.execute("select 1 from hechas where clave=?", (clave,)).fetchone() is not None

    def marcar(self, clave: str, total: int) -> None:
        self.db.execute("insert or replace into hechas values (?,?,?)", (clave, total, time.strftime("%Y-%m-%dT%H:%M:%S")))
        self.db.execute("delete from faltantes where clave=?", (clave,))
        self.db.commit()

    def faltante(self, clave: str, entidad: str, args: dict, esperado: int, obtenido: int, motivo: str) -> None:
        self.db.execute("insert or replace into faltantes values (?,?,?,?,?,?)",
                        (clave, entidad, json.dumps(args, ensure_ascii=False), esperado, obtenido, motivo))
        self.db.commit()

    def faltantes(self, entidad: Optional[str] = None) -> list[dict]:
        q = "select clave, entidad, args, esperado, obtenido, motivo from faltantes"
        filas = self.db.execute(q + (" where entidad=?" if entidad else ""), (entidad,) if entidad else ()).fetchall()
        return [{"clave": c, "entidad": e, "args": json.loads(a), "esperado": x, "obtenido": o, "motivo": m}
                for c, e, a, x, o, m in filas]

    # manifiesto y valores sueltos
    def manifiesto(self, entidad: str, clave: str, total: int) -> None:
        self.db.execute("insert or replace into manifiesto values (?,?,?)", (entidad, clave, int(total)))
        self.db.commit()

    def manifiestos(self) -> dict[tuple[str, str], int]:
        return {(e, c): t for e, c, t in self.db.execute("select entidad, clave, total from manifiesto")}

    def valor(self, clave: str, nuevo: Any = None) -> Any:
        if nuevo is not None:
            self.db.execute("insert or replace into valores values (?,?)", (clave, json.dumps(nuevo)))
            self.db.commit()
            return nuevo
        r = self.db.execute("select valor from valores where clave=?", (clave,)).fetchone()
        return json.loads(r[0]) if r else None

    def cerrar(self) -> None:
        self.db.commit()
        self.db.close()


# ---------------------------------------------------------------- especificaciones

def _dia(d: date) -> str:
    return d.isoformat()


@dataclass
class Spec:
    """Cómo se busca una entidad en el conector."""
    entidad: str
    herramienta: str
    lista: str                       # llave de la lista en la respuesta
    por_pagina: int
    base: dict
    fechas: Callable[[date, date], dict]   # ventana [a, b] (días incluidos) → argumentos
    divisores: list[tuple[str, Callable[["Extractor"], list]]] = field(default_factory=list)
    reemplaza: dict = field(default_factory=dict)   # param del divisor → param base que sustituye
    id_de: Callable[[dict], Optional[str]] = lambda r: None if r.get("id") is None else str(r["id"])

    @property
    def tope(self) -> int:
        return self.por_pagina * MAX_PAGINAS


def id_interes(r: dict) -> Optional[str]:
    c = (r.get("contact") or {}).get("id")
    p = (r.get("property") or {}).get("public_id") or (r.get("property") or {}).get("id")
    return None if c is None or p is None else f"{c}:{p}"


def _correos(x: "Extractor") -> list:
    return list(x.agentes)


def _correos_y_nadie(x: "Extractor") -> list:
    return [*x.agentes, "unassigned"]


SPECS: dict[str, Spec] = {
    "tarea": Spec(
        "tarea", "search_tasks", "tasks", 20,
        {"status": "all", "date_type": "created", "order_by": "created", "order": "asc"},
        lambda a, b: {"from": _dia(a), "to": _dia(b)},
        [("status", lambda x: ["pending", "completed"]), ("assigned_to", _correos),
         ("category", lambda x: CATEGORIAS)]),
    "evento": Spec(
        "evento", "search_history", "events", 50, {},
        lambda a, b: {"from": _dia(a), "to": _dia(b)},
        [("user", _correos), ("category", lambda x: CATEGORIAS)]),
    "contacto": Spec(
        "contacto", "search_contacts", "contacts", 20, {"sort_by": "created_at-asc"},
        lambda a, b: {"created_after": _dia(a), "created_before": _dia(b + timedelta(days=1))},
        [("status", lambda x: [[s] for s in ESTATUS_CONTACTO]), ("assigned_to", _correos_y_nadie)]),
    "operacion": Spec(
        "operacion", "search_transactions", "transactions", 20, {"date_type": "created_on"},
        lambda a, b: {"from": _dia(a), "to": _dia(b)},
        [("status", lambda x: ["pending", "closed", "cancelled"]), ("operation_type", lambda x: ["sale", "rental"])]),
    "interes": Spec(
        "interes", "search_property_interests", "interests", 20, {"date_type": "created"},
        lambda a, b: {"from": _dia(a), "to": _dia(b)},
        [("status", lambda x: ESTATUS_INTERES)], id_de=id_interes),
}

# Totales de control que pide el reporte 1 a 1 (entidad, clave, herramienta, args).
CONTROLES: list[tuple[str, str, str, dict]] = [
    ("tarea", "total", "search_tasks", {"status": "all"}),
    ("tarea", "pending", "search_tasks", {"status": "pending"}),
    ("tarea", "completed", "search_tasks", {"status": "completed", "date_type": "completed"}),
    ("evento", "total", "search_history", {}),
    ("contacto", "total", "search_contacts", {}),
    *[("contacto", s, "search_contacts", {"status": [s]}) for s in ESTATUS_CONTACTO],
    ("operacion", "total", "search_transactions", {}),
    ("operacion", "closed", "search_transactions", {"status": "closed"}),
    ("operacion", "pending", "search_transactions", {"status": "pending"}),
    ("operacion", "cancelled", "search_transactions", {"status": "cancelled"}),
    ("interes", "total", "search_property_interests", {}),
    ("lista", "total", "search_lists", {}),
]


def _clave(entidad: str, args: dict) -> str:
    return entidad + "|" + json.dumps(args, sort_keys=True, ensure_ascii=False)


def _partir(a: date, b: date, total: int = 0, tope: int = 1) -> list[tuple[date, date]]:
    """Ventanas grandes por año (rápido en cuentas viejas); luego en tantas
    partes como haga falta para que quepan: ir por mitades gasta llamadas."""
    if (b - a).days > 400:
        cortes, y = [], a.year
        while date(y, 1, 1) <= b:
            ini, fin = max(a, date(y, 1, 1)), min(b, date(y, 12, 31))
            cortes.append((ini, fin))
            y += 1
        return cortes
    dias = (b - a).days + 1
    n = min(dias, max(2, math.ceil(total / tope * 1.3)))
    ini = [a + timedelta(days=dias * i // n) for i in range(n + 1)]
    return [(x, y - timedelta(days=1)) for x, y in zip(ini, ini[1:])]


# ---------------------------------------------------------------- extractor

class Extractor:
    def __init__(self, llamar: Llamar, almacen: Almacen, *, agentes: Optional[list[str]] = None,
                 avisar: Callable[[str], None] = lambda _m: None):
        self.llamar = llamar
        self.al = almacen
        self.agentes = agentes or []
        self.avisar = avisar
        self.llamadas = 0

    async def _llamar(self, herramienta: str, args: dict) -> dict:
        self.llamadas += 1
        return await self.llamar(herramienta, {k: v for k, v in sin_privados(args).items() if v is not None})

    # --- equipo y controles
    async def cargar_agentes(self) -> list[str]:
        correos: list[str] = []
        for page in range(1, MAX_PAGINAS + 1):
            r = await self._llamar("search_team_members", {"page": page})
            miembros = r.get("team_members") or r.get("members") or []
            correos += [m["email"] for m in miembros if m.get("email")]
            if page >= (r.get("total_pages") or 1):
                break
        self.agentes = sorted(set(correos))
        self.al.valor("agentes", self.agentes)
        return self.agentes

    async def controles(self) -> dict:
        for entidad, clave, herr, args in CONTROLES:
            r = await self._llamar(herr, args)
            if isinstance(r.get("total_count"), int):
                self.al.manifiesto(entidad, clave, r["total_count"])
        return {f"{e}:{c}": t for (e, c), t in self.al.manifiestos().items()}

    # --- búsqueda paginada con corte adaptativo
    async def _paginas(self, spec: Spec, args: dict, primera: dict) -> list[dict]:
        regs = list(primera.get(spec.lista) or [])
        paginas = min(primera.get("total_pages") or 1, MAX_PAGINAS)
        for page in range(2, paginas + 1):
            r = await self._llamar(spec.herramienta, {**args, "page": page})
            regs += r.get(spec.lista) or []
        return regs

    async def _por_cursor(self, spec: Spec, args: dict, primera: dict) -> list[dict]:
        """El historial puede venir por cursor (sin total_count)."""
        regs = list(primera.get(spec.lista) or [])
        r, vistas = primera, set()
        while r.get("has_more") and r.get("cursor") and r["cursor"] not in vistas:
            vistas.add(r["cursor"])
            r = await self._llamar(spec.herramienta, {**args, "cursor": r["cursor"]})
            regs += r.get(spec.lista) or []
        return regs

    def _guardar(self, spec: Spec, regs: list[dict]) -> int:
        return self.al.guardar(spec.entidad, [(i, r) for r in regs if (i := spec.id_de(r))])

    async def ventana(self, spec: Spec, args: dict, nivel: int = 0) -> int:
        """Trae todo lo que coincide con ``args``. Devuelve cuántos dijo
        EasyBroker que había (para cuadrar contra el nivel de arriba)."""
        clave = _clave(spec.entidad, args)
        if self.al.hecha(clave):
            return self.al.db.execute("select total from hechas where clave=?", (clave,)).fetchone()[0]
        primera = await self._llamar(spec.herramienta, {**args, "page": 1} if "cursor" not in args else args)
        total = primera.get("total_count")
        if total is None:                       # modo cursor
            regs = await self._por_cursor(spec, args, primera)
            self._guardar(spec, regs)
            self.al.marcar(clave, len(regs))
            return len(regs)
        if total <= spec.tope:
            regs = await self._paginas(spec, args, primera)
            self._guardar(spec, regs)
            if len(regs) < total:
                self.al.faltante(clave, spec.entidad, args, total, len(regs), "páginas incompletas")
            else:
                self.al.marcar(clave, total)
            return total
        # No cabe: partir por fechas y, si ya es un día, por otro filtro.
        a, b = date.fromisoformat(args["_a"]), date.fromisoformat(args["_b"])
        if a < b:
            suma = 0
            for x, y in _partir(a, b, total, spec.tope):
                suma += await self.ventana(spec, {**args, "_a": _dia(x), "_b": _dia(y), **spec.fechas(x, y)}, nivel + 1)
            self._cuadrar(spec, clave, args, total, suma, "las mitades no suman lo de la ventana")
            return total
        return await self._dividir(spec, clave, args, total, nivel)

    async def _dividir(self, spec: Spec, clave: str, args: dict, total: int, nivel: int) -> int:
        """Un solo día que no cabe: se parte por cada filtro disponible hasta
        que las partes sumen el total del día."""
        usados = set(args.get("_por") or [])
        mejor = 0
        for param, valores in spec.divisores:
            if param in usados:
                continue
            vals = valores(self)
            if not vals:
                continue
            self.avisar(f"{spec.entidad}: {args['_a']} trae {total}, lo parto por {param}")
            suma = 0
            for v in vals:
                suma += await self.ventana(spec, {**args, param: v, "_por": sorted(usados | {param})}, nivel + 1)
            if suma >= total:
                self.al.marcar(clave, total)
                return total
            mejor = max(mejor, suma)
        # Ningún filtro alcanzó: se trae lo que se pueda y se anota lo que falta.
        primera = await self._llamar(spec.herramienta, {**args, "page": 1})
        regs = await self._paginas(spec, args, primera)
        self._guardar(spec, regs)
        self.al.faltante(clave, spec.entidad, args, total, max(mejor, len(regs)),
                         "un día con más de lo que se puede paginar")
        return total

    def _cuadrar(self, spec: Spec, clave: str, args: dict, total: int, suma: int, motivo: str) -> None:
        if suma >= total:
            self.al.marcar(clave, total)
        else:
            self.al.faltante(clave, spec.entidad, args, total, suma, motivo)

    async def entidad(self, nombre: str, desde: date, hasta: date) -> int:
        spec = SPECS[nombre]
        args = {**spec.base, "_a": _dia(desde), "_b": _dia(hasta), **spec.fechas(desde, hasta)}
        await self.ventana(spec, _limpio_y(args))
        return self.al.contar(nombre)

    # --- listas (pocas: sin fechas)
    async def listas(self) -> int:
        spec = Spec("lista", "search_lists", "lists", 10, {}, lambda a, b: {})
        primera = await self._llamar("search_lists", {"page": 1})
        regs = await self._paginas(spec, {}, primera)
        self._guardar(spec, regs)
        total = primera.get("total_count") or len(regs)
        if len(regs) < total:
            self.al.faltante("lista|{}", "lista", {}, total, len(regs), "más de 50 listas")
        return len(regs)

    # --- buzón: sin filtro de fechas
    async def conversaciones(self) -> int:
        spec = Spec("conversacion", "search_conversations", "conversations", 20, {}, lambda a, b: {})
        totales: dict[str, int] = {}
        for vista in VISTAS_BUZON:
            for fuente in (None, "leads", "agents"):
                base = {"view": vista, "source": fuente}
                agentes = [None, *self.agentes] if vista in VISTAS_CON_AGENTE else [None]
                for agente in agentes:
                    args = {**base, "assigned_to": agente}
                    total = await self._barrer_buzon(spec, args)
                    if agente is None and fuente is None:
                        totales[vista] = total
                    if agente is None and total <= 2 * spec.tope:
                        break   # ya salió completo sin partir por agente
        # Lo que solo aparece en el historial (conversation_summary).
        for _i, ev in list(self.al.registros("evento")):
            cid = ev.get("conversation_id") or (ev.get("conversation") or {}).get("id")
            if cid and not self.al.payload("conversacion", str(cid)):
                contacto = next((c.get("id") for c in ev.get("contacts") or [] if c.get("id")), None)
                self.al.guardar("conversacion", [(str(cid), {"id": cid, "contact_id": contacto, "_de": "historial"})])
        self.al.db.commit()
        visibles = sum(totales.get(v, 0) for v in ("agency", "archived", "blocked"))
        self.al.manifiesto("conversacion", "total", max(visibles, self.al.contar("conversacion")))
        await self.mensajes()
        return self.al.contar("conversacion")

    async def _barrer_buzon(self, spec: Spec, args: dict) -> int:
        """Hasta 100 de cada orden (desc y asc): 200 por combinación."""
        total = 0
        for orden in ("desc", "asc"):
            a = {**args, "order": orden}
            clave = _clave("conversacion", a)
            primera = await self._llamar(spec.herramienta, {**a, "page": 1})
            total = primera.get("total_count") or 0
            if not self.al.hecha(clave):
                self._guardar(spec, await self._paginas(spec, a, primera))
                self.al.marcar(clave, total)
            if total <= spec.tope:
                break
        return total

    async def mensajes(self) -> int:
        """Los mensajes de cada conversación (get_conversation)."""
        hechas = 0
        for cid, conv in list(self.al.registros("conversacion")):
            if conv.get("_leida"):
                continue
            acts: list = []
            esperado = None
            for page in range(1, MAX_PAGINAS + 1):
                r = await self._llamar("get_conversation", {"conversation_id": int(cid), "page": page})
                lote = r.get("activities") or r.get("messages") or []
                acts += lote
                esperado = r.get("total_count", esperado)
                if conv.get("contact_id") is None:
                    conv["contact_id"] = r.get("contact_id") or (r.get("contact") or {}).get("id")
                if page >= (r.get("total_pages") or 1):
                    break
            conv["activities"], conv["_leida"] = acts, True
            self.al.guardar("conversacion", [(cid, conv)])
            if esperado is not None and len(acts) < esperado:
                self.al.faltante(f"conversacion|{cid}", "conversacion", {"conversation_id": cid},
                                 esperado, len(acts), "conversación con más de 250 mensajes")
            hechas += 1
            if hechas % 50 == 0:
                self.al.db.commit()
                self.avisar(f"conversaciones leídas: {hechas}")
        self.al.db.commit()
        return hechas

    def resumen(self) -> dict:
        man = self.al.manifiestos()
        out = {}
        for ent in ("contacto", "tarea", "evento", "operacion", "interes", "conversacion", "lista"):
            eb, n = man.get((ent, "total")), self.al.contar(ent)
            out[ent] = {"easybroker": eb, "extraidos": n,
                        "faltan": None if eb is None else max(0, eb - n),
                        "cortes_con_faltantes": len(self.al.faltantes(ent))}
        out["_llamadas"] = self.llamadas
        return out


def _limpio_y(args: dict) -> dict:
    return {k: v for k, v in args.items() if v is not None}


def sin_privados(args: dict) -> dict:
    """Quita las llaves internas (_a, _b, _por) antes de mandar al conector."""
    return {k: v for k, v in args.items() if not k.startswith("_")}


async def pausa_minima(segundos: float, ultimo: list[float]) -> None:
    falta = segundos - (time.monotonic() - (ultimo[0] if ultimo else 0.0))
    if falta > 0:
        await asyncio.sleep(falta)
    if ultimo:
        ultimo[0] = time.monotonic()
    else:
        ultimo.append(time.monotonic())
