"""Autenticar una petición con llave de Cecil y ejecutar una operación.

Lo comparten REST, MCP y Zapier: misma llave, mismos permisos, misma bitácora.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Optional

from fastapi import Request

from core.database import post_rows

from cecil_api import acceso, llaves
from cecil_api.catalogo import Operacion, validar
from cecil_api.como_usuario import ComoUsuario
from cecil_api.errores import ErrorCecil

_pendientes: set[asyncio.Task] = set()


@dataclass
class Contexto:
    user_id: str
    llave_id: str
    permisos: list[str]
    cliente: ComoUsuario
    canal: str = "rest"


def token_de_peticion(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("x-api-key") or "").strip()


def ip_de(request: Request) -> str:
    return (request.headers.get("cf-connecting-ip")
            or (request.client.host if request.client else "")
            or "127.0.0.1")[:60]


async def contexto(request: Request, *, canal: str = "rest") -> Contexto:
    if not acceso.api_encendida():
        raise ErrorCecil(503, "La API de Cecil está apagada.")
    token = token_de_peticion(request)
    if not token:
        raise ErrorCecil(401, "Falta la llave de Cecil (Authorization: Bearer cecil_sk_…).")
    llave = await llaves.verificar(token)
    if not llave:
        raise ErrorCecil(401, "La llave de Cecil no es válida, está revocada o ya venció.")
    if not await acceso.puede_usar_api(llave["user_id"]):
        raise ErrorCecil(403, "Esta cuenta no tiene acceso a la API de Cecil.")
    cliente = ComoUsuario(request.app, llave["user_id"], ip=ip_de(request))
    return Contexto(llave["user_id"], llave["id"], llave["permisos"], cliente, canal)


def autorizada(ctx: Contexto, op: Operacion) -> bool:
    return llaves.permite(ctx.permisos, op.accion, op.modulo)


async def ejecutar(ctx: Contexto, op: Operacion, entrada: Optional[dict]) -> Any:
    inicio = time.monotonic()
    status = 200
    try:
        if not autorizada(ctx, op):
            raise ErrorCecil(403, f"Esta llave no tiene permiso para {op.accion} {op.modulo} ({op.accion}:{op.modulo}).")
        argumentos = validar(op, entrada)
        return await op.ejecutar(ctx.cliente, argumentos)
    except ErrorCecil as e:
        status = e.status
        raise
    except Exception:
        status = 500
        raise
    finally:
        _anotar(ctx, op, status, int((time.monotonic() - inicio) * 1000))


def _anotar(ctx: Contexto, op: Operacion, status: int, ms: int) -> None:
    """Bitácora de uso (quién, qué, cuándo, resultado). Nunca guarda datos."""
    fila = {"llave_id": ctx.llave_id, "user_id": ctx.user_id, "operacion": op.nombre, "accion": op.accion,
            "canal": ctx.canal, "status": status, "ms": ms}

    async def guardar() -> None:
        try:
            await post_rows("cecil_api_bitacora", fila, prefer="return=minimal")
        except Exception:
            pass

    try:
        tarea = asyncio.get_running_loop().create_task(guardar())
    except RuntimeError:
        return
    _pendientes.add(tarea)
    tarea.add_done_callback(_pendientes.discard)
