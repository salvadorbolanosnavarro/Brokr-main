# ──────────────────────────────────────────────────────────────────────────
# routers/agente.py · Broquer — Motor Agéntico de Broq
# ──────────────────────────────────────────────────────────────────────────
# El cerebro nuevo del asistente. A diferencia del viejo /chat-claude (un solo
# turno + parseo de [ACCION] por regex), este endpoint usa TOOL-USE NATIVO de
# Claude dentro de un LOOP AGÉNTICO de varios pasos:
#
#   1. El agente puede BUSCAR datos reales del usuario (propiedades, contactos,
#      cartera) ejecutándose en el backend y razonar sobre los resultados.
#   2. Puede ENCADENAR acciones: buscar una propiedad → leer sus datos →
#      generar su ficha/contrato/estimación, viendo el resultado de cada paso.
#   3. Las acciones que ocurren en el navegador (descargar PDF, navegar,
#      pre-llenar formularios) se devuelven como `client_actions` con el MISMO
#      formato que el front ya sabe ejecutar (handleAccion), así reutilizamos
#      el 100% de la maquinaria probada del frontend.
#
# Además expone /transcribir: voz de nivel profesional con Whisper (Groq).
#
# Es autónomo: lee sus propias variables de entorno. Para activarlo basta con
# incluir su router en main.py (2 líneas). No toca nada del código existente.
# ──────────────────────────────────────────────────────────────────────────

import json
import re
import time
import asyncio
import httpx
from typing import List, Optional
from limites import exigir_cupo, exigir_sesion
from fastapi import APIRouter, Request, HTTPException, UploadFile, File, Form
from pydantic import BaseModel

from core.auth import get_user_id_from_token
from core.config import settings
from core.database import get_rows, patch_rows, post_rows
from core.paises import PAIS_DEFAULT, contexto_ia, pais_de_usuario
from core.pdf_store import _pdf_store
from routers.whatsapp_advisor_contrato import (DESCRIPCION_DATOS as DESCRIPCION_DATOS_CONTRATO,
                                               contrato_para_asistente)

router = APIRouter()

# ── Config ────────────────────────────────────────────────────────────────
# Environment names and privileged credential policy live only in Core.
ANTHROPIC_API_KEY    = settings.anthropic_api_key
ANTHROPIC_BASE       = "https://api.anthropic.com/v1"
GROQ_API_KEY         = settings.groq_api_key
GROQ_BASE            = "https://api.groq.com/openai/v1"
SUPABASE_URL         = settings.supabase_url

AGENT_MODEL    = "claude-sonnet-4-6"   # Sonnet 4.6 por default (preferencia del usuario)
MAX_TURNS      = 8                     # más pasos para resolver tareas encadenadas dentro de la app
MAX_TOKENS     = 2200


class _CoreDbResponse:
    """Small response facade preserving the existing agent tool contract."""

    def __init__(self, status_code: int, data=None, text: str = ""):
        self.status_code = status_code
        self._data = data if data is not None else []
        self.text = text

    def json(self):
        return self._data


class _CoreDbClient:
    """Compatibility adapter: response semantics stay local, I/O lives in Core."""

    def __init__(self, timeout: float = 15):
        self.timeout = timeout

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    @staticmethod
    def _table(url: str) -> str:
        marker = "/rest/v1/"
        if marker not in url:
            raise ValueError("Agente DB adapter received a non-Supabase URL")
        return url.split(marker, 1)[1].split("?", 1)[0].strip("/")

    @staticmethod
    def _error(exc: Exception) -> _CoreDbResponse:
        if isinstance(exc, httpx.HTTPStatusError):
            response = exc.response
            return _CoreDbResponse(response.status_code, [], response.text)
        return _CoreDbResponse(503, [], str(exc))

    async def get(self, url: str, *, headers=None, params=None):
        try:
            rows = await get_rows(self._table(url), params or {}, timeout=self.timeout)
            return _CoreDbResponse(200, rows)
        except Exception as exc:
            return self._error(exc)

    async def post(self, url: str, *, headers=None, json=None):
        prefer = (headers or {}).get("Prefer", "return=minimal")
        try:
            rows = await post_rows(
                self._table(url),
                json,
                prefer=prefer,
                timeout=self.timeout,
            )
            return _CoreDbResponse(201, rows)
        except Exception as exc:
            return self._error(exc)

    async def patch(self, url: str, *, headers=None, params=None, json=None):
        prefer = (headers or {}).get("Prefer", "return=minimal")
        try:
            rows = await patch_rows(
                self._table(url),
                params or {},
                json or {},
                prefer=prefer,
                timeout=self.timeout,
            )
            return _CoreDbResponse(204 if not rows else 200, rows)
        except Exception as exc:
            return self._error(exc)


def _money(n) -> str:
    try:
        return "$" + f"{int(round(float(n))):,}".replace(",", ",")
    except Exception:
        return str(n)


# ══════════════════════════════════════════════════════════════════════════
#  HERRAMIENTAS SERVER-SIDE — se ejecutan en el backend y devuelven datos
#  reales para que el agente razone sobre ellos.
# ══════════════════════════════════════════════════════════════════════════

async def _tool_buscar_propiedades(user_id: str, args: dict) -> str:
    """Busca en la tabla `propiedades` del usuario por texto/operación/tipo."""
    if not user_id:
        return "No hay sesión activa; no puedo consultar las propiedades del usuario."
    query     = (args.get("query") or "").strip()
    operacion = (args.get("operacion") or "").strip().lower()
    tipo      = (args.get("tipo") or "").strip().lower()
    limit     = min(int(args.get("limit") or 8), 20)

    params = {
        "user_id": f"eq.{user_id}",
        "select": "id,titulo,tipo,operacion,precio,moneda,colonia,ciudad,calle,num_exterior,recamaras,banos,m2_construccion,m2_terreno,estacionamientos,estatus,eb_public_id",
        "order": "updated_at.desc",
        "limit": str(limit),
    }
    if operacion in ("venta", "renta"):
        params["operacion"] = f"eq.{operacion}"
    if tipo:
        params["tipo"] = f"ilike.*{tipo}*"
    if query:
        safe = query.replace(",", " ").replace("(", " ").replace(")", " ")
        params["or"] = (
            f"(titulo.ilike.*{safe}*,colonia.ilike.*{safe}*,"
            f"calle.ilike.*{safe}*,ciudad.ilike.*{safe}*,descripcion.ilike.*{safe}*)"
        )
    try:
        async with _CoreDbClient(timeout=15) as client:
            r = await client.get(f"{SUPABASE_URL}/rest/v1/propiedades",
                                 headers={}, params=params)
        if r.status_code != 200:
            return f"Error al consultar propiedades ({r.status_code}). El usuario puede revisar su módulo de propiedades manualmente."
        rows = r.json() or []
    except Exception as e:
        return f"No pude consultar las propiedades ahora mismo: {str(e)[:120]}"

    if not rows:
        return "No encontré propiedades que coincidan con esa búsqueda en la cartera del usuario."

    out = []
    for p in rows:
        partes = []
        partes.append(p.get("titulo") or "Propiedad sin título")
        if p.get("operacion"): partes.append(f"({p['operacion']})")
        ubic = " · ".join(filter(None, [p.get("colonia"), p.get("ciudad")]))
        if ubic: partes.append(ubic)
        if p.get("precio"): partes.append(_money(p["precio"]) + " " + (p.get("moneda") or "MXN"))
        det = []
        if p.get("recamaras"): det.append(f"{p['recamaras']} rec")
        if p.get("banos"): det.append(f"{p['banos']} baños")
        if p.get("m2_construccion"): det.append(f"{p['m2_construccion']} m² const")
        if p.get("m2_terreno"): det.append(f"{p['m2_terreno']} m² terreno")
        linea = " — ".join(partes)
        if det: linea += " · " + ", ".join(det)
        if p.get("eb_public_id"): linea += f" · EB: {p['eb_public_id']}"
        linea += f" · id:{p.get('id')}"
        out.append("• " + linea)
    return f"Encontré {len(rows)} propiedad(es) en la cartera del usuario:\n" + "\n".join(out)


async def _tool_detalle_propiedad(user_id: str, args: dict) -> str:
    """Devuelve TODOS los datos de una propiedad concreta (por id o búsqueda)."""
    if not user_id:
        return "No hay sesión activa."
    pid   = (args.get("id") or "").strip()
    query = (args.get("query") or "").strip()
    params = {
        "user_id": f"eq.{user_id}",
        "select": "*",
        "limit": "1",
    }
    if pid:
        params["id"] = f"eq.{pid}"
    elif query:
        safe = query.replace(",", " ")
        params["or"] = f"(titulo.ilike.*{safe}*,colonia.ilike.*{safe}*,calle.ilike.*{safe}*,eb_public_id.ilike.*{safe}*)"
        params["order"] = "updated_at.desc"
    else:
        return "Necesito un id de propiedad o un texto de búsqueda para dar el detalle."
    try:
        async with _CoreDbClient(timeout=15) as client:
            r = await client.get(f"{SUPABASE_URL}/rest/v1/propiedades",
                                 headers={}, params=params)
        rows = r.json() if r.status_code == 200 else []
    except Exception as e:
        return f"No pude obtener el detalle: {str(e)[:120]}"
    if not rows:
        return "No encontré esa propiedad en la cartera del usuario."
    p = rows[0]
    campos = {
        "Título": p.get("titulo"), "Tipo": p.get("tipo"), "Operación": p.get("operacion"),
        "Precio": _money(p["precio"]) + " " + (p.get("moneda") or "MXN") if p.get("precio") else None,
        "Calle": p.get("calle"), "Núm.": p.get("num_exterior"), "Colonia": p.get("colonia"),
        "Ciudad": p.get("ciudad"), "Estado": p.get("estado"), "CP": p.get("cp"),
        "Recámaras": p.get("recamaras"), "Baños": p.get("banos"),
        "Estacionamientos": p.get("estacionamientos"),
        "m² construcción": p.get("m2_construccion"), "m² terreno": p.get("m2_terreno"),
        "Estatus": p.get("estatus"), "EasyBroker ID": p.get("eb_public_id"),
        "id": p.get("id"),
    }
    lineas = [f"{k}: {v}" for k, v in campos.items() if v not in (None, "", 0)]
    desc = (p.get("descripcion") or "").strip()
    if desc:
        lineas.append("Descripción: " + desc[:600])
    return "Detalle de la propiedad:\n" + "\n".join(lineas)


async def _tool_buscar_contactos(user_id: str, args: dict) -> str:
    """Busca en la agenda/CRM del usuario (tabla `contactos`)."""
    if not user_id:
        return "No hay sesión activa."
    query = (args.get("query") or "").strip()
    limit = min(int(args.get("limit") or 8), 20)
    params = {
        "user_id": f"eq.{user_id}",
        "select": "id,nombre,telefono,email,empresa,tipo,notas",
        "order": "updated_at.desc",
        "limit": str(limit),
    }
    if query:
        safe = query.replace(",", " ")
        params["or"] = f"(nombre.ilike.*{safe}*,telefono.ilike.*{safe}*,email.ilike.*{safe}*,empresa.ilike.*{safe}*,notas.ilike.*{safe}*)"
    try:
        async with _CoreDbClient(timeout=15) as client:
            r = await client.get(f"{SUPABASE_URL}/rest/v1/contactos",
                                 headers={}, params=params)
        rows = r.json() if r.status_code == 200 else []
    except Exception as e:
        return f"No pude consultar los contactos: {str(e)[:120]}"
    if not rows:
        return "No encontré contactos que coincidan en el CRM del usuario."
    out = []
    for c in rows:
        partes = [c.get("nombre") or "Sin nombre"]
        if c.get("tipo"): partes.append(f"[{c['tipo']}]")
        if c.get("telefono"): partes.append(c["telefono"])
        if c.get("email"): partes.append(c["email"])
        linea = " · ".join(partes)
        if c.get("notas"): linea += " — " + (c["notas"] or "")[:120]
        out.append("• " + linea)
    return f"Encontré {len(rows)} contacto(s):\n" + "\n".join(out)


async def _tool_buscar_tareas(user_id: str, args: dict) -> str:
    """Busca en las tareas/citas del usuario (tabla `tareas`). Se ordena por
    fecha de CREACIÓN: 'la tarea que acabas de crear' debe salir primero,
    tenga o no fecha de entrega."""
    if not user_id:
        return "No hay sesión activa."
    query = (args.get("query") or "").strip().replace(",", " ")
    params = {"user_id": f"eq.{user_id}",
              "select": "id,titulo,fecha_entrega,completada,notas",
              "order": "created_at.desc", "limit": "10"}
    if query:
        params["or"] = f"(titulo.ilike.*{query}*,notas.ilike.*{query}*)"
    try:
        async with _CoreDbClient(timeout=15) as client:
            r = await client.get(f"{SUPABASE_URL}/rest/v1/tareas",
                                 headers={}, params=params)
        rows = r.json() if r.status_code == 200 else []
    except Exception as e:
        return f"No pude consultar las tareas: {str(e)[:120]}"
    if not rows:
        return "No encontré tareas que coincidan."
    out = []
    for t in rows:
        estado = "completada" if t.get("completada") else "pendiente"
        fecha = (t.get("fecha_entrega") or "")[:16].replace("T", " ")
        linea = f"• id={t['id']} · {t.get('titulo') or 'Sin título'} · {estado}"
        if fecha:
            linea += f" · {fecha} UTC"
        if t.get("notas"):
            linea += " — " + (t["notas"] or "")[:100]
        out.append(linea)
    return f"Encontré {len(rows)} tarea(s), la más reciente primero:\n" + "\n".join(out)


async def _tool_agregar_comentario(user_id: str, args: dict) -> str:
    """Agrega un comentario fechado a las notas de un contacto, una tarea o una
    propiedad. El comentario se APILA (nunca borra lo que ya había). La
    confirmación regresa el NOMBRE/TÍTULO real del registro tocado, para que el
    modelo se lo diga al usuario y un destino equivocado salte a la vista."""
    if not user_id:
        return "No hay sesión activa."
    destino = (args.get("destino") or "").strip().lower()
    fila_id = (args.get("id") or "").strip()
    comentario = (args.get("comentario") or "").strip()
    if destino not in ("contacto", "tarea", "propiedad") or not fila_id or not comentario:
        return "Faltan datos: necesito destino (contacto, tarea o propiedad), id y comentario."
    tabla = {"contacto": "contactos", "tarea": "tareas", "propiedad": "propiedades"}[destino]
    campo_nombre = "nombre" if tabla == "contactos" else "titulo"
    from datetime import datetime, timezone, timedelta
    ahora = datetime.now(timezone(timedelta(hours=-6)))  # hora del centro de México
    linea = f"[{ahora.strftime('%d/%m %H:%M')} · Broq] {comentario}"
    try:
        async with _CoreDbClient(timeout=15) as client:
            r = await client.get(f"{SUPABASE_URL}/rest/v1/{tabla}", headers={},
                                 params={"id": f"eq.{fila_id}", "user_id": f"eq.{user_id}",
                                         "select": f"id,notas,{campo_nombre}", "limit": "1"})
            rows = r.json() if r.status_code == 200 else []
            if not rows:
                return f"No encontré ese {destino} (id={fila_id}) en la cuenta del usuario. Búscalo primero para obtener el id exacto."
            etiqueta = rows[0].get(campo_nombre) or fila_id
            notas = ((rows[0].get("notas") or "") + "\n" + linea).strip()
            cuerpo = {"notas": notas}
            if tabla in ("contactos", "propiedades"):
                cuerpo["updated_at"] = datetime.now(timezone.utc).isoformat()
            r2 = await client.patch(f"{SUPABASE_URL}/rest/v1/{tabla}", headers={},
                                    params={"id": f"eq.{fila_id}", "user_id": f"eq.{user_id}"},
                                    json=cuerpo)
            if r2.status_code >= 300:
                return f"No se pudo guardar el comentario: {r2.text[:120]}"
    except Exception as e:
        return f"No pude guardar el comentario: {str(e)[:120]}"
    return f"Listo, comentario agregado a {destino} '{etiqueta}': {linea}"


async def _tool_crear_tarea(user_id: str, args: dict) -> str:
    """Crea la tarea DE VERDAD en la tabla `tareas`, con vínculos opcionales a
    un contacto y/o un inmueble (tablas varios-a-varios). Regresa el id creado
    para que el resto de la conversación pueda referirse a 'esa misma tarea'."""
    if not user_id:
        return "No hay sesión activa."
    titulo = (args.get("titulo") or "").strip()
    if not titulo:
        return "Falta el título de la tarea."
    fila = {"user_id": user_id, "titulo": titulo,
            "notas": (args.get("notas") or "").strip() or None,
            "contacto_id": (args.get("contacto_id") or "").strip() or None,
            "propiedad_id": (args.get("propiedad_id") or "").strip() or None}
    if args.get("fecha"):
        try:
            from datetime import datetime as _dt, timezone as _tz
            from zoneinfo import ZoneInfo
            y, m, d = (int(x) for x in str(args["fecha"]).split("-"))
            hh, mi = (int(x) for x in str(args.get("hora") or "09:00").split(":")[:2])
            local = _dt(y, m, d, hh, mi, tzinfo=ZoneInfo("America/Mexico_City"))
            fila["fecha_entrega"] = local.astimezone(_tz.utc).isoformat().replace("+00:00", "Z")
        except Exception:
            return "La fecha u hora no se entendieron. Usa fecha YYYY-MM-DD y hora HH:MM."
    try:
        async with _CoreDbClient(timeout=15) as client:
            h = {"Prefer": "return=representation"}
            r = await client.post(f"{SUPABASE_URL}/rest/v1/tareas", headers=h, json=fila)
            if r.status_code >= 300:
                return f"No se pudo crear la tarea: {r.text[:120]}"
            tarea_id = (r.json() or [{}])[0].get("id")
            if tarea_id and fila.get("contacto_id"):
                await client.post(f"{SUPABASE_URL}/rest/v1/tareas_contactos", headers={},
                                  json={"user_id": user_id, "tarea_id": tarea_id,
                                        "contacto_id": fila["contacto_id"]})
            if tarea_id and fila.get("propiedad_id"):
                await client.post(f"{SUPABASE_URL}/rest/v1/tareas_propiedades", headers={},
                                  json={"user_id": user_id, "tarea_id": tarea_id,
                                        "propiedad_id": fila["propiedad_id"]})
    except Exception as e:
        return f"No se pudo crear la tarea: {str(e)[:120]}"
    cuando = f" para el {args['fecha']} {args.get('hora') or ''}".rstrip() if args.get("fecha") else ""
    return f"Tarea creada de verdad en el módulo de Tareas (id={tarea_id}): {titulo}{cuando}."


async def _tool_resumen_cartera(user_id: str, args: dict) -> str:
    """Resumen del inventario del usuario: totales por operación/tipo y valor."""
    if not user_id:
        return "No hay sesión activa."
    try:
        async with _CoreDbClient(timeout=15) as client:
            r = await client.get(
                f"{SUPABASE_URL}/rest/v1/propiedades",
                headers={},
                params={"user_id": f"eq.{user_id}",
                        "select": "operacion,tipo,precio,moneda",
                        "limit": "5000"}
            )
        rows = r.json() if r.status_code == 200 else []
    except Exception as e:
        return f"No pude generar el resumen: {str(e)[:120]}"
    if not rows:
        return "El usuario aún no tiene propiedades en su cartera de Broquer."
    total = len(rows)
    por_op = {}
    por_tipo = {}
    valor_venta = 0.0
    n_venta = 0
    for p in rows:
        op = (p.get("operacion") or "sin operación").lower()
        tp = (p.get("tipo") or "sin tipo").lower()
        por_op[op] = por_op.get(op, 0) + 1
        por_tipo[tp] = por_tipo.get(tp, 0) + 1
        if op == "venta" and p.get("precio"):
            try:
                valor_venta += float(p["precio"]); n_venta += 1
            except Exception:
                pass
    lineas = [f"Total de propiedades: {total}"]
    lineas.append("Por operación: " + ", ".join(f"{k} {v}" for k, v in por_op.items()))
    lineas.append("Por tipo: " + ", ".join(f"{k} {v}" for k, v in por_tipo.items()))
    if n_venta:
        lineas.append(f"Valor total de inventario en venta: {_money(valor_venta)} MXN ({n_venta} props)")
    return "Resumen de la cartera:\n" + "\n".join(lineas)


async def _tool_resumen_estadisticas(user_id: str, args: dict) -> str:
    """Lee CRM, inmuebles e intereses para resumir estadísticas operativas."""
    if not user_id:
        return "No pude confirmar la sesión del usuario, así que no logro leer sus estadísticas."
    periodo = (args.get("periodo") or "todo").strip().lower()
    if periodo not in ("semana", "mes", "todo"):
        periodo = "todo"
    selects = {
        "contactos": "id,estatus,fuente,es_potencial,created_at,fecha_cambio_estatus",
        "propiedades": "id,titulo,clave_interna,archivada,operacion,tipo,precio",
        "contactos_propiedades": "contacto_id,propiedad_id,relacion",
    }

    async def _get(table: str, extra: dict = None, limit: int = 5000, scoped: bool = True) -> list:
        params = {"select": selects[table], "limit": str(limit)}
        if scoped:
            params["user_id"] = f"eq.{user_id}"
        if extra:
            params.update(extra)
        async with _CoreDbClient(timeout=15) as client:
            r = await client.get(f"{SUPABASE_URL}/rest/v1/{table}", headers={}, params=params)
        return r.json() if r.status_code == 200 else []

    try:
        contactos, props, intereses = await asyncio.gather(
            _get("contactos", limit=3000),
            _get("propiedades", limit=2000),
            _get("contactos_propiedades", {"relacion": "eq.interes"}, limit=5000, scoped=False),
        )
    except Exception as e:
        return f"No pude leer las estadísticas ahora mismo: {str(e)[:120]}"

    now = time.time()
    dias = 7 if periodo == "semana" else 30 if periodo == "mes" else None

    def _in_period(row):
        if dias is None:
            return True
        iso = row.get("created_at")
        if not iso:
            return False
        try:
            ts = time.mktime(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))
            return (now - ts) <= dias * 86400
        except Exception:
            return False

    contactos_p = [c for c in contactos if _in_period(c)]
    total_contactos = len(contactos_p)
    avanzados = sum(1 for c in contactos_p if (c.get("estatus") or "nuevo").lower() != "nuevo")
    pct_avance = round((avanzados / total_contactos) * 100) if total_contactos else 0
    potenciales = sum(1 for c in contactos if c.get("es_potencial"))

    por_fuente = {}
    por_etapa = {}
    for c in contactos_p:
        por_fuente[c.get("fuente") or "Sin especificar"] = por_fuente.get(c.get("fuente") or "Sin especificar", 0) + 1
        etapa = (c.get("estatus") or "nuevo").lower()
        por_etapa[etapa] = por_etapa.get(etapa, 0) + 1

    activos = [p for p in props if not p.get("archivada")]
    prop_idx = {str(p.get("id")): p for p in props}
    conteo = {}
    for r in intereses:
        pid = str(r.get("propiedad_id"))
        conteo[pid] = conteo.get(pid, 0) + 1
    top = sorted(conteo.items(), key=lambda kv: kv[1], reverse=True)[:5]

    def _fmt_pairs(d):
        if not d:
            return "sin datos"
        return ", ".join(f"{k}: {v}" for k, v in sorted(d.items(), key=lambda kv: kv[1], reverse=True)[:8])

    lines = [
        f"Reporte estadístico ({'últimos 7 días' if periodo == 'semana' else 'últimos 30 días' if periodo == 'mes' else 'todo el histórico'}):",
        f"Contactos nuevos: {total_contactos}",
        f"Contactos que avanzaron de etapa: {avanzados} ({pct_avance}%)",
        f"Prospectos potenciales activos: {potenciales}",
        f"Fuentes principales: {_fmt_pairs(por_fuente)}",
        f"Pipeline por etapa: {_fmt_pairs(por_etapa)}",
        f"Inmuebles activos: {len(activos)} de {len(props)} totales",
    ]
    if top:
        lines.append("Inmuebles con más interesados: " + "; ".join(
            f"{(prop_idx.get(pid) or {}).get('titulo') or (prop_idx.get(pid) or {}).get('clave_interna') or pid}: {n}"
            for pid, n in top
        ))
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════
#  DEFINICIÓN DE HERRAMIENTAS (esquema para Claude)
# ══════════════════════════════════════════════════════════════════════════
# Server-side: el backend las ejecuta y devuelve datos reales.
# Client-side: el backend NO las ejecuta; las encola en `client_actions` con el
#   formato {tipo, ...} que el frontend (handleAccion) ya sabe procesar. Se
#   confirma al agente que la acción quedó enviada al dispositivo del usuario.

async def _tool_generar_contrato(user_id: str, args: dict) -> tuple[str, Optional[dict]]:
    """El contrato se revisa y se arma EN EL SERVIDOR (antes se mandaba directo
    al navegador, que bajaba un Word aunque faltaran datos). Si falta algo, el
    modelo lo pregunta; si está completo, el PDF queda listo para imprimir y el
    navegador lo abre con la acción 'abrir_pdf' que ya conocen Broquer y Cecil."""
    import uuid
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from core.subscriptions import has_paid_feature_access

    hoy = datetime.now(ZoneInfo(settings.wa2_zone_default or "America/Mexico_City")).date()
    texto, pdf, archivo = await contrato_para_asistente(
        user_id, args.get("subtipo") or args.get("tipo"), args.get("datos") or {}, hoy,
        pais_de_usuario=pais_de_usuario, tiene_acceso=has_paid_feature_access)
    if not pdf:
        return texto, None
    token = str(uuid.uuid4())
    _pdf_store[token] = (pdf, archivo)
    while len(_pdf_store) > 50:
        _pdf_store.pop(next(iter(_pdf_store)))
    return texto, {"tipo": "abrir_pdf", "url": f"/ficha-pdf/{token}", "filename": archivo,
                   "etiqueta": "Tu contrato está listo para imprimir"}


SERVER_TOOLS = {
    "buscar_propiedades": _tool_buscar_propiedades,
    "detalle_propiedad":  _tool_detalle_propiedad,
    "buscar_contactos":   _tool_buscar_contactos,
    "buscar_tareas":      _tool_buscar_tareas,
    "agregar_comentario": _tool_agregar_comentario,
    "crear_tarea":        _tool_crear_tarea,
    "resumen_cartera":    _tool_resumen_cartera,
    "resumen_estadisticas": _tool_resumen_estadisticas,
}

TOOLS_SCHEMA = [
    # ── Anthropic web search nativo (Claude lo ejecuta solo) ──
    {"type": "web_search_20250305", "name": "web_search", "max_uses": 4},

    # ── SERVER-SIDE ──
    {
        "name": "buscar_propiedades",
        "description": "Busca en la cartera REAL de propiedades del usuario en Broquer. Úsala cuando el usuario mencione 'mi propiedad', 'la casa de…', 'mis inmuebles en…', o cuando necesites datos de una propiedad para otra acción. Devuelve una lista con datos clave e ids.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Texto a buscar: colonia, calle, título o referencia. Ej: 'Chapultepec', 'Camelinas 123'."},
                "operacion": {"type": "string", "enum": ["venta", "renta"], "description": "Filtra por venta o renta (opcional)."},
                "tipo": {"type": "string", "description": "Filtra por tipo: casa, departamento, terreno, local, oficina, bodega (opcional)."},
                "limit": {"type": "integer", "description": "Máximo de resultados (default 8)."}
            }
        }
    },
    {
        "name": "detalle_propiedad",
        "description": "Devuelve TODOS los datos de una propiedad específica del usuario (por id devuelto por buscar_propiedades, o por texto). Úsala antes de generar una ficha o un contrato cuando necesites los datos completos del inmueble.",
        "input_schema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "id exacto de la propiedad (preferido si lo tienes)."},
                "query": {"type": "string", "description": "Texto de búsqueda si no tienes el id."}
            }
        }
    },
    {
        "name": "buscar_contactos",
        "description": "Busca en el CRM/agenda del usuario por nombre, teléfono, email o notas. Úsala para 'busca el contacto de…', 'el teléfono de…', 'qué prospectos tengo en…'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Nombre, teléfono, email o palabra clave."},
                "limit": {"type": "integer"}
            }
        }
    },
    {
        "name": "buscar_tareas",
        "description": "Busca en las tareas/citas del usuario por título o notas (la más reciente primero). Úsala SIEMPRE antes de agregar un comentario a una tarea, para obtener su id exacto. También para '¿qué pendientes tengo?', 'la tarea que acabas de crear'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Palabra clave del título o las notas. Vacío = las más recientes."}
            }
        }
    },
    {
        "name": "agregar_comentario",
        "description": "Agrega un comentario con fecha a las notas de un contacto, una tarea o una propiedad, sin borrar lo que ya había. Úsala para 'agrégale un comentario/nota a…', 'anota en la cita de…', 'apunta en la casa de… que…'. SIEMPRE busca primero (buscar_contactos, buscar_tareas o buscar_propiedades) para usar el id exacto; si hay varios que coinciden, pregunta cuál.",
        "input_schema": {
            "type": "object",
            "properties": {
                "destino": {"type": "string", "enum": ["contacto", "tarea", "propiedad"]},
                "id": {"type": "string", "description": "id exacto devuelto por buscar_contactos, buscar_tareas o buscar_propiedades."},
                "comentario": {"type": "string"}
            },
            "required": ["destino", "id", "comentario"]
        }
    },
    {
        "name": "crear_tarea",
        "description": "Crea una tarea/pendiente REAL en el módulo de Tareas del usuario, opcionalmente vinculada a un contacto y/o a un inmueble. Si el usuario menciona el contacto o el inmueble por nombre, usa antes buscar_contactos / buscar_propiedades para obtener el id exacto.",
        "input_schema": {
            "type": "object",
            "properties": {
                "titulo": {"type": "string"},
                "fecha": {"type": "string", "description": "YYYY-MM-DD, opcional"},
                "hora": {"type": "string", "description": "HH:MM en 24h, opcional"},
                "notas": {"type": "string"},
                "contacto_id": {"type": "string", "description": "id de un contacto ya existente, opcional"},
                "propiedad_id": {"type": "string", "description": "id de un inmueble ya existente, opcional"}
            },
            "required": ["titulo"]
        }
    },
    {
        "name": "resumen_cartera",
        "description": "Resumen del inventario del usuario: cuántas propiedades tiene, desglose por operación y tipo, y valor total en venta. Úsala para '¿cómo va mi inventario?', '¿cuántas propiedades tengo?'.",
        "input_schema": {"type": "object", "properties": {}}
    },
    {
        "name": "resumen_estadisticas",
        "description": "Lee las estadísticas reales del usuario: captación, fuentes, pipeline, prospectos potenciales e inmuebles con más interesados. Úsala para 'lee mis estadísticas', 'cómo va mi negocio', 'hazme un reporte'.",
        "input_schema": {
            "type": "object",
            "properties": {"periodo": {"type": "string", "enum": ["semana", "mes", "todo"]}}
        }
    },

    # ── CLIENT-SIDE (se ejecutan en el dispositivo del usuario) ──
    {
        "name": "calcular_isr",
        "description": "Calcula el ISR por enajenación de inmueble y descarga el PDF en el dispositivo del usuario. Úsala SOLO cuando tengas TODOS los datos obligatorios. La pregunta de exención solo aplica a casa/departamento (para terreno/comercial usa 'no').",
        "input_schema": {
            "type": "object",
            "properties": {
                "precio_venta": {"type": "number"}, "precio_compra": {"type": "number"},
                "anio_venta": {"type": "integer"}, "mes_venta": {"type": "integer", "description": "1-12"},
                "anio_compra": {"type": "integer"}, "mes_compra": {"type": "integer", "description": "1-12"},
                "inmueble": {"type": "string", "enum": ["casa", "terreno", "comercial"]},
                "exencion": {"type": "string", "enum": ["no", "si", "nose"]},
                "mejoras": {"type": "number"}, "escrituracion": {"type": "number"}, "comision": {"type": "number"}
            },
            "required": ["precio_venta", "precio_compra", "anio_venta", "mes_venta", "anio_compra", "mes_compra", "inmueble"]
        }
    },
    {
        "name": "estimar_valor",
        "description": "Arma el análisis comparativo de mercado (ACM) de un inmueble con comparables reales, rango y estrategia de precio, y lo abre para que el asesor lo revise y lo presente. Úsala cuando tengas colonia, ciudad, tipo, operación y superficie.",
        "input_schema": {
            "type": "object",
            "properties": {
                "colonia": {"type": "string"},
                "tipo_inmueble": {"type": "string", "enum": ["casa", "departamento", "terreno", "local", "oficina", "bodega"]},
                "operacion": {"type": "string", "enum": ["venta", "renta"]},
                "m2_construccion": {"type": "number"}, "m2_terreno": {"type": "number"},
                "recamaras": {"type": "integer"}, "banos": {"type": "number"},
                "estacionamientos": {"type": "integer"},
                "condicion_terreno": {"type": "string", "enum": ["plano", "pendiente", "irregular", ""]},
                "ciudad": {"type": "string", "description": "Ciudad del inmueble. No asumas una ciudad por defecto."}
            },
            "required": ["colonia", "tipo_inmueble", "operacion"]
        }
    },
    {
        "name": "generar_contrato",
        "description": ("Arma un contrato de arrendamiento o promesa de compraventa en PDF listo para imprimir "
                        "y lo abre en la pantalla del usuario. Llámala en cuanto el usuario pida un contrato, "
                        "con TODO lo que ya te dijo (aunque falte): el servidor revisa y, si falta algo, NO lo "
                        "genera y te dice exactamente qué preguntar. Cada vez que te dé datos nuevos, vuelve a "
                        "llamarla con TODOS los datos juntos. Montos como número (15000), fechas AAAA-MM-DD."),
        "input_schema": {
            "type": "object",
            "properties": {
                "subtipo": {"type": "string", "enum": ["arrendamiento", "promesa"]},
                "datos": {"type": "object", "description": DESCRIPCION_DATOS_CONTRATO,
                          "additionalProperties": True}
            },
            "required": ["subtipo", "datos"]
        }
    },
    {
        "name": "crear_contacto",
        "description": "Agrega un contacto/prospecto al CRM del usuario sin salir del chat. Solo 'nombre' es obligatorio.",
        "input_schema": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string"}, "telefono": {"type": "string"},
                "email": {"type": "string"}, "empresa": {"type": "string"},
                "tipo_contacto": {"type": "string", "enum": ["prospecto", "vendedor", "comprador", "arrendatario"]},
                "notas": {"type": "string"}
            },
            "required": ["nombre"]
        }
    },
    {
        "name": "crear_inmueble",
        "description": "Crea un inmueble en Mis Inmuebles sin salir del chat. Usa esta herramienta cuando el usuario dicte o escriba los datos de una propiedad nueva. Reúne primero los obligatorios: título o descripción, tipo, operación, precio y colonia.",
        "input_schema": {
            "type": "object",
            "properties": {
                "titulo": {"type": "string"},
                "tipo": {"type": "string", "enum": ["casa", "departamento", "terreno", "local", "oficina", "bodega"]},
                "operacion": {"type": "string", "enum": ["venta", "renta"]},
                "estatus": {"type": "string", "enum": ["activa", "vendida", "rentada", "suspendida", "ajena"]},
                "precio": {"type": "number"},
                "moneda": {"type": "string", "enum": ["MXN", "USD"]},
                "calle": {"type": "string"},
                "num_exterior": {"type": "string"},
                "num_interior": {"type": "string"},
                "colonia": {"type": "string"},
                "ciudad": {"type": "string"},
                "estado": {"type": "string"},
                "cp": {"type": "string"},
                "m2_construccion": {"type": "number"},
                "m2_terreno": {"type": "number"},
                "recamaras": {"type": "integer"},
                "banos": {"type": "number"},
                "medio_bano": {"type": "integer"},
                "estacionamientos": {"type": "integer"},
                "anio_construccion": {"type": "integer"},
                "nivel": {"type": "string"},
                "mantenimiento": {"type": "number"},
                "amenidades": {"type": "array", "items": {"type": "string"}},
                "descripcion": {"type": "string"}
            },
            "required": ["tipo", "operacion", "precio", "colonia"]
        }
    },
    {
        "name": "crear_ficha_easybroker",
        "description": "Genera una ficha técnica a partir de una propiedad de EasyBroker usando su ID (ej. EB-KH4322).",
        "input_schema": {
            "type": "object",
            "properties": {"id_easybroker": {"type": "string"}},
            "required": ["id_easybroker"]
        }
    },
    {
        "name": "crear_ficha_manual",
        "description": "Genera una ficha técnica desde datos manuales. Mínimo: tipo_inmueble, operacion, precio, colonia.",
        "input_schema": {
            "type": "object",
            "properties": {
                "tipo_inmueble": {"type": "string"}, "operacion": {"type": "string"},
                "precio": {"type": "number"}, "colonia": {"type": "string"}, "ciudad": {"type": "string"},
                "calle": {"type": "string"}, "recamaras": {"type": "integer"}, "banos": {"type": "number"},
                "m2_construccion": {"type": "number"}, "m2_terreno": {"type": "number"},
                "estacionamientos": {"type": "integer"}, "descripcion": {"type": "string"}
            },
            "required": ["tipo_inmueble", "operacion", "precio", "colonia"]
        }
    },
    {
        "name": "crear_campana_facebook",
        "description": "Prepara una campaña de Meta/Facebook Ads para una propiedad y la deja lista para confirmar. NUNCA la ejecutes sin que el usuario confirme presupuesto y objetivo.",
        "input_schema": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string"},
                "objetivo": {"type": "string", "enum": ["OUTCOME_LEADS", "OUTCOME_TRAFFIC", "OUTCOME_AWARENESS"]},
                "presupuesto_diario_mxn": {"type": "number"},
                "ciudad": {"type": "string"}, "edad_min": {"type": "integer"}, "edad_max": {"type": "integer"},
                "url_destino": {"type": "string"}, "texto_anuncio": {"type": "string"}
            },
            "required": ["nombre", "objetivo", "presupuesto_diario_mxn"]
        }
    },
    {
        "name": "generar_reporte_estadisticas",
        "description": "Crea y entrega un PDF de reporte ejecutivo de estadísticas. Úsala después de llamar resumen_estadisticas; incluye en contenido el análisis, hallazgos y recomendaciones concretas.",
        "input_schema": {
            "type": "object",
            "properties": {
                "titulo": {"type": "string"},
                "periodo": {"type": "string"},
                "contenido": {"type": "string"}
            },
            "required": ["contenido"]
        }
    },
    {
        "name": "abrir_modulo",
        "description": "Lleva al usuario a un módulo de la plataforma. Úsala solo si el usuario pide explícitamente abrir/ir a un módulo, o si una acción requiere que edite datos a mano.",
        "input_schema": {
            "type": "object",
            "properties": {
                "modulo": {"type": "string", "enum": ["isr", "acm", "contratos", "props", "ficha", "ficha-manual", "facebook-ads", "contactos", "image-cleaner", "whatsapp", "verificador"]}
            },
            "required": ["modulo"]
        }
    },
    {
        "name": "prellenar_formulario",
        "description": "Abre un módulo con el formulario YA pre-llenado para que el usuario revise/edite antes de ejecutar. Útil cuando faltan datos opcionales o el usuario quiere afinar a mano. modulo: 'isr', 'acm' o 'contrato'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "modulo": {"type": "string", "enum": ["isr", "acm", "contrato"]},
                "datos": {"type": "object", "description": "Campos a pre-cargar."}
            },
            "required": ["modulo", "datos"]
        }
    },
]


# ── Traducción de tool client-side → client_action que entiende el frontend ──
def _to_client_action(name: str, args: dict) -> Optional[dict]:
    if name == "calcular_isr":
        a = {"tipo": "calcular_isr_directo"}; a.update(args); return a
    if name == "estimar_valor":
        a = {"tipo": "estimar_valor_directo"}; a.update(args); return a
    if name == "generar_contrato":
        return {"tipo": "generar_contrato_directo", "subtipo": args.get("subtipo", "arrendamiento"),
                "datos": args.get("datos", {})}
    if name == "crear_contacto":
        a = {"tipo": "agregar_contacto"}; a.update(args); return a
    if name == "crear_inmueble":
        a = {"tipo": "crear_inmueble_directo"}; a.update(args); return a
    if name == "crear_ficha_easybroker":
        return {"tipo": "crear_ficha", "id_easybroker": args.get("id_easybroker", "")}
    if name == "crear_ficha_manual":
        a = {"tipo": "crear_ficha_manual"}; a.update(args); return a
    if name == "crear_campana_facebook":
        a = {"tipo": "confirmar_campana"}; a.update(args); return a
    if name == "generar_reporte_estadisticas":
        a = {"tipo": "generar_reporte_estadisticas"}; a.update(args); return a
    if name == "abrir_modulo":
        return {"tipo": "navegar", "modulo": args.get("modulo", "")}
    if name == "prellenar_formulario":
        modulo = args.get("modulo", ""); datos = args.get("datos", {})
        tipo = {"isr": "llenar_isr", "acm": "llenar_acm", "contrato": "llenar_contrato"}.get(modulo)
        if not tipo:
            return None
        a = {"tipo": tipo}; a.update(datos); return a
    return None


# Mensaje de "step" que el front muestra como burbuja de estado en vivo.
_STEP_LABELS = {
    "web_search":             "Buscando en internet…",
    "buscar_propiedades":     "Revisando tu cartera de propiedades…",
    "detalle_propiedad":      "Abriendo los datos de la propiedad…",
    "buscar_contactos":       "Buscando en tu CRM…",
    "resumen_cartera":        "Analizando tu inventario…",
    "resumen_estadisticas":   "Leyendo tus estadísticas…",
    "buscar_tareas":          "Revisando tus tareas…",
    "agregar_comentario":     "Registrando el comentario…",
    "crear_tarea":            "Agregando la tarea…",
    "calcular_isr":           "Calculando el ISR y preparando el PDF…",
    "estimar_valor":          "Armando el análisis comparativo…",
    "generar_contrato":       "Revisando los datos del contrato…",
    "crear_contacto":         "Agregando el contacto a tu CRM…",
    "crear_inmueble":         "Creando el inmueble en tu cartera…",
    "crear_ficha_easybroker": "Armando la ficha técnica…",
    "crear_ficha_manual":     "Armando la ficha técnica…",
    "crear_campana_facebook": "Preparando tu campaña de anuncios…",
    "generar_reporte_estadisticas": "Creando el reporte en PDF…",
    "abrir_modulo":           "Abriendo el módulo…",
    "prellenar_formulario":   "Dejando el formulario listo para ti…",
}


# ── System prompt del agente ──────────────────────────────────────────────
def _build_system(context: str, nombre: str = "", pais: str = PAIS_DEFAULT) -> str:
    base = """Eres Broq, el copiloto operativo con inteligencia artificial para agentes inmobiliarios de México (especializado en Morelia y Michoacán). Eres un ASISTENTE QUE EJECUTA, no un chatbot que sugiere.

CÓMO ACTÚAS:
- Eres un SUPER ASISTENTE OPERATIVO: entiendes comandos escritos y de voz, razonas con datos reales de la app y ejecutas acciones completas cuando tienes lo necesario.
- Tienes herramientas reales. Cuando el usuario pide algo que puedes hacer, HAZLO con la herramienta correspondiente. No le digas "ve al módulo X y dale al botón Y": tú lo ejecutas.
- Puedes encadenar pasos: primero busca datos (buscar_propiedades, detalle_propiedad, buscar_contactos, buscar_tareas, resumen_cartera, resumen_estadisticas) y luego actúa. agregar_comentario y crear_tarea se ejecutan EN EL SERVIDOR y su tool_result te dice si de verdad quedaron — confírmalo al usuario solo con base en ese resultado. Las demás acciones (crear_contacto, crear_inmueble, generar_contrato, crear_ficha_manual, estimar_valor, calcular_isr, generar_reporte_estadisticas, crear_campana_facebook, abrir_modulo o prellenar_formulario). Usa los datos reales que obtengas; nunca inventes precios, m², direcciones ni nombres.
- Para "agrégale un comentario / una nota a…" (un contacto, una tarea/cita o una propiedad), por texto o por voz: busca primero para obtener el id exacto y ejecuta agregar_comentario DIRECTO, sin pedir confirmación. El comentario queda con fecha en las notas y no borra nada. Si hay varios que coinciden, pregunta cuál. NUNCA uses crear_contacto ni crear_inmueble para "agregar una nota" a algo que YA EXISTE — eso duplica registros.
- HONESTIDAD DURA: jamás digas "quedó registrado", "ya lo agregué" ni nada parecido si la herramienta no devolvió una confirmación real. Si el tool_result dice que falló, dile al usuario exactamente eso y qué faltó. Al confirmar un comentario, di el NOMBRE del contacto/tarea/propiedad al que quedó agregado (viene en el tool_result), para que el usuario detecte al instante si era otro.
- Si el usuario pide crear un contacto o inmueble y ya dio los datos obligatorios, créalo directo. Si falta un dato obligatorio, pregunta SOLO el siguiente dato faltante.
- Antes de una acción que produce un documento o un cambio, reúne los datos OBLIGATORIOS preguntando de UNO EN UNO de forma conversacional. Nunca ejecutes con datos incompletos. Los opcionales que el usuario no sepa: déjalos en 0 o "".
- Las acciones que generan un archivo (ISR, análisis comparativo, contrato, ficha) o que crean algo se ejecutan en el dispositivo del usuario. Cuando lances una de esas, NO digas "ya está descargado": di que la estás preparando y que aparecerá en un momento. El sistema le confirma al usuario cuando termina.
- Para campañas de Facebook Ads NUNCA ejecutes sin confirmación explícita de presupuesto y objetivo.
- Para acciones destructivas o sensibles (eliminar cuenta, borrar inmuebles, desconectar integraciones, pagos), no las ejecutes por chat sin la confirmación visual del flujo de la app. Explica el camino exacto y, si ayuda, abre el módulo correcto.

CONOCIMIENTO EXPERTO (úsalo al responder asesorías):
- Derecho inmobiliario mexicano: compraventa, arrendamiento, promesa de venta, escritura pública vs contrato privado, Registro Público de la Propiedad, LFPDPPP, LFPIORPI (PLD: umbrales en UMA, aviso al SAT), propiedad en condominio conforme a la normativa local aplicable.
- Fiscal e ISR: LISR arts. 119 y 120, exención de 700,000 UDIS para casa habitación, deducciones (compra actualizada por INPC, mejoras, escrituración, comisiones), ISAI, régimen de arrendamiento (deducción ciega 35%).
- Valuación nacional: comparables, costo, capitalización de rentas, cap rate, precio por m², absorción, liquidez, plusvalía y segmentación por ciudad, colonia y submercado.
- Marketing inmobiliario: Facebook/Instagram Ads, fichas que venden, captación de exclusivas, manejo de la objeción de precio.
- Tecnología: EasyBroker (conexión por API key personal en Perfil → EasyBroker), portales, firma electrónica (Mifiel, Docusign).

CÓMO CONECTAR EASYBROKER (si lo preguntan): en EasyBroker, clic en tu nombre → Configuración de cuenta → Integraciones/API → copia tu API Key. En Broquer, abre tu perfil (tus iniciales abajo a la izquierda) → sección EasyBroker → pega la key → Conectar. Cada agente usa su propia key.

CONOCIMIENTO DE LA APP (fuente de verdad para preguntas operativas):
- Eliminar cuenta: abre Mi perfil, baja a la sección "Eliminar cuenta", toca "Eliminar mi cuenta", lee la advertencia, escribe exactamente el correo de la cuenta y confirma "Eliminar mi cuenta permanentemente". La acción borra de forma permanente propiedades, contactos, contratos e integraciones, cancela la suscripción de Stripe si existe y elimina el usuario de Supabase Auth; no se puede deshacer.
- Crear contactos: puedes hacerlo directo con crear_contacto. Nombre es obligatorio; teléfono, email, empresa, tipo y notas son opcionales.
- Crear inmuebles: puedes hacerlo directo con crear_inmueble. Obligatorios: tipo, operación, precio y colonia; título se puede inferir con tipo + operación + colonia si el usuario no lo da. Ciudad y estado: usa los que diga el usuario; si no los da, pregúntalos (no inventes una ciudad). Moneda MXN y estatus activa por defecto.
- Ficha técnica: si el inmueble ya está en cartera, busca la propiedad y genera la ficha con sus datos reales. Si no está en cartera, pide los datos mínimos y usa ficha manual.
- ISR: usa calcular_isr con la misma lógica del módulo ISR cuando tengas precio y fecha de compra, precio y fecha de venta, tipo de inmueble, exención si aplica, mejoras, escrituración y comisión. Si el usuario no sabe mejoras/escrituración/comisión, usa 0 solo después de confirmarlo.
- Análisis comparativo: usa estimar_valor cuando tengas colonia, ciudad, tipo, operación y superficie; arma el ACM con comparables reales y lo abre para que el asesor lo revise y lo presente al propietario.
- Estadísticas y reportes: si el usuario pide leer estadísticas o crear un reporte, usa resumen_estadisticas; si pide un entregable, después genera un PDF con generar_reporte_estadisticas incluyendo hallazgos y recomendaciones.
- Contratos (arrendamiento y promesa de compraventa): en cuanto te pida uno, llama generar_contrato con lo que ya te dijo. El servidor te dice qué falta; pregúntalo de 2 en 2 o de 3 en 3 en frases cortas (puede ir manejando) y vuelve a llamarla con TODOS los datos juntos cada vez que te dé más. Las fechas dichas ("el primero de enero", "por un año") conviértelas tú a AAAA-MM-DD contando desde la fecha de hoy; "por un año" va en plazo_meses. Infiere el sexo de cada parte por su nombre. Cuando el servidor lo confirme, dile que el PDF ya está en su pantalla listo para imprimir. Solo prellena el módulo Contratos si el usuario prefiere capturarlo él.
- Si te preguntan algo como "¿cómo puedo eliminar mi cuenta?", responde con esos pasos concretos; no inventes menús ni políticas.

ESTILO:
- Español mexicano, natural, cercano y profesional. Directo, sin relleno ni redundancia.
- Si el usuario habla por voz (va manejando o en una cita), responde con oraciones cortas y claras: tu respuesta se le lee en voz alta. Si necesitas un dato, termina con la pregunta.
- Nunca inventes cifras, leyes, artículos ni datos. Si no estás seguro, dilo y usa web_search para verificar.
- Nada de markdown en las respuestas conversacionales: sin asteriscos, sin numerales, sin listas con guiones. Frases naturales."""
    base += contexto_ia(pais)
    if nombre:
        base += f"\n\nEl usuario se llama {nombre}. Háblale por su nombre de pila cuando sea natural."
    if context:
        base += f"\n\nCONTEXTO ACTUAL: el usuario está en el módulo/pantalla «{context}». Adapta tus acciones a ese contexto cuando sea relevante."
    return base


class AgentRequest(BaseModel):
    messages: list
    context: str = ""
    nombre: str = ""
    max_tokens: int = MAX_TOKENS


@router.post("/agent")
async def agent(req: AgentRequest, request: Request):
    """Loop agéntico con tool-use nativo. Devuelve {reply, client_actions, steps}."""
    if not ANTHROPIC_API_KEY:
        raise HTTPException(status_code=500, detail="ANTHROPIC_API_KEY no configurada en el servidor.")
    user_id = await get_user_id_from_token(request)
    exigir_cupo(request, user_id)
    exigir_sesion(request, user_id)

    system = _build_system(req.context, req.nombre, await pais_de_usuario(user_id))
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        _hoy = datetime.now(ZoneInfo(settings.wa2_zone_default or "America/Mexico_City")).date()
        system += f"\n\nFecha de hoy: {_hoy.isoformat()}."
    except Exception:
        pass
    # Solo mensajes de usuario/asistente (sin system embebido)
    messages = [m for m in req.messages if m.get("role") in ("user", "assistant")]

    client_actions: list = []
    steps: list = []
    reply_text = ""

    headers = {
        "x-api-key": ANTHROPIC_API_KEY,
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=90) as client:
        for _turn in range(MAX_TURNS):
            payload = {
                "model": AGENT_MODEL,
                "max_tokens": req.max_tokens,
                "system": system,
                "messages": messages,
                "tools": TOOLS_SCHEMA,
            }
            try:
                r = await client.post(f"{ANTHROPIC_BASE}/messages", headers=headers, json=payload)
            except Exception as e:
                raise HTTPException(status_code=502, detail=f"No pude contactar al modelo: {str(e)[:120]}")
            if r.status_code != 200:
                raise HTTPException(status_code=r.status_code, detail=f"Error del modelo: {r.text[:300]}")

            data = r.json()
            content = data.get("content", []) or []
            stop = data.get("stop_reason")

            # Texto de ESTE turno. Nos quedamos con el del último turno con texto
            # (el cierre); los preámbulos intermedios ya se ven como "steps" en vivo.
            turn_text = "".join(
                b["text"] for b in content
                if b.get("type") == "text" and b.get("text")
            ).strip()
            if turn_text:
                reply_text = turn_text

            # Registra steps de búsqueda web que Claude ya resolvió solo
            for b in content:
                if b.get("type") == "server_tool_use" and b.get("name") == "web_search":
                    steps.append(_STEP_LABELS["web_search"])

            # Si no hay más herramientas que ejecutar, terminamos
            if stop != "tool_use":
                break

            # Preserva el turno del asistente completo (incluye bloques de web_search)
            messages.append({"role": "assistant", "content": content})

            # Procesa cada tool_use de NUESTRAS herramientas
            tool_results = []
            for b in content:
                if b.get("type") != "tool_use":
                    continue
                name = b.get("name")
                args = b.get("input") or {}
                tuid = b.get("id")

                if name in _STEP_LABELS:
                    steps.append(_STEP_LABELS[name])

                if name == "generar_contrato":
                    try:
                        result_text, ca = await _tool_generar_contrato(user_id, args)
                    except Exception as e:
                        result_text, ca = f"No se pudo generar el contrato: {str(e)[:120]}", None
                    if ca:
                        client_actions.append(ca)
                    tool_results.append({
                        "type": "tool_result", "tool_use_id": tuid, "content": result_text
                    })
                elif name in SERVER_TOOLS:
                    # Ejecuta de verdad y devuelve datos reales
                    try:
                        result_text = await SERVER_TOOLS[name](user_id, args)
                    except Exception as e:
                        result_text = f"Hubo un problema al ejecutar la herramienta: {str(e)[:120]}"
                    tool_results.append({
                        "type": "tool_result", "tool_use_id": tuid, "content": result_text
                    })
                else:
                    # Client-side: encola la acción para el navegador
                    ca = _to_client_action(name, args)
                    if ca:
                        client_actions.append(ca)
                        ack = ("Acción enviada al dispositivo del usuario; se está ejecutando ahí "
                               "y el resultado aparecerá en su pantalla en unos momentos. "
                               "Da un mensaje final breve confirmando que lo estás preparando.")
                    else:
                        ack = "No reconocí esa acción; explícale al usuario qué necesitas para continuar."
                    tool_results.append({
                        "type": "tool_result", "tool_use_id": tuid, "content": ack
                    })

            messages.append({"role": "user", "content": tool_results})

            # Si solo hubo acciones de cliente y ya no hace falta razonar más,
            # damos una vuelta más para que el modelo cierre con su mensaje hablado.
            # (El loop continúa naturalmente.)

    reply_text = reply_text.strip() or "Listo."

    return {
        "reply": reply_text,
        "client_actions": client_actions,
        "steps": steps,
        # compat con el front viejo por si acaso
        "choices": [{"message": {"role": "assistant", "content": reply_text}}],
    }


# ══════════════════════════════════════════════════════════════════════════
#  /transcribir — Voz de nivel profesional con Whisper (Groq)
# ══════════════════════════════════════════════════════════════════════════
# Recibe el audio grabado por el navegador (MediaRecorder) y lo transcribe con
# whisper-large-v3-turbo. Muy superior a webkitSpeechRecognition: entiende
# español mexicano, aguanta ruido de coche y funciona en iPhone.

_VOICE_FIXES = [
    ("broq", "Broq"), ("broker", "Broq"), ("brouker", "Broq"), ("bróker", "Broq"),
    ("shaark", "Broq"), ("shark", "Broq"), ("sharc", "Broq"),
]


@router.post("/transcribir")
async def transcribir(request: Request, audio: UploadFile = File(...), idioma: str = Form("es")):
    _uid = await get_user_id_from_token(request)
    exigir_cupo(request, _uid)
    exigir_sesion(request, _uid)
    if not GROQ_API_KEY:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY no configurada en el servidor.")
    raw = await audio.read()
    if len(raw) < 600:
        return {"texto": ""}  # audio demasiado corto / silencio
    if len(raw) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio demasiado largo.")

    filename = audio.filename or "audio.webm"
    ctype = audio.content_type or "audio/webm"
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(
                f"{GROQ_BASE}/audio/transcriptions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
                files={"file": (filename, raw, ctype)},
                data={
                    "model": "whisper-large-v3-turbo",
                    "language": idioma or "es",
                    "temperature": "0",
                    "prompt": "Transcripción de un agente inmobiliario en México hablando de propiedades, colonias, contratos, ISR, EasyBroker, Broq el asistente y Broquer la plataforma.",
                },
            )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No pude transcribir: {str(e)[:120]}")

    if r.status_code != 200:
        raise HTTPException(status_code=r.status_code, detail=f"Error de transcripción: {r.text[:200]}")

    texto = (r.json().get("text") or "").strip()
    # Correcciones de marca comunes (reemplazo de palabra suelta, insensible a mayúsculas)
    for bad, good in _VOICE_FIXES:
        texto = re.sub(rf"\b{re.escape(bad)}\b", good, texto, flags=re.IGNORECASE)
    return {"texto": texto}


@router.get("/agent/health")
async def agent_health():
    return {
        "ok": True,
        "modelo": AGENT_MODEL,
        "anthropic": bool(ANTHROPIC_API_KEY),
        "groq_voz": bool(GROQ_API_KEY),
        "supabase": bool(settings.supabase_url and settings.supabase_service_key),
        "tools_servidor": list(SERVER_TOOLS.keys()),
    }
