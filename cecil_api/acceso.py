"""Quién puede usar la API de Cecil.

Decisión del dueño (3/dic/2026): solo sus cuentas y las de su equipo. En
concreto, una cuenta puede usar la API si TODO esto se cumple:

1. CECIL_API_ACTIVA está encendida (interruptor general; apagada por defecto).
2. La cuenta está activa en Cecil (`usuarios.activo` no es falso).
3. La cuenta está en CECIL_UI_USER_IDS (las mismas cuentas del piloto de
   Cecil), o es miembro ACTIVO de una empresa cuyo dueño está en esa lista,
   o es miembro ACTIVO de una empresa de CECIL_API_ORG_IDS (28/dic/2026:
   Grupo Navarro y sus agentes). Esa lista abre solo la API y el MCP; no
   cambia quién ve la interfaz de Cecil.

Ser elegible no da permisos de datos: lo que cada cuenta ve y cambia lo siguen
decidiendo sus permisos en Cecil (RLS y endpoints). Esto solo abre la puerta.
"""
from __future__ import annotations

import time
from typing import Optional

from core.config import settings
from core.database import get_rows

_CACHE_SEGUNDOS = 60.0
_cache: dict[str, tuple[float, bool]] = {}


def cuentas_base() -> set[str]:
    return {item.strip() for item in (settings.cecil_ui_user_ids or "").split(",") if item.strip()}


def empresas_extra() -> set[str]:
    return {item.strip() for item in (settings.cecil_api_org_ids or "").split(",") if item.strip()}


def api_encendida() -> bool:
    return bool(settings.cecil_api_activa)


async def es_equipo_de(user_id: str, duenos: set[str]) -> bool:
    """¿Es miembro ACTIVO de una empresa cuyo dueño está en `duenos`?

    Los errores de la base se propagan: quien llama decide qué hacer. La usa
    también el diseño (routers/cecil_ui.py).
    """
    if not duenos:
        return False
    membresias = await get_rows("organizacion_miembros", {
        "user_id": f"eq.{user_id}", "activo": "eq.true", "select": "org_id", "limit": "20",
    })
    org_ids = [m["org_id"] for m in membresias if m.get("org_id")]
    if not org_ids:
        return False
    lista_orgs = ",".join(org_ids)
    lista_duenos = ",".join(sorted(duenos))
    orgs = await get_rows("organizaciones", {
        "id": f"in.({lista_orgs})", "owner_id": f"in.({lista_duenos})", "select": "id", "limit": "1",
    })
    return bool(orgs)


async def _calcular(user_id: str) -> bool:
    usuarios = await get_rows("usuarios", {"id": f"eq.{user_id}", "select": "activo", "limit": "1"})
    if not usuarios or usuarios[0].get("activo") is False:
        return False
    base = cuentas_base()
    if user_id in base:
        return True
    extra = empresas_extra()
    if extra:
        membresias = await get_rows("organizacion_miembros", {
            "user_id": f"eq.{user_id}", "activo": "eq.true",
            "org_id": f"in.({','.join(sorted(extra))})", "select": "org_id", "limit": "20",
        })
        if any(m.get("org_id") in extra for m in membresias):
            return True
    return await es_equipo_de(user_id, base)


async def puede_usar_api(user_id: Optional[str]) -> bool:
    if not user_id or not api_encendida():
        return False
    ahora = time.monotonic()
    guardado = _cache.get(user_id)
    if guardado and ahora - guardado[0] < _CACHE_SEGUNDOS:
        return guardado[1]
    try:
        resultado = await _calcular(user_id)
    except Exception:
        resultado = False  # ante la duda, cerrado
    _cache[user_id] = (ahora, resultado)
    return resultado


def olvidar(user_id: str | None = None) -> None:
    if user_id:
        _cache.pop(user_id, None)
    else:
        _cache.clear()
