"""Recepción busca EN VIVO en la cuenta de EasyBroker del asesor.

Si la organización tiene conectada su llave de EasyBroker, la IA tiene una
herramienta más: `buscar_en_easybroker`. Sirve para lo que todavía no está en
Broquer (propiedades nuevas publicadas después de la última importación o de
otros asesores de la inmobiliaria). Solo lee propiedades PUBLICADAS y solo
datos públicos: nunca código de llave, clave interna, datos del asesor ni
notas. Si la propiedad ya está en Broquer, se da su id de Broquer para mandar
la ficha de siempre; si no, la IA comparte su liga pública de EasyBroker.
"""
from __future__ import annotations

import json

from routers.whatsapp_herramientas import (
    DEFINICIONES, REGLAS_HERRAMIENTAS, _contiene, _corto, _num, detalle, ejecutor, por_ids,
)

PAGINAS = 4          # 4 × 50 = las 200 publicadas más recientes
TIPOS_OP = {"venta": ("sale",), "renta": ("rental", "temporary_rental")}

DEFINICION_EB = {
    "name": "buscar_en_easybroker",
    "description": ("Busca EN VIVO entre las propiedades PUBLICADAS en EasyBroker de la inmobiliaria (incluye "
                    "las que todavía no están en Broquer y las de otros asesores del equipo). Úsala cuando "
                    "buscar_inmuebles no encuentre lo que piden, o si preguntan por algo recién publicado. Para "
                    "ver una completa usa ver_inmueble con su id (empieza con EB-)."),
    "input_schema": {"type": "object", "properties": {
        "operacion": {"type": "string", "enum": ["venta", "renta"]},
        "tipo": {"type": "string", "description": "casa, departamento, terreno, local, oficina, bodega…"},
        "zona": {"type": "string", "description": "colonia, fraccionamiento, desarrollo o ciudad"},
        "precio_min": {"type": "number"}, "precio_max": {"type": "number"},
        "recamaras_min": {"type": "integer"}, "banos_min": {"type": "number"},
        "m2_construccion_min": {"type": "number"}, "m2_terreno_min": {"type": "number"},
    }}}

REGLAS_EB = (
    "También tienes buscar_en_easybroker (en vivo). Si un resultado trae 'id_broquer', mándalo con "
    "enviar_inmuebles usando ese id. Si no lo trae, NO lo pongas en enviar_inmuebles: comparte su "
    "'liga' en tu respuesta.\n"
)


def _operacion(p: dict, operacion: str | None) -> dict | None:
    ops = [o for o in (p.get("operations") or []) if isinstance(o, dict)]
    if operacion:
        ops = [o for o in ops if o.get("type") in TIPOS_OP.get(operacion, ())]
    return ops[0] if ops else None


def _precio(p: dict, op: dict | None) -> str:
    if p.get("show_prices") is False:
        return "precio no público (el asesor lo da directamente)"
    if not op or not op.get("amount"):
        return "sin precio registrado"
    renta = op.get("type") in TIPOS_OP["renta"]
    return (f"${float(op['amount']):,.0f} {str(op.get('currency') or 'MXN').upper()}"
            + (" al mes" if renta else ""))


def _zona(p: dict) -> str:
    loc = p.get("location")
    if isinstance(loc, dict):   # en el detalle: nunca la calle, solo la zona
        return str(loc.get("name") or ", ".join(str(loc[k]) for k in ("city_area", "city", "region") if loc.get(k)))
    return str(loc or "")


def resumen_eb(p: dict, operacion: str | None = None) -> dict:
    op = _operacion(p, operacion)
    return {k: v for k, v in {
        "id": p.get("public_id"), "titulo": p.get("title"), "tipo": p.get("property_type"),
        "operacion": {"sale": "venta"}.get((op or {}).get("type"), "renta" if op else None),
        "precio": _precio(p, op), "zona": _zona(p), "recamaras": p.get("bedrooms"),
        "banos": p.get("bathrooms"), "m2_construccion": p.get("construction_size"),
        "m2_terreno": p.get("lot_size"), "estacionamientos": p.get("parking_spaces"),
    }.items() if v not in (None, "", [])}


def detalle_eb(p: dict) -> dict:
    d = resumen_eb(p)
    feats = [f.get("name") if isinstance(f, dict) else f for f in (p.get("features") or [])]
    extra = {"descripcion": _corto(p.get("description"), 2500) or None,
             "amenidades": [f for f in feats if f][:25] or None, "medio_bano": p.get("half_bathrooms"),
             "antiguedad": p.get("age"), "piso": p.get("floor"),
             "mantenimiento": f"${float(p['expenses']):,.0f} al mes" if _num(p.get("expenses")) else None,
             "fotos": len(p.get("property_images") or []) or None, "liga": p.get("public_url")}
    d.update({k: v for k, v in extra.items() if v not in (None, "", [])})
    return d


def _pasa(p: dict, a: dict) -> bool:
    op = _operacion(p, a.get("operacion"))
    if a.get("operacion") and not op:
        return False
    if a.get("tipo") and not _contiene(p, ("property_type", "title"), a["tipo"]):
        return False
    if a.get("zona") and not _contiene({"z": _zona(p), "t": p.get("title")}, ("z", "t"), a["zona"]):
        return False
    monto = _num((op or {}).get("amount"))
    for k, campo, minimo in (("precio_min", None, True), ("precio_max", None, False),
                             ("recamaras_min", "bedrooms", True), ("banos_min", "bathrooms", True),
                             ("m2_construccion_min", "construction_size", True),
                             ("m2_terreno_min", "lot_size", True)):
        limite = _num(a.get(k))
        if limite is None:
            continue
        valor = monto if campo is None else _num(p.get(campo))
        if valor is None or (valor < limite if minimo else valor > limite):
            return False
    return True


async def buscar_eb(user_id: str, a: dict, *, eb_get, sb_get) -> list[dict]:
    encontrados = []
    for pagina in range(1, PAGINAS + 1):
        data = await eb_get("/properties", [("limit", 50), ("page", pagina), ("search[statuses][]", "published")])
        if not data:
            break
        encontrados += [p for p in data.get("content") or [] if _pasa(p, a)]
        if len(encontrados) >= 8 or not (data.get("pagination") or {}).get("next_page"):
            break
    res = [resumen_eb(p, a.get("operacion")) for p in encontrados[:8]]
    ids = [r["id"] for r in res if r.get("id")]
    if ids:
        filas = await sb_get("propiedades", {"user_id": f"eq.{user_id}", "eb_public_id": f"in.({','.join(ids)})",
                                             "select": "id,eb_public_id,archivada"})
        mapa = {f["eb_public_id"]: f["id"] for f in filas if not f.get("archivada")}
        for r in res:
            if r.get("id") in mapa:
                r["id_broquer"] = mapa[r["id"]]
    return res


def _id_eb(v) -> str | None:
    v = str(v or "").strip()
    return v if v.upper().startswith("EB-") and all(ch.isalnum() or ch == "-" for ch in v) else None


def ejecutor_con_eb(user_id: str, entren: dict, *, sb_get, log, eb_get):
    base = ejecutor(user_id, entren, sb_get=sb_get, log=log)

    async def correr(nombre: str, args: dict) -> str:
        args = args or {}
        try:
            if nombre == "buscar_en_easybroker":
                res = await buscar_eb(user_id, args, eb_get=eb_get, sb_get=sb_get)
                return json.dumps({"resultados": res} if res else
                                  {"resultados": [], "nota": "Nada publicado en EasyBroker con esos filtros."},
                                  ensure_ascii=False)
            pid = _id_eb(args.get("id")) if nombre == "ver_inmueble" else None
            if pid:
                propia = await sb_get("propiedades", {"user_id": f"eq.{user_id}", "eb_public_id": f"eq.{pid}",
                                                      "select": "id", "limit": "1"})
                if propia:
                    filas = await por_ids(user_id, [propia[0]["id"]], sb_get=sb_get)
                    if filas:
                        return json.dumps(dict(detalle(filas[0]), id_broquer=filas[0]["id"]),
                                          ensure_ascii=False, default=str)
                p = await eb_get(f"/properties/{pid}", None)
                if not p or (p.get("status") and p.get("status") != "published"):
                    return json.dumps({"error": "No existe o ya no está publicada."})
                return json.dumps(detalle_eb(p), ensure_ascii=False, default=str)
        except Exception as e:
            log.warning("Herramienta EasyBroker %s falló: %s", nombre, e)
            return json.dumps({"error": "No se pudo consultar EasyBroker en este momento."})
        return await base(nombre, args)

    correr.definiciones = DEFINICIONES + [DEFINICION_EB]
    correr.reglas = REGLAS_HERRAMIENTAS + REGLAS_EB
    return correr


async def herramientas_de(user_id: str | None, entren: dict, *, sb_get, log):
    """Las herramientas de Recepción; con EasyBroker si la organización lo tiene conectado."""
    if not user_id:
        return None
    try:
        from routers.easybroker_config import get_eb_key_for_user
        llave = await get_eb_key_for_user(user_id)
    except Exception:
        llave = None
    if not llave:
        return ejecutor(user_id, entren, sb_get=sb_get, log=log)

    async def eb_get(ruta: str, params):
        import httpx
        from core.easybroker import EB_BASE, eb_headers
        async with httpx.AsyncClient(timeout=12) as client:
            r = await client.get(f"{EB_BASE}{ruta}", headers=eb_headers(llave), params=params)
        return r.json() if r.status_code == 200 else None

    return ejecutor_con_eb(user_id, entren, sb_get=sb_get, log=log, eb_get=eb_get)
