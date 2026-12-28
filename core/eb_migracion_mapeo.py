"""Mapeo puro de lo que la API pública de EasyBroker no expone (tareas,
historial, operaciones, intereses, conversaciones y listas) a Cecil.

Las formas de entrada son las del conector de EasyBroker (search_tasks,
search_history, search_transactions, search_property_interests,
search_conversations + get_conversation, search_lists), tal cual se cargan
al paquete (tabla eb_paquete). Nada aquí toca red ni base de datos.

Cada función recibe un ``Resolver`` que traduce ids de EasyBroker a ids de
Cecil (contactos, inmuebles, agentes) y regresa la fila lista para upsert por
(org_id, eb_id), o None con el motivo cuando no hay a dónde ligarla.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core.eb_contactos import _clave


@dataclass
class Resolver:
    org_id: str
    user_id: str                                   # quien corre la migración
    contactos: dict = field(default_factory=dict)  # eb contact id (str) → contacto_id
    propiedades: dict = field(default_factory=dict)  # EB-XXXX → propiedad_id
    agentes_email: dict = field(default_factory=dict)  # correo → user_id
    agentes_nombre: dict = field(default_factory=dict)  # nombre normalizado → user_id

    def contacto(self, eb_id: Any) -> Optional[str]:
        return self.contactos.get(str(eb_id)) if eb_id is not None else None

    def propiedad(self, public_id: Any) -> Optional[str]:
        return self.propiedades.get(str(public_id)) if public_id else None

    def agente(self, quien: Any) -> Optional[str]:
        """user_id de Cecil de un agente que llega como correo, nombre o
        {name, email}."""
        if isinstance(quien, dict):
            em = str(quien.get("email") or "").strip().lower()
            if em and em in self.agentes_email:
                return self.agentes_email[em]
            quien = quien.get("full_name") or quien.get("name")
        if not quien:
            return None
        texto = str(quien).strip()
        if "@" in texto and texto.lower() in self.agentes_email:
            return self.agentes_email[texto.lower()]
        return self.agentes_nombre.get(_clave(texto))


def nombres_por_correo(payloads: list, por_email: dict) -> dict:
    """nombre normalizado en EasyBroker → user_id de Cecil. Tareas e historial
    traen sólo el nombre del agente, que puede no ser el de su cuenta de Cecil;
    operaciones y contactos traen {name, email}, y el correo sí la identifica."""
    out = {}
    for p in payloads:
        for quien in (p or {}).values():
            if isinstance(quien, dict) and quien.get("name"):
                uid = por_email.get(str(quien.get("email") or "").strip().lower())
                if uid:
                    out[_clave(quien["name"])] = uid
    return out


def _fecha_entrega(v: Any) -> Optional[str]:
    """Un día sin hora va al mediodía de México, como las tareas de Cecil: a
    medianoche UTC se vería (y vencería) el día anterior."""
    return f"{v}T12:00:00-06:00" if v and len(str(v)) == 10 else v or None


def _txt(v: Any, n: int) -> Optional[str]:
    s = str(v).strip() if v is not None else ""
    return s[:n] or None


def _num(v: Any) -> Optional[float]:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _nombre_agente(a: Any) -> Optional[str]:
    if isinstance(a, dict):
        return _txt(a.get("name") or a.get("full_name"), 120)
    return _txt(a, 120)


def _ids(lista: Any, llave: str) -> list:
    return [x.get(llave) for x in (lista or []) if isinstance(x, dict) and x.get(llave) is not None]


# ── Tareas ──────────────────────────────────────────────────────────────────

def mapear_tarea(t: dict, r: Resolver) -> dict:
    """search_tasks → fila de tareas. Pendientes y completadas. Una tarea sin
    contacto ni inmueble también se migra (en EasyBroker existe así)."""
    contactos = [c for c in (r.contacto(i) for i in _ids(t.get("contacts"), "id")) if c]
    props = [p for p in (r.propiedad(i) for i in _ids(t.get("properties"), "public_id")) if p]
    asignado = r.agente(t.get("assigned_to"))
    creador = r.agente(t.get("created_by"))
    completada = bool(t.get("completed"))
    notas = []
    if t.get("assigned_to") and not asignado:
        notas.append(f"Asignada en EasyBroker a: {_nombre_agente(t.get('assigned_to'))}")
    faltan_c = len(_ids(t.get("contacts"), "id")) - len(contactos)
    faltan_p = len(_ids(t.get("properties"), "public_id")) - len(props)
    if faltan_c > 0 or faltan_p > 0:
        notas.append("Ligas de EasyBroker que no están en Cecil: "
                     + ", ".join([*(f"{x.get('full_name') or x.get('id')}" for x in t.get("contacts") or []
                                    if r.contacto(x.get("id")) is None),
                                  *(f"{x.get('public_id')}" for x in t.get("properties") or []
                                    if r.propiedad(x.get("public_id")) is None)]))
    fila = {
        "org_id": r.org_id,
        "eb_id": str(t["id"]),
        "user_id": creador or asignado or r.user_id,
        "asignado_a": asignado,
        "titulo": _txt(t.get("name"), 500) or "Tarea de EasyBroker",
        "descripcion": _txt(t.get("description"), 4000),
        "categoria": _txt(t.get("category"), 60),
        "fecha_entrega": _fecha_entrega(t.get("due")),
        "sin_hora": len(str(t.get("due") or "")) == 10,   # EasyBroker sólo dio el día
        "completada": completada,
        "fecha_completada": t.get("completed_at") if completada else None,
        "contacto_id": contactos[0] if contactos else None,
        "propiedad_id": props[0] if props else None,
        "notas": "\n".join(notas) or None,
        "created_at": t.get("created_at") or None,
        "updated_at": t.get("completed_at") or t.get("created_at") or None,
    }
    fila["_contactos"] = contactos
    fila["_propiedades"] = props
    return fila


# ── Historial (notas, llamadas, correos, mensajes, cambios de estatus) ─────

TIPO_ACTIVIDAD = {
    "note": "nota", "call": "llamada", "email": "correo", "whatsapp": "whatsapp",
    "message": "mensaje", "web_request": "solicitud", "meeting": "cita", "task": "tarea",
}

# Eventos que llevan contenido propio. Los demás (contact_created,
# contact_description_changed, asignaciones…) no traen texto: no se migran
# como nota para no llenar la bitácora de ruido; se cuentan como omitidos.
EVENTOS_MIGRABLES = frozenset({
    "activity_created", "contact_status_changed", "property_status_changed",
    "operation_status_changed",
})


def mapear_evento(e: dict, r: Resolver) -> tuple[Optional[dict], str]:
    """search_history → fila de actividades, o (None, motivo)."""
    evento = e.get("event") or ""
    if evento not in EVENTOS_MIGRABLES:
        return None, "evento_sin_contenido"
    if evento == "activity_created" and (e.get("activity") or {}).get("type") == "task":
        return None, "tarea"   # ya viene en el paso de tareas
    contacto = next((c for c in (r.contacto(i) for i in _ids(e.get("contacts"), "id")) if c), None)
    prop = next((p for p in (r.propiedad(i) for i in _ids(e.get("properties"), "public_id")) if p), None)
    if not contacto and not prop:
        return None, "sin_destino"
    act = e.get("activity") or {}
    if evento == "activity_created":
        tipo = TIPO_ACTIVIDAD.get(act.get("type") or "", "nota")
        partes = [act.get("subject"), act.get("body")]
        autor = (act.get("author") or {})
        if autor.get("name") and not autor.get("team_member"):
            partes.insert(0, f"De: {autor['name']}")
        texto = "\n".join(str(p) for p in partes if p)
        categoria = act.get("category")
    else:
        tipo = "cambio_estatus"
        texto = f"Estatus en EasyBroker: {e.get('status') or e.get('previous_status') or '—'}"
        if e.get("previous_status"):
            texto = f"Estatus en EasyBroker: {e['previous_status']} → {e.get('status') or '—'}"
        categoria = None
    quien = r.agente(e.get("by"))
    if not quien and e.get("by") and e.get("by") != "EasyBroker":
        texto = f"[{e['by']}] {texto}"
    return {
        "org_id": r.org_id,
        "eb_id": f"ev:{e['id']}",
        "user_id": quien or r.user_id,
        "tipo": tipo,
        "categoria": _txt(categoria, 60),
        "texto": (texto or "(sin texto)")[:10000],
        "contacto_id": contacto,
        "propiedad_id": prop,
        "created_at": e.get("happened_at") or None,
    }, ""


# ── Operaciones → cierres ───────────────────────────────────────────────────

_OP = {"sale": "venta", "rental": "renta", "temporary_rental": "renta_temporal"}
_ETAPA = {"closed": "cerrada", "pending": "reservada", "cancelled": "cancelada"}


def mapear_operacion(t: dict, r: Resolver) -> dict:
    """search_transactions → fila de cierres, con todas las comisiones."""
    prop = r.propiedad((t.get("property") or {}).get("public_id"))
    owner = t.get("owner") or {}
    client = t.get("client") or {}
    la, ba = t.get("listing_agent"), t.get("buyer_agent")
    notas = []
    if t.get("description"):
        notas.append(str(t["description"]))
    if not prop:
        ext = t.get("external_property") or t.get("property") or {}
        notas.append("Inmueble (no está en el inventario): "
                     + " · ".join(str(x) for x in (ext.get("public_id") or ext.get("id"), ext.get("title")) if x))
    if owner.get("name"):
        notas.append(f"Propietario: {owner['name']}")
    if client.get("name") and not r.contacto(client.get("contact_id")):
        notas.append(f"Cliente: {client['name']}")
    if t.get("crm_url"):
        notas.append(f"EasyBroker: {t['crm_url']}")
    total = _num(t.get("total_commission"))
    estatus = t.get("status") or "pending"
    return {
        "org_id": r.org_id,
        "eb_id": str(t["id"]),
        "eb_estatus": estatus,
        "propiedad_id": prop,
        "user_id": r.agente(t.get("created_by")) or r.user_id,
        "origen": "importado",
        "tipo_operacion": _OP.get(t.get("operation_type") or "", "venta"),
        "etapa": _ETAPA.get(estatus, "reservada"),
        "fecha_reserva": t.get("reserved_on") or None,
        "monto_reserva": _num(t.get("reservation_amount")),
        "moneda_reserva": (t.get("reservation_currency") or "MXN")[:3],
        "fecha_cierre": t.get("closed_on") or None,
        "precio_cierre": _num(t.get("closing_price")),
        "moneda_cierre": (t.get("closing_currency") or "MXN")[:3],
        "comprador_contacto_id": r.contacto(client.get("contact_id")),
        "comision_tipo": "monto",
        "comision_valor": total,
        "comision_total": total,
        "moneda_comision": (t.get("commission_currency") or "MXN")[:3],
        "comision_inmobiliaria": _num(t.get("company_commission")),
        "opcionador_user_id": r.agente(la),
        "opcionador_nombre": _nombre_agente(la),
        "opcionador_comision": _num(t.get("listing_agent_commission")),
        "asesor_user_id": r.agente(ba),
        "asesor_nombre": _nombre_agente(ba),
        "asesor_comision": _num(t.get("buyer_agent_commission")),
        "precio_publicacion": _num(t.get("asking_price")),
        "publicada_en": t.get("listed_on") or None,
        "notas": "\n".join(notas) or None,
        # Historia: lo cerrado en EasyBroker se considera cobrado; así no
        # aparecen 2,000 comisiones «por cobrar» del pasado en Finanzas.
        "cobrado": estatus == "closed",
        "created_at": t.get("created_at") or None,
    }


def mapear_propietario(t: dict, r: Resolver) -> Optional[dict]:
    """El propietario de una operación → vínculo «propietario» del inmueble. Es
    el único lugar donde EasyBroker entrega de quién es cada inmueble."""
    eb_c, eb_p = (t.get("owner") or {}).get("contact_id"), (t.get("property") or {}).get("public_id")
    contacto, prop = r.contacto(eb_c), r.propiedad(eb_p)
    if not contacto or not prop:
        return None
    return {"org_id": r.org_id, "eb_id": f"propietario:{eb_c}:{eb_p}", "user_id": r.user_id,
            "contacto_id": contacto, "propiedad_id": prop, "relacion": "propietario"}


# ── Intereses ───────────────────────────────────────────────────────────────

ESTATUS_INTERES = {
    "interested": "Le interesa", "might_interest": "Podría interesarle", "first_visit": "Primera visita",
    "didnt_like": "No le gustó", "didnt_respond": "No respondió", "will_think_it": "Lo va a pensar",
    "not_qualified": "No le alcanza", "high_price": "Precio alto", "offered": "Hizo oferta", "other": "Otro",
}


def eb_id_interes(i: dict) -> str:
    return f"{(i.get('contact') or {}).get('id')}:{(i.get('property') or {}).get('public_id')}"


def mapear_interes(i: dict, r: Resolver) -> tuple[Optional[dict], str]:
    """search_property_interests → fila de contactos_propiedades (relación
    interés), con su estatus y comentario."""
    prop_eb = i.get("property") or {}
    if prop_eb.get("mls"):
        return None, "mls"
    contacto = r.contacto((i.get("contact") or {}).get("id"))
    if not contacto:
        return None, "sin_contacto"
    prop = r.propiedad(prop_eb.get("public_id"))
    if not prop:
        return None, "sin_propiedad"
    return {
        "org_id": r.org_id,
        "eb_id": eb_id_interes(i),
        "user_id": r.user_id,
        "contacto_id": contacto,
        "propiedad_id": prop,
        "relacion": "interes",
        "eb_estatus": i.get("status") or "interested",
        "comentario": _txt(i.get("comments"), 2000),
        "created_at": i.get("created_at") or None,
        "updated_at": i.get("updated_at") or None,
    }, ""


# ── Conversaciones del buzón → historial ───────────────────────────────────

def mapear_conversacion(conv: dict, r: Resolver) -> tuple[list[dict], str]:
    """Una conversación (search_conversations, con ``messages`` de
    get_conversation si se leyeron) → una actividad por mensaje. Sin mensajes
    leídos, una actividad con el último mensaje."""
    contacto = r.contacto(conv.get("contact_id"))
    if not contacto:
        return [], "sin_contacto"
    mensajes = conv.get("messages") or conv.get("activities") or []
    filas = []
    if mensajes:
        for m in mensajes:
            if m.get("id") is None:
                continue
            autor = m.get("author") or {}
            texto = "\n".join(str(x) for x in (m.get("subject"), m.get("body") or m.get("text")) if x)
            if autor.get("name"):
                texto = f"{'' if autor.get('team_member') else 'De: '}{autor['name']}: {texto}"
            filas.append({
                "org_id": r.org_id, "eb_id": f"conv:{conv['id']}:{m['id']}",
                "user_id": (r.agente(autor) if autor.get("team_member") else None) or r.user_id,
                "tipo": TIPO_ACTIVIDAD.get(m.get("type") or "", "mensaje"),
                "categoria": "Buzón EasyBroker",
                "texto": (texto or "(sin texto)")[:10000],
                "contacto_id": contacto, "propiedad_id": None,
                "created_at": m.get("created_at") or m.get("happened_at") or None,
            })
    elif conv.get("last_message"):
        filas.append({
            "org_id": r.org_id, "eb_id": f"conv:{conv['id']}:ultimo",
            "user_id": r.agente(conv.get("assigned_to")) or r.user_id,
            "tipo": "mensaje", "categoria": "Buzón EasyBroker",
            "texto": str(conv["last_message"])[:10000],
            "contacto_id": contacto, "propiedad_id": None,
            "created_at": conv.get("last_message_at") or None,
        })
    return filas, ""


# ── Listas ──────────────────────────────────────────────────────────────────

def mapear_lista(lst: dict, r: Resolver) -> tuple[dict, list[dict]]:
    """search_lists → fila de listas_propiedades + sus items."""
    fila = {
        "org_id": r.org_id, "eb_id": str(lst["id"]),
        "user_id": r.agente(lst.get("owner")) or r.user_id,
        "nombre": _txt(lst.get("name"), 200) or "Lista de EasyBroker",
        "dueno_nombre": _nombre_agente(lst.get("owner")),
        "share_url": _txt(lst.get("share_url"), 500),
        "contactos": [{"eb_id": c.get("id"), "contacto_id": r.contacto(c.get("id")),
                       "nombre": c.get("full_name") or c.get("name")} for c in (lst.get("contacts") or [])],
        "updated_at": lst.get("updated_at") or None,
    }
    items = [{"eb_public_id": p.get("public_id"), "propiedad_id": r.propiedad(p.get("public_id"))}
             for p in (lst.get("properties") or []) if p.get("public_id")]
    return fila, items


def sin_vacios(fila: dict) -> dict:
    return {k: v for k, v in fila.items() if not k.startswith("_")}


MAPEADORES: dict[str, Callable] = {
    "tarea": mapear_tarea, "evento": mapear_evento, "operacion": mapear_operacion,
    "interes": mapear_interes, "conversacion": mapear_conversacion, "lista": mapear_lista,
}
