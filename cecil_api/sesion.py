"""Sesión delegada: el servidor obtiene una sesión REAL del dueño de la llave.

Con esa sesión la API consulta la base y los endpoints de Cecil exactamente
como lo haría la app con el usuario adentro, así que las reglas de RLS y de
permisos de empresa aplican sin reimplementarlas (y sin abrir nada de más).

Cómo se obtiene: con la llave de servicio se pide un enlace mágico para el
correo de la cuenta (`/auth/v1/admin/generate_link`, que NO envía correo) y se
canjea su `hashed_token` en `/auth/v1/verify`. La sesión se guarda en memoria
y se renueva con su refresh token; si eso falla, se pide una nueva.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Optional

import httpx

from core.config import settings
from core.database import service_headers

from cecil_api.errores import ErrorCecil

_MARGEN_SEGUNDOS = 120


@dataclass
class _Sesion:
    access_token: str
    refresh_token: str
    vence: float


_sesiones: dict[str, _Sesion] = {}
_candados: dict[str, asyncio.Lock] = {}


def _auth_url(ruta: str) -> str:
    settings.require_supabase_public()
    return f"{settings.supabase_url}/auth/v1/{ruta.lstrip('/')}"


def _headers_publicos() -> dict[str, str]:
    return {"apikey": settings.supabase_anon_key, "Content-Type": "application/json"}


def _desde_respuesta(datos: dict, user_id: str) -> _Sesion:
    token = datos.get("access_token")
    usuario = datos.get("user") or {}
    if not token or usuario.get("id") != user_id:
        raise ErrorCecil(502, "No se pudo abrir la sesión de la cuenta.")
    vida = int(datos.get("expires_in") or 3600)
    return _Sesion(token, datos.get("refresh_token") or "", time.time() + vida)


async def _renovar(cliente: httpx.AsyncClient, sesion: _Sesion, user_id: str) -> Optional[_Sesion]:
    if not sesion.refresh_token:
        return None
    r = await cliente.post(
        _auth_url("token"), params={"grant_type": "refresh_token"},
        headers=_headers_publicos(), json={"refresh_token": sesion.refresh_token},
    )
    if r.status_code != 200:
        return None
    try:
        return _desde_respuesta(r.json(), user_id)
    except (ValueError, ErrorCecil):
        return None


async def _nueva(cliente: httpx.AsyncClient, user_id: str) -> _Sesion:
    r = await cliente.get(_auth_url(f"admin/users/{user_id}"), headers=service_headers())
    if r.status_code != 200:
        raise ErrorCecil(401, "La cuenta de esta llave ya no existe.")
    correo = (r.json() or {}).get("email")
    if not correo:
        raise ErrorCecil(409, "La cuenta de esta llave no tiene correo y no puede usar la API.")
    r = await cliente.post(
        _auth_url("admin/generate_link"), headers=service_headers(),
        json={"type": "magiclink", "email": correo},
    )
    if r.status_code != 200:
        raise ErrorCecil(502, "No se pudo abrir la sesión de la cuenta.")
    datos = r.json() or {}
    hashed = datos.get("hashed_token") or (datos.get("properties") or {}).get("hashed_token")
    if not hashed:
        raise ErrorCecil(502, "No se pudo abrir la sesión de la cuenta.")
    ultima = None
    for tipo in ("magiclink", "email"):
        r = await cliente.post(_auth_url("verify"), headers=_headers_publicos(),
                               json={"type": tipo, "token_hash": hashed})
        if r.status_code == 200:
            return _desde_respuesta(r.json(), user_id)
        ultima = r.status_code
    raise ErrorCecil(502, f"No se pudo abrir la sesión de la cuenta ({ultima}).")


async def token_de(user_id: str, *, forzar: bool = False) -> str:
    """Access token vigente de la cuenta `user_id`."""
    candado = _candados.setdefault(user_id, asyncio.Lock())
    async with candado:
        actual = _sesiones.get(user_id)
        if actual and not forzar and actual.vence - time.time() > _MARGEN_SEGUNDOS:
            return actual.access_token
        async with httpx.AsyncClient(timeout=15) as cliente:
            nueva = await _renovar(cliente, actual, user_id) if actual else None
            if nueva is None:
                nueva = await _nueva(cliente, user_id)
        _sesiones[user_id] = nueva
        return nueva.access_token


def olvidar(user_id: str | None = None) -> None:
    if user_id:
        _sesiones.pop(user_id, None)
    else:
        _sesiones.clear()
