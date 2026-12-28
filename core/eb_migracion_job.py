"""Migración completa EasyBroker → Cecil como trabajo persistente.

- El avance se guarda por paso y página en Supabase (eb_migracion,
  eb_migracion_pasos): un redeploy o un reinicio no pierde nada; al arrancar
  el servidor se retoman las migraciones que estaban en curso.
- Idempotente: cada registro se escribe por su eb_id (upsert); repetir una
  página, un paso o la migración entera no duplica.
- Un solo trabajador por organización a la vez (lease con vencimiento): si
  el servidor muere, otro proceso la toma cuando el lease vence.

Pasos (en orden):
  propiedades    API pública: published, not_published, reserved, sold,
                 rented y suspended (éstas archivadas). Liga propietarios.
  contactos      API pública + generated_at del paquete. Estatus → etapa/tipo.
  tareas, historial, operaciones, intereses, conversaciones, listas
                 del paquete (eb_paquete), que se llena desde el conector de
                 EasyBroker porque la API pública no los expone.
  reporte        conteos EasyBroker vs Cecil por entidad (core.eb_migracion_reporte).
"""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

import httpx

from core import database as _database
from core.eb_migracion_mapeo import (
    Resolver, eb_id_interes, mapear_conversacion, mapear_evento, mapear_interes,
    mapear_lista, mapear_operacion, mapear_propietario, mapear_tarea, nombres_por_correo, sin_vacios,
)

PAGINA_PAQUETE = 200
LEASE_SEGUNDOS = 180
ESPERA_TURNO = 30  # segundos entre intentos mientras otro proceso tiene el lease
REINTENTOS_PAGINA = 3

ENTIDADES_PAQUETE = ("contacto", "tarea", "evento", "operacion", "interes", "conversacion", "lista")


def ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Acceso a datos (inyectable en pruebas) ──────────────────────────────────

class Db:
    """Envoltura delgada sobre core.database para poder sustituirla."""

    async def get(self, tabla, params, **kw):
        return await _database.get_rows(tabla, params, **kw)

    async def post(self, tabla, filas, **kw):
        return await _database.post_rows(tabla, filas, **kw)

    async def upsert(self, tabla, filas, *, conflict, **kw):
        return await _database.upsert_rows(tabla, filas, conflict=conflict, **kw)

    async def patch(self, tabla, params, datos, **kw):
        return await _database.patch_rows(tabla, params, datos, **kw)

    async def count(self, tabla, params, **kw):
        return await _database.count_rows(tabla, params, **kw)

    async def rpc(self, funcion, datos, **kw):
        return await _database.call_service_rpc(funcion, datos, **kw)


@dataclass
class Contexto:
    org_id: str
    user_id: str
    eb_key: str
    db: Db
    eb_get: Callable[..., Awaitable[Optional[httpx.Response]]]
    mapa_agentes: dict = field(default_factory=lambda: {"por_email": {}, "por_nombre": {}})
    _resolver: Optional[Resolver] = None
    _indice_contactos: Any = None
    _indice_propietarios: Optional[dict] = None
    progreso: Callable[[str], None] = lambda texto: None

    async def resolver(self, refrescar: bool = False) -> Resolver:
        if self._resolver is None or refrescar:
            org = f"eq.{self.org_id}"
            contactos = await self.db.get("contactos", {"org_id": org, "eb_id": "not.is.null", "select": "id,eb_id"}, timeout=60)
            mapa = {str(c["eb_id"]): c["id"] for c in contactos if c.get("eb_id")}
            try:
                fusionados = await self.db.get("contactos_fusionados", {"org_id": org, "eb_id": "not.is.null",
                                                                         "select": "contacto_id,eb_id"}, timeout=60)
            except httpx.HTTPStatusError:
                fusionados = []
            for f in fusionados:
                mapa.setdefault(str(f["eb_id"]), f["contacto_id"])
            props = await self.db.get("propiedades", {"org_id": org, "eb_public_id": "not.is.null",
                                                     "select": "id,eb_public_id"}, timeout=60)
            por_email = dict(self.mapa_agentes.get("por_email") or {})
            agentes = await self.db.get("eb_paquete", {"org_id": org, "entidad": "in.(operacion,contacto,lista)",
                                                       "select": "payload", "order": "entidad.asc,eb_id.asc"}, timeout=60)
            self._resolver = Resolver(
                org_id=self.org_id, user_id=self.user_id, contactos=mapa,
                propiedades={p["eb_public_id"]: p["id"] for p in props if p.get("eb_public_id")},
                agentes_email=por_email,
                agentes_nombre={**(self.mapa_agentes.get("por_nombre") or {}),
                                **nombres_por_correo([a.get("payload") for a in agentes], por_email)},
            )
        return self._resolver


# Un paso recibe (ctx, cursor) y regresa (conteos de la página, cursor siguiente
# o None si ya terminó).
Paso = Callable[[Contexto, dict], Awaitable[tuple[dict, Optional[dict]]]]


# ── Utilidades de EasyBroker ────────────────────────────────────────────────

async def _detalles(ctx: Contexto, rutas: list[str]) -> tuple[list[dict], list[dict]]:
    """Lee detalles en lotes respetando el ritmo histórico (8 cada 0.5 s)."""
    from core.easybroker import _EB_LOTE, _EB_PAUSA_LOTE
    buenos, malos = [], []
    for i in range(0, len(rutas), _EB_LOTE):
        lote = rutas[i:i + _EB_LOTE]
        t0 = time.monotonic()
        res = await asyncio.gather(*[ctx.eb_get(r) for r in lote])
        for ruta, r in zip(lote, res):
            if r is not None and r.status_code == 200:
                buenos.append(r.json())
            else:
                malos.append({"id": ruta.rsplit("/", 1)[-1], "status": getattr(r, "status_code", None)})
        resto = _EB_PAUSA_LOTE - (time.monotonic() - t0)
        if resto > 0 and i + _EB_LOTE < len(rutas):
            await asyncio.sleep(resto)
    if rutas and not buenos:
        raise ErrorReintentable(f"EasyBroker no devolvió ningún detalle de la página ({malos[:3]})")
    return buenos, malos


class ErrorReintentable(RuntimeError):
    pass


class ErrorFatal(RuntimeError):
    pass


def _revisar_respuesta(r: Optional[httpx.Response], que: str) -> dict:
    if r is None:
        raise ErrorReintentable(f"EasyBroker no respondió ({que})")
    if r.status_code == 401:
        raise ErrorFatal("Tu API key de EasyBroker fue rechazada. Reconéctala en Perfil.")
    if r.status_code == 429 or r.status_code >= 500:
        raise ErrorReintentable(f"EasyBroker respondió {r.status_code} ({que})")
    if r.status_code != 200:
        raise ErrorFatal(f"EasyBroker respondió {r.status_code} ({que}): {r.text[:200]}")
    return r.json()


# ── Paso: propiedades ───────────────────────────────────────────────────────

async def paso_propiedades(ctx: Contexto, cursor: dict) -> tuple[dict, Optional[dict]]:
    from core.easybroker_mapping import (
        _EB_STATUS_DEFAULT, _eb_to_brokr, aplicar_estatus_eb, completar_obligatorios, eb_extras)
    from core.eb_comercial import comision_sin_columna, leer_previos, quitar_comerciales
    from core.eb_contactos import resolver_agente
    from routers.easybroker_migration import EB_COLUMNAS_FASE9, fusionar_fase9, indice_contactos_org, ligar_propietarios

    estatus = list(_EB_STATUS_DEFAULT)
    s_idx = int(cursor.get("s", 0))
    pagina = int(cursor.get("page", 1))
    if s_idx >= len(estatus):
        return {}, None
    eb_status = estatus[s_idx]
    ctx.progreso(f"propiedades {eb_status}, página {pagina}")
    data = _revisar_respuesta(
        await ctx.eb_get("/properties", [("limit", 50), ("page", pagina), ("search[statuses][]", eb_status)]),
        f"propiedades {eb_status} p{pagina}")
    lista = data.get("content") or []
    pids = [p["public_id"] for p in lista if p.get("public_id")]
    conteo = {"leidas": len(pids), f"eb_{eb_status}": len(pids)}
    if pids:
        detalles, malos = await _detalles(ctx, [f"/properties/{pid}" for pid in pids])
        conteo["errores"] = len(malos)
        if malos:
            conteo["fallidas"] = malos
        prev_rows, hay_comerciales = await leer_previos(
            ctx.db.get, {"org_id": f"eq.{ctx.org_id}", "eb_public_id": f"in.({','.join(pids)})"},
            ("eb_public_id", "notas", "estatus", "tipo", "operacion", "precio", "operaciones", *EB_COLUMNAS_FASE9), timeout=30)
        prev = {r["eb_public_id"]: r for r in prev_rows}
        filas, propietarios = [], {}
        for full in detalles:
            pid = full.get("public_id")
            if not pid:
                continue
            inm = _eb_to_brokr(full, ctx.user_id)
            inm["org_id"] = ctx.org_id
            aplicar_estatus_eb(inm, eb_status)
            p = prev.get(pid) or {}
            faltaban = completar_obligatorios(inm, p)
            if faltaban:
                conteo.setdefault("incompletas", []).append({"id": pid, "faltaba": faltaban})
            if p.get("notas"):
                inm["notas"] = p["notas"]
            if p.get("estatus") and eb_status not in ("suspended",):
                # Lo que se trabajó en Cecil manda sobre EasyBroker, salvo
                # el archivado de las suspendidas.
                inm["estatus"] = p["estatus"]
            extras = eb_extras(full)
            ag = extras.get("agente")
            fusionar_fase9(inm, p, extras, resolver_agente({"agent": ag} if isinstance(ag, dict) else {}, ctx.mapa_agentes))
            if extras.get("propietario"):
                propietarios[pid] = extras["propietario"]
            if comision_sin_columna(full):
                conteo.setdefault("comision_por_capturar", []).append({"id": pid, "motivo": "renta en porcentaje"})
            filas.append(inm if hay_comerciales else quitar_comerciales(inm))
        if filas:
            await ctx.db.upsert("propiedades", uniformes(filas), conflict="org_id,eb_public_id",
                                prefer="resolution=merge-duplicates,return=minimal", timeout=60)
        conteo["guardadas"] = len(filas)
        if propietarios:
            if ctx._indice_propietarios is None:
                ctx._indice_propietarios = await indice_contactos_org(ctx.org_id, ctx.db.get)
            ligados, errs = await ligar_propietarios(ctx.org_id, ctx.user_id, propietarios, ctx.db.get,
                                                     indice=ctx._indice_propietarios)
            conteo["propietarios_ligados"] = ligados
            conteo["errores"] = conteo.get("errores", 0) + len(errs)
    if lista and (data.get("pagination") or {}).get("next_page"):
        return conteo, {"s": s_idx, "page": pagina + 1}
    if s_idx + 1 < len(estatus):
        return conteo, {"s": s_idx + 1, "page": 1}
    ctx._resolver = None   # las propiedades cambiaron
    return conteo, None


# ── Paso: contactos ─────────────────────────────────────────────────────────

async def _solo_nombres(ctx: Contexto, desde: str) -> tuple[dict, Optional[dict]]:
    """Relee en EasyBroker sólo a los contactos que conservan el nombre de
    WhatsApp y corrige nada más el nombre (cursor {"solo_nombres": ""})."""
    from core.eb_contactos import conviene_nombre_eb, mapear_contacto
    filtro = {"org_id": f"eq.{ctx.org_id}", "eb_id": "not.is.null", "select": "id,eb_id,nombre,name_source,etiquetas",
              "order": "id.asc", "limit": "1000"}
    if desde:
        filtro["id"] = f"gt.{desde}"
    leidos = await ctx.db.get("contactos", filtro, timeout=60)
    filas = [c for c in leidos if "WhatsApp 2.0" in (c.get("etiquetas") or []) and c.get("name_source") != "manual"
             and (c.get("nombre") or "") == (c.get("nombre") or "").upper()][:50]
    detalles, malos = await _detalles(ctx, [f"/contacts/{c['eb_id']}" for c in filas])
    nombres, antes = {str(d.get("id")): mapear_contacto(d)["nombre"] for d in detalles}, []
    for c in filas:
        nuevo = nombres.get(str(c["eb_id"])) or ""
        if conviene_nombre_eb(c, nuevo):
            await ctx.db.patch("contactos", {"id": f"eq.{c['id']}", "org_id": f"eq.{ctx.org_id}"},
                               {"nombre": nuevo, "updated_at": ahora_iso()}, timeout=20)
            antes.append({"id": c["id"], "antes": c.get("nombre")})
    conteo = {"nombres_corregidos": len(antes), "nombres_anteriores": antes, "nombres_sin_leer": malos}
    if len(filas) == 50:
        return conteo, {"solo_nombres": filas[-1]["id"]}
    return conteo, {"solo_nombres": leidos[-1]["id"]} if len(leidos) == 1000 else None


async def paso_contactos(ctx: Contexto, cursor: dict) -> tuple[dict, Optional[dict]]:
    from routers.easybroker_contact_import import guardar_contactos, leer_indice_contactos

    if "solo_nombres" in cursor:
        return await _solo_nombres(ctx, cursor["solo_nombres"])
    pagina = int(cursor.get("page", 1))
    ctx.progreso(f"contactos, página {pagina}")
    data = _revisar_respuesta(await ctx.eb_get("/contacts", {"page": pagina, "limit": 50}), f"contactos p{pagina}")
    items = data.get("content", data.get("data", [])) or []
    ids = [str(it["id"]) for it in items if it.get("id") is not None]
    conteo: dict = {"leidos": len(ids)}
    if ids:
        detalles, malos = await _detalles(ctx, [f"/contacts/{i}" for i in ids])
        # generated_at y agente asignado del paquete del conector (la API
        # pública no traen generated_at).
        paquete = await ctx.db.get("eb_paquete", {"org_id": f"eq.{ctx.org_id}", "entidad": "eq.contacto",
                                                  "eb_id": f"in.({','.join(ids)})", "select": "eb_id,payload"}, timeout=30)
        extra = {p["eb_id"]: p.get("payload") or {} for p in paquete}
        for d in detalles:
            x = extra.get(str(d.get("id"))) or {}
            if x.get("assigned_to") and not d.get("assigned_to"):
                d["assigned_to"] = x["assigned_to"]
        generados = {k: v.get("generated_at") for k, v in extra.items() if v.get("generated_at")}
        if ctx._indice_contactos is None:
            ctx._indice_contactos = await leer_indice_contactos(ctx.org_id, ctx.user_id)
        parcial = await guardar_contactos(detalles, indice=ctx._indice_contactos, org_id=ctx.org_id,
                                          user_id=ctx.user_id, mapa_agentes=ctx.mapa_agentes, generados=generados)
        conteo.update(parcial)
        conteo["errores"] = conteo.get("errores", 0) + len(malos)
        if malos:
            conteo["fallidos"] = malos
    if items and (data.get("pagination") or {}).get("next_page"):
        return conteo, {"page": pagina + 1}
    ctx._resolver = None   # ya hay eb_id de contactos
    return conteo, None


# ── Pasos del paquete ───────────────────────────────────────────────────────

async def _pagina_paquete(ctx: Contexto, entidad: str, cursor: dict) -> tuple[list[dict], Optional[dict]]:
    """Keyset por eb_id: estable aunque se sigan cargando registros."""
    params = {"org_id": f"eq.{ctx.org_id}", "entidad": f"eq.{entidad}", "select": "eb_id,payload",
              "order": "eb_id.asc", "limit": str(PAGINA_PAQUETE)}
    if cursor.get("despues"):
        params["eb_id"] = f"gt.{cursor['despues']}"
    filas = await ctx.db.get("eb_paquete", params, timeout=60)
    sig = {"despues": filas[-1]["eb_id"]} if len(filas) >= PAGINA_PAQUETE else None
    return filas, sig


def uniformes(filas: list[dict]) -> list[dict]:
    """PostgREST exige las mismas llaves en todas las filas de un upsert por
    lote; las que falten van en None."""
    llaves: list = []
    for f in filas:
        for k in f:
            if k not in llaves:
                llaves.append(k)
    return [{k: f.get(k) for k in llaves} for f in filas]


def _con_fechas(filas: list[dict]) -> list[dict]:
    t = ahora_iso()
    filas = uniformes(filas)
    for f in filas:
        if "created_at" in f and not f["created_at"]:
            f["created_at"] = t
        if "updated_at" in f and not f["updated_at"]:
            f["updated_at"] = t
    return filas


async def paso_tareas(ctx: Contexto, cursor: dict) -> tuple[dict, Optional[dict]]:
    filas_p, sig = await _pagina_paquete(ctx, "tarea", cursor)
    ctx.progreso(f"tareas: {len(filas_p)} más")
    r = await ctx.resolver()
    mapeadas = [mapear_tarea(f["payload"], r) for f in filas_p]
    conteo = {"leidas": len(mapeadas), "completadas": sum(1 for m in mapeadas if m["completada"]),
              "pendientes": sum(1 for m in mapeadas if not m["completada"])}
    if mapeadas:
        guardadas = await ctx.db.upsert("tareas", _con_fechas([sin_vacios(m) for m in mapeadas]), conflict="org_id,eb_id",
                                        prefer="resolution=merge-duplicates,return=representation", timeout=60)
        id_por_eb = {g["eb_id"]: g["id"] for g in guardadas}
        ligas_c, ligas_p = [], []
        for m in mapeadas:
            tid = id_por_eb.get(m["eb_id"])
            if not tid:
                continue
            ligas_c += [{"user_id": m["user_id"], "tarea_id": tid, "contacto_id": c} for c in m["_contactos"]]
            ligas_p += [{"user_id": m["user_id"], "tarea_id": tid, "propiedad_id": p} for p in m["_propiedades"]]
        if ligas_c:
            await ctx.db.upsert("tareas_contactos", ligas_c, conflict="tarea_id,contacto_id",
                                prefer="resolution=ignore-duplicates,return=minimal", timeout=60)
        if ligas_p:
            await ctx.db.upsert("tareas_propiedades", ligas_p, conflict="tarea_id,propiedad_id",
                                prefer="resolution=ignore-duplicates,return=minimal", timeout=60)
        conteo["guardadas"] = len(guardadas)
    return conteo, sig


async def _guardar_actividades(ctx: Contexto, filas: list[dict]) -> int:
    if not filas:
        return 0
    await ctx.db.upsert("actividades", _con_fechas(filas), conflict="org_id,eb_id",
                        prefer="resolution=merge-duplicates,return=minimal", timeout=60)
    return len(filas)


async def paso_historial(ctx: Contexto, cursor: dict) -> tuple[dict, Optional[dict]]:
    filas_p, sig = await _pagina_paquete(ctx, "evento", cursor)
    ctx.progreso(f"historial: {len(filas_p)} eventos más")
    r = await ctx.resolver()
    conteo: dict = {"leidos": len(filas_p)}
    filas = []
    for f in filas_p:
        fila, motivo = mapear_evento(f["payload"], r)
        if fila:
            filas.append(fila)
        else:
            conteo[f"omitidos_{motivo}"] = conteo.get(f"omitidos_{motivo}", 0) + 1
    conteo["guardados"] = await _guardar_actividades(ctx, filas)
    return conteo, sig


async def paso_operaciones(ctx: Contexto, cursor: dict) -> tuple[dict, Optional[dict]]:
    filas_p, sig = await _pagina_paquete(ctx, "operacion", cursor)
    ctx.progreso(f"operaciones: {len(filas_p)} más")
    r = await ctx.resolver()
    filas = _con_fechas([mapear_operacion(f["payload"], r) for f in filas_p])
    if filas:
        await ctx.db.upsert("cierres", filas, conflict="org_id,eb_id",
                            prefer="resolution=merge-duplicates,return=minimal", timeout=60)
    # Varias operaciones del mismo inmueble repiten al dueño; si ya está ligado, se respeta.
    duenos = {d["eb_id"]: d for f in filas_p if (d := mapear_propietario(f["payload"], r))}
    if duenos:
        ya = await ctx.db.get("contactos_propiedades", {
            "propiedad_id": "in.(" + ",".join(sorted({str(d["propiedad_id"]) for d in duenos.values()})) + ")",
            "relacion": "eq.propietario", "select": "contacto_id,propiedad_id,eb_id"}, timeout=30)
        ligados = {(str(x["contacto_id"]), str(x["propiedad_id"])) for x in ya} | {x.get("eb_id") for x in ya}
        faltan = [d for d in duenos.values() if d["eb_id"] not in ligados
                  and (str(d["contacto_id"]), str(d["propiedad_id"])) not in ligados]
        if faltan:
            await ctx.db.upsert("contactos_propiedades", faltan, conflict="org_id,eb_id",
                                prefer="resolution=ignore-duplicates,return=minimal", timeout=60)
    return {"leidas": len(filas_p), "guardadas": len(filas), "propietarios": len(duenos),
            "sin_inmueble": sum(1 for x in filas if not x["propiedad_id"])}, sig


async def paso_intereses(ctx: Contexto, cursor: dict) -> tuple[dict, Optional[dict]]:
    filas_p, sig = await _pagina_paquete(ctx, "interes", cursor)
    ctx.progreso(f"intereses: {len(filas_p)} más")
    r = await ctx.resolver()
    conteo: dict = {"leidos": len(filas_p)}
    filas = []
    for f in filas_p:
        fila, motivo = mapear_interes(f["payload"], r)
        if fila:
            filas.append(fila)
        else:
            conteo[f"omitidos_{motivo}"] = conteo.get(f"omitidos_{motivo}", 0) + 1
    if filas:
        # Ligas de interés que ya existían (importador anterior, sin eb_id):
        # se adoptan en vez de duplicarse.
        cids = sorted({f["contacto_id"] for f in filas})
        previas = await ctx.db.get("contactos_propiedades", {
            "contacto_id": "in.(" + ",".join(f'"{c}"' for c in cids) + ")", "relacion": "eq.interes",
            "select": "id,contacto_id,propiedad_id,eb_id"}, timeout=30)
        sin_eb = {(p["contacto_id"], p["propiedad_id"]): p["id"] for p in previas if not p.get("eb_id")}
        nuevas = []
        for f in filas:
            vieja = sin_eb.pop((f["contacto_id"], f["propiedad_id"]), None)
            if vieja:
                await ctx.db.patch("contactos_propiedades", {"id": f"eq.{vieja}"},
                                   {k: v for k, v in f.items() if k not in ("user_id", "created_at")}, timeout=20)
                conteo["adoptados"] = conteo.get("adoptados", 0) + 1
            else:
                nuevas.append(f)
        if nuevas:
            await ctx.db.upsert("contactos_propiedades", _con_fechas(nuevas), conflict="org_id,eb_id",
                                prefer="resolution=merge-duplicates,return=minimal", timeout=60)
        conteo["guardados"] = len(filas)
    return conteo, sig


async def paso_conversaciones(ctx: Contexto, cursor: dict) -> tuple[dict, Optional[dict]]:
    filas_p, sig = await _pagina_paquete(ctx, "conversacion", cursor)
    ctx.progreso(f"conversaciones: {len(filas_p)} más")
    r = await ctx.resolver()
    conteo: dict = {"leidas": len(filas_p)}
    filas = []
    for f in filas_p:
        msgs, motivo = mapear_conversacion(f["payload"], r)
        if motivo:
            conteo[f"omitidas_{motivo}"] = conteo.get(f"omitidas_{motivo}", 0) + 1
        filas.extend(msgs)
    conteo["mensajes"] = await _guardar_actividades(ctx, filas)
    return conteo, sig


async def paso_listas(ctx: Contexto, cursor: dict) -> tuple[dict, Optional[dict]]:
    filas_p, sig = await _pagina_paquete(ctx, "lista", cursor)
    r = await ctx.resolver()
    conteo = {"leidas": len(filas_p), "inmuebles": 0, "inmuebles_fuera_de_cecil": 0}
    for f in filas_p:
        fila, items = mapear_lista(f["payload"], r)
        guardada = await ctx.db.upsert("listas_propiedades", _con_fechas([fila]), conflict="org_id,eb_id",
                                       prefer="resolution=merge-duplicates,return=representation", timeout=30)
        # listas_items exige un inmueble de Cecil: los de otras agencias (MLS) y
        # los suspendidos que no se trajeron sólo se cuentan.
        dentro = [i for i in items if i["propiedad_id"]]
        conteo["inmuebles_fuera_de_cecil"] += len(items) - len(dentro)
        if not guardada or not dentro:
            continue
        items = dentro
        lid = guardada[0]["id"]
        await ctx.db.upsert("listas_items", [{**i, "lista_id": lid, "user_id": fila["user_id"]} for i in items],
                            conflict="lista_id,eb_public_id", prefer="resolution=merge-duplicates,return=minimal", timeout=30)
        conteo["inmuebles"] += len(items)
    return conteo, sig


async def paso_reporte(ctx: Contexto, cursor: dict) -> tuple[dict, Optional[dict]]:
    from core.eb_migracion_reporte import generar_reporte
    rep = await generar_reporte(ctx)
    await ctx.db.patch("eb_migracion", {"org_id": f"eq.{ctx.org_id}"}, {"reporte": rep, "actualizado_en": ahora_iso()})
    return {"cuadra": rep["cuadra"], "diferencias": len(rep["diferencias"])}, None


PASOS: list[tuple[str, Paso]] = [
    ("propiedades", paso_propiedades),
    ("contactos", paso_contactos),
    ("tareas", paso_tareas),
    ("historial", paso_historial),
    ("operaciones", paso_operaciones),
    ("intereses", paso_intereses),
    ("conversaciones", paso_conversaciones),
    ("listas", paso_listas),
    ("reporte", paso_reporte),
]
NOMBRES_PASOS = [n for n, _ in PASOS]


# ── Estado persistente ──────────────────────────────────────────────────────

class Estado:
    """Lectura/escritura de eb_migracion y eb_migracion_pasos."""

    def __init__(self, db: Db, org_id: str, dueno: str):
        self.db, self.org_id, self.dueno = db, org_id, dueno

    async def crear_o_reanudar(self, user_id: str, *, reiniciar_pasos: tuple[str, ...] = ()) -> None:
        await self.db.upsert("eb_migracion", [{"org_id": self.org_id, "user_id": user_id, "estado": "en_curso",
                                               "error": None, "actualizado_en": ahora_iso()}],
                             conflict="org_id", prefer="resolution=merge-duplicates,return=minimal")
        filas = [{"org_id": self.org_id, "paso": n, "orden": i} for i, n in enumerate(NOMBRES_PASOS)]
        await self.db.upsert("eb_migracion_pasos", filas, conflict="org_id,paso",
                             prefer="resolution=ignore-duplicates,return=minimal")
        # Un paso con error se reintenta desde su cursor; el reporte siempre
        # se rehace al final.
        await self.db.patch("eb_migracion_pasos", {"org_id": f"eq.{self.org_id}", "estado": "eq.error"},
                            {"estado": "pendiente", "error": None})
        for paso in {*reiniciar_pasos, "reporte"}:
            await self.db.patch("eb_migracion_pasos", {"org_id": f"eq.{self.org_id}", "paso": f"eq.{paso}"},
                                {"estado": "pendiente", "cursor": {}, "paginas": 0, "conteos": {}, "error": None})

    async def tomar_lease(self) -> bool:
        ahora = datetime.now(timezone.utc)
        filas = await self.db.patch(
            "eb_migracion",
            {"org_id": f"eq.{self.org_id}", "estado": "eq.en_curso",
             "or": f'(lease_hasta.is.null,lease_hasta.lt."{ahora.isoformat()}",lease_dueno.eq.{self.dueno})'},
            {"lease_dueno": self.dueno, "lease_hasta": (ahora + timedelta(seconds=LEASE_SEGUNDOS)).isoformat(),
             "actualizado_en": ahora.isoformat()},
            prefer="return=representation")
        return bool(filas)

    async def sigue_en_curso(self) -> bool:
        return bool(await self.db.get("eb_migracion", {"org_id": f"eq.{self.org_id}", "estado": "eq.en_curso",
                                                       "select": "org_id"}))

    async def soltar_lease(self, estado: str, error: Optional[str] = None) -> None:
        datos: dict = {"estado": estado, "error": error, "lease_dueno": None, "lease_hasta": None,
                       "actualizado_en": ahora_iso()}
        if estado == "terminada":
            datos["terminada_en"] = ahora_iso()
        await self.db.patch("eb_migracion", {"org_id": f"eq.{self.org_id}", "lease_dueno": f"eq.{self.dueno}"}, datos)

    async def pasos(self) -> list[dict]:
        return await self.db.get("eb_migracion_pasos", {"org_id": f"eq.{self.org_id}", "select": "*", "order": "orden.asc"})

    async def guardar_paso(self, paso: str, datos: dict) -> None:
        await self.db.patch("eb_migracion_pasos", {"org_id": f"eq.{self.org_id}", "paso": f"eq.{paso}"},
                            {**datos, "actualizado_en": ahora_iso()})


def sumar(a: dict, b: dict) -> dict:
    """Acumula conteos de página: números se suman, listas se juntan (con
    tope, para no inflar el renglón), lo demás se reemplaza."""
    r = dict(a or {})
    for k, v in (b or {}).items():
        if isinstance(v, list):
            r[k] = (list(r.get(k) or []) + v)[:500]
        elif isinstance(v, bool) or not isinstance(v, (int, float)):
            r[k] = v
        else:
            r[k] = r.get(k, 0) + v
    return r


async def correr(ctx: Contexto, estado: Estado, *, dormir=asyncio.sleep) -> str:
    """Corre los pasos pendientes, guardando el cursor después de cada página.

    Regresa el estado final: terminada | error | perdida (otro proceso tomó la
    migración)."""
    if not await estado.tomar_lease():
        return "perdida"
    try:
        pasos_db = {p["paso"]: p for p in await estado.pasos()}
        for nombre, fn in PASOS:
            p = pasos_db.get(nombre) or {}
            if p.get("estado") == "terminado":
                continue
            cursor = p.get("cursor") or {}
            conteos = p.get("conteos") or {}
            paginas = int(p.get("paginas") or 0)
            intentos = 0
            await estado.guardar_paso(nombre, {"estado": "en_curso"})
            while True:
                try:
                    delta, siguiente = await fn(ctx, cursor)
                    intentos = 0
                except ErrorFatal as e:
                    await estado.guardar_paso(nombre, {"estado": "error", "error": str(e)[:500]})
                    await estado.soltar_lease("error", f"{nombre}: {e}"[:500])
                    return "error"
                except (ErrorReintentable, httpx.HTTPError) as e:
                    intentos += 1
                    if intentos > REINTENTOS_PAGINA:
                        msg = f"{nombre}: {str(e)[:300]}. Se guardó el avance; vuelve a iniciar para retomar desde aquí."
                        await estado.guardar_paso(nombre, {"estado": "error", "error": msg, "intentos": intentos})
                        await estado.soltar_lease("error", msg)
                        return "error"
                    await dormir(min(60, 5 * 2 ** intentos))
                    continue
                conteos = sumar(conteos, delta)
                paginas += 1
                terminado = siguiente is None
                await estado.guardar_paso(nombre, {"cursor": siguiente or cursor, "conteos": conteos, "paginas": paginas,
                                                   "estado": "terminado" if terminado else "en_curso", "error": None})
                if terminado:
                    break
                cursor = siguiente
                if not await estado.tomar_lease():
                    return "perdida"
        await estado.soltar_lease("terminada")
        return "terminada"
    except Exception as e:  # nunca dejar la migración trabada «en curso»
        await estado.soltar_lease("error", f"El trabajo se interrumpió: {str(e)[:300]}")
        raise


# ── Arranque desde el router y al levantar el servidor ─────────────────────

DUENO_PROCESO = f"{uuid.uuid4().hex[:12]}"
_TAREAS: dict[str, asyncio.Task] = {}


async def contexto_para(org_id: str, user_id: str, *, db: Optional[Db] = None) -> Contexto:
    from core.contact_import import map_org_agents
    from core.easybroker import EB_BASE, _eb_get_reintentos, eb_headers
    from core.easybroker_migration import set_import_progress
    from routers.easybroker_config import get_eb_key_for_user

    eb_key = await get_eb_key_for_user(user_id)
    if not eb_key:
        raise ErrorFatal("Configura tu API key de EasyBroker en Perfil → Integración EasyBroker antes de migrar.")
    cliente = httpx.AsyncClient(timeout=30)

    async def eb_get(ruta, params=None):
        return await _eb_get_reintentos(cliente, f"{EB_BASE}{ruta}", eb_headers(eb_key), params, timeout=30.0)

    try:
        mapa = await map_org_agents(org_id, user_id)
    except Exception:
        mapa = {"por_email": {}, "por_nombre": {}}
    return Contexto(org_id=org_id, user_id=user_id, eb_key=eb_key, db=db or Db(), eb_get=eb_get,
                    mapa_agentes=mapa, progreso=lambda t: set_import_progress(user_id, t))


async def correr_hasta_terminar(ctx: Contexto, estado: Estado, *, dormir=asyncio.sleep) -> str:
    """Como `correr`, pero si otro proceso tiene el lease espera su turno.

    En un redeploy el servidor nuevo arranca con el lease del anterior todavía
    vigente: con un solo intento la migración se quedaba detenida «en curso».
    Si la pausaron (ya no está en curso), no insiste."""
    while True:
        r = await correr(ctx, estado, dormir=dormir)
        if r != "perdida" or not await estado.sigue_en_curso():
            return r
        await dormir(ESPERA_TURNO)


async def _correr_en_fondo(org_id: str, user_id: str) -> None:
    db = Db()
    estado = Estado(db, org_id, DUENO_PROCESO)
    try:
        ctx = await contexto_para(org_id, user_id, db=db)
    except ErrorFatal as e:
        if await estado.tomar_lease():
            await estado.soltar_lease("error", str(e))
        return
    try:
        await correr_hasta_terminar(ctx, estado)
    except Exception as e:
        print(f"[eb-migracion] {org_id}: {e}")


def lanzar(org_id: str, user_id: str) -> bool:
    t = _TAREAS.get(org_id)
    if t and not t.done():
        return False
    _TAREAS[org_id] = asyncio.create_task(_correr_en_fondo(org_id, user_id))
    return True


async def reanudar_pendientes(db: Optional[Db] = None) -> int:
    """Al levantar el servidor: retoma las migraciones que quedaron en curso
    (las del proceso anterior perdieron su lease al morir)."""
    db = db or Db()
    try:
        filas = await db.get("eb_migracion", {"estado": "eq.en_curso", "select": "org_id,user_id"})
    except Exception as e:
        print(f"[eb-migracion] no se pudieron leer migraciones pendientes: {e}")
        return 0
    n = 0
    for f in filas:
        if lanzar(f["org_id"], f["user_id"]):
            n += 1
    return n


def _quitar_privadas(m: dict) -> dict:
    return {k: v for k, v in m.items() if not k.startswith("_")}


__all__ = ["PASOS", "NOMBRES_PASOS", "Contexto", "Db", "Estado", "correr", "lanzar", "reanudar_pendientes",
           "ENTIDADES_PAQUETE", "eb_id_interes", "ErrorFatal", "ErrorReintentable", "_quitar_privadas"]
