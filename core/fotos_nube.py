"""Copia a Cecil las fotos de inmuebles que siguen en servidores ajenos.

Corre en el servidor por lotes chicos. Lo hecho vive en fotos_copia_detalle, así
que un redeploy no pierde nada ni copia dos veces. No borra nada: guarda la liga
original de cada foto (fotos_copia_regresar la devuelve). Sólo trabaja con
renglones de fotos_copia en 'en_curso': nadie la enciende por accidente.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import uuid
from datetime import datetime, timedelta, timezone

from core.config import settings
from core.eb_migracion_job import DUENO_PROCESO, Db
from core.property_photos import FOTOS_BUCKET, importar_foto_externa

log = logging.getLogger("broquer.fotos_copia")
LOTE = 12
A_LA_VEZ = 3
LEASE = timedelta(minutes=10)
MAX_FALLOS = 8


async def copiar_foto(original: str, *, comprimir=None) -> str | None:
    if not original.startswith("data:image/"):
        return await importar_foto_externa(original, comprimir=comprimir)
    # Foto que quedó pegada dentro del registro en vez de guardarse como archivo.
    from core.file_validation import validar_archivo
    from core.storage import upload_object
    try:
        raw = base64.b64decode(original.split(",", 1)[1], validate=True)
        val = validar_archivo(raw, None, "foto_importada")
        return await upload_object(FOTOS_BUCKET, val.nombre_interno, raw, content_type=val.mime, timeout=60)
    except (binascii.Error, IndexError, ValueError):
        return None
    except Exception:
        return None


class Copia:
    def __init__(self, db: Db, fila: dict, *, dueno: str, copiar=copiar_foto, comprimir=None, pausa: float = 0.5,
                 ahora=lambda: datetime.now(timezone.utc)):
        self.db, self.org, self.dueno, self.copiar = db, fila["org_id"], dueno, copiar
        self.comprimir, self.pausa, self.ahora = comprimir, pausa, ahora
        self.fallos = int(fila.get("fallos") or 0)

    async def _turno(self, **datos) -> bool:
        """Renueva el turno; False si la pausaron o la lleva otro proceso."""
        ahora = self.ahora()
        return bool(await self.db.patch(
            "fotos_copia",
            {"org_id": f"eq.{self.org}", "estado": "eq.en_curso",
             "or": f'(lease_hasta.is.null,lease_hasta.lt."{ahora.isoformat()}",lease_dueno.eq.{self.dueno})'},
            {"lease_dueno": self.dueno, "lease_hasta": (ahora + LEASE).isoformat(), "actualizado_en": ahora.isoformat(), **datos},
            prefer="return=representation"))

    async def _soltar(self, **datos) -> None:
        await self.db.patch("fotos_copia", {"org_id": f"eq.{self.org}", "lease_dueno": f"eq.{self.dueno}"},
                            {"lease_dueno": None, "lease_hasta": None, "actualizado_en": self.ahora().isoformat(), **datos})

    async def _lote(self) -> bool:
        """Copia un lote. False si ya no queda ninguna."""
        filas = await self.db.post("rpc/fotos_copia_pendientes", {
            "p_org": self.org, "p_base": settings.supabase_url, "p_limite": LOTE}, timeout=60)
        if not filas:
            return False
        turno = asyncio.Semaphore(A_LA_VEZ)

        async def una(f: dict):
            async with turno:
                return await self.copiar(f["original"], comprimir=self.comprimir)
        nuevas = await asyncio.gather(*[una(f) for f in filas])
        # Si fallan todas, lo caído es la red o el almacén, no las fotos: no se
        # les cuenta el intento, salvo que ya vaya varias veces.
        if len(filas) >= 5 and not any(nuevas) and self.fallos < 3:
            raise RuntimeError("Ninguna foto del lote se pudo copiar.")
        await self.db.upsert("fotos_copia_detalle", [
            {"org_id": self.org, "propiedad_id": f["propiedad_id"], "huella": f["huella"], "original": f["original"],
             "nueva": n, "intentos": int(f["intentos"]) + 1} for f, n in zip(filas, nuevas)],
            conflict="propiedad_id,huella", prefer="resolution=merge-duplicates,return=minimal", timeout=60)
        if any(nuevas):
            self.fallos = 0
        await self._aplicar({f["propiedad_id"] for f, n in zip(filas, nuevas) if n})
        return True

    async def _aplicar(self, ids) -> None:
        if ids:
            await self.db.post("rpc/fotos_copia_aplicar", {"p_org": self.org, "p_ids": sorted(ids)}, timeout=60)

    async def correr(self) -> str:
        if not await self._turno(espera_hasta=None):
            return "perdida"
        try:
            # Un corte entre guardar el detalle y cambiar la liga se completa aquí.
            desde = 0
            while True:
                hechas = await self.db.get("fotos_copia_detalle", {
                    "org_id": f"eq.{self.org}", "nueva": "not.is.null", "select": "propiedad_id",
                    "order": "propiedad_id.asc,huella.asc", "limit": "1000", "offset": str(desde)}, timeout=60)
                await self._aplicar({h["propiedad_id"] for h in hechas})
                if len(hechas) < 1000:
                    break
                desde += 1000
            while await self._lote():
                if not await self._turno(fallos=self.fallos):
                    await self._soltar()
                    return "perdida"
                await asyncio.sleep(self.pausa)
            await self._soltar(estado="terminada", error=None, fallos=0)
            return "terminada"
        except Exception as e:
            fallos = self.fallos + 1
            datos: dict = {"fallos": fallos, "error": f"{type(e).__name__}: {e}"[:300]}
            if fallos >= MAX_FALLOS:
                datos["estado"] = "error"
            else:
                datos["espera_hasta"] = (self.ahora() + timedelta(minutes=10 * fallos)).isoformat()
            await self._soltar(**datos)
            return "error" if fallos >= MAX_FALLOS else "fallo"


async def revisar(db: Db, comprimir=None) -> None:
    ahora = datetime.now(timezone.utc)
    for fila in await db.get("fotos_copia", {"estado": "eq.en_curso", "select": "*"}):
        espera = fila.get("espera_hasta")
        if espera and datetime.fromisoformat(str(espera).replace("Z", "+00:00")) > ahora:
            continue
        r = await Copia(db, fila, dueno=f"{DUENO_PROCESO}{uuid.uuid4().hex[:4]}", comprimir=comprimir).correr()
        if r != "perdida":
            log.warning("Copia de fotos %s: %s", fila["org_id"], r)


async def ciclo(comprimir=None) -> None:
    db, avisado = Db(), None
    while True:
        try:
            await revisar(db, comprimir)
            avisado = None
        except Exception as e:
            if str(e) != avisado:   # p. ej. falta correr el SQL: una vez basta
                avisado = str(e)
                log.error("Falló la copia de fotos: %s", e)
        await asyncio.sleep(60)
