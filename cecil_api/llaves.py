"""Llaves de la API de Cecil.

Una llave se muestra UNA sola vez al crearla; en la base solo queda su huella
SHA-256 (la llave tiene 256 bits al azar, así que una huella simple basta y
permite buscarla con un índice). La tabla `cecil_api_llaves` no tiene políticas
RLS: solo el servidor (service role) la lee o escribe.

Permisos de una llave: lista de cadenas "<acción>:<módulo>", donde acción es
`leer` o `escribir` y módulo es uno del catálogo o `*`. Ejemplos:
    ["leer:*"]                          → solo lectura de todo
    ["leer:*", "escribir:*"]            → todo
    ["leer:finanzas", "leer:perfil"]    → solo finanzas
Los permisos de la llave RECORTAN lo que su dueño puede hacer; nunca lo amplían.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from core.database import get_rows, patch_rows, patch_rows_no_response, post_rows

from cecil_api.errores import ErrorCecil

PREFIJO = "cecil_sk_"
TABLA = "cecil_api_llaves"
ACCIONES = ("leer", "escribir")
MAX_LLAVES_POR_USUARIO = 25
_PATRON_LLAVE = re.compile(r"^cecil_sk_[A-Za-z0-9_-]{40,60}$")
_PATRON_PERMISO = re.compile(r"^(leer|escribir):([a-z_]+|\*)$")

# Caché corta de llaves verificadas: evita una consulta por petición. Revocar
# una llave tarda como máximo esto en surtir efecto en cada instancia.
_CACHE_SEGUNDOS = 30.0
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
# No se reescribe `ultimo_uso_en` en cada petición.
_USO_CADA_SEGUNDOS = 300.0


def huella(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def generar() -> str:
    return PREFIJO + secrets.token_urlsafe(32)


def parece_llave(texto: str) -> bool:
    return bool(texto) and bool(_PATRON_LLAVE.match(texto))


def normalizar_permisos(permisos: Optional[Iterable[str]], modulos_validos: Iterable[str]) -> list[str]:
    """Valida y ordena los permisos pedidos. Sin permisos → solo lectura."""
    validos = set(modulos_validos) | {"*"}
    salida: list[str] = []
    for bruto in permisos or ["leer:*"]:
        texto = str(bruto or "").strip().lower()
        m = _PATRON_PERMISO.match(texto)
        if not m or m.group(2) not in validos:
            raise ErrorCecil(400, f"Permiso no válido: {bruto!r}. Usa leer:<módulo>, escribir:<módulo> o leer:* / escribir:*.")
        if texto not in salida:
            salida.append(texto)
    if not salida:
        raise ErrorCecil(400, "La llave necesita al menos un permiso.")
    return sorted(salida)


def permite(permisos: Iterable[str], accion: str, modulo: str) -> bool:
    permisos = set(permisos or ())
    return f"{accion}:*" in permisos or f"{accion}:{modulo}" in permisos


def _publica(fila: dict[str, Any]) -> dict[str, Any]:
    """Lo que el dueño ve de una llave (nunca la huella)."""
    return {
        "id": fila.get("id"),
        "nombre": fila.get("nombre"),
        "prefijo": fila.get("prefijo"),
        "permisos": fila.get("permisos") or [],
        "creada_en": fila.get("creada_en"),
        "ultimo_uso_en": fila.get("ultimo_uso_en"),
        "expira_en": fila.get("expira_en"),
        "revocada_en": fila.get("revocada_en"),
        "origen": fila.get("origen") or "manual",
    }


async def crear(user_id: str, nombre: str, permisos: list[str], *,
                expira_dias: Optional[int] = None, origen: str = "manual") -> dict[str, Any]:
    nombre = (nombre or "").strip()[:80] or "Llave de Cecil"
    activas = await get_rows(TABLA, {
        "user_id": f"eq.{user_id}", "revocada_en": "is.null", "select": "id", "limit": str(MAX_LLAVES_POR_USUARIO + 1),
    })
    if len(activas) >= MAX_LLAVES_POR_USUARIO:
        raise ErrorCecil(409, f"Ya tienes {MAX_LLAVES_POR_USUARIO} llaves activas. Revoca alguna antes de crear otra.")
    texto = generar()
    fila: dict[str, Any] = {
        "user_id": user_id,
        "nombre": nombre,
        "prefijo": texto[: len(PREFIJO) + 6],
        "hash": huella(texto),
        "permisos": permisos,
        "origen": origen if origen in ("manual", "oauth", "zapier") else "manual",
    }
    if expira_dias:
        dias = max(1, min(int(expira_dias), 3650))
        fila["expira_en"] = (datetime.now(timezone.utc) + timedelta(days=dias)).isoformat()
    creada = await post_rows(TABLA, fila)
    if not creada:
        raise ErrorCecil(500, "No se pudo guardar la llave.")
    publica = _publica(creada[0])
    publica["llave"] = texto  # única vez que sale completa
    return publica


async def listar(user_id: str) -> list[dict[str, Any]]:
    filas = await get_rows(TABLA, {
        "user_id": f"eq.{user_id}",
        "select": "id,nombre,prefijo,permisos,creada_en,ultimo_uso_en,expira_en,revocada_en,origen",
        "order": "creada_en.desc", "limit": "200",
    })
    return [_publica(f) for f in filas]


async def revocar(user_id: str, llave_id: str) -> bool:
    if not re.match(r"^[0-9a-fA-F-]{36}$", llave_id or ""):
        raise ErrorCecil(404, "Esa llave no existe.")
    filas = await patch_rows(
        TABLA,
        {"id": f"eq.{llave_id}", "user_id": f"eq.{user_id}", "revocada_en": "is.null"},
        {"revocada_en": datetime.now(timezone.utc).isoformat()},
        prefer="return=representation",
    )
    _cache.clear()
    if not filas:
        raise ErrorCecil(404, "Esa llave no existe o ya estaba revocada.")
    return True


def _vigente(fila: dict[str, Any]) -> bool:
    if fila.get("revocada_en"):
        return False
    expira = fila.get("expira_en")
    if expira:
        try:
            cuando = datetime.fromisoformat(str(expira).replace("Z", "+00:00"))
        except ValueError:
            return False
        if cuando <= datetime.now(timezone.utc):
            return False
    return True


async def verificar(texto: str) -> Optional[dict[str, Any]]:
    """Regresa {id, user_id, permisos} si la llave existe y está vigente."""
    if not parece_llave(texto):
        return None
    clave = huella(texto)
    ahora = time.monotonic()
    guardada = _cache.get(clave)
    if guardada and ahora - guardada[0] < _CACHE_SEGUNDOS:
        fila = guardada[1]
    else:
        filas = await get_rows(TABLA, {
            "hash": f"eq.{clave}",
            "select": "id,user_id,permisos,expira_en,revocada_en,ultimo_uso_en",
            "limit": "1",
        })
        if not filas:
            _cache.pop(clave, None)
            return None
        fila = filas[0]
        _cache[clave] = (ahora, fila)
    if not _vigente(fila):
        return None
    await _marcar_uso(fila)
    return {"id": fila["id"], "user_id": fila["user_id"], "permisos": list(fila.get("permisos") or [])}


async def _marcar_uso(fila: dict[str, Any]) -> None:
    ultimo = fila.get("ultimo_uso_en")
    ahora = datetime.now(timezone.utc)
    if ultimo:
        try:
            previo = datetime.fromisoformat(str(ultimo).replace("Z", "+00:00"))
            if (ahora - previo).total_seconds() < _USO_CADA_SEGUNDOS:
                return
        except ValueError:
            pass
    fila["ultimo_uso_en"] = ahora.isoformat()
    try:
        await patch_rows_no_response(TABLA, {"id": f"eq.{fila['id']}"}, {"ultimo_uso_en": ahora.isoformat()})
    except Exception:
        pass  # la marca de uso es informativa: nunca tumba la petición
