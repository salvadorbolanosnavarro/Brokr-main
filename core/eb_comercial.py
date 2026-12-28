"""Comisión, colaboración, dirección, fecha de alta y detalles de EasyBroker.

Nombres confirmados contra respuestas reales de GET /v1/properties/{id}; todos
llegan con la API key, sin pasar por el conector:
  operations[].commission   {"type": "percentage", "value": "3.0"}
                            {"type": "months", "value": 1}
                            {"type": "amount", "value": 50000, "currency": "MXN"}
                            {"type": "unspecified"}
  share_commission          true / false
  shared_commission_percentage   número o null
  exclusive                 true / null (null = no indicado)
  location.street / exterior_number / interior_number / postal_code
  created_at                fecha original de alta
  collaboration_notes       texto libre
  maintenance_amount / maintenance_currency   número / "MXN"
  expenses                  texto libre: "4230.93", "7%", "Por definir"
  rental_maintenance_included    true / false / null
  floors                    pisos de la construcción
  uncovered_space           m² no cubiertos
  conservation_state        new / excellent / good / null
  age                       año, "new_construction" o "under_construction"

Regla al reimportar y al rellenar: lo que ya tiene valor en Cecil manda.
"""
from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from core.catalogo_inmuebles import COLUMNAS_COMERCIALES, COLUMNAS_PARIDAD, normaliza

COMISION = {
    "venta": ("comision_venta_pct", "comision_venta_monto", "comision_venta_moneda"),
    "renta": ("comision_renta_meses", "comision_renta_monto", "comision_renta_moneda"),
}
_DIRECCION = ("calle", "num_exterior", "num_interior", "colonia", "ciudad", "estado", "cp")
_DETALLES = ("condiciones_compartir", "mantenimiento", "mantenimiento_incluido", "pisos_edificio",
             "m2_superficie_no_cubierta", "condicion")
# Lo que nunca se pisa al reimportar y lo único que toca el relleno.
COLUMNAS_PROTEGIDAS = (*COMISION["venta"], *COMISION["renta"], "comision_compartida",
                       "comision_compartida_pct", "exclusiva", *_DIRECCION, "fecha_alta", *_DETALLES)
_COORDENADAS = ("lat", "lng")


def _numero(v: Any) -> Optional[float]:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if 0 <= n < float("inf") else None


def _vacio(col: str, v: Any) -> bool:
    if v is None or (isinstance(v, str) and not v.strip()):
        return True
    return col in ("exclusiva", "mantenimiento_incluido") and v == "no_indicado"


def comisiones_eb(operaciones) -> dict:
    """Comisión de venta y de renta → columnas. Cada operación usa una sola
    forma: porcentaje (venta), meses (renta) o monto fijo (cualquiera)."""
    out: dict = {c: None for cols in COMISION.values() for c in cols}
    for op in operaciones or []:
        if not isinstance(op, dict):
            continue
        clase = {"sale": "venta", "rental": "renta"}.get(op.get("type"))
        com = op.get("commission")
        if not clase or not isinstance(com, dict):
            continue
        valor = _numero(com.get("value"))
        if valor is None:
            continue
        normal, monto, moneda = COMISION[clase]
        if com.get("type") == "amount":
            out[monto] = valor
            out[moneda] = str(com.get("currency") or op.get("currency") or "MXN").upper()[:3]
        elif com.get("type") == {"venta": "percentage", "renta": "months"}[clase]:
            out[normal] = valor
    return out


def comision_sin_columna(prop_full: dict) -> bool:
    """EasyBroker también permite cobrar una renta en porcentaje. No dice de
    qué base, así que no se convierte a meses: se avisa para capturarla."""
    return any(isinstance(op, dict) and op.get("type") == "rental" and isinstance(op.get("commission"), dict)
               and op["commission"].get("type") == "percentage" and _numero(op["commission"].get("value")) is not None
               for op in prop_full.get("operations") or [])


def colaboracion_eb(prop_full: dict) -> dict:
    """Si EasyBroker no lo indica queda «No indicado» (None / no_indicado)."""
    comparte = prop_full.get("share_commission")
    comparte = comparte if isinstance(comparte, bool) else None
    # EasyBroker manda false por omisión. Sin ninguna comisión capturada nadie lo indicó.
    capturada = any(isinstance(op, dict) and isinstance(op.get("commission"), dict)
                    and op["commission"].get("type") not in (None, "unspecified")
                    for op in prop_full.get("operations") or [])
    if comparte is False and not capturada:
        comparte = None
    exclusiva = prop_full.get("exclusive")
    return {
        "comision_compartida": comparte,
        "comision_compartida_pct": _numero(prop_full.get("shared_commission_percentage")) if comparte else None,
        "exclusiva": {True: "si", False: "no"}[exclusiva] if isinstance(exclusiva, bool) else "no_indicado",
    }


_CONSERVACION = {"new": "nuevo", "excellent": "excelente", "good": "bueno", "regular": "regular", "fair": "regular"}
_EDAD = {"under_construction": "en_construccion", "new_construction": "nuevo"}


def detalles_eb(prop_full: dict) -> dict:
    """Mantenimiento, pisos, condición, superficie no cubierta y notas de
    colaboración. Lo que EasyBroker no indica se queda vacío."""
    # Cecil guarda el mantenimiento en pesos; otra moneda no se convierte.
    pesos = str(prop_full.get("maintenance_currency") or "MXN").upper() == "MXN"
    mantenimiento = _numero(prop_full.get("maintenance_amount")) if pesos else None
    incluido = prop_full.get("rental_maintenance_included")
    pisos = _numero(prop_full.get("floors"))
    edad = prop_full.get("age")
    notas = prop_full.get("collaboration_notes")
    return {
        "condiciones_compartir": (notas.strip()[:1000] or None) if isinstance(notas, str) else None,
        "mantenimiento": mantenimiento or _numero(prop_full.get("expenses")) or None,
        "mantenimiento_incluido": {True: "si", False: "no"}[incluido] if isinstance(incluido, bool) else "no_indicado",
        "pisos_edificio": int(pisos) if pisos else None,
        "m2_superficie_no_cubierta": _numero(prop_full.get("uncovered_space")) or None,
        # En obra manda sobre el estado de conservación; "a estrenar" sólo si no hay otro dato.
        "condicion": ("en_construccion" if edad == "under_construction"
                      else _CONSERVACION.get(prop_full.get("conservation_state")) or _EDAD.get(edad)),
    }


# «módulo 70», «lote 4», «calle 5»: el número es parte del nombre, no el exterior.
_NO_ES_NUMERO = re.compile(
    r"(?:^|[\s,.\-])(?:m[oó]dulo|mod|lote|lt|manzana|mza?|km|kil[oó]metro|edificio|edif|torre|etapa|secci[oó]n|coto|interior|int|"
    r"condominio|calle|avenida|av|privada|priv|cerrada|circuito|andador)\.?$", re.IGNORECASE)


def direccion_eb(prop_full: dict, separar) -> tuple:
    """(calle, número exterior, número interior). Si EasyBroker manda los
    números, la calle se conserva completa; si no, se separan del texto."""
    loc = prop_full.get("location") if isinstance(prop_full.get("location"), dict) else {}
    calle = str(prop_full.get("street") or loc.get("street") or "").strip() or None

    def num(k):
        v = loc.get(k) if loc.get(k) not in (None, "") else prop_full.get(k)
        v = str(v).strip() if v is not None else ""
        return v if any(c.isalnum() for c in v) else None  # "." o "-" es "sin número"

    ext, inte = num("exterior_number"), num("interior_number")
    if ext or inte or not calle:
        return calle, ext, inte
    base, ext, inte = separar(calle)
    if ext and _NO_ES_NUMERO.search(base or ""):
        return (f"{base} {ext}" if inte else calle), None, inte
    return base or calle, ext, inte


def respetar_cecil(inm: dict, prev: dict) -> None:
    """Deja en ``inm`` lo que ya tenía valor en Cecil (``prev``) y usa lo de
    EasyBroker sólo donde estaba vacío. La comisión de cada operación va en
    bloque: un 5% capturado en Cecil no convive con un monto de EasyBroker."""
    if not prev:
        return
    for cols in COMISION.values():
        if any(not _vacio(c, prev.get(c)) for c in cols[:2]):
            inm.update({c: prev.get(c) for c in cols})

    if prev.get("comision_compartida") is not None:
        mismo = prev["comision_compartida"] is True and inm.get("comision_compartida") is True
        inm["comision_compartida"] = prev["comision_compartida"]
        if not mismo:
            inm["comision_compartida_pct"] = None
    for c in ("comision_compartida_pct", "exclusiva", "fecha_alta", *_DETALLES):
        if not _vacio(c, prev.get(c)):
            inm[c] = prev[c]

    # Un número o un C.P. de EasyBroker sólo completa la MISMA calle o
    # colonia; si en Cecil la cambiaron, mezclarlos daría otra dirección.
    def completar(ancla, dependientes):
        cambio = not _vacio(ancla, prev.get(ancla)) and normaliza(prev[ancla]) != normaliza(inm.get(ancla))
        for c in (ancla, *dependientes):
            if not _vacio(c, prev.get(c)):
                inm[c] = prev[c]
            elif cambio:
                inm[c] = None
    completar("calle", ("num_exterior", "num_interior"))
    completar("colonia", ("cp",))
    for c in ("ciudad", "estado"):
        if not _vacio(c, prev.get(c)):
            inm[c] = prev[c]
    if all(prev.get(c) is not None for c in _COORDENADAS):
        inm.update({c: prev[c] for c in _COORDENADAS})


def cambios_relleno(mapeado: dict, fila: dict) -> dict:
    """Sólo las columnas vacías en Cecil que EasyBroker sí trae."""
    nuevo = dict(mapeado)
    respetar_cecil(nuevo, fila)
    return {c: nuevo.get(c) for c in COLUMNAS_PROTEGIDAS
            if _vacio(c, fila.get(c)) and not _vacio(c, nuevo.get(c))}


def quitar_comerciales(fila: dict) -> dict:
    return {k: v for k, v in fila.items() if k not in COLUMNAS_COMERCIALES}


async def leer_previos(get_rows, params: dict, columnas, **kw) -> tuple[list[dict], bool]:
    """Lee lo que ya hay en Cecil con las columnas protegidas. Regresa también
    si la base ya tiene las columnas nuevas (migracion-easybroker-comisiones.sql).
    Si ni así se puede leer, truena: importar a ciegas pisaría datos."""
    todas = list(dict.fromkeys([*columnas, *COLUMNAS_PROTEGIDAS, *_COORDENADAS]))
    try:
        return await get_rows("propiedades", {**params, "select": ",".join(todas)}, **kw), True
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 400:
            raise
    viejas = [c for c in todas if c not in COLUMNAS_COMERCIALES and c not in COLUMNAS_PARIDAD]
    return await get_rows("propiedades", {**params, "select": ",".join(viejas)}, **kw), False
