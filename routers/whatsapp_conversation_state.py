"""WhatsApp contact/conversation creation helpers.

Kept dependency-injected so root compatibility wrappers preserve runtime monkeypatches.
"""
from __future__ import annotations

from core.telefonos import variantes_wa
from routers.whatsapp_identidad import clase_de_contacto, nombre_inicial


async def _get_o_crea_contacto_core(user_id: str, numero_id: str, wa_id: str, nombre: str | None,
                                    crear_crm: bool = True, *, sb_get, _solo_digitos,
                                    _crear_contacto_crm, sb_post, _now,
                                    buscar_contacto_crm=None) -> dict:
    """WhatsApp contact for this sender, created on first contact.

    `nombre` is ONLY the WhatsApp profile name (profile.name) or a fixed label
    such as "Tú · Broq"; never text taken from a message. Mexican numbers are
    matched in every spelling Meta uses (521… / 52…), so the same person
    never becomes two contacts.
    """
    variantes = variantes_wa(wa_id) or [wa_id]
    filtro_wa = f"in.({','.join(variantes)})" if len(variantes) > 1 else f"eq.{wa_id}"
    rows = await sb_get("wa2_contactos", {"numero_id": f"eq.{numero_id}", "wa_id": filtro_wa,
                                          "select": "*", "order": "created_at.asc", "limit": "1"})
    if rows:
        return rows[0]
    agenda = await sb_get("wa2_agenda", {"numero_id": f"eq.{numero_id}",
                                         "telefono": f"in.({','.join(_solo_digitos(v) for v in variantes)})",
                                         "select": "*", "limit": "1"})
    nombre_agenda = (agenda[0].get("nombre") or "").strip() if agenda else ""
    conocido = bool(agenda and agenda[0].get("conocido"))

    # The team's CRM decides first: an existing contact keeps its name and
    # record; a new CRM contact is created only when there is none.
    fila_crm = None
    if crear_crm and buscar_contacto_crm is not None:
        try:
            fila_crm = await buscar_contacto_crm(user_id, wa_id)
        except Exception:
            fila_crm = None
    display, fuente = nombre_inicial(fila_crm, None)
    if not display and nombre_agenda:
        display, fuente = nombre_agenda, "manual"   # how the advisor saved it on the phone
    if not display and (nombre or "").strip():
        display, fuente = (nombre or "").strip(), "whatsapp_profile"
    if fila_crm:
        contacto_crm_id = fila_crm["id"]
    else:
        contacto_crm_id = await _crear_contacto_crm(user_id, wa_id, display) if crear_crm else None
    fila = {
        "user_id": user_id, "numero_id": numero_id, "wa_id": wa_id,
        "nombre": display, "nombre_agenda": nombre_agenda or None,
        "nombre_wa": (nombre or None), "conocido": conocido,
        "contacto_crm_id": contacto_crm_id,
        "name_source": fuente, "clase": clase_de_contacto(fila_crm),
        "created_at": _now(), "updated_at": _now(),
    }
    created = await sb_post("wa2_contactos", fila)
    if not created:
        # Migration pending (name_source / clase missing): never lose the contact.
        fila.pop("name_source", None)
        fila.pop("clase", None)
        created = await sb_post("wa2_contactos", fila)
    if created:
        return created[0]
    rows = await sb_get("wa2_contactos", {"numero_id": f"eq.{numero_id}", "wa_id": filtro_wa,
                                          "select": "*", "order": "created_at.asc", "limit": "1"})
    return rows[0] if rows else {}


async def _get_o_crea_conversacion_core(user_id: str, numero_id: str, contacto_id: str,
                                        ia_default: bool = True, *, sb_get, _now, sb_post) -> dict:
    rows = await sb_get("wa2_conversaciones", {"contacto_id": f"eq.{contacto_id}", "select": "*", "limit": "1"})
    if rows:
        return rows[0]
    # Un CONOCIDO del asesor (agenda del celular o historial previo) arranca con
    # la IA apagada: la recepcionista es para prospectos nuevos, no para caerle
    # en frío a un cliente de años. El asesor la puede prender en esa conversación.
    fila = {
        "user_id": user_id, "numero_id": numero_id, "contacto_id": contacto_id,
        "ai_enabled": ia_default,
        # Chat nuevo de un desconocido: nace en 'auto' (obedece el modo global
        # del número) y con la sesión de "cliente nuevo" abierta — es la
        # primera vez que este número escribe. Chat de un conocido: nace en
        # 'off' y el agente la enciende si quiere.
        "ia_modo": "auto" if ia_default else "off",
        "ia_sesion_nueva": bool(ia_default),
        "created_at": _now(), "last_message_at": _now(),
    }
    created = await sb_post("wa2_conversaciones", fila)
    if not created:
        # Migración pendiente (columnas nuevas ausentes): reintentar sin ellas
        # para que el webhook no pierda ni un mensaje.
        fila.pop("ia_modo", None)
        fila.pop("ia_sesion_nueva", None)
        created = await sb_post("wa2_conversaciones", fila)
    if created:
        return created[0]
    rows = await sb_get("wa2_conversaciones", {"contacto_id": f"eq.{contacto_id}", "select": "*", "limit": "1"})
    return rows[0] if rows else {}
