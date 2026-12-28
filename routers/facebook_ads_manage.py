"""List the ads inside a campaign and pause/activate one ad (ads_read, ads_management).

Only ads in the ad account the user selected in their profile can be read or
changed: the ad's account_id is checked against the saved ad_account_id.
"""
from __future__ import annotations

import re

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core.auth import get_user_id_from_token
from core.facebook_connection_store import get_facebook_meta
from core.facebook_graph import _fb_exigir_ok, _fb_get_json, _fb_paginate, _fb_request
from core.facebook_insights import FB_INSIGHTS_FIELDS, normalize_facebook_insights

router = APIRouter()
_ID = re.compile(r"^[0-9]+$")


class FbAdToggle(BaseModel):
    ad_id: str
    status: str


def _digits(value) -> str:
    return str(value or "").replace("act_", "").strip()


async def _context(request: Request) -> tuple[str, str]:
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="No autenticado")
    meta = await get_facebook_meta(user_id)
    token = meta.get("user_token", "")
    if not token:
        raise HTTPException(status_code=400, detail="Reconecta tu Facebook.")
    account = _digits(meta.get("ad_account_id"))
    if not account:
        raise HTTPException(status_code=400, detail="Selecciona una cuenta publicitaria en tu perfil.")
    return token, account


async def _check_owner(client, token: str, object_id: str, account: str) -> dict:
    data = await _fb_get_json(
        client,
        object_id,
        token=token,
        params={"fields": "account_id,name,status,effective_status"},
        prefix="No se encontró en Facebook",
    )
    if _digits(data.get("account_id")) != account:
        raise HTTPException(status_code=403, detail="Eso no pertenece a tu cuenta publicitaria.")
    return data


@router.get("/facebook/campaign/ads")
async def facebook_campaign_ads(request: Request, campaign_id: str = ""):
    """Ads of one campaign with their status and last-7-days metrics."""
    campaign_id = (campaign_id or "").strip()
    if not _ID.match(campaign_id):
        raise HTTPException(status_code=400, detail="campaign_id no válido")
    token, account = await _context(request)
    async with httpx.AsyncClient(timeout=40) as client:
        await _check_owner(client, token, campaign_id, account)
        ads = await _fb_paginate(
            client,
            f"{campaign_id}/ads",
            token=token,
            params={
                "fields": "id,name,status,effective_status,created_time,"
                "creative{thumbnail_url,title,body}",
                "limit": "50",
            },
            max_items=100,
            prefix="Error obteniendo anuncios",
        )
        metricas: dict = {}
        try:
            filas = await _fb_paginate(
                client,
                f"{campaign_id}/insights",
                token=token,
                params={"level": "ad", "fields": FB_INSIGHTS_FIELDS + ",ad_id",
                        "date_preset": "last_7d", "limit": "100"},
                max_items=200,
                prefix="Error obteniendo métricas",
            )
            metricas = {f.get("ad_id"): normalize_facebook_insights(f) for f in filas if f.get("ad_id")}
        except HTTPException:
            metricas = {}
    vacio = normalize_facebook_insights({})
    salida = []
    for ad in ads:
        creative = ad.get("creative") or {}
        salida.append({
            "id": ad.get("id", ""),
            "name": ad.get("name", ""),
            "status": ad.get("status", ""),
            "effective_status": ad.get("effective_status", ""),
            "created_time": ad.get("created_time", ""),
            "thumbnail": creative.get("thumbnail_url", ""),
            "title": creative.get("title", ""),
            "body": (creative.get("body") or "")[:280],
            **metricas.get(ad.get("id"), vacio),
        })
    return {"campaign_id": campaign_id, "ads": salida}


@router.post("/facebook/ad/toggle")
async def facebook_ad_toggle(req: FbAdToggle, request: Request):
    """Pause or activate one ad of the user's ad account."""
    ad_id = (req.ad_id or "").strip()
    if not _ID.match(ad_id):
        raise HTTPException(status_code=400, detail="ad_id no válido")
    if req.status not in ("ACTIVE", "PAUSED"):
        raise HTTPException(status_code=400, detail="status debe ser ACTIVE o PAUSED")
    token, account = await _context(request)
    async with httpx.AsyncClient(timeout=30) as client:
        await _check_owner(client, token, ad_id, account)
        resp = await _fb_request(client, "POST", ad_id, token=token, json_body={"status": req.status})
        _fb_exigir_ok(resp, "No se pudo cambiar el anuncio")
        verificado = await _check_owner(client, token, ad_id, account)
    return {
        "ok": verificado.get("status") == req.status,
        "ad_id": ad_id,
        "status": verificado.get("status", req.status),
        "effective_status": verificado.get("effective_status", ""),
    }
