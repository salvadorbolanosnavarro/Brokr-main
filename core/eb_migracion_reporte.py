"""Reporte final de la migración: conteos EasyBroker vs Cecil por entidad.

Tiene que cuadrar 1 a 1. Para cada renglón hay hasta tres números:
  easybroker   lo que EasyBroker dice que hay (API pública, o el total que el
               conector reportó al cargar el paquete: eb_paquete_manifiesto)
  paquete      cuántos registros se cargaron al paquete (sólo entidades del
               conector): si no cuadra con easybroker, la extracción quedó
               incompleta
  cecil        cuántos hay en Cecil con ese eb_id

Exclusiones explicadas (no son pérdidas, se listan aparte): intereses en
inmuebles del MLS (no son de la agencia y no existen en Cecil).
"""
from __future__ import annotations

from typing import Optional

ESTATUS_PROPIEDAD = ("published", "not_published", "reserved", "sold", "rented", "suspended")
# Los de la cuenta (search_contacts del conector); los que aparezcan de más en
# Cecil o en el manifiesto se agregan solos.
ESTATUS_CONTACTO = ("Nuevo", "Contactado", "Activo", "Futuro", "Cerrado", "Descartado", "Basura",
                    "Sin estatus", "Propietario", "Agente", "Valuador", "Juridico", "Otros")


def renglon(entidad: str, clave: str, easybroker: Optional[int], cecil: Optional[int],
            paquete: Optional[int] = None, excluidos: int = 0) -> dict:
    esperado = None if easybroker is None else easybroker - excluidos
    cuadra = esperado is not None and cecil is not None and cecil == esperado and (
        paquete is None or paquete == easybroker)
    return {"entidad": entidad, "clave": clave, "easybroker": easybroker, "paquete": paquete,
            "excluidos": excluidos, "cecil": cecil, "cuadra": cuadra,
            "diferencia": None if esperado is None or cecil is None else cecil - esperado}


def armar_reporte(eb: dict, cecil: dict, paquete: dict, excluidos: Optional[dict] = None) -> dict:
    """Puro: arma los renglones a partir de los conteos ya leídos.

    eb / cecil / paquete: {(entidad, clave): número}. Una entidad del conector
    sin manifiesto (easybroker None) NO cuadra: no hay contra qué comparar."""
    excluidos = excluidos or {}
    llaves = list(dict.fromkeys([*eb.keys(), *cecil.keys(), *paquete.keys()]))
    renglones = [renglon(e, c, eb.get((e, c)), cecil.get((e, c)), paquete.get((e, c)), excluidos.get((e, c), 0))
                 for (e, c) in llaves]
    diferencias = [r for r in renglones if not r["cuadra"]]
    return {"cuadra": not diferencias and bool(renglones), "renglones": renglones, "diferencias": diferencias}


async def _total_eb(ctx, ruta: str, params: list) -> Optional[int]:
    r = await ctx.eb_get(ruta, [("limit", 1), ("page", 1), *params])
    if r is None or r.status_code != 200:
        return None
    pag = (r.json() or {}).get("pagination") or {}
    total = pag.get("total")
    return int(total) if isinstance(total, (int, float)) or str(total).isdigit() else None


async def _contar(ctx, tabla: str, params: dict) -> Optional[int]:
    try:
        return await ctx.db.count(tabla, {"org_id": f"eq.{ctx.org_id}", **params})
    except Exception:
        return None


async def generar_reporte(ctx) -> dict:
    eb: dict = {}
    cecil: dict = {}
    paquete: dict = {}
    excluidos: dict = {}

    # Listados que EasyBroker tiene sin operación: Cecil exige una (operacion es
    # NOT NULL) y no hay forma honesta de inventarla, así que el paso los salta.
    # Se restan aquí para que el reporte no los cuente como pérdida.
    pasos = await ctx.db.get("eb_migracion_pasos", {
        "org_id": f"eq.{ctx.org_id}", "paso": "eq.propiedades", "select": "conteos"}) or []
    saltados = (pasos[0].get("conteos") or {}) if pasos else {}

    # Propiedades por estatus (API pública).
    for s in ESTATUS_PROPIEDAD:
        eb[("propiedades", s)] = await _total_eb(ctx, "/properties", [("search[statuses][]", s)])
        excluidos[("propiedades", s)] = len(saltados.get(f"sin_operacion_{s}") or [])
        cecil[("propiedades", s)] = await _contar(ctx, "propiedades", {"eb_estatus": f"eq.{s}", "eb_public_id": "not.is.null"})

    # Contactos por estatus (API pública). Los fusionados por la limpieza de
    # duplicados siguen contando: su eb_id vive en contactos_fusionados.
    manifiesto = await ctx.db.get("eb_paquete_manifiesto", {"org_id": f"eq.{ctx.org_id}", "select": "entidad,clave,total"})
    man = {(m["entidad"], m["clave"]): int(m["total"]) for m in manifiesto}
    estatus_c = list(dict.fromkeys([*ESTATUS_CONTACTO, *(c for (e, c) in man if e == "contacto" and c != "total")]))
    for s in estatus_c:
        # El conector filtra por estatus exacto (incluido «Sin estatus»); la
        # API pública es el respaldo si no se cargó el manifiesto.
        total = man.get(("contacto", s))
        if total is None:
            total = await _total_eb(ctx, "/contacts", [("search[statuses][]", s)])
        vivos = await _contar(ctx, "contactos", {"eb_estatus": f"eq.{s}"})
        fusion = await _contar(ctx, "contactos_fusionados", {"eb_estatus": f"eq.{s}"})
        eb[("contactos", s)] = total
        cecil[("contactos", s)] = None if vivos is None else vivos + (fusion or 0)
    eb[("contactos", "total")] = man.get(("contacto", "total"))
    if eb[("contactos", "total")] is None:
        eb[("contactos", "total")] = await _total_eb(ctx, "/contacts", [])
    vivos = await _contar(ctx, "contactos", {"eb_id": "not.is.null"})
    fusion = await _contar(ctx, "contactos_fusionados", {"eb_id": "not.is.null"})
    cecil[("contactos", "total")] = None if vivos is None else vivos + (fusion or 0)

    # Entidades del conector.
    async def del_paquete(entidad: str, nombre: str, tabla: str, filtros: dict[str, dict]):
        for clave, filtro in filtros.items():
            eb[(nombre, clave)] = man.get((entidad, clave))
            cecil[(nombre, clave)] = await _contar(ctx, tabla, {"eb_id": "not.is.null", **filtro})
        paquete[(nombre, "total")] = await _contar(ctx, "eb_paquete", {"entidad": f"eq.{entidad}"})

    await del_paquete("tarea", "tareas", "tareas", {
        "total": {}, "pending": {"completada": "not.is.true"}, "completed": {"completada": "is.true"}})
    await del_paquete("operacion", "operaciones", "cierres", {
        "total": {}, "closed": {"eb_estatus": "eq.closed"}, "pending": {"eb_estatus": "eq.pending"},
        "cancelled": {"eb_estatus": "eq.cancelled"}})
    await del_paquete("interes", "intereses", "contactos_propiedades", {"total": {}})
    await del_paquete("lista", "listas", "listas_propiedades", {"total": {}})
    excluidos[("intereses", "total")] = await _contar(ctx, "eb_paquete", {
        "entidad": "eq.interes", "payload->property->>mls": "eq.true"}) or 0

    rep = armar_reporte(eb, cecil, paquete, excluidos)
    from core.eb_migracion_job import ahora_iso
    rep["generado_en"] = ahora_iso()
    return rep


def a_texto(rep: dict) -> str:
    """Tabla legible del reporte (para la consola / correo)."""
    lineas = ["entidad        clave          EasyBroker  paquete  excluidos  Cecil   ¿cuadra?"]
    for r in rep["renglones"]:
        f = lambda v: "—" if v is None else str(v)
        lineas.append(f"{r['entidad']:<14} {r['clave']:<14} {f(r['easybroker']):>10} {f(r['paquete']):>8} "
                      f"{r['excluidos']:>10} {f(r['cecil']):>6}   {'sí' if r['cuadra'] else 'NO'}")
    lineas.append("CUADRA 1 A 1" if rep["cuadra"] else f"NO CUADRA: {len(rep['diferencias'])} diferencias")
    return "\n".join(lineas)


__all__ = ["armar_reporte", "generar_reporte", "renglon", "a_texto", "ESTATUS_PROPIEDAD", "ESTATUS_CONTACTO"]
