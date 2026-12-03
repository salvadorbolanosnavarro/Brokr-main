"""Rutas HTTP de la API de Cecil (montadas en /cecil del backend).

Públicamente se sirven en CECIL_API_URL (https://api.cecilapp.co), que el
Worker de Cloudflare traduce a /cecil/... de este servidor.

  /v1/<operación>        → una ruta por operación del catálogo (llave)
  /v1/llaves             → crear, listar y revocar llaves (sesión de Cecil)
  /v1, /v1/openapi.json  → descripción de la API
  /llaves                → página para administrar llaves
  /mcp, /oauth/…, /.well-known/…  → ver mcp.py y oauth.py
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from core.auth import get_user_id_from_token
from core.config import settings

from cecil_api import acceso, llaves, paginas
from cecil_api.catalogo import MODULOS, Operacion, operaciones
from cecil_api.ejecucion import contexto, ejecutar, token_de_peticion
from cecil_api.errores import ErrorCecil
from cecil_api.openapi import documento

log = logging.getLogger("cecil.api")
router = APIRouter(prefix="/cecil", include_in_schema=False)
_SIN_CACHE = {"Cache-Control": "no-store", "Vary": "Authorization"}


def respuesta_error(e: Exception) -> JSONResponse:
    if isinstance(e, ErrorCecil):
        return JSONResponse(e.cuerpo(), status_code=e.status, headers=_SIN_CACHE)
    log.exception("Error inesperado en la API de Cecil")
    return JSONResponse({"error": "Error interno de Cecil. Intenta de nuevo.", "status": 500}, status_code=500, headers=_SIN_CACHE)


async def _entrada(op: Operacion, request: Request) -> dict[str, Any]:
    entrada: dict[str, Any] = {}
    for clave, valor in request.query_params.multi_items():
        esquema = op.propiedades.get(clave) or {}
        if esquema.get("type") == "array":
            entrada.setdefault(clave, []).extend(v for v in valor.split(",") if v)
        else:
            entrada[clave] = valor
    if op.metodo in ("POST", "PATCH", "PUT"):
        cuerpo = await request.body()
        if cuerpo.strip():
            try:
                datos = await request.json()
            except ValueError:
                raise ErrorCecil(400, "El cuerpo debe ser JSON.")
            if not isinstance(datos, dict):
                raise ErrorCecil(400, "El cuerpo debe ser un objeto JSON.")
            entrada.update(datos)
    entrada.update(request.path_params)
    return entrada


def _manejador(op: Operacion):
    async def manejar(request: Request):
        try:
            ctx = await contexto(request, canal="zapier" if request.headers.get("x-cecil-cliente") == "zapier" else "rest")
            resultado = await ejecutar(ctx, op, await _entrada(op, request))
            return JSONResponse(resultado, headers=_SIN_CACHE)
        except Exception as e:  # noqa: BLE001 — se traduce a JSON
            return respuesta_error(e)
    manejar.__name__ = f"cecil_{op.nombre}"
    return manejar


# ── Ícono de Cecil (Claude, Zapier y navegadores lo piden en la raíz) ──────

_MARCA = Path(__file__).parent / "marca"
_ICONOS = {"favicon.ico": "image/x-icon", "icon.png": "image/png", "icon.svg": "image/svg+xml"}


def _servir_icono(archivo: str):
    async def icono():
        return FileResponse(_MARCA / archivo, media_type=_ICONOS[archivo],
                            headers={"Cache-Control": "public, max-age=86400"})
    return icono


for _archivo in _ICONOS:
    router.add_api_route(f"/{_archivo}", _servir_icono(_archivo), methods=["GET", "HEAD"], include_in_schema=False)


# ── Descripción ─────────────────────────────────────────────────────────────

@router.get("/v1")
async def indice(request: Request):
    if "text/html" in request.headers.get("accept", ""):
        # Navegadores y buscadores de íconos (Google, Claude): una portada con el ícono.
        return HTMLResponse(paginas.portada(), headers=paginas.cabeceras())
    return {
        "nombre": "API de Cecil", "version": "1",
        "base": f"{settings.cecil_api_url}/v1",
        "documentacion": f"{settings.cecil_api_url}/v1/openapi.json",
        "mcp": f"{settings.cecil_api_url}/mcp",
        "llaves": f"{settings.cecil_api_url}/llaves",
        "activa": acceso.api_encendida(),
        "modulos": [{"modulo": m, "descripcion": d,
                     "operaciones": [{"nombre": o.nombre, "metodo": o.metodo, "ruta": "/v1" + o.ruta, "accion": o.accion}
                                     for o in operaciones() if o.modulo == m]}
                    for m, d in MODULOS.items()],
    }


@router.get("/v1/openapi.json")
async def openapi():
    return documento()


# ── Llaves (con la sesión normal de Cecil, nunca con otra llave) ─────────────

async def _dueno(request: Request) -> str:
    if not acceso.api_encendida():
        raise ErrorCecil(503, "La API de Cecil está apagada.")
    if llaves.parece_llave(token_de_peticion(request)):
        raise ErrorCecil(403, "Las llaves se administran con tu sesión de Cecil, no con otra llave.")
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise ErrorCecil(401, "Inicia sesión en Cecil.")
    if not await acceso.puede_usar_api(user_id):
        raise ErrorCecil(403, "Tu cuenta no tiene acceso a la API de Cecil.")
    return user_id


@router.get("/v1/llaves")
async def llaves_listar(request: Request):
    try:
        return JSONResponse({"llaves": await llaves.listar(await _dueno(request))}, headers=_SIN_CACHE)
    except Exception as e:  # noqa: BLE001
        return respuesta_error(e)


@router.post("/v1/llaves")
async def llaves_crear(request: Request):
    try:
        user_id = await _dueno(request)
        try:
            datos = await request.json()
        except ValueError:
            datos = {}
        datos = datos if isinstance(datos, dict) else {}
        permisos = llaves.normalizar_permisos(datos.get("permisos"), MODULOS)
        creada = await llaves.crear(user_id, str(datos.get("nombre") or ""), permisos,
                                    expira_dias=datos.get("expira_dias") or None)
        return JSONResponse(creada, status_code=201, headers=_SIN_CACHE)
    except Exception as e:  # noqa: BLE001
        return respuesta_error(e)


@router.delete("/v1/llaves/{llave_id}")
async def llaves_revocar(llave_id: str, request: Request):
    try:
        await llaves.revocar(await _dueno(request), llave_id)
        return JSONResponse({"ok": True}, headers=_SIN_CACHE)
    except Exception as e:  # noqa: BLE001
        return respuesta_error(e)


@router.get("/llaves", response_class=HTMLResponse)
async def pagina_llaves():
    return HTMLResponse(paginas.llaves(), headers={"Cache-Control": "no-store", **paginas.cabeceras()})


# ── Una ruta por operación ─────────────────────────────────────────────────

for _op in operaciones():
    router.add_api_route("/v1" + _op.ruta, _manejador(_op), methods=[_op.metodo], include_in_schema=False,
                         name=f"cecil_{_op.nombre}")
