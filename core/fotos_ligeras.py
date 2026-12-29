"""Versión ligera de las fotos de inmuebles (listas, buscador y tira de la ficha).

La original nunca se toca. La ligera vive en el mismo bucket, en
``mini/<nombre de la original>.webp``: el navegador la pide directo ahí y, si
todavía no existe, a ``/fotos/mini/<nombre>``, que la hace en ese momento.
``ciclo`` va haciendo por adelantado las que faltan.
"""
from __future__ import annotations

import asyncio
import io
import logging
import re

import httpx

from core.config import settings
from core.property_photos import FOTOS_BUCKET
from core.storage import download_object, object_path_from_url, upload_object

log = logging.getLogger("broquer.fotos_ligeras")
LADO, CALIDAD = 720, 70
CARPETA = "mini/"
NOMBRE = re.compile(r"[A-Za-z0-9._-]{5,160}\.(?:jpe?g|png|webp)", re.IGNORECASE)
MAX_PIXELES = 40_000_000
_turno = asyncio.Semaphore(3)
_en_curso: dict[str, asyncio.Task] = {}


def ruta_ligera(nombre: str) -> str | None:
    return f"{CARPETA}{nombre}.webp" if NOMBRE.fullmatch(nombre or "") else None


def reducir(raw: bytes) -> bytes:
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(raw)) as im:
        if im.width * im.height > MAX_PIXELES:
            raise ValueError("Foto demasiado grande")
        im.draft("RGB", (LADO * 2, LADO * 2))  # JPEG: decodifica ya reducida
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
        im.thumbnail((LADO, LADO), Image.LANCZOS)
        salida = io.BytesIO()
        im.save(salida, format="WEBP", quality=CALIDAD, method=4)
        return salida.getvalue()


async def _hacer(nombre: str) -> bytes:
    async with _turno:
        raw = await download_object(FOTOS_BUCKET, nombre, timeout=40)
        ligera = await asyncio.to_thread(reducir, raw)
        await upload_object(FOTOS_BUCKET, ruta_ligera(nombre), ligera, content_type="image/webp", timeout=40)
        return ligera


async def hacer_ligera(nombre: str) -> bytes:
    """Hace y guarda la versión ligera. Pedida dos veces a la vez, se hace una."""
    if not ruta_ligera(nombre):
        raise ValueError("Nombre de foto inválido")
    tarea = _en_curso.get(nombre)
    if tarea is None:
        tarea = _en_curso[nombre] = asyncio.create_task(_hacer(nombre))
        tarea.add_done_callback(lambda _t: _en_curso.pop(nombre, None))
    return await asyncio.shield(tarea)


async def _hechas() -> set[str]:
    """Nombres (de la original) que ya tienen versión ligera."""
    nombres: set[str] = set()
    cabeceras = {"apikey": settings.supabase_service_key, "Authorization": f"Bearer {settings.supabase_service_key}"}
    async with httpx.AsyncClient(timeout=60) as client:
        while True:
            r = await client.post(f"{settings.supabase_url}/storage/v1/object/list/{FOTOS_BUCKET}", headers=cabeceras,
                                  json={"prefix": CARPETA, "limit": 1000, "offset": len(nombres),
                                        "sortBy": {"column": "name", "order": "asc"}})
            r.raise_for_status()
            filas = r.json()
            antes = len(nombres)
            nombres.update(f["name"] for f in filas)
            if len(filas) < 1000 or len(nombres) == antes:
                return {n.removesuffix(".webp") for n in nombres}


async def _usadas(db) -> list[str]:
    """Fotos que usa algún inmueble; primero las portadas, que son las de las listas."""
    portadas: dict[str, None] = {}
    demas: dict[str, None] = {}
    cursor = None
    while True:
        filtro = {"select": "id,fotos", "order": "id.asc", "limit": "500"}
        if cursor:
            filtro["id"] = f"gt.{cursor}"
        filas = await db.get("propiedades", filtro, timeout=60)
        for f in filas:
            for i, url in enumerate(f.get("fotos") or []):
                nombre = object_path_from_url(FOTOS_BUCKET, url) if str(url).startswith(settings.supabase_url) else None
                if nombre and ruta_ligera(nombre):
                    (demas if i else portadas)[nombre] = None
        if len(filas) < 500:
            return [*portadas, *(n for n in demas if n not in portadas)]
        cursor = filas[-1]["id"]


async def ponerse_al_dia(db, *, pausa: float = 0.15, imposibles: set[str] | None = None) -> int:
    imposibles = set() if imposibles is None else imposibles
    hechas = await _hechas()
    n = 0
    for nombre in await _usadas(db):
        if nombre in hechas or nombre in imposibles:
            continue
        try:
            await hacer_ligera(nombre)
            n += 1
        except Exception:  # borrada, dañada o sin red: esa lista usa la original
            imposibles.add(nombre)
        await asyncio.sleep(pausa)
    return n


async def ciclo() -> None:
    from core.eb_migracion_job import Db
    db, imposibles = Db(), set()
    await asyncio.sleep(45)  # primero que arranque el servidor
    while True:
        try:
            n = await ponerse_al_dia(db, imposibles=imposibles)
            if n:
                log.warning("Fotos ligeras: %s nuevas, %s no se pudieron", n, len(imposibles))
        except Exception as e:
            log.error("Fotos ligeras: %s: %s", type(e).__name__, e)
        await asyncio.sleep(6 * 3600)
