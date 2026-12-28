"""«Ver lo mismo que mis compañeros»: el candado del backend.

El backend entra a la base con service role, así que RLS no lo detiene. Para
quien eligió ver solo lo de su empresa (tabla ``elecciones_datos_empresa``),
este módulo agrega el filtro de empresa a cada lectura, edición y borrado que
pasa por ``core/database.py``. Es el espejo de la política «solo datos de mi
empresa si asi lo eligio» (20261228-invitaciones-solo-cuentas-nuevas.sql).

La persona sale de la sesión (la fija ``core/auth.py``) o, en los procesos sin
sesión (WhatsApp, avisos, recordatorios), del filtro ``user_id=eq.…`` de la
propia consulta. Para todos los demás no cambia nada.
"""
from __future__ import annotations

import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Mapping, Optional

import httpx

from core.config import settings

# Siempre llevan empresa: una fila sin empresa no se muestra.
TABLAS_ESTRICTAS = frozenset({"propiedades", "contactos", "tareas", "actividades", "contactos_propiedades"})
# Una fila sin empresa es de la persona, no de su cuenta anterior.
TABLAS_FLEXIBLES = frozenset({
    "listas_propiedades", "machotes_contrato", "pipeline_etapas", "respuestas_guardadas",
    "fuentes_captacion", "testimonios", "user_integrations", "acm_analisis",
    "requerimientos_busqueda", "cierres",
})
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_NINGUNA = "00000000-0000-0000-0000-000000000000"
_VIGENCIA = 60.0

_usuario: ContextVar[Optional[str]] = ContextVar("alcance_usuario", default=None)
_completo: ContextVar[bool] = ContextVar("alcance_completo", default=False)
_elecciones: dict[str, Optional[str]] = {}
_leidas_en: Optional[float] = None


def fijar_usuario(user_id: Optional[str]) -> None:
    """La persona por la que se trabaja en esta petición."""
    _usuario.set(user_id)


@contextmanager
def alcance_completo():
    """Para eliminar la cuenta: ahí sí hay que alcanzar todo lo suyo."""
    marca = _completo.set(True)
    try:
        yield
    finally:
        _completo.reset(marca)


def olvidar() -> None:
    global _leidas_en
    _elecciones.clear()
    _leidas_en = None


async def _leer(tabla: str, params: dict[str, str]) -> Optional[list[dict[str, Any]]]:
    """Filas, o None si la tabla todavía no existe. Cualquier otra falla se propaga."""
    headers = {"apikey": settings.supabase_service_key, "Authorization": f"Bearer {settings.supabase_service_key}"}
    async with httpx.AsyncClient(timeout=8) as client:
        r = await client.get(f"{settings.supabase_url}/rest/v1/{tabla}", headers=headers, params=params)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    filas = r.json()
    return filas if isinstance(filas, list) else []


async def _eleccion(user_id: str) -> Optional[str]:
    global _leidas_en
    fresca = _leidas_en is not None and time.monotonic() - _leidas_en < _VIGENCIA
    # Quien aún no elige se vuelve a revisar cada vez: su elección aplica al
    # instante. Quien no está en la tabla no vuelve a consultarse en un minuto.
    if fresca and not (user_id in _elecciones and _elecciones[user_id] is None):
        return _elecciones.get(user_id)
    try:
        filas = await _leer("elecciones_datos_empresa", {"select": "user_id,eleccion"})
    except (httpx.HTTPError, ValueError):
        # Sin respuesta solo se sigue si ya se sabe que no le toca o que ya eligió.
        if _leidas_en is not None and not (user_id in _elecciones and _elecciones[user_id] is None):
            return _elecciones.get(user_id)
        raise
    _elecciones.clear()
    _elecciones.update({f["user_id"]: f.get("eleccion") for f in filas or [] if f.get("user_id")})
    _leidas_en = time.monotonic()
    return _elecciones.get(user_id)


def _de_la_consulta(params: Mapping[str, Any]) -> Optional[str]:
    for campo in ("user_id", "asignado_a"):
        valor = params.get(campo)
        if isinstance(valor, str) and valor.startswith("eq."):
            return valor[3:]
    return None


async def empresa_obligada(user_id: Optional[str]) -> Optional[str]:
    """La única empresa cuyos datos puede ver, o None si no eligió eso."""
    if not user_id or not _UUID.match(user_id) or not settings.supabase_url or not settings.supabase_service_key:
        return None
    if await _eleccion(user_id) != "equipo":
        return None
    filas = await _leer("organizacion_miembros", {
        "user_id": f"eq.{user_id}", "activo": "eq.true", "select": "org_id", "limit": "1"})
    return (filas[0].get("org_id") if filas else None) or _NINGUNA


async def acotar(tabla: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """Los mismos parámetros, con el filtro de empresa si a esta persona le toca."""
    salida = dict(params)
    if _completo.get() or tabla not in TABLAS_ESTRICTAS and tabla not in TABLAS_FLEXIBLES:
        return salida
    if tabla == "propiedades" and salida.get("en_bolsa") == "eq.true":
        return salida  # la bolsa es pública para todos los usuarios de Cecil
    org = None
    for quien in dict.fromkeys((_usuario.get(), _de_la_consulta(salida))):
        org = await empresa_obligada(quien)
        if org:
            break
    if not org:
        return salida
    regla = f"org_id.eq.{org}" if tabla in TABLAS_ESTRICTAS else f"or(org_id.is.null,org_id.eq.{org})"
    previo = str(salida.get("and") or "").strip()
    salida["and"] = f"({regla},and{previo})" if previo else f"({regla})"
    return salida
