"""Runtime del alta automática desde WhatsApp: dependencias reales, ciclo y endpoints.

La lógica vive en ``routers.whatsapp_alta_colegas``; aquí solo se conecta con
Supabase, Storage, la API de Meta y la IA propia del usuario (Claude o ChatGPT).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, HTTPException, Request

from core.property_photos import FOTOS_BUCKET
from core.storage import download_object, object_path_from_url
from routers.whatsapp_access import _ids_visibles, _require_user
from routers.whatsapp_alta_colegas import (
    Deps, dar_de_alta, extraer_con_vision, faltantes, procesar_tandas_listas, revisar_pendientes,
    revisar_vencidos,
)
from routers.whatsapp_data import sb_delete, sb_get, sb_patch, sb_post
from routers.whatsapp_ia_propia import llave_de, marcar_falla
from routers.whatsapp_media_storage import WA_MEDIA_BUCKET, publicar_foto
from routers.whatsapp_time import hora_local
from routers.whatsapp_utils import in_filter

log = logging.getLogger("broquer.whatsapp2")
router = APIRouter()

# whatsapp.py registra aquí sus funciones de envío (evita un import circular).
_RUNTIME: dict = {}


def configurar(*, wa_send_text, guardar_mensaje, guardar_nota, enviar_push, get_org_context) -> None:
    _RUNTIME.update(wa_send_text=wa_send_text, guardar_mensaje=guardar_mensaje, guardar_nota=guardar_nota,
                    enviar_push=enviar_push, get_org_context=get_org_context)


async def _descargar_medio(ruta: str) -> bytes | None:
    try:
        return await download_object(WA_MEDIA_BUCKET, ruta, timeout=40)
    except Exception:
        return None


async def _descargar_foto_publica(url: str) -> bytes | None:
    ruta = object_path_from_url(FOTOS_BUCKET, url)
    if not ruta:
        return None
    try:
        return await download_object(FOTOS_BUCKET, ruta, timeout=40)
    except Exception:
        return None


async def _extraer(mensajes, imagenes, pendientes, user_id: str | None = None):
    """Con la IA propia del dueño de la cuenta; nunca con la llave del servidor."""
    try:
        llave = await llave_de(user_id, sb_get=sb_get)
    except Exception as e:
        log.warning("Alta de colegas: no se pudo leer la IA propia de %s: %s", user_id, e)
        llave = None

    async def _falla(cfg, status, err):
        return await marcar_falla(cfg, status, err, sb_patch=sb_patch,
                                  enviar_push=_RUNTIME.get("enviar_push", _nada), log=log)

    return await extraer_con_vision(mensajes, imagenes, pendientes, httpx=httpx, llave=llave, log=log,
                                    on_llave_falla=_falla)


async def _nada(*a, **k):
    return None


def deps() -> Deps:
    return Deps(
        sb_get=sb_get, sb_post=sb_post, sb_patch=sb_patch, sb_delete=sb_delete,
        enviar_push=_RUNTIME.get("enviar_push", _nada),
        wa_send_text=_RUNTIME.get("wa_send_text", _nada),
        guardar_mensaje=_RUNTIME.get("guardar_mensaje", _nada),
        guardar_nota=_RUNTIME.get("guardar_nota", _nada),
        descargar_medio=_descargar_medio, descargar_foto_publica=_descargar_foto_publica,
        publicar_foto=publicar_foto, extraer=_extraer,
        get_org_context=_RUNTIME.get("get_org_context", _nada),
        now=lambda: datetime.now(timezone.utc), hora_local=hora_local, log=log,
    )


async def ciclo() -> None:
    """Cada minuto: tandas con 15 min de silencio y borradores con 72 h sin completar.

    Cada 5 minutos, además, revisa los borradores abiertos (ciudad de la cuenta
    y propiedades que el asesor ya subió por su cuenta).
    """
    vuelta = 0
    while True:
        try:
            d = deps()
            n = await procesar_tandas_listas(d)
            if n:
                log.info("Alta de colegas: %s tanda(s) evaluadas", n)
            if vuelta % 5 == 0:
                r = await revisar_pendientes(d)
                if r["creadas"] or r["ya_subidas"]:
                    log.info("Alta de colegas: %s creadas, %s ya subidas por el asesor",
                             len(r["creadas"]), len(r["ya_subidas"]))
            await revisar_vencidos(d)
        except Exception as e:
            log.error("Alta de colegas: falló la revisión: %s", e)
        vuelta += 1
        await asyncio.sleep(60)


# ─────────────────────────────────────────────────────────────────────────
# "Propiedades de colegas por completar"
# ─────────────────────────────────────────────────────────────────────────

async def _borrador_visible(request: Request, borrador_id: str) -> tuple[str, dict]:
    user_id = await _require_user(request)
    ids = await _ids_visibles(user_id)
    filas = await sb_get("wa2_borradores_propiedad", {"id": f"eq.{borrador_id}", "user_id": in_filter(ids),
                                                      "select": "*", "limit": "1"})
    if not filas:
        raise HTTPException(status_code=404, detail="Borrador no encontrado")
    return user_id, filas[0]


@router.get("/alta-colegas/pendientes")
async def pendientes(request: Request):
    user_id = await _require_user(request)
    ids = await _ids_visibles(user_id)
    filas = await sb_get("wa2_borradores_propiedad", {
        "user_id": in_filter(ids), "estado": "in.(pendiente,por_completar)",
        "select": "id,estado,datos,fotos,faltantes,colega_nombre,colega_telefono,conversacion_id,"
                  "solicitud_enviada_at,created_at",
        "order": "created_at.desc", "limit": "100"})
    for f in filas:
        f["num_fotos"] = len(f.pop("fotos", None) or [])
    return {"borradores": filas}


@router.post("/alta-colegas/{borrador_id}/descartar")
async def descartar(borrador_id: str, request: Request):
    _, b = await _borrador_visible(request, borrador_id)
    await sb_patch("wa2_borradores_propiedad", {"id": f"eq.{b['id']}"},
                   {"estado": "descartado", "updated_at": datetime.now(timezone.utc).isoformat()})
    return {"ok": True}


@router.post("/alta-colegas/{borrador_id}/crear")
async def crear_asi(borrador_id: str, request: Request):
    """El asesor decide darla de alta con lo que hay (sigue siendo 'ajena' y sin verificar)."""
    _, b = await _borrador_visible(request, borrador_id)
    d = deps()
    r = await dar_de_alta(b, b.get("datos") or {}, b.get("fotos") or [], b.get("colega_nombre") or "",
                          b.get("colega_telefono") or "", d, forzar=True)
    if not r.get("propiedad_id"):
        raise HTTPException(status_code=500, detail="No se pudo crear la propiedad")
    return r


__all__ = ["router", "configurar", "ciclo", "deps", "faltantes"]
