"""OpenAPI 3.1 de la API de Cecil, generado del catálogo."""
from __future__ import annotations

from core.config import settings

from cecil_api.catalogo import MODULOS, operaciones


def documento() -> dict:
    rutas: dict[str, dict] = {}
    for op in operaciones():
        params = []
        for nombre, esquema in op.propiedades.items():
            if nombre in op.parametros_ruta:
                params.append({"name": nombre, "in": "path", "required": True, "schema": esquema})
            elif op.metodo in ("GET", "DELETE"):
                params.append({"name": nombre, "in": "query", "required": nombre in op.requeridos, "schema": esquema,
                               "description": esquema.get("description", "")})
        cuerpo = None
        if op.metodo in ("POST", "PATCH", "PUT"):
            props = {k: v for k, v in op.propiedades.items() if k not in op.parametros_ruta}
            req = [r for r in op.requeridos if r in props]
            cuerpo = {"required": bool(req), "content": {"application/json": {"schema": {
                "type": "object", "properties": props, **({"required": req} if req else {})}}}}
        operacion = {
            "operationId": op.nombre,
            "summary": op.titulo,
            "description": op.descripcion + f"\n\nPermiso necesario: `{op.accion}:{op.modulo}`.",
            "tags": [op.modulo],
            "parameters": params,
            "responses": {"200": {"description": "OK"}, "400": {"description": "Datos no válidos"},
                          "401": {"description": "Llave faltante o no válida"},
                          "403": {"description": "Sin permiso"}, "404": {"description": "No existe o no lo puedes ver"}},
        }
        if cuerpo:
            operacion["requestBody"] = cuerpo
        if op.externa:
            operacion["x-cecil-externa"] = True
        rutas.setdefault("/v1" + op.ruta, {})[op.metodo.lower()] = operacion
    return {
        "openapi": "3.1.0",
        "info": {"title": "API de Cecil", "version": "1.0.0",
                 "description": ("Lee y opera tu cuenta de Cecil. Cada llave actúa como su dueño: ve y cambia "
                                 "exactamente lo que su dueño ve y cambia en Cecil, recortado por los permisos "
                                 "de la llave (leer:<módulo>, escribir:<módulo>).")},
        "servers": [{"url": settings.cecil_api_url}],
        "tags": [{"name": m, "description": d} for m, d in MODULOS.items()],
        "components": {"securitySchemes": {"llave": {"type": "http", "scheme": "bearer", "bearerFormat": "cecil_sk_…"}}},
        "security": [{"llave": []}],
        "paths": rutas,
    }
