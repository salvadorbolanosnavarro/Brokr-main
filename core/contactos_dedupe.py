"""Plan puro para juntar contactos duplicados por teléfono o correo.

No toca la base: recibe los contactos y regresa qué grupo se junta en cuál,
con el parche del que se queda. scripts/dedupe_contactos_cuenta.py lo aplica.

Reglas:
- Dos contactos son el mismo si comparten teléfono (cualquier escritura:
  +52, 521…, 10 dígitos; también el WhatsApp) o correo (sin mayúsculas). Es
  transitivo: A~B por teléfono y B~C por correo → A, B y C son uno.
- Un teléfono o correo compartido por demasiados contactos (el de la oficina,
  un «sin@correo.com») NO junta: se reporta como sospechoso.
- Se queda el que tiene eb_id; si hay varios o ninguno, el más completo, y en
  empate el más antiguo. Los demás aportan lo que al que se queda le falta;
  etiquetas se suman, notas se juntan sin repetir, la fecha de alta es la más
  antigua. Los eb_id de los que se van se guardan en contactos_fusionados
  para que el reporte EasyBroker vs Cecil siga cuadrando.
"""
from __future__ import annotations

from typing import Iterable, Optional

from core.eb_contactos import instante
from core.telefonos import clave_telefono

CAMPOS_RELLENO = ("nombre", "telefono", "wa", "email", "empresa", "fuente", "probabilidad",
                  "calle", "mpio", "cp", "asignado_a", "estatus", "puesto")
TOPE_SOSPECHOSO = 10

# Tablas que apuntan a un contacto: (tabla, columna). Las que no existan en la
# base se saltan.
REFERENCIAS = (
    ("actividades", "contacto_id"),
    ("actividades_historial", "contacto_id"),
    ("tareas", "contacto_id"),
    ("tareas_contactos", "contacto_id"),
    ("contactos_propiedades", "contacto_id"),
    ("cierres", "comprador_contacto_id"),
    ("cierres", "opcionador_contacto_id"),
    ("cierres", "asesor_contacto_id"),
    ("acm_analisis", "contacto_id"),
    ("alertas_enviadas", "contacto_id"),
    ("busqueda_resultados", "contacto_id"),
    ("buzon_leads", "contacto_id"),
    ("fin_movimientos", "contacto_id"),
    ("firma_firmantes", "contacto_id"),
    ("requerimientos_busqueda", "contacto_id"),
    ("pld_expedientes", "contacto_id"),
)
# Ligas con llave única: antes de mover se borran las que ya tiene el que se queda.
UNICAS = {"tareas_contactos": "tarea_id", "contactos_propiedades": "propiedad_id"}


def _correo(v) -> str:
    s = str(v or "").strip().lower()
    return s if "@" in s and "." in s.split("@")[-1] else ""


def llaves(c: dict) -> list[str]:
    ks = []
    for campo in ("telefono", "wa"):
        t = clave_telefono(c.get(campo) or "") if c.get(campo) else ""
        if t and len("".join(ch for ch in t if ch.isdigit())) >= 8:
            ks.append("tel:" + t)
    em = _correo(c.get("email"))
    if em:
        ks.append("mail:" + em)
    return list(dict.fromkeys(ks))


def _completitud(c: dict) -> int:
    return sum(1 for k in (*CAMPOS_RELLENO, "notas", "etiquetas") if c.get(k))


def _orden_conservar(c: dict):
    alta = instante(c.get("created_at"))
    return (0 if c.get("eb_id") else 1, -_completitud(c), alta.timestamp() if alta else float("inf"), str(c.get("id")))


def planear(contactos: Iterable[dict], tope: int = TOPE_SOSPECHOSO) -> dict:
    contactos = [c for c in contactos if c.get("id")]
    por_llave: dict[str, list[int]] = {}
    for i, c in enumerate(contactos):
        for k in llaves(c):
            por_llave.setdefault(k, []).append(i)
    sospechosas = {k: len(v) for k, v in por_llave.items() if len(v) > tope}

    padre = list(range(len(contactos)))

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    for k, idx in por_llave.items():
        if k in sospechosas or len(idx) < 2:
            continue
        for j in idx[1:]:
            a, b = raiz(idx[0]), raiz(j)
            if a != b:
                padre[b] = a

    grupos: dict[int, list[dict]] = {}
    for i, c in enumerate(contactos):
        grupos.setdefault(raiz(i), []).append(c)

    fusiones = []
    for miembros in grupos.values():
        if len(miembros) < 2:
            continue
        miembros = sorted(miembros, key=_orden_conservar)
        queda, van = miembros[0], miembros[1:]
        fusiones.append({"queda": queda["id"], "van": [v["id"] for v in van],
                         "parche": parche(queda, van),
                         "fusionados": [{"contacto_borrado_id": v["id"], "eb_id": v.get("eb_id"),
                                         "eb_estatus": v.get("eb_estatus")} for v in van],
                         "llaves": sorted({k for m in miembros for k in llaves(m)} - set(sospechosas))})
    return {"total": len(contactos), "grupos": len(fusiones),
            "a_borrar": sum(len(f["van"]) for f in fusiones), "fusiones": fusiones,
            "sospechosas": sospechosas}


def parche(queda: dict, van: list[dict]) -> dict:
    p: dict = {}
    for campo in CAMPOS_RELLENO:
        if not queda.get(campo):
            for v in van:
                if v.get(campo):
                    p[campo] = v[campo]
                    break
    etiquetas = list(queda.get("etiquetas") or [])
    for v in van:
        etiquetas += [e for e in (v.get("etiquetas") or []) if e not in etiquetas]
    if etiquetas != list(queda.get("etiquetas") or []):
        p["etiquetas"] = etiquetas
    notas = [n for n in [queda.get("notas"), *(v.get("notas") for v in van)] if n]
    notas_unicas = list(dict.fromkeys(n.strip() for n in notas if n.strip()))
    if len(notas_unicas) > 1 or (notas_unicas and not queda.get("notas")):
        p["notas"] = "\n\n".join(notas_unicas)[:8000]
    alta: Optional[str] = queda.get("created_at")
    for v in van:
        dv, da = instante(v.get("created_at")), instante(alta)
        if dv and (da is None or dv < da):
            alta = v["created_at"]
    if alta and alta != queda.get("created_at"):
        p["created_at"] = alta
    if any(v.get("es_potencial") for v in van) and not queda.get("es_potencial"):
        p["es_potencial"] = True
    return p
