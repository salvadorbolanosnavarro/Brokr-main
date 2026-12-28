"""Herramientas de Recepción: lo que la IA puede CONSULTAR antes de contestar.

Antes la IA contestaba a ciegas: pedía "mándale propiedades con estos filtros"
y nunca veía qué se encontró, así que no podía contestar "¿tiene alberca?" ni
proponer horarios libres. Ahora, antes de responder, puede:

- buscar_inmuebles: buscar en el catálogo del asesor con cualquier dato y VER
  los resultados.
- ver_inmueble: abrir uno completo (descripción, amenidades, metros, etc.).
- ver_agenda: ver qué horarios tiene ocupados el asesor.

Solo lectura y solo del propio asesor. Nunca se exponen datos internos
(comisiones, notas privadas, código de llave, clave interna) ni el precio o la
dirección exacta cuando el asesor los marcó como no públicos. Lo que se le
manda al cliente (fichas, citas) sigue saliendo por las acciones de siempre.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

VISIBLE = "(estatus.is.null,estatus.not.in.(vendida,rentada,suspendida,no_activa,ajena))"
SEL_LISTA = ("id,titulo,tipo,operacion,precio,precio_renta,moneda,mostrar_precio,colonia,ciudad,recamaras,banos,"
             "medio_bano,m2_construccion,m2_terreno,estacionamientos,amenidades,caracteristicas,descripcion,archivada")
SEL_DETALLE = (SEL_LISTA + ",estatus,calle,num_exterior,mostrar_ubicacion_exacta,estado,niveles,nivel,antiguedad,"
               "anio_construccion,condicion,mantenimiento,mantenimiento_incluido,otras_caracteristicas,"
               "subtipo,fotos,videos,tours,eb_public_id")
MAX_RONDAS = 4

DEFINICIONES = [
    {"name": "buscar_inmuebles",
     "description": ("Busca en el inventario REAL del asesor y te devuelve lo que encontró (id, precio, zona, "
                     "recámaras, metros, amenidades). Úsala antes de recomendar, comparar o mandar propiedades, y "
                     "cada vez que el prospecto pregunte si hay algo con ciertas características. Deja vacío lo "
                     "que no sepas. Si no hay resultados, prueba quitando filtros antes de decir que no hay."),
     "input_schema": {"type": "object", "properties": {
         "operacion": {"type": "string", "enum": ["venta", "renta"]},
         "tipo": {"type": "string", "description": "casa, departamento, terreno, local, oficina, bodega…"},
         "zona": {"type": "string", "description": "colonia, fraccionamiento, desarrollo o ciudad que mencionó"},
         "precio_min": {"type": "number"}, "precio_max": {"type": "number"},
         "recamaras_min": {"type": "integer"}, "banos_min": {"type": "number"},
         "m2_construccion_min": {"type": "number"}, "m2_terreno_min": {"type": "number"},
         "caracteristica": {"type": "string",
                            "description": "una palabra clave: alberca, jardín, roof, amueblado, crédito, mascotas…"},
     }}},
    {"name": "ver_inmueble",
     "description": ("Abre un inmueble completo por su id (de buscar_inmuebles o de los que ya se le mandaron): "
                     "descripción, amenidades, metros, mantenimiento, antigüedad, niveles, etc. Úsala para "
                     "contestar preguntas concretas sobre una propiedad en vez de decir que lo confirmas."),
     "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "ver_agenda",
     "description": ("Muestra los horarios OCUPADOS del asesor en los próximos días y su horario de atención. "
                     "Úsala antes de proponer o confirmar una visita, para ofrecer solo horarios libres."),
     "input_schema": {"type": "object", "properties": {
         "desde": {"type": "string", "description": "YYYY-MM-DD; si no se da, hoy"},
         "dias": {"type": "integer", "description": "cuántos días revisar (1 a 14)"}}}},
]

REGLAS_HERRAMIENTAS = (
    "HERRAMIENTAS: tienes buscar_inmuebles, ver_inmueble y ver_agenda. Consulta ANTES de contestar cuando haga "
    "falta, en vez de decir que lo confirmas con el asesor. Nunca inventes datos de un inmueble: si no viene en lo "
    "que consultaste, entonces sí dilo. Para mandarle al prospecto fichas de inmuebles que ya viste, usa la acción "
    "enviar_inmuebles con 'ids' (máximo 3), en vez de filtros. Para agendar, propone solo horarios libres según "
    "ver_agenda y dentro del horario de atención.\n"
)


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except Exception:
        return None


def _precio_publico(p: dict) -> str:
    if p.get("mostrar_precio") is False:
        return "precio no público (el asesor lo da directamente)"
    precio = p.get("precio") if p.get("operacion") != "renta" else (p.get("precio_renta") or p.get("precio"))
    if not precio:
        return "sin precio registrado"
    return f"${float(precio):,.0f} {p.get('moneda') or 'MXN'}" + (" al mes" if p.get("operacion") == "renta" else "")


def _corto(t, n):
    t = " ".join(str(t or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def resumen_lista(p: dict) -> dict:
    lista = [x for x in (p.get("amenidades") or []) + (p.get("caracteristicas") or []) if x]
    return {k: v for k, v in {
        "id": p.get("id"), "titulo": p.get("titulo"), "tipo": p.get("tipo"), "operacion": p.get("operacion"),
        "precio": _precio_publico(p), "zona": ", ".join(x for x in [p.get("colonia"), p.get("ciudad")] if x),
        "recamaras": p.get("recamaras"), "banos": p.get("banos"), "medio_bano": p.get("medio_bano"),
        "m2_construccion": p.get("m2_construccion"), "m2_terreno": p.get("m2_terreno"),
        "estacionamientos": p.get("estacionamientos"), "amenidades": lista[:12] or None,
        "descripcion": _corto(p.get("descripcion"), 240) or None,
    }.items() if v not in (None, "", [])}


def detalle(p: dict) -> dict:
    d = resumen_lista(p)
    d["descripcion"] = _corto(p.get("descripcion"), 2500) or None
    if p.get("mostrar_ubicacion_exacta"):
        d["direccion"] = " ".join(x for x in [p.get("calle"), p.get("num_exterior")] if x) or None
    for k in ("estado", "subtipo", "niveles", "nivel", "antiguedad", "anio_construccion", "condicion",
              "mantenimiento_incluido", "otras_caracteristicas"):
        if p.get(k) not in (None, "", []):
            d[k] = p[k]
    if p.get("mantenimiento"):
        d["mantenimiento"] = f"${float(p['mantenimiento']):,.0f} al mes"
    d["fotos"] = len(p.get("fotos") or [])
    if p.get("videos") or p.get("tours"):
        d["tiene_video_o_tour"] = True
    return {k: v for k, v in d.items() if v not in (None, "", [])}


def _sin_acentos(t) -> str:
    import unicodedata
    t = unicodedata.normalize("NFD", str(t or "").lower())
    return "".join(ch for ch in t if unicodedata.category(ch) != "Mn")


def _contiene(p: dict, campos: tuple, buscado: str) -> bool:
    aguja = _sin_acentos(buscado).strip()
    if not aguja:
        return True
    pajar = []
    for c in campos:
        v = p.get(c)
        pajar.extend(v if isinstance(v, list) else [v])
    texto = _sin_acentos(" ".join(str(x) for x in pajar if x))
    return all(pal in texto for pal in aguja.split())


async def buscar(user_id: str, a: dict, *, sb_get) -> list[dict]:
    """Filtros simples en la base; zona y características se revisan aquí
    (sin acentos ni mayúsculas, y también dentro de amenidades)."""
    p = {"user_id": f"eq.{user_id}", "select": SEL_LISTA + ",otras_caracteristicas,updated_at", "or": VISIBLE,
         "order": "updated_at.desc", "limit": "300"}
    if a.get("operacion") in ("venta", "renta"):
        p["operacion"] = f"eq.{a['operacion']}"
    tipo = "".join(ch for ch in str(a.get("tipo") or "") if ch.isalnum() or ch == " ").strip()
    if tipo:
        p["tipo"] = f"ilike.*{tipo}*"
    y = []
    rangos = [("precio", "gte", "precio_min"), ("precio", "lte", "precio_max"), ("recamaras", "gte", "recamaras_min"),
              ("banos", "gte", "banos_min"), ("m2_construccion", "gte", "m2_construccion_min"),
              ("m2_terreno", "gte", "m2_terreno_min")]
    for col, op, k in rangos:
        v = _num(a.get(k))
        if v is not None:
            y.append(f"{col}.{op}.{int(v) if v == int(v) else v}")
    if y:
        p["and"] = "(" + ",".join(y) + ")"
    filas = [f for f in await sb_get("propiedades", p) if not f.get("archivada")]
    if a.get("zona"):
        filas = [f for f in filas if _contiene(f, ("colonia", "ciudad", "titulo", "descripcion"), a["zona"])]
    if a.get("caracteristica"):
        filas = [f for f in filas if _contiene(f, ("amenidades", "caracteristicas", "otras_caracteristicas",
                                                   "titulo", "descripcion"), a["caracteristica"])]
    return [resumen_lista(f) for f in filas[:8]]


async def por_ids(user_id: str, ids: list, *, sb_get, select: str = SEL_DETALLE) -> list[dict]:
    limpios = [str(i) for i in ids if i and all(ch.isalnum() or ch == "-" for ch in str(i))][:3]
    if not limpios:
        return []
    filas = await sb_get("propiedades", {"user_id": f"eq.{user_id}", "id": f"in.({','.join(limpios)})",
                                         "or": VISIBLE, "select": select, "limit": "3"})
    orden = {i: n for n, i in enumerate(limpios)}
    return sorted((f for f in filas if not f.get("archivada")), key=lambda f: orden.get(f.get("id"), 99))


async def agenda(user_id: str, a: dict, entren: dict, *, sb_get, ahora: datetime | None = None) -> dict:
    from zoneinfo import ZoneInfo
    zona = ZoneInfo(entren.get("zona_horaria") or "America/Mexico_City")
    ahora = ahora or datetime.now(timezone.utc)
    try:
        desde = datetime.strptime(str(a.get("desde")), "%Y-%m-%d").replace(tzinfo=zona)
    except Exception:
        desde = ahora.astimezone(zona).replace(hour=0, minute=0, second=0, microsecond=0)
    dias = max(1, min(int(_num(a.get("dias")) or 7), 14))
    hasta = desde + timedelta(days=dias)
    filas = await sb_get("tareas", {"user_id": f"eq.{user_id}", "completada": "not.is.true",
                                    "and": f"(fecha_entrega.gte.{desde.astimezone(timezone.utc).isoformat()},"
                                           f"fecha_entrega.lt.{hasta.astimezone(timezone.utc).isoformat()})",
                                    "select": "fecha_entrega", "order": "fecha_entrega.asc", "limit": "200"})
    ocupados = []
    for f in filas:
        try:
            t = datetime.fromisoformat(str(f["fecha_entrega"]).replace("Z", "+00:00")).astimezone(zona)
        except Exception:
            continue
        ocupados.append(t.strftime("%Y-%m-%d %H:%M"))
    horario = (f"{entren.get('hora_inicio', '08:00')} a {entren.get('hora_fin', '21:00')}"
               if entren.get("horario_activo") else "no definido (usa horas razonables, 9:00 a 19:00)")
    return {"zona_horaria": str(zona), "hoy": ahora.astimezone(zona).strftime("%Y-%m-%d %H:%M"),
            "horario_de_atencion": horario, "ocupados_cada_uno_aprox_1_hora": ocupados,
            "nota": "Lo que no aparece como ocupado está libre."}


def ejecutor(user_id: str | None, entren: dict, *, sb_get, log):
    """Función que corre una herramienta y devuelve texto para el modelo."""
    async def correr(nombre: str, args: dict) -> str:
        if not user_id:
            return json.dumps({"error": "Herramienta no disponible en esta conversación."})
        try:
            if nombre == "buscar_inmuebles":
                res = await buscar(user_id, args or {}, sb_get=sb_get)
                return json.dumps({"resultados": res, "total": len(res)} if res else
                                  {"resultados": [], "nota": "Sin resultados con esos filtros."}, ensure_ascii=False)
            if nombre == "ver_inmueble":
                filas = await por_ids(user_id, [(args or {}).get("id")], sb_get=sb_get)
                return json.dumps(detalle(filas[0]) if filas else {"error": "No existe o ya no está disponible."},
                                  ensure_ascii=False, default=str)
            if nombre == "ver_agenda":
                return json.dumps(await agenda(user_id, args or {}, entren, sb_get=sb_get), ensure_ascii=False)
        except Exception as e:
            log.warning("Herramienta %s falló: %s", nombre, e)
            return json.dumps({"error": "No se pudo consultar en este momento."})
        return json.dumps({"error": f"No existe la herramienta {nombre}."})
    return correr
