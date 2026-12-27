"""Conectar EasyBroker para la extracción desde el servidor (core/eb_nube.py).

La liga de conexión es de un solo uso y vence: el renglón de eb_extraccion se
crea a mano, con la huella de la liga y la organización ya fijada. Conectar NO
inicia la extracción: eso es poner el renglón «en_curso».
"""
from __future__ import annotations

import asyncio
import html
import logging
import secrets
from datetime import datetime, timezone
from typing import Optional

import httpx
from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from core.config import settings
from core.eb_mcp_cliente import ClienteMCP, Credenciales, canjear, url_autorizacion
from core.eb_migracion_job import Db
from core.eb_nube import AlmacenNube, ciclo, huella

router = APIRouter()
log = logging.getLogger("broquer.eb_extraccion")
VUELTA = "https://api.broquer.app/easybroker/extraccion/vuelta"
CONECTABLES = "in.(por_conectar,conectada,error)"


def _pagina(titulo: str, texto: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html lang='es'><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
        f"<title>{html.escape(titulo)}</title><body style='font:17px/1.5 system-ui;max-width:32rem;margin:18vh auto;padding:0 1.5rem'>"
        f"<h1 style='font-size:1.4rem'>{html.escape(titulo)}</h1><p>{html.escape(texto)}</p></body></html>",
        status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


async def _fila(db: Db, columna: str, secreto: str) -> Optional[dict]:
    filas = await db.get("eb_extraccion", {columna: f"eq.{huella(secreto)}", "estado": CONECTABLES, "select": "*"})
    if not filas:
        return None
    vence = datetime.fromisoformat(str(filas[0]["enlace_vence"]).replace("Z", "+00:00"))
    return filas[0] if vence > datetime.now(timezone.utc) else None


@router.get("/easybroker/extraccion/conectar/{enlace}")
async def extraccion_conectar(enlace: str) -> Response:
    db = Db()
    fila = await _fila(db, "enlace_hash", enlace)
    if not fila:
        return _pagina("Esta liga ya no sirve", "Pide una nueva para conectar EasyBroker.", 404)
    al = AlmacenNube(db, fila["org_id"])
    await al.cargar(fila)
    cred = Credenciales(al)
    async with httpx.AsyncClient(timeout=30) as http:
        url = await url_autorizacion(http, cred, redirect=VUELTA)
    await al.vaciar()
    await db.patch("eb_extraccion", {"org_id": f"eq.{fila['org_id']}"}, {"estado_oauth_hash": huella(cred.get()["estado"])})
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.get("/easybroker/extraccion/vuelta")
async def extraccion_vuelta(code: str = "", state: str = "") -> Response:
    db = Db()
    fila = await _fila(db, "estado_oauth_hash", state) if state else None
    if not fila:
        return _pagina("Esta liga ya no sirve", "Vuelve a abrir la liga para conectar EasyBroker.", 404)
    if not code:
        return _pagina("No se conectó", "EasyBroker no dio permiso. Vuelve a abrir la liga e inténtalo otra vez.", 400)
    al = AlmacenNube(db, fila["org_id"])
    await al.cargar(fila)
    cred = Credenciales(al)
    if not secrets.compare_digest(str(cred.get().get("estado") or ""), state):
        return _pagina("Esta liga ya no sirve", "Vuelve a abrir la liga para conectar EasyBroker.", 404)
    try:
        async with httpx.AsyncClient(timeout=30) as http:
            await canjear(http, cred, code, redirect=VUELTA)
        await al.vaciar()
        cli = ClienteMCP(cred)
        try:
            cuenta = await cli.llamar("get_account", {})
        finally:
            await cli.cerrar()
        await al.vaciar()
    except Exception as e:
        log.error("No se pudo conectar EasyBroker para la extracción: %s", e)
        return _pagina("No se conectó", "EasyBroker no respondió bien. Vuelve a abrir la liga e inténtalo otra vez.", 502)
    await db.patch("eb_extraccion", {"org_id": f"eq.{fila['org_id']}"},
                   {"estado": "conectada", "cuenta": cuenta, "enlace_hash": None, "estado_oauth_hash": None,
                    "error": None, "fallos": 0})
    return _pagina("Listo, EasyBroker quedó conectado", "Ya puedes cerrar esta ventana. La extracción todavía no empieza.")


_tarea: Optional[asyncio.Task] = None


@router.on_event("startup")
async def _iniciar_extraccion() -> None:
    global _tarea
    if _tarea or settings.sin_trabajos_fondo or not settings.reminders_enabled:   # sólo en UNA instancia
        return
    _tarea = asyncio.create_task(ciclo())
