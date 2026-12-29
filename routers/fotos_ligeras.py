"""Versión ligera de una foto pública de inmueble, hecha al momento si falta."""
from __future__ import annotations

import asyncio

import httpx
from fastapi import APIRouter, HTTPException, Response

from core.config import settings
from core.fotos_ligeras import ciclo, hacer_ligera, ruta_ligera

router = APIRouter()
_tarea: asyncio.Task | None = None


@router.get("/fotos/mini/{nombre}")
async def foto_ligera(nombre: str):
    if not ruta_ligera(nombre):
        raise HTTPException(status_code=404, detail="Foto no encontrada.")
    try:
        datos = await hacer_ligera(nombre)
    except (httpx.HTTPError, ValueError, OSError):
        raise HTTPException(status_code=404, detail="Foto no encontrada.")
    return Response(datos, media_type="image/webp", headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.on_event("startup")
async def _iniciar() -> None:
    global _tarea
    if _tarea or settings.sin_trabajos_fondo or not settings.reminders_enabled:  # sólo en UNA instancia
        return
    _tarea = asyncio.create_task(ciclo())
