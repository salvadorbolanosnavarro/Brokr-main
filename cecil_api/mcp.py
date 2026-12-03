"""Servidor MCP de Cecil (transporte Streamable HTTP, sin estado).

Una herramienta por operación del catálogo, filtradas por los permisos de la
llave: una llave de solo lectura ni siquiera ve las herramientas de escritura.
Autenticación: `Authorization: Bearer <llave>` (Claude Code, Cursor…) u OAuth
(conectores remotos de Claude), que entrega una llave igual.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from core.config import settings

from cecil_api.catalogo import MODULOS, Operacion, obtener, operaciones
from cecil_api.ejecucion import Contexto, autorizada, contexto, ejecutar
from cecil_api.errores import ErrorCecil

router = APIRouter(prefix="/cecil", include_in_schema=False)

VERSIONES = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
_MAX_TEXTO = 200_000

INSTRUCCIONES = (
    "Estás conectado a la cuenta de Cecil (CRM inmobiliario) del usuario. Ves y cambias exactamente lo que él "
    "ve y cambia en Cecil, incluidos los permisos de su empresa. Empieza con mi_cuenta si no sabes quién es. "
    "Para encontrar registros usa las herramientas de búsqueda y después las de detalle con el id. Los ids de "
    "agentes (user_id, asignado_a) se traducen a nombres con equipo_listar. Fechas: AAAA-MM-DD, hora de México. "
    "Antes de cualquier herramienta que mande algo fuera de Cecil (whatsapp_enviar) o gaste créditos "
    "(acm_investigar), confirma con el usuario. Nunca inventes datos: si algo no está en Cecil, dilo."
)


def _herramienta(op: Operacion) -> dict:
    return {
        "name": op.nombre,
        "title": op.titulo,
        "description": f"[{MODULOS[op.modulo]}] {op.descripcion}",
        "inputSchema": op.esquema(),
        "annotations": {
            "title": op.titulo,
            "readOnlyHint": op.accion == "leer",
            "destructiveHint": op.destructiva,
            "idempotentHint": op.accion == "leer",
            "openWorldHint": op.externa,
        },
    }


def _resultado_rpc(id_: Any, resultado: dict) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "result": resultado}


def _error_rpc(id_: Any, codigo: int, mensaje: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": codigo, "message": mensaje}}


def _texto(datos: Any) -> str:
    texto = json.dumps(datos, ensure_ascii=False, default=str)
    if len(texto) > _MAX_TEXTO:
        texto = texto[:_MAX_TEXTO] + '… [respuesta recortada: usa filtros, límite o desplazamiento para ver el resto]'
    return texto


async def _llamar(ctx: Contexto, params: dict) -> dict:
    nombre = params.get("name")
    op = obtener(nombre) if isinstance(nombre, str) else None
    if not op or not autorizada(ctx, op):
        raise ValueError(f"Herramienta desconocida: {nombre}")
    argumentos = params.get("arguments") or {}
    if not isinstance(argumentos, dict):
        raise ValueError("arguments debe ser un objeto.")
    try:
        datos = await ejecutar(ctx, op, argumentos)
    except ErrorCecil as e:
        return {"content": [{"type": "text", "text": f"Error {e.status}: {e.mensaje}"}], "isError": True}
    resultado: dict[str, Any] = {"content": [{"type": "text", "text": _texto(datos)}], "isError": False}
    if isinstance(datos, dict) and len(resultado["content"][0]["text"]) < _MAX_TEXTO:
        resultado["structuredContent"] = json.loads(json.dumps(datos, default=str))
    return resultado


async def _atender(ctx: Contexto, mensaje: Any) -> Optional[dict]:
    if not isinstance(mensaje, dict) or mensaje.get("jsonrpc") != "2.0" or not isinstance(mensaje.get("method"), str):
        return _error_rpc(mensaje.get("id") if isinstance(mensaje, dict) else None, -32600, "Petición JSON-RPC no válida.")
    metodo, id_ = mensaje["method"], mensaje.get("id")
    params = mensaje.get("params") or {}
    if "id" not in mensaje:  # notificación: no lleva respuesta
        return None
    if metodo == "initialize":
        pedida = params.get("protocolVersion")
        return _resultado_rpc(id_, {
            "protocolVersion": pedida if pedida in VERSIONES else VERSIONES[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "cecil", "title": "Cecil", "version": "1.0.0", "websiteUrl": "https://cecilapp.co",
                           "icons": [{"src": f"{settings.cecil_api_url}/icon.png", "mimeType": "image/png", "sizes": ["512x512"]},
                                     {"src": f"{settings.cecil_api_url}/icon.svg", "mimeType": "image/svg+xml", "sizes": ["any"]}]},
            "instructions": INSTRUCCIONES,
        })
    if metodo == "ping":
        return _resultado_rpc(id_, {})
    if metodo == "tools/list":
        return _resultado_rpc(id_, {"tools": [_herramienta(op) for op in operaciones() if autorizada(ctx, op)]})
    if metodo == "tools/call":
        try:
            return _resultado_rpc(id_, await _llamar(ctx, params))
        except ValueError as e:
            return _error_rpc(id_, -32602, str(e))
    if metodo in ("resources/list", "resources/templates/list", "prompts/list"):
        clave = {"resources/list": "resources", "resources/templates/list": "resourceTemplates", "prompts/list": "prompts"}[metodo]
        return _resultado_rpc(id_, {clave: []})
    return _error_rpc(id_, -32601, f"Método no soportado: {metodo}")


def _no_autorizado(e: ErrorCecil) -> JSONResponse:
    metadatos = f"{settings.cecil_api_url}/.well-known/oauth-protected-resource/mcp"
    cabeceras = {"Cache-Control": "no-store"}
    if e.status == 401:
        cabeceras["WWW-Authenticate"] = f'Bearer resource_metadata="{metadatos}", error="invalid_token"'
    return JSONResponse(e.cuerpo(), status_code=e.status, headers=cabeceras)


@router.post("/mcp")
async def mcp(request: Request):
    try:
        ctx = await contexto(request, canal="mcp")
    except ErrorCecil as e:
        return _no_autorizado(e)
    try:
        cuerpo = await request.json()
    except ValueError:
        return JSONResponse(_error_rpc(None, -32700, "JSON no válido."), status_code=400)
    if isinstance(cuerpo, list):
        respuestas = [r for r in [await _atender(ctx, m) for m in cuerpo] if r is not None]
        return JSONResponse(respuestas) if respuestas else Response(status_code=202)
    respuesta = await _atender(ctx, cuerpo)
    if respuesta is None:
        return Response(status_code=202)
    return JSONResponse(respuesta, headers={"Cache-Control": "no-store"})


@router.get("/mcp")
@router.delete("/mcp")
async def mcp_otros():
    return Response(status_code=405, headers={"Allow": "POST"})
