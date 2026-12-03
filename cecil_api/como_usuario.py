"""Cliente que actúa como el dueño de la llave.

- `rest()` / `rpc()`: la base de datos con la sesión del usuario → RLS decide.
- `interno()`: un endpoint de Cecil llamado dentro del mismo proceso (ASGI),
  con la sesión del usuario y origen cecilapp.co (marca Cecil en documentos).
  Así se reutiliza la lógica de finanzas, estadísticas, campañas, ACM, etc.,
  sin duplicarla ni saltarse sus permisos.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

import httpx

from core.config import settings
from core.database import rest_url, rpc_url
from core.marca_documentos import CECIL_URL

from cecil_api import sesion
from cecil_api.errores import ErrorCecil, mensaje_de

_TIEMPO_REST = httpx.Timeout(20.0)
_TIEMPO_INTERNO = httpx.Timeout(120.0)


def _limpiar_params(params: Optional[Mapping[str, Any]]) -> dict[str, str]:
    return {k: str(v) for k, v in (params or {}).items() if v is not None and v != ""}


class ComoUsuario:
    def __init__(self, app: Any, user_id: str, *, ip: str = "127.0.0.1"):
        self.app = app
        self.user_id = user_id
        self.ip = ip or "127.0.0.1"
        self._org: Any = ...  # sin consultar todavía

    async def _token(self, forzar: bool = False) -> str:
        return await sesion.token_de(self.user_id, forzar=forzar)

    # ── Base de datos con RLS ─────────────────────────────────────────────
    async def _pedir_db(self, metodo: str, url: str, *, params=None, json=None, prefer=None,
                        respuesta: bool = False) -> Any:
        for intento in (0, 1):
            token = await self._token(forzar=bool(intento))
            headers = {
                "apikey": settings.supabase_anon_key,
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
            if prefer:
                headers["Prefer"] = prefer
            async with httpx.AsyncClient(timeout=_TIEMPO_REST) as cliente:
                r = await cliente.request(metodo, url, params=_limpiar_params(params), json=json, headers=headers)
            if r.status_code == 401 and intento == 0:
                continue  # sesión caducada a media petición: una nueva y otra vez
            break
        datos: Any = None
        if r.content:
            try:
                datos = r.json()
            except ValueError:
                datos = None
        if r.status_code >= 400:
            status = 403 if r.status_code in (401, 403) else (400 if r.status_code < 500 else 502)
            if isinstance(datos, dict) and datos.get("code") == "42501":
                status = 403
            raise ErrorCecil(status, mensaje_de(datos, "La base de datos rechazó la operación."))
        return r if respuesta else datos

    async def rest(self, metodo: str, tabla: str, *, params=None, json=None, prefer=None) -> Any:
        return await self._pedir_db(metodo, rest_url(tabla), params=params, json=json, prefer=prefer)

    async def leer(self, tabla: str, params: Mapping[str, Any]) -> list[dict[str, Any]]:
        datos = await self.rest("GET", tabla, params=params)
        return datos if isinstance(datos, list) else []

    async def contar(self, tabla: str, params: Mapping[str, Any]) -> int:
        """Cuántas filas de `tabla` ve el usuario con esos filtros (RLS incluido)."""
        r = await self._pedir_db("GET", rest_url(tabla), params={**params, "select": "id", "limit": "1"},
                                 prefer="count=exact", respuesta=True)
        total = (r.headers.get("content-range") or "").rpartition("/")[2]
        return int(total) if total.isdigit() else 0

    async def rpc(self, funcion: str, argumentos: Optional[dict] = None) -> Any:
        return await self._pedir_db("POST", rpc_url(funcion), json=argumentos or {})

    async def org_id(self) -> Optional[str]:
        """Empresa activa del usuario (la misma regla `mi_org()` que usa RLS)."""
        if self._org is ...:
            valor = await self.rpc("mi_org")
            self._org = valor if isinstance(valor, str) and valor else None
        return self._org

    # ── Endpoints de Cecil dentro del mismo proceso ───────────────────────
    async def interno(self, metodo: str, ruta: str, *, params=None, json=None,
                      crudo: bool = False) -> Any:
        if self.app is None:
            raise ErrorCecil(503, "El servidor de Cecil no está disponible.")
        transporte = httpx.ASGITransport(app=self.app, client=(self.ip, 0))
        for intento in (0, 1):
            token = await self._token(forzar=bool(intento))
            headers = {
                "Authorization": f"Bearer {token}",
                "Origin": CECIL_URL,
                "X-Cecil-API": "1",
            }
            async with httpx.AsyncClient(transport=transporte, base_url="http://cecil.interno",
                                         timeout=_TIEMPO_INTERNO) as cliente:
                r = await cliente.request(metodo, ruta, params=_limpiar_params(params), json=json, headers=headers)
            if r.status_code == 401 and intento == 0:
                continue
            break
        if crudo:
            return r
        datos: Any = None
        if r.content:
            try:
                datos = r.json()
            except ValueError:
                datos = r.text
        if r.status_code == 401:
            # La sesión de Cecil acaba de renovarse, así que este 401 viene de un
            # servicio conectado (Facebook, Meta...), no de la llave. Un 401 haría
            # que Zapier o Claude dieran la llave por inválida.
            mensaje = mensaje_de(datos, "Un servicio conectado a tu cuenta rechazó la solicitud.").rstrip()
            raise ErrorCecil(409, mensaje.rstrip(".") + ". Vuelve a conectarlo desde Cecil.")
        if r.status_code >= 400:
            raise ErrorCecil(r.status_code if r.status_code < 500 else 502,
                             mensaje_de(datos, f"Cecil respondió {r.status_code}."),
                             datos.get("detail") if isinstance(datos, dict) and isinstance(datos.get("detail"), dict) else None)
        return datos
