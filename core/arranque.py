"""Arranque del servidor: cada tarea de fondo se enciende UNA sola vez.

FastAPI, al incluir un router, copia sus funciones de arranque a la app y
además conserva el arranque propio del router: cada una corría dos veces y
había dos ciclos de recordatorios, alertas, etc. trabajando a la vez.
"""
from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from typing import Any, Callable, Iterable

from fastapi import FastAPI


async def _correr(funciones: Iterable[Callable[[], Any]]) -> None:
    for funcion in dict.fromkeys(funciones):  # sin repetidos y en orden
        resultado = funcion()
        if inspect.isawaitable(resultado):
            await resultado


def arranque_unico(app: FastAPI) -> None:
    """Llamar DESPUÉS del último include_router: cada include vuelve a
    encadenar el arranque propio de su router."""

    @asynccontextmanager
    async def ciclo_de_vida(_app: Any):
        await _correr(app.router.on_startup)
        try:
            yield
        finally:
            await _correr(app.router.on_shutdown)

    app.router.lifespan_context = ciclo_de_vida
