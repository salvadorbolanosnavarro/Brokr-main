from __future__ import annotations

import asyncio
import time
import uuid as _uuid
from datetime import datetime

import httpx
from fastapi import APIRouter, HTTPException, Request

from core.auth import get_user_id_from_token
from core.catalogo_inmuebles import es_error_columna_faltante
from core.contact_import import map_org_agents
from core.eb_contactos import fila_nueva, mapear_contacto, parche_existente, resolver_agente
from core.telefonos import clave_telefono
from core.database import get_rows, patch_rows, post_rows
from core.easybroker import EB_BASE, _EB_LOTE, _EB_PAUSA_LOTE, _eb_get_reintentos, eb_headers
from core.easybroker_migration import set_import_progress
from routers.easybroker_config import get_eb_key_for_user
from routers.organizaciones import get_org_id_for_user


router = APIRouter()

SELECT_EXISTENTES = ("id,telefono,email,nombre,empresa,notas,fuente,probabilidad,calle,mpio,cp,wa,etiquetas,"
                     "tipo,estatus,asignado_a,created_at,eb_id,eb_estatus,name_source")
SELECT_EXISTENTES_VIEJO = "id,telefono,email,nombre,empresa,notas,fuente,probabilidad,calle,mpio,cp,wa,etiquetas"


class IndiceContactos:
    """Contactos ya en Cecil, por eb_id, teléfono (cualquier escritura) y correo.

    1 a 1 con EasyBroker: un contacto de Cecil que ya representa a OTRO
    contacto de EasyBroker (otro eb_id) no se reutiliza aunque comparta
    teléfono o correo; esos duplicados los junta después el script de
    limpieza, que conserva los eb_id fusionados."""

    def __init__(self, filas: list[dict]):
        self.por_eb: dict = {}
        self.por_tel: dict = {}
        self.por_mail: dict = {}
        for c in filas:
            self.agregar(c)

    def agregar(self, c: dict) -> None:
        if c.get("eb_id"):
            self.por_eb[str(c["eb_id"])] = c
        if c.get("telefono"):
            self.por_tel.setdefault(clave_telefono(c["telefono"]), c)
        if c.get("email"):
            self.por_mail.setdefault(c["email"].strip().lower(), c)

    def buscar(self, m: dict):
        if m.get("eb_id") and m["eb_id"] in self.por_eb:
            return self.por_eb[m["eb_id"]]
        for cand in ((self.por_tel.get(clave_telefono(m["telefono"])) if m.get("telefono") else None),
                     (self.por_mail.get(m["email"]) if m.get("email") else None)):
            if cand and (not cand.get("eb_id") or not m.get("eb_id") or str(cand["eb_id"]) == m["eb_id"]):
                return cand
        return None


async def leer_indice_contactos(org_id, user_id) -> IndiceContactos:
    filtro = {"org_id": f"eq.{org_id}"} if org_id else {"user_id": f"eq.{user_id}"}
    try:
        filas = await get_rows("contactos", {**filtro, "select": SELECT_EXISTENTES}, timeout=60)
    except httpx.HTTPStatusError:
        # Base sin las columnas de la migración completa: lo de siempre.
        try:
            filas = await get_rows("contactos", {**filtro, "select": SELECT_EXISTENTES_VIEJO}, timeout=60)
        except httpx.HTTPStatusError:
            filas = []
    return IndiceContactos(filas)


COLUMNAS_MIGRACION = ("eb_id", "eb_estatus")


async def _escribir(fn, *args, fila: dict, **kw):
    """Escribe; si la base aún no tiene las columnas de la migración completa
    reintenta sin ellas (el contacto se guarda igual)."""
    try:
        return await fn(*args, fila, **kw)
    except httpx.HTTPStatusError as e:
        if not es_error_columna_faltante(e.response.text):
            raise
        sin = {k: v for k, v in fila.items() if k not in COLUMNAS_MIGRACION}
        if not sin or sin == fila:
            raise
        return await fn(*args, sin, **kw)


async def guardar_contactos(detalles: list[dict], *, indice: IndiceContactos, org_id, user_id,
                            mapa_agentes, generados: dict | None = None) -> dict:
    """Guarda una tanda de contactos (detalle de EasyBroker). Idempotente.

    ``generados``: {eb_id: generated_at} del paquete del conector, que la API
    pública no trae."""
    conteo = {"importados": 0, "actualizados": 0, "omitidos": 0, "errores": 0}
    filtro_patch = {"org_id": f"eq.{org_id}"} if org_id else {"user_id": f"eq.{user_id}"}
    for c in detalles:
        if generados and str(c.get("id")) in generados and generados[str(c.get("id"))]:
            c = {**c, "generated_at": generados[str(c.get("id"))]}
        m = mapear_contacto(c)
        if not m["nombre"] and not m["telefono"] and not m["email"]:
            conteo["omitidos"] += 1
            continue
        now_iso = datetime.utcnow().isoformat()
        agente = resolver_agente(c, mapa_agentes)
        existente = indice.buscar(m)
        if existente:
            patch = parche_existente(existente, m, agente, now_iso)
            if not patch:
                conteo["omitidos"] += 1
                continue
            try:
                await _escribir(patch_rows, "contactos", {"id": f"eq.{existente['id']}", **filtro_patch},
                                fila=patch, timeout=20, accepted_statuses=(200, 204))
                existente.update(patch)
                indice.agregar(existente)
                conteo["actualizados"] += 1
            except httpx.HTTPStatusError:
                conteo["errores"] += 1
        else:
            nuevo = fila_nueva(m, org_id=org_id, user_id=user_id, agente_uid=agente,
                               ahora=now_iso, contacto_id=str(_uuid.uuid4()))
            try:
                await _escribir(post_rows, "contactos", fila=nuevo, prefer="return=minimal", timeout=20,
                                accepted_statuses=(200, 201))
                indice.agregar(nuevo)
                conteo["importados"] += 1
            except httpx.HTTPStatusError:
                conteo["errores"] += 1
    return conteo


@router.post("/contactos/importar-eb")
async def importar_contactos_eb(request: Request):
    """Import EasyBroker contacts while preserving the legacy merge contract."""
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="No autenticado.")

    eb_key = await get_eb_key_for_user(user_id)
    if not eb_key:
        raise HTTPException(status_code=400, detail="No tienes una API Key de EasyBroker configurada. Ve a Configuración → Integraciones.")

    org_id_import = await get_org_id_for_user(user_id)
    indice = await leer_indice_contactos(org_id_import, user_id)
    total_eb = 0
    page = 1
    mapa_ag = await map_org_agents(org_id_import, user_id)

    eb_ids = []
    async with httpx.AsyncClient(timeout=20) as client:
        while True:
            r = await _eb_get_reintentos(
                client,
                f"{EB_BASE}/contacts",
                eb_headers(eb_key),
                {"page": page, "limit": 50},
            )
            if r is None:
                raise HTTPException(status_code=502, detail="EasyBroker no respondió tras varios intentos. Espera un minuto y vuelve a intentar.")
            if r.status_code == 404:
                raise HTTPException(status_code=400, detail="Tu plan de EasyBroker no tiene acceso a contactos vía API, o el endpoint no está disponible.")
            if r.status_code != 200:
                raise HTTPException(status_code=502, detail=f"EasyBroker respondió {r.status_code}: {r.text[:300]}")
            data = r.json()
            items = data.get("content", data.get("data", [])) or []
            if not items:
                break
            for it in items:
                cid = it.get("id")
                if cid is not None:
                    eb_ids.append(cid)
            pagination = data.get("pagination", {})
            if len(items) < 50 or not pagination.get("next_page"):
                break
            page += 1

    total_eb = len(eb_ids)

    async def _detalle(client, cid):
        try:
            rd = await _eb_get_reintentos(
                client, f"{EB_BASE}/contacts/{cid}", eb_headers(eb_key))
            if rd is not None and rd.status_code == 200:
                return rd.json()
        except Exception:
            pass
        return None

    detalles = []
    lotes_fallidos_seguidos = 0
    async with httpx.AsyncClient(timeout=20) as client:
        for i in range(0, len(eb_ids), _EB_LOTE):
            lote = eb_ids[i:i + _EB_LOTE]
            set_import_progress(user_id, f"contactos {min(i + _EB_LOTE, len(eb_ids))} de {len(eb_ids)}")
            inicio_lote = time.monotonic()
            res = await asyncio.gather(*[_detalle(client, cid) for cid in lote])
            buenos = [d for d in res if d]
            detalles.extend(buenos)
            resto = _EB_PAUSA_LOTE - (time.monotonic() - inicio_lote)
            if resto > 0 and i + _EB_LOTE < len(eb_ids):
                await asyncio.sleep(resto)
            lotes_fallidos_seguidos = (lotes_fallidos_seguidos + 1 if not buenos else 0)
            if lotes_fallidos_seguidos >= 4:
                raise HTTPException(status_code=429, detail="EasyBroker está limitando las peticiones de tu cuenta (429 sostenido). Espera 10-15 minutos y vuelve a correr la migración: lo ya importado no se pierde ni se duplica.")

    conteo = {"importados": 0, "actualizados": 0, "omitidos": 0, "errores": 0}
    for i in range(0, len(detalles), 25):
        set_import_progress(user_id, f"guardando contactos {i} de {len(detalles)}")
        parcial = await guardar_contactos(detalles[i:i + 25], indice=indice, org_id=org_id_import,
                                          user_id=user_id, mapa_agentes=mapa_ag)
        for k, v in parcial.items():
            conteo[k] += v

    return {"ok": True, "total": total_eb, **conteo}
