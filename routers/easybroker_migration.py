from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request

from core.auth import get_user_id_from_token
from core.catalogo_inmuebles import es_error_columna_faltante
from core.contact_import import map_org_agents
from core.easybroker_mapping import aplicar_estatus_eb, eb_extras, quitar_columnas_extendidas
from core.easybroker_migration import MIGRACIONES, PROGRESO_IMPORT, migration_key
from routers.organizaciones import get_org_id_for_user


router = APIRouter()

# Columnas que la Fase 9 llena desde EasyBroker (existen desde antes en
# propiedades; si una base vieja no las tiene, el guardado reintenta sin ellas).
EB_COLUMNAS_FASE9 = ("clave_interna", "codigo_llave", "etiquetas", "asignado_a")
# Columnas de la migración completa (migracion-easybroker-completa.sql).
EB_COLUMNAS_MIGRACION = ("eb_estatus",)


def fusionar_fase9(inmueble: dict, prev: dict, extras: dict, agente_uid) -> None:
    """Re-importar no pisa lo que se trabajó en Broquer: la clave y el código
    de llave sólo se llenan si EasyBroker trae dato (si no, queda el previo),
    las etiquetas se suman, el agente sólo cambia si EasyBroker trae uno que
    es miembro del equipo, y la descripción privada se agrega a las notas
    internas una sola vez."""
    for k in ("clave_interna", "codigo_llave"):
        inmueble[k] = inmueble.get(k) or prev.get(k) or None
    previas = prev.get("etiquetas") if isinstance(prev.get("etiquetas"), list) else []
    inmueble["etiquetas"] = list(dict.fromkeys([*previas, *(inmueble.get("etiquetas") or [])]))[:60]
    inmueble["asignado_a"] = agente_uid or prev.get("asignado_a") or None
    nota = extras.get("nota_privada")
    if nota:
        actuales = inmueble.get("notas") or ""
        if nota not in actuales:
            inmueble["notas"] = (actuales + "\n\n" if actuales else "") + "Descripción privada (EasyBroker):\n" + nota


def lotes_por_llaves(filas: list[dict], tam: int) -> list[list[dict]]:
    """Parte en lotes que PostgREST acepte: exige que todos los objetos de un
    insert masivo traigan las mismas llaves (PGRST102). «notas» sólo existe
    cuando EasyBroker trae descripción privada, así que un inmueble sin ella
    tiraba el lote entero. Se agrupa por juego de llaves en vez de rellenar
    con None: los existentes se leen por user_id pero el upsert resuelve por
    org_id, y un None borraría las notas que otro usuario ya trabajó."""
    grupos: dict[tuple, list[dict]] = {}
    for f in filas:
        grupos.setdefault(tuple(sorted(f)), []).append(f)
    return [g[i:i + tam] for g in grupos.values() for i in range(0, len(g), tam)]


async def indice_contactos_org(org_id: str, get_rows_dep) -> dict:
    """Índice teléfono (10 dígitos) / correo → id de TODOS los contactos de la
    organización (get_rows pagina; ya no se corta en 5000)."""
    contactos = await get_rows_dep("contactos", {"org_id": f"eq.{org_id}", "select": "id,telefono,email"}, timeout=60)
    return {"por_tel": {c["telefono"][-10:]: c["id"] for c in contactos if c.get("telefono")},
            "por_mail": {c["email"].lower(): c["id"] for c in contactos if c.get("email")}}


async def ligar_propietarios(org_id: str, user_id: str, por_pid: dict, get_rows_dep, indice: dict | None = None) -> tuple:
    """Crea (o reutiliza) el contacto del propietario y lo liga al inmueble
    con relación «propietario». Idempotente: no duplica contactos ni ligas.
    ``indice`` (de indice_contactos_org) evita releer todos los contactos en
    cada página de la migración persistente; se actualiza en sitio."""
    from core.database import post_rows
    ligados, errores = 0, []
    try:
        props = await get_rows_dep("propiedades", {"org_id": f"eq.{org_id}", "eb_public_id": f"in.({','.join(por_pid)})",
                                                   "select": "id,eb_public_id"}, timeout=20)
        if indice is None:
            indice = await indice_contactos_org(org_id, get_rows_dep)
    except Exception as e:
        return 0, [{"id": "propietarios", "error": f"No se pudieron ligar propietarios: {str(e)[:150]}"}]
    id_por_eb = {p["eb_public_id"]: p["id"] for p in props}
    por_tel = indice["por_tel"]
    por_mail = indice["por_mail"]
    for pid, d in por_pid.items():
        prop_id = id_por_eb.get(pid)
        if not prop_id:
            continue
        try:
            cid = (d["telefono"] and por_tel.get(d["telefono"][-10:])) or (d["email"] and por_mail.get(d["email"]))
            if not cid:
                nuevo = await post_rows("contactos", {"user_id": user_id, "org_id": org_id, "nombre": d["nombre"],
                                                      "telefono": d["telefono"] or None, "email": d["email"] or None,
                                                      "tipo": "arrendador", "fuente": "EasyBroker"})
                cid = nuevo[0]["id"]
                if d["telefono"]:
                    por_tel[d["telefono"][-10:]] = cid
                if d["email"]:
                    por_mail[d["email"]] = cid
            ya = await get_rows_dep("contactos_propiedades", {"contacto_id": f"eq.{cid}", "propiedad_id": f"eq.{prop_id}",
                                                              "select": "id", "limit": "1"}, timeout=10)
            if not ya:
                await post_rows("contactos_propiedades", {"user_id": user_id, "contacto_id": cid, "propiedad_id": prop_id,
                                                          "relacion": "propietario"})
            ligados += 1
        except Exception as e:
            errores.append({"id": pid, "error": f"Propietario «{d['nombre']}» no ligado: {str(e)[:150]}"})
    return ligados, errores


def _resumen_compat(pasos: dict) -> dict:
    """La pantalla de avance de contactos.html lee propiedades / contactos /
    historial con los campos del migrador viejo de 3 pasos."""
    c = lambda n: (pasos.get(n) or {}).get("conteos") or {}
    hecho = lambda n: (pasos.get(n) or {}).get("estado") == "terminado"
    prop, cont = c("propiedades"), c("contactos")
    hist, inter = c("historial"), c("intereses")
    return {
        "propiedades": ({**prop, "importadas": prop.get("guardadas", 0), "actualizadas": 0}
                        if hecho("propiedades") else None),
        "contactos": cont if hecho("contactos") else None,
        "historial": ({"creados": hist.get("guardados", 0), "ya_estaban": 0, "marcados": 0,
                       "vinculos": inter.get("guardados", 0)} if hecho("intereses") else None),
    }


@router.post("/easybroker/migracion/iniciar")
async def migracion_eb_iniciar(request: Request):
    """Inicia (o reanuda) la migración completa como trabajo persistente.
    Idempotente: si ya va en curso no arranca una segunda."""
    from core.eb_migracion_job import Db, Estado, DUENO_PROCESO, NOMBRES_PASOS, lanzar
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Tu sesión expiró. Vuelve a iniciar sesión.")
    org_id = await get_org_id_for_user(user_id)
    if not org_id:
        raise HTTPException(status_code=403, detail="Tu cuenta no está configurada. Contacta a soporte.")
    try:
        body = await request.json()
    except Exception:
        body = {}
    repetir = tuple(p for p in ((body or {}).get("repetir") or []) if p in NOMBRES_PASOS)
    db = Db()
    try:
        previa = await db.get("eb_migracion", {"org_id": f"eq.{org_id}", "select": "estado,lease_hasta"})
    except httpx.HTTPStatusError:
        raise HTTPException(status_code=503, detail="Falta correr migracion-easybroker-completa.sql en Supabase.")
    if previa and previa[0].get("estado") == "en_curso" and not repetir:
        lanzar(org_id, user_id)  # si murió el proceso que la llevaba, éste la toma al vencer el lease
        return {"ok": True, "en_curso": True}
    await Estado(db, org_id, DUENO_PROCESO).crear_o_reanudar(user_id, reiniciar_pasos=repetir)
    lanzar(org_id, user_id)
    MIGRACIONES[migration_key(org_id, user_id)] = {"inicio": time.time()}
    return {"ok": True, "en_curso": False}


@router.get("/easybroker/migracion/estado")
async def migracion_eb_estado(request: Request):
    from core.eb_migracion_job import Db, NOMBRES_PASOS
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Tu sesión expiró. Vuelve a iniciar sesión.")
    org_id = await get_org_id_for_user(user_id)
    db = Db()
    try:
        mig = await db.get("eb_migracion", {"org_id": f"eq.{org_id}", "select": "*"}) if org_id else []
        pasos_l = await db.get("eb_migracion_pasos", {"org_id": f"eq.{org_id}", "select": "*", "order": "orden.asc"}) if mig else []
    except httpx.HTTPStatusError:
        mig, pasos_l = [], []
    if not mig:
        return {"ok": True, "existe": False}
    m = mig[0]
    pasos = {p["paso"]: p for p in pasos_l}
    actual = next((i for i, n in enumerate(NOMBRES_PASOS, start=1)
                   if (pasos.get(n) or {}).get("estado") != "terminado"), len(NOMBRES_PASOS))
    terminado = m["estado"] in ("terminada", "error", "pausada")
    return {
        "ok": True, "existe": True,
        "detalle": PROGRESO_IMPORT.get(user_id),
        "estado": m["estado"],
        "paso": actual, "total_pasos": len(NOMBRES_PASOS),
        "paso_nombre": NOMBRES_PASOS[actual - 1],
        "terminado": terminado,
        "error": m.get("error"),
        "pasos": [{"paso": p["paso"], "estado": p["estado"], "paginas": p.get("paginas"),
                   "conteos": p.get("conteos"), "error": p.get("error")} for p in pasos_l],
        "reporte": m.get("reporte"),
        **_resumen_compat(pasos),
    }


@router.post("/easybroker/migracion/paquete")
async def migracion_eb_paquete(request: Request):
    """Carga al paquete lo que la API pública no expone (viene del conector
    de EasyBroker). Idempotente por (entidad, eb_id).

    Body: {"entidad": "tarea", "registros": [...],
           "manifiesto": {"total": 86717, "pending": 120, "completed": 86597}}"""
    from core.eb_migracion_job import Db, ENTIDADES_PAQUETE, eb_id_interes
    from routers.organizaciones import exigir_gestion_integraciones
    user_id = await exigir_gestion_integraciones(request)
    org_id = await get_org_id_for_user(user_id)
    body = await request.json()
    entidad = (body or {}).get("entidad")
    if entidad not in ENTIDADES_PAQUETE:
        raise HTTPException(status_code=400, detail=f"entidad debe ser una de: {', '.join(ENTIDADES_PAQUETE)}")
    registros = (body or {}).get("registros") or []
    if not isinstance(registros, list) or len(registros) > 1000:
        raise HTTPException(status_code=400, detail="registros: lista de hasta 1000 por llamada.")
    filas = []
    for r in registros:
        if not isinstance(r, dict):
            continue
        eb_id = eb_id_interes(r) if entidad == "interes" else r.get("id")
        if eb_id in (None, "", "None:None"):
            continue
        filas.append({"org_id": org_id, "entidad": entidad, "eb_id": str(eb_id), "payload": r})
    db = Db()
    for i in range(0, len(filas), 200):
        await db.upsert("eb_paquete", filas[i:i + 200], conflict="org_id,entidad,eb_id",
                        prefer="resolution=merge-duplicates,return=minimal", timeout=60)
    man = (body or {}).get("manifiesto") or {}
    if isinstance(man, dict) and man:
        await db.upsert("eb_paquete_manifiesto",
                        [{"org_id": org_id, "entidad": entidad, "clave": str(k)[:60], "total": int(v)}
                         for k, v in man.items() if str(v).isdigit()],
                        conflict="org_id,entidad,clave", prefer="resolution=merge-duplicates,return=minimal")
    return {"ok": True, "guardados": len(filas), "descartados": len(registros) - len(filas)}


@router.get("/easybroker/migracion/reporte")
async def migracion_eb_reporte(request: Request):
    """Rehace y regresa el reporte de conteos EasyBroker vs Cecil."""
    from core.eb_migracion_job import ErrorFatal, contexto_para
    from core.eb_migracion_reporte import a_texto, generar_reporte
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Tu sesión expiró. Vuelve a iniciar sesión.")
    org_id = await get_org_id_for_user(user_id)
    try:
        ctx = await contexto_para(org_id, user_id)
    except ErrorFatal as e:
        raise HTTPException(status_code=400, detail=str(e))
    rep = await generar_reporte(ctx)
    return {"ok": True, **rep, "texto": a_texto(rep)}


@router.on_event("startup")
async def _reanudar_migraciones_eb():
    """Tras un redeploy: retoma las migraciones que iban en curso."""
    from core.config import settings
    if settings.sin_trabajos_fondo:
        return
    from core.eb_migracion_job import reanudar_pendientes
    asyncio.get_event_loop().create_task(reanudar_pendientes())


def create_import_all_router(get_context: Callable[[], dict[str, Any]]) -> APIRouter:
    """Create the legacy bulk-property import route without mounting it early.

    During the prepared state only ``router`` is mounted by main.py, so this
    factory cannot duplicate ``POST /easybroker/import-all``. The bounded AST
    transform mounts this router only after removing the legacy @app route.
    Dependencies are resolved on every request to preserve main.py's mutable
    compatibility/test seams exactly during progressive decomposition.
    """
    import_all_router = APIRouter()

    @import_all_router.post("/easybroker/import-all")
    async def easybroker_import_all(request: Request):
        deps = get_context()
        get_user_id_from_token_dep = deps["get_user_id_from_token"]
        get_eb_key_for_user_dep = deps["get_eb_key_for_user"]
        supabase_url = deps["SUPABASE_URL"]
        supabase_service_key = deps["SUPABASE_SERVICE_KEY"]
        eb_status_map = deps["_EB_STATUS_MAP"]
        eb_status_default = deps["_EB_STATUS_DEFAULT"]
        eb_limite_propiedades = deps["_EB_LIMITE_PROPIEDADES"]
        get_rows_dep = deps["get_rows"]
        eb_get_reintentos = deps["_eb_get_reintentos"]
        eb_base = deps["EB_BASE"]
        eb_headers_dep = deps["eb_headers"]
        get_org_id_for_user_dep = deps["get_org_id_for_user"]
        eb_to_brokr = deps["_eb_to_brokr"]
        eb_lote = deps["_EB_LOTE"]
        eb_pausa_lote = deps["_EB_PAUSA_LOTE"]
        prog = deps["_prog"]
        upsert_rows_dep = deps["upsert_rows"]
        migrar_fotos_org = deps["_migrar_fotos_org"]
        httpx_dep = deps["httpx"]
        asyncio_dep = deps["asyncio"]
        time_dep = deps["time"]

        user_id = await get_user_id_from_token_dep(request)
        if not user_id:
            raise HTTPException(status_code=401, detail="Tu sesión expiró. Vuelve a iniciar sesión.")
        user_key = await get_eb_key_for_user_dep(user_id)
        if not user_key:
            raise HTTPException(status_code=400, detail="Configura tu API key de EasyBroker en Perfil → Integración EasyBroker antes de importar.")
        if not supabase_url or not supabase_service_key:
            raise HTTPException(status_code=500, detail="Supabase no está configurado en el servidor.")

        try:
            body_imp = await request.json()
        except Exception:
            body_imp = {}
        fotos_diferidas = bool((body_imp or {}).get("fotos_diferidas"))
        pedidos = (body_imp or {}).get("statuses")
        if isinstance(pedidos, str):
            pedidos = [pedidos]
        if isinstance(pedidos, list):
            statuses_elegidos = [s for s in eb_status_map if s in pedidos]
        else:
            statuses_elegidos = []
        if not statuses_elegidos:
            statuses_elegidos = list(eb_status_default)

        sb_headers = {
            "apikey": supabase_service_key,
            "Authorization": f"Bearer {supabase_service_key}",
            "Content-Type": "application/json",
        }
        _ = sb_headers  # Preserve the legacy construction in this behavior-only cut.

        existentes_por_eb_id = {}
        try:
            try:
                filas_existentes = await get_rows_dep(
                    "propiedades",
                    {"user_id": f"eq.{user_id}",
                     "eb_public_id": "not.is.null",
                     "select": "eb_public_id,notas,estatus," + ",".join(EB_COLUMNAS_FASE9)},
                    timeout=15,
                )
            except httpx_dep.HTTPStatusError:
                # Base sin alguna columna: lo de siempre (notas y estatus).
                try:
                    filas_existentes = await get_rows_dep(
                        "propiedades",
                        {"user_id": f"eq.{user_id}",
                         "eb_public_id": "not.is.null",
                         "select": "eb_public_id,notas,estatus"},
                        timeout=15,
                    )
                except httpx_dep.HTTPStatusError:
                    filas_existentes = []
            for row in filas_existentes:
                eb_id = row.get("eb_public_id")
                if eb_id:
                    existentes_por_eb_id[eb_id] = {
                        "notas": row.get("notas"),
                        "estatus": row.get("estatus"),
                        **{k: row.get(k) for k in EB_COLUMNAS_FASE9},
                    }
        except Exception as e:
            print(f"[import-all] Error leyendo existentes: {e}")

        estatus_por_pid = {}
        conteo_por_estatus = {}
        ids_published = []
        limite_alcanzado = False
        descartadas_estatus = 0
        for s in statuses_elegidos:
            conteo_por_estatus[s] = 0

        async with httpx_dep.AsyncClient(timeout=30) as client:
            for eb_status in statuses_elegidos:
                if limite_alcanzado:
                    break
                pagina = 1
                while pagina <= 400:
                    r = await eb_get_reintentos(
                        client,
                        f"{eb_base}/properties",
                        eb_headers_dep(user_key),
                        [("limit", 50), ("page", pagina),
                         ("search[statuses][]", eb_status)],
                        timeout=30.0,
                    )
                    if r is None:
                        break
                    if r.status_code == 401:
                        raise HTTPException(status_code=401, detail="Tu API key de EasyBroker fue rechazada. Reconéctala en Perfil.")
                    if r.status_code != 200:
                        break
                    data = r.json()
                    content = data.get("content", []) or []
                    if not content:
                        break
                    for p in content:
                        if len(ids_published) >= eb_limite_propiedades:
                            limite_alcanzado = True
                            break
                        pid = p.get("public_id")
                        if not pid:
                            continue
                        if pid in estatus_por_pid:
                            descartadas_estatus += 1
                            continue
                        estatus_por_pid[pid] = eb_status
                        conteo_por_estatus[eb_status] = conteo_por_estatus.get(eb_status, 0) + 1
                        ids_published.append(pid)
                    if limite_alcanzado:
                        break
                    if not data.get("pagination", {}).get("next_page"):
                        break
                    pagina += 1

        total_eb = len(ids_published)
        errores: list = []
        inmuebles_listos: list = []

        org_id_import = await get_org_id_for_user_dep(user_id)
        if not org_id_import:
            raise HTTPException(status_code=403, detail="Tu cuenta no está configurada. Contacta a soporte.")

        propietarios_por_pid: dict = {}
        mapa_agentes = None
        try:
            mapa_agentes = await map_org_agents(org_id_import, user_id)
        except Exception as e:
            print(f"[import-all] No se pudo leer el equipo para asignar agentes: {e}")

        def agente_a_usuario(ag):
            if not ag or not mapa_agentes:
                return None
            em = (ag.get("email") or "").strip().lower()
            if em and em in mapa_agentes["por_email"]:
                return mapa_agentes["por_email"][em]
            for llave in ("full_name", "name"):
                nm = mapa_agentes["_nrm"](ag.get(llave))
                if nm and nm in mapa_agentes["por_nombre"]:
                    return mapa_agentes["por_nombre"][nm]
            return None

        async def fetch_one(client, pid: str):
            try:
                rd = await eb_get_reintentos(
                    client,
                    f"{eb_base}/properties/{pid}",
                    eb_headers_dep(user_key),
                    timeout=20.0,
                )
                if rd is None:
                    return ("err", {"id": pid, "error": "EasyBroker no respondió tras varios intentos"})
                if rd.status_code != 200:
                    motivo = {404: "ya no existe en EasyBroker", 401: "la llave de EasyBroker fue rechazada",
                              403: "tu llave de EasyBroker no tiene acceso a este inmueble",
                              429: "EasyBroker limitó las peticiones; vuelve a importar en unos minutos"}.get(rd.status_code, "")
                    return ("err", {"id": pid, "error": f"EB status {rd.status_code}" + (f" ({motivo})" if motivo else "")})
                prop_full = rd.json()
                inmueble = eb_to_brokr(prop_full, user_id)
                inmueble["org_id"] = org_id_import
                aplicar_estatus_eb(inmueble, estatus_por_pid.get(pid))
                prev = existentes_por_eb_id.get(pid)
                if prev:
                    if prev.get("notas"):
                        inmueble["notas"] = prev["notas"]
                    if prev.get("estatus"):
                        inmueble["estatus"] = prev["estatus"]
                extras = eb_extras(prop_full)
                fusionar_fase9(inmueble, prev or {}, extras, agente_a_usuario(extras.get("agente")))
                if extras.get("propietario"):
                    propietarios_por_pid[pid] = extras["propietario"]
                return ("ok", inmueble)
            except Exception as e:
                return ("err", {"id": pid, "error": str(e)[:120]})

        batch = eb_lote
        lotes_fallidos_seguidos = 0
        async with httpx_dep.AsyncClient(timeout=30) as client:
            for i in range(0, len(ids_published), batch):
                chunk = ids_published[i:i+batch]
                prog(user_id, f"propiedades {min(i + batch, len(ids_published))} de {len(ids_published)}")
                inicio_lote = time_dep.monotonic()
                results = await asyncio_dep.gather(*[fetch_one(client, pid) for pid in chunk])
                resto = eb_pausa_lote - (time_dep.monotonic() - inicio_lote)
                if resto > 0 and i + batch < len(ids_published):
                    await asyncio_dep.sleep(resto)
                fallos_lote = 0
                for status, payload in results:
                    if status == "ok":
                        inmuebles_listos.append(payload)
                    else:
                        errores.append(payload)
                        fallos_lote += 1
                lotes_fallidos_seguidos = (lotes_fallidos_seguidos + 1
                                           if fallos_lote == len(chunk) else 0)
                if lotes_fallidos_seguidos >= 4:
                    raise HTTPException(status_code=429, detail="EasyBroker está limitando las peticiones de tu cuenta (429 sostenido). Espera 10-15 minutos y vuelve a correr la migración: lo ya importado no se pierde ni se duplica.")

        upserted = 0
        upsert_batch = 50
        lotes = lotes_por_llaves(inmuebles_listos, upsert_batch)
        async with httpx_dep.AsyncClient(timeout=60) as client:
            _ = client  # Preserve legacy client lifetime although Core owns the upsert call.
            for n_lote, chunk in enumerate(lotes):
                ultimo_fallo = "sin respuesta"
                guardado = False
                for intento in range(3):
                    try:
                        await upsert_rows_dep(
                            "propiedades",
                            chunk,
                            conflict="org_id,eb_public_id",
                            prefer="resolution=merge-duplicates,return=minimal",
                            timeout=60,
                            accepted_statuses=(200, 201, 204),
                        )
                        upserted += len(chunk)
                        guardado = True
                        break
                    except httpx_dep.HTTPStatusError as e:
                        ultimo_fallo = f"Supabase {e.response.status_code}: {e.response.text[:200]}"
                        # Columnas nuevas (paridad EasyBroker) aún sin migrar en
                        # esta base: se reintenta con sólo las columnas de siempre
                        # en vez de perder el lote completo.
                        if es_error_columna_faltante(e.response.text):
                            chunk = [{k: v for k, v in quitar_columnas_extendidas(r).items()
                                      if k not in EB_COLUMNAS_FASE9 and k not in EB_COLUMNAS_MIGRACION}
                                     for r in chunk]
                            continue
                        # Llaves disparejas: reintentar el mismo cuerpo da lo
                        # mismo tres veces. Se reporta de una.
                        if "PGRST102" in e.response.text:
                            ultimo_fallo += " (lote con llaves disparejas: no se reintenta)"
                            break
                    except Exception as e:
                        ultimo_fallo = str(e)[:200]
                    await asyncio_dep.sleep(1.5 * (2 ** intento))
                if not guardado:
                    errores.append({
                        "id": f"lote_{n_lote}",
                        "error": ultimo_fallo
                    })

        nuevas = sum(1 for inm in inmuebles_listos if inm["eb_public_id"] not in existentes_por_eb_id)
        actualizadas = upserted - nuevas if upserted >= nuevas else 0

        propietarios_ligados, errores_propietario = 0, []
        if propietarios_por_pid and upserted:
            propietarios_ligados, errores_propietario = await ligar_propietarios(
                org_id_import, user_id, propietarios_por_pid, get_rows_dep)
            errores.extend(errores_propietario)
        asignadas_agente = sum(1 for inm in inmuebles_listos if inm.get("asignado_a"))

        fotos_lanzado = False
        if org_id_import and upserted and not fotos_diferidas:
            try:
                asyncio_dep.create_task(migrar_fotos_org(org_id_import))
                fotos_lanzado = True
            except Exception as e:
                print(f"[import-all] No se pudo lanzar el guardado de fotos: {e}")

        return {
            "total_easybroker": total_eb,
            "importadas": nuevas,
            "actualizadas": actualizadas,
            "ya_existian": actualizadas,
            "por_estatus": conteo_por_estatus,
            "statuses": statuses_elegidos,
            "descartadas": descartadas_estatus,
            "limite": eb_limite_propiedades,
            "limite_alcanzado": limite_alcanzado,
            "fotos_en_proceso": fotos_lanzado,
            "propietarios_ligados": propietarios_ligados,
            "asignadas_agente": asignadas_agente,
            "errores": errores
        }

    return import_all_router
