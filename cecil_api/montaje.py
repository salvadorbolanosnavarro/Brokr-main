"""Monta la API, el MCP y el OAuth de Cecil en la app de FastAPI."""
from __future__ import annotations


def montar(app) -> None:
    from cecil_api import mcp, oauth, rutas

    app.include_router(oauth.router)
    app.include_router(mcp.router)
    app.include_router(rutas.router)
