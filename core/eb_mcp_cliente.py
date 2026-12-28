"""Cliente del conector oficial de EasyBroker (MCP en https://www.easybroker.com/mcp).

OAuth 2.1 con registro automático y PKCE, como lo describe EasyBroker en
https://ayuda.easybroker.com/article/612-conecta-easybroker-con-asistentes-de-ia.
El token se guarda en el almacén local de la extracción (archivo con permisos
600) y se renueva solo con el refresh_token. Solo se usan herramientas de
lectura (search_*/get_*).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
import time
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

BASE = "https://www.easybroker.com"
MCP_URL = f"{BASE}/mcp"
REDIRECT = "http://127.0.0.1:8765/callback"
VERSION_MCP = "2025-06-18"
HERRAMIENTAS_LECTURA = {"search_tasks", "search_history", "search_contacts", "search_transactions",
                        "search_property_interests", "search_conversations", "get_conversation",
                        "search_lists", "search_team_members", "get_account",
                        "search_properties", "get_property", "get_contact"}


class ErrorConector(RuntimeError):
    pass


class SesionPerdida(ErrorConector):
    """Hay que volver a dar permiso en EasyBroker."""


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def pkce() -> tuple[str, str]:
    verificador = _b64(secrets.token_bytes(32))
    return verificador, _b64(hashlib.sha256(verificador.encode()).digest())


class Credenciales:
    """Guarda/lee client_id, tokens y el PKCE pendiente en ``valor()`` del almacén."""

    def __init__(self, almacen):
        self.al = almacen

    def get(self) -> dict:
        return self.al.valor("oauth") or {}

    def set(self, **cambios) -> dict:
        d = {**self.get(), **cambios}
        self.al.valor("oauth", d)
        return d


async def registrar(http: httpx.AsyncClient, cred: Credenciales, redirect: str = REDIRECT) -> str:
    d = cred.get()
    if d.get("client_id"):
        return d["client_id"]
    r = await http.post(f"{BASE}/oauth/clients", json={
        "client_name": "Cecil - migración de cuenta",
        "redirect_uris": [redirect],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": "mcp",
    })
    r.raise_for_status()
    return cred.set(client_id=r.json()["client_id"])["client_id"]


async def url_autorizacion(http: httpx.AsyncClient, cred: Credenciales, redirect: str = REDIRECT) -> str:
    client_id = await registrar(http, cred, redirect)
    verificador, reto = pkce()
    estado = _b64(secrets.token_bytes(16))
    cred.set(verificador=verificador, estado=estado)
    return f"{BASE}/oauth/authorize?" + urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "scope": "mcp",
        "state": estado, "code_challenge": reto, "code_challenge_method": "S256", "resource": MCP_URL,
    })


def codigo_de(texto: str, estado: str) -> str:
    """Saca el code de la dirección a la que volvió el navegador (o del code solo)."""
    texto = texto.strip()
    if "code=" not in texto:
        return texto
    q = parse_qs(urlparse(texto).query)
    if q.get("state", [None])[0] != estado:
        raise ErrorConector("La dirección no corresponde a este inicio de sesión (state distinto).")
    return q["code"][0]


async def canjear(http: httpx.AsyncClient, cred: Credenciales, codigo: str, redirect: str = REDIRECT) -> dict:
    d = cred.get()
    r = await http.post(f"{BASE}/oauth/token", data={
        "grant_type": "authorization_code", "code": codigo, "redirect_uri": redirect,
        "client_id": d["client_id"], "code_verifier": d["verificador"], "resource": MCP_URL,
    })
    if r.status_code >= 400:
        raise ErrorConector(f"EasyBroker no aceptó el código ({r.status_code}): {r.text[:200]}")
    return _guardar_token(cred, r.json(), verificador=None, estado=None)


def _guardar_token(cred: Credenciales, t: dict, **extra) -> dict:
    return cred.set(access_token=t["access_token"], refresh_token=t.get("refresh_token") or cred.get().get("refresh_token"),
                    vence=time.time() + float(t.get("expires_in") or 3600) - 60, **extra)


async def renovar(http: httpx.AsyncClient, cred: Credenciales) -> dict:
    d = cred.get()
    if not d.get("refresh_token"):
        raise SesionPerdida("No hay sesión con EasyBroker: corre primero «conectar».")
    r = await http.post(f"{BASE}/oauth/token", data={
        "grant_type": "refresh_token", "refresh_token": d["refresh_token"], "client_id": d["client_id"],
        "resource": MCP_URL,
    })
    if r.status_code == 429 or r.status_code >= 500:
        raise _Reintentar(f"renovar sesión: {r.status_code}")
    if r.status_code >= 400:
        raise SesionPerdida(f"No se pudo renovar la sesión ({r.status_code}); vuelve a «conectar».")
    return _guardar_token(cred, r.json())


def _leer_rpc(resp: httpx.Response) -> dict:
    """Respuesta JSON o text/event-stream con el mensaje JSON-RPC."""
    tipo = resp.headers.get("content-type", "")
    if "text/event-stream" in tipo:
        ultimo = None
        for linea in resp.text.splitlines():
            if linea.startswith("data:"):
                try:
                    msg = json.loads(linea[5:].strip())
                except ValueError:
                    continue
                if "result" in msg or "error" in msg:
                    ultimo = msg
        if ultimo is None:
            raise ErrorConector("Respuesta vacía del conector.")
        return ultimo
    return resp.json()


def contenido(resultado: dict) -> dict:
    """Resultado de tools/call → el JSON que devuelve la herramienta."""
    if resultado.get("isError"):
        texto = " ".join(c.get("text", "") for c in resultado.get("content") or [])
        raise ErrorConector(f"El conector respondió con error: {texto[:300]}")
    if isinstance(resultado.get("structuredContent"), dict):
        return resultado["structuredContent"]
    for c in resultado.get("content") or []:
        if c.get("type") == "text":
            try:
                return json.loads(c["text"])
            except ValueError:
                raise ErrorConector(f"Respuesta no JSON: {c['text'][:200]}")
    return {}


class ClienteMCP:
    def __init__(self, cred: Credenciales, *, http: Optional[httpx.AsyncClient] = None,
                 pausa: float = 0.35, dormir: Callable[[float], Any] = asyncio.sleep, reintentos: int = 6):
        self.cred = cred
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=20.0))
        self.sesion: Optional[str] = None
        self.pausa = pausa
        self.dormir = dormir
        self.reintentos = reintentos
        self._ultimo = 0.0
        self._n = 0

    async def _token(self) -> str:
        d = self.cred.get()
        if not d.get("access_token") or time.time() >= float(d.get("vence") or 0):
            d = await renovar(self.http, self.cred)
        return d["access_token"]

    async def _rpc(self, metodo: str, params: Optional[dict] = None, *, notificacion: bool = False) -> dict:
        self._n += 1
        cuerpo = {"jsonrpc": "2.0", "method": metodo, **({"params": params} if params is not None else {})}
        if not notificacion:
            cuerpo["id"] = self._n
        headers = {"Authorization": f"Bearer {await self._token()}", "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": VERSION_MCP}
        if self.sesion:
            headers["Mcp-Session-Id"] = self.sesion
        r = await self.http.post(MCP_URL, json=cuerpo, headers=headers)
        if r.headers.get("mcp-session-id"):
            self.sesion = r.headers["mcp-session-id"]
        if r.status_code == 401:
            await renovar(self.http, self.cred)
            raise _Reintentar("401")
        if r.status_code == 404 and self.sesion:
            self.sesion = None
            raise _Reintentar("sesión vencida")
        if r.status_code == 429 or r.status_code >= 500:
            raise _Reintentar(str(r.status_code), espera=float(r.headers.get("retry-after") or 0))
        if r.status_code >= 400:
            raise ErrorConector(f"{metodo}: {r.status_code} {r.text[:200]}")
        if notificacion:
            return {}
        msg = _leer_rpc(r)
        if "error" in msg:
            raise ErrorConector(f"{metodo}: {msg['error']}")
        return msg.get("result") or {}

    async def iniciar(self) -> None:
        await self._con_reintentos(lambda: self._rpc("initialize", {
            "protocolVersion": VERSION_MCP, "capabilities": {},
            "clientInfo": {"name": "cecil-migracion", "version": "1"}}))
        await self._con_reintentos(lambda: self._rpc("notifications/initialized", notificacion=True))

    async def _con_reintentos(self, fn):
        for intento in range(self.reintentos + 1):
            espera = self.pausa - (time.monotonic() - self._ultimo)
            if espera > 0:
                await self.dormir(espera)
            self._ultimo = time.monotonic()
            try:
                return await fn()
            except (_Reintentar, httpx.TransportError) as e:
                if intento >= self.reintentos:
                    raise ErrorConector(f"El conector no respondió tras {self.reintentos} reintentos: {e}")
                if isinstance(e, _Reintentar) and e.args[0] == "sesión vencida":
                    await self.iniciar()
                await self.dormir(max(getattr(e, "espera", 0) or 0, min(120.0, 2.0 * 2 ** intento)))

    async def llamar(self, herramienta: str, args: dict) -> dict:
        if herramienta not in HERRAMIENTAS_LECTURA:
            raise ErrorConector(f"{herramienta} no es de lectura: la extracción no la usa.")
        if self.sesion is None:
            await self.iniciar()

        async def una():
            res = await self._rpc("tools/call", {"name": herramienta, "arguments": args})
            try:
                return contenido(res)
            except ErrorConector as e:
                if "daily limit" in str(e).lower():
                    raise   # se acabó el día: reintentar no sirve
                if any(p in str(e).lower() for p in ("rate", "too many", "límite", "intenta")):
                    raise _Reintentar("límite", espera=30.0)
                raise
        return await self._con_reintentos(una)

    async def cerrar(self) -> None:
        await self.http.aclose()


class _Reintentar(Exception):
    def __init__(self, motivo: str, espera: float = 0.0):
        super().__init__(motivo)
        self.espera = espera
