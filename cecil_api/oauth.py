"""OAuth 2.1 mínimo para conectar Claude (conectores remotos MCP) y Zapier.

El flujo termina entregando una LLAVE de Cecil como access token: así todo lo
que se conecta por OAuth queda en la página de llaves, con su nombre, su
último uso y un botón para revocarlo. No hay tokens de otro tipo.

- Registro dinámico de clientes (RFC 7591) sin estado: el client_id es un
  sobre cifrado con el nombre del cliente y sus redirect_uri permitidos.
- PKCE S256 obligatorio para clientes registrados así (Claude lo usa).
- El "code" es un sobre cifrado de 5 minutos y de un solo uso.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Optional
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from core.config import settings

from cecil_api import acceso, llaves, paginas
from cecil_api.catalogo import MODULOS

router = APIRouter(prefix="/cecil", include_in_schema=False)

_VIDA_CODIGO = 300
_codigos_usados: dict[str, float] = {}
# Clientes fijos (no usan registro dinámico).
CLIENTES_FIJOS = {
    "zapier": {"nombre": "Zapier", "prefijos": ("https://zapier.com/dashboard/auth/oauth/return/",), "pkce": False},
}


def _base() -> str:
    return settings.cecil_api_url.rstrip("/")


def _fernet() -> Fernet:
    secreto = settings.require_cecil_api_secret()
    clave = hashlib.sha256(("cecil-oauth:" + secreto).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(clave))


def sellar(datos: dict) -> str:
    return _fernet().encrypt(json.dumps(datos, separators=(",", ":")).encode()).decode()


def abrir(sobre: str, *, vida: Optional[int] = None) -> Optional[dict]:
    try:
        crudo = _fernet().decrypt(sobre.encode(), ttl=vida) if vida else _fernet().decrypt(sobre.encode())
        datos = json.loads(crudo)
        return datos if isinstance(datos, dict) else None
    except (InvalidToken, ValueError, TypeError):
        return None


def _redirect_valido(uri: str) -> bool:
    try:
        partes = urlsplit(uri)
    except ValueError:
        return False
    if partes.fragment:
        return False
    if partes.scheme == "https" and partes.hostname:
        return True
    return partes.scheme == "http" and partes.hostname in ("localhost", "127.0.0.1")


def cliente(client_id: str) -> Optional[dict]:
    if client_id in CLIENTES_FIJOS:
        return {"id": client_id, **CLIENTES_FIJOS[client_id]}
    datos = abrir(client_id or "")
    if not datos or datos.get("t") != "dcr":
        return None
    return {"id": client_id, "nombre": str(datos.get("n") or "Aplicación")[:60], "uris": list(datos.get("r") or []), "pkce": True}


def _redirect_permitido(cli: dict, uri: str) -> bool:
    if not _redirect_valido(uri):
        return False
    if "prefijos" in cli:
        return any(uri.startswith(p) for p in cli["prefijos"])
    return uri in cli.get("uris", [])


# ── Metadatos ──────────────────────────────────────────────────────────────

def _metadatos_servidor() -> dict:
    b = _base()
    return {
        "issuer": b,
        "authorization_endpoint": f"{b}/oauth/authorize",
        "token_endpoint": f"{b}/oauth/token",
        "registration_endpoint": f"{b}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
        "scopes_supported": ["leer", "escribir"],
        "service_documentation": f"{b}/v1",
    }


def metadatos_recurso() -> dict:
    b = _base()
    return {"resource": f"{b}/mcp", "authorization_servers": [b], "bearer_methods_supported": ["header"],
            "scopes_supported": ["leer", "escribir"], "resource_name": "Cecil"}


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/{resto:path}")
@router.get("/.well-known/openid-configuration")
async def servidor(resto: str = ""):
    return _metadatos_servidor()


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/{resto:path}")
async def recurso(resto: str = ""):
    return metadatos_recurso()


# ── Registro dinámico ──────────────────────────────────────────────────────

def _error(codigo: str, descripcion: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": codigo, "error_description": descripcion}, status_code=status,
                        headers={"Cache-Control": "no-store"})


@router.post("/oauth/register")
async def registrar(request: Request):
    if not acceso.api_encendida():
        return _error("temporarily_unavailable", "La API de Cecil está apagada.", 503)
    try:
        datos = await request.json()
    except ValueError:
        return _error("invalid_client_metadata", "El cuerpo debe ser JSON.")
    uris = datos.get("redirect_uris") if isinstance(datos, dict) else None
    if not isinstance(uris, list) or not uris or len(uris) > 10 or not all(isinstance(u, str) and _redirect_valido(u) for u in uris):
        return _error("invalid_redirect_uri", "redirect_uris debe ser una lista de URLs https (o http://localhost).")
    nombre = str(datos.get("client_name") or "Aplicación")[:60]
    client_id = sellar({"t": "dcr", "n": nombre, "r": uris})
    return JSONResponse({
        "client_id": client_id, "client_id_issued_at": int(time.time()), "client_name": nombre,
        "redirect_uris": uris, "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code"], "response_types": ["code"],
    }, status_code=201, headers={"Cache-Control": "no-store"})


# ── Autorización ───────────────────────────────────────────────────────────

_CAMPOS = ("response_type", "client_id", "redirect_uri", "state", "code_challenge", "code_challenge_method", "scope")


def _validar_peticion(p: dict) -> tuple[Optional[dict], Optional[str]]:
    cli = cliente(p.get("client_id") or "")
    if not cli:
        return None, "La aplicación que intenta conectarse no está registrada."
    if not _redirect_permitido(cli, p.get("redirect_uri") or ""):
        return None, "La dirección de regreso de la aplicación no es válida."
    if p.get("response_type") != "code":
        return None, "Solo se admite response_type=code."
    if cli.get("pkce") and (not p.get("code_challenge") or p.get("code_challenge_method") != "S256"):
        return None, "La aplicación debe usar PKCE (S256)."
    return cli, None


def _pagina_error(mensaje: str, status: int = 400) -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>Cecil</title><p style='font:16px system-ui;padding:24px'>{mensaje}</p>",
                        status_code=status, headers=paginas.cabeceras())


@router.get("/oauth/authorize")
async def autorizar_form(request: Request):
    if not acceso.api_encendida():
        return _pagina_error("La API de Cecil está apagada.", 503)
    p = {k: request.query_params.get(k, "") for k in _CAMPOS}
    cli, error = _validar_peticion(p)
    if error:
        return _pagina_error(error)
    escribir = "escribir" in (p.get("scope") or "escribir").split() or not p.get("scope")
    return HTMLResponse(paginas.autorizar(cliente=cli["nombre"], campos_ocultos=p, escribir=escribir),
                        headers={"Cache-Control": "no-store", **paginas.cabeceras()})


async def _usuario_por_contrasena(email: str, password: str) -> Optional[str]:
    if not email or not password:
        return None
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.post(f"{settings.supabase_url}/auth/v1/token", params={"grant_type": "password"},
                            headers={"apikey": settings.supabase_anon_key, "Content-Type": "application/json"},
                            json={"email": email, "password": password})
    if r.status_code != 200:
        return None
    return ((r.json() or {}).get("user") or {}).get("id")


@router.post("/oauth/authorize")
async def autorizar_envio(request: Request):
    if not acceso.api_encendida():
        return _pagina_error("La API de Cecil está apagada.", 503)
    form = await request.form()
    p = {k: str(form.get(k) or "") for k in _CAMPOS}
    cli, error = _validar_peticion(p)
    if error:
        return _pagina_error(error)
    escribir = form.get("escribir") == "1"

    def otra_vez(mensaje: str) -> HTMLResponse:
        return HTMLResponse(paginas.autorizar(cliente=cli["nombre"], campos_ocultos=p, error=mensaje, escribir=escribir),
                            status_code=400, headers={"Cache-Control": "no-store", **paginas.cabeceras()})

    llave_pegada = str(form.get("llave") or "").strip()
    if llave_pegada:
        info = await llaves.verificar(llave_pegada)
        if not info:
            return otra_vez("Esa llave no es válida o está revocada.")
        user_id, llave_texto, permisos = info["user_id"], llave_pegada, info["permisos"]
    else:
        user_id = await _usuario_por_contrasena(str(form.get("email") or "").strip(), str(form.get("password") or ""))
        if not user_id:
            return otra_vez("Correo o contraseña incorrectos.")
        llave_texto, permisos = None, None
    if not await acceso.puede_usar_api(user_id):
        return otra_vez("Tu cuenta no tiene acceso a la API de Cecil.")
    if llave_texto is None:
        permisos = ["leer:*", "escribir:*"] if escribir else ["leer:*"]
        creada = await llaves.crear(user_id, f"Conector: {cli['nombre']}", llaves.normalizar_permisos(permisos, MODULOS),
                                    origen="zapier" if cli["id"] == "zapier" else "oauth")
        llave_texto = creada["llave"]
    codigo = sellar({"k": llave_texto, "c": hashlib.sha256(cli["id"].encode()).hexdigest(), "r": p["redirect_uri"],
                     "ch": p.get("code_challenge") or "", "s": " ".join(sorted({x.split(":")[0] for x in permisos}))})
    separador = "&" if "?" in p["redirect_uri"] else "?"
    destino = p["redirect_uri"] + separador + urlencode({"code": codigo, **({"state": p["state"]} if p.get("state") else {})})
    return RedirectResponse(destino, status_code=302, headers={"Cache-Control": "no-store"})


# ── Token ──────────────────────────────────────────────────────────────────

def _limpiar_usados() -> None:
    ahora = time.time()
    for k, t in list(_codigos_usados.items()):
        if ahora - t > _VIDA_CODIGO * 2:
            _codigos_usados.pop(k, None)


@router.post("/oauth/token")
async def token(request: Request):
    tipo = request.headers.get("content-type", "")
    if "application/json" in tipo:
        try:
            datos: dict[str, Any] = await request.json()
        except ValueError:
            datos = {}
    else:
        datos = {k: str(v) for k, v in (await request.form()).items()}
    client_id = datos.get("client_id") or ""
    auth = request.headers.get("authorization", "")
    if not client_id and auth.lower().startswith("basic "):
        try:
            client_id = base64.b64decode(auth[6:]).decode().split(":", 1)[0]
        except (ValueError, UnicodeDecodeError):
            client_id = ""
    if datos.get("grant_type") != "authorization_code":
        return _error("unsupported_grant_type", "Solo authorization_code.")
    codigo = datos.get("code") or ""
    sobre = abrir(codigo, vida=_VIDA_CODIGO)
    if not sobre or "k" not in sobre:
        return _error("invalid_grant", "El código no es válido o ya venció.")
    huella = hashlib.sha256(codigo.encode()).hexdigest()
    _limpiar_usados()
    if huella in _codigos_usados:
        return _error("invalid_grant", "El código ya se usó.")
    if not hmac.compare_digest(sobre.get("c", ""), hashlib.sha256(client_id.encode()).hexdigest()):
        return _error("invalid_client", "El código no es de esta aplicación.")
    if datos.get("redirect_uri") and datos["redirect_uri"] != sobre.get("r"):
        return _error("invalid_grant", "redirect_uri no coincide.")
    if sobre.get("ch"):
        verificador = datos.get("code_verifier") or ""
        calculado = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).decode().rstrip("=")
        if not verificador or not hmac.compare_digest(calculado, sobre["ch"]):
            return _error("invalid_grant", "code_verifier no coincide.")
    _codigos_usados[huella] = time.time()
    return JSONResponse({"access_token": sobre["k"], "token_type": "Bearer", "scope": sobre.get("s") or "leer"},
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})
