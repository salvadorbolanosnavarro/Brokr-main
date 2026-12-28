"""Who is writing: CRM match, display name and contact kind for WhatsApp.

Rules (owner's decision, 2026-12-03):
  * The name NEVER comes from the text of a message. In "Hola X", X is who is
    being greeted (or a place: a colonia, a street, a development), never the
    sender.
  * Priority: (a) the name already in the CRM, never overwritten
    automatically; (b) the WhatsApp profile name; (c) no name at all.
  * Only exception: the person explicitly introduces themselves ("soy X",
    "me llamo X", "habla X", "mi nombre es X"). Even then it is stored only
    when the contact had no name, with name_source = "self_reported".
  * Colleagues and contacts tagged "no IA" are never answered by the AI.
  * Temperature (Frío/Tibio/Caliente) is only for prospects.
"""
from __future__ import annotations

import re
import unicodedata

from core.alcance_datos import alcance_completo, empresa_obligada
from core.telefonos import clave_telefono

NAME_SOURCES = ("crm", "whatsapp_profile", "self_reported", "manual")

# CRM `contactos.tipo` -> the four kinds the AI understands.
_TIPO_A_CLASE = {
    "colega": "colega", "asesor": "colega", "broker": "colega", "agente": "colega",
    "arrendador": "propietario", "vendedor": "propietario", "propietario": "propietario",
    "comprador": "prospecto", "arrendatario": "prospecto", "prospecto": "prospecto",
    "cliente": "cliente",
}
_ETIQUETAS_SIN_IA = {"no ia", "noia", "no-ia", "sin ia", "no_ia"}


def _sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn")


def clase_de_contacto(fila_crm: dict | None) -> str:
    """'colega' | 'propietario' | 'cliente' | 'prospecto' for a CRM row.

    A contact the advisor already had in the CRM with a generic type
    ('otro', empty) is treated as a client, never as a cold prospect.
    """
    if not fila_crm:
        return "prospecto"
    tipo = _sin_acentos(str(fila_crm.get("tipo") or "")).strip().lower()
    if tipo in _TIPO_A_CLASE:
        return _TIPO_A_CLASE[tipo]
    return "cliente"


def sin_ia(fila_crm: dict | None) -> bool:
    """Colleague or tagged 'no IA': the AI must not answer automatically."""
    if not fila_crm:
        return False
    if clase_de_contacto(fila_crm) == "colega":
        return True
    etiquetas = fila_crm.get("etiquetas") or []
    if isinstance(etiquetas, str):
        etiquetas = [etiquetas]
    return any(_sin_acentos(str(e)).strip().lower() in _ETIQUETAS_SIN_IA for e in etiquetas)


async def marca_sin_ia_oculta(user_id: str, crm_id: str, sb_get) -> dict | None:
    """Quien eligió ver solo lo de su empresa ya no ve este contacto, pero si lo
    marcó como colega o "no IA", la IA sigue sin contestarle. No regresa nada más."""
    if not await empresa_obligada(user_id):
        return None
    with alcance_completo():
        filas = await sb_get("contactos", {"id": f"eq.{crm_id}", "select": "tipo,etiquetas", "limit": "1"})
    return filas[0] if filas and sin_ia(filas[0]) else None


def es_prospecto(contacto_wa2: dict | None, fila_crm: dict | None) -> bool:
    """Only prospects get a temperature."""
    if (contacto_wa2 or {}).get("clase") and contacto_wa2.get("clase") != "prospecto":
        return False
    return clase_de_contacto(fila_crm) == "prospecto"


def nombre_crm(fila_crm: dict | None) -> str:
    if not fila_crm:
        return ""
    partes = [str(fila_crm.get("nombre") or "").strip(), str(fila_crm.get("apellido") or "").strip()]
    nombre = " ".join(p for p in partes if p).strip()
    # Contacts auto-created from WhatsApp without a name used the phone number.
    return "" if not nombre or re.fullmatch(r"[\d\s+()-]+", nombre) else nombre


def nombre_inicial(fila_crm: dict | None, perfil_whatsapp: str | None) -> tuple[str | None, str | None]:
    """(name, name_source) for a contact seen for the first time."""
    crm = nombre_crm(fila_crm)
    if crm:
        return crm, "crm"
    perfil = (perfil_whatsapp or "").strip()
    if perfil:
        return perfil, "whatsapp_profile"
    return None, None


# "soy Carlos Pérez", "me llamo Ana", "habla Juan Gómez", "mi nombre es Luis".
_PRESENTACION = re.compile(
    r"(?:^|[\s,.;:!¡¿?])(?i:soy|me\s+llamo|habla|le\s+habla|te\s+habla|mi\s+nombre\s+es)\s+"
    r"((?:[A-ZÁÉÍÓÚÑÜ][a-záéíóúñü'’]+)(?:\s+(?:[A-ZÁÉÍÓÚÑÜ][a-záéíóúñü'’]+|de|del|de\s+la|y)){0,3})",
)
_PRESENTACION_EXPLICITA = re.compile(
    r"(?i:me\s+llamo|mi\s+nombre\s+es)\s+([a-záéíóúñü'’]+(?:\s+[a-záéíóúñü'’]+)?)\b", re.IGNORECASE)
# Capitalised words after "soy" that are not a name.
_NO_NOMBRES = {
    "el", "la", "los", "las", "un", "una", "de", "del", "yo", "su", "tu", "agente", "asesor", "asesora",
    "colega", "propietario", "propietaria", "dueño", "dueña", "cliente", "broker", "inmobiliaria",
    "interesado", "interesada", "vecino", "vecina", "parte", "quien", "nuevo", "nueva",
}


def nombre_autopresentado(texto: str | None) -> str | None:
    """The name a person explicitly gives for themselves, or None.

    Only explicit self-introductions count. A bare name ("Hola Agustin
    Arriaga") is never a self-introduction.
    """
    if not texto:
        return None
    m = _PRESENTACION.search(texto)
    if m:
        palabras = m.group(1).split()
    else:
        # "me llamo ana" / "mi nombre es luis": unambiguous even in lowercase.
        m = _PRESENTACION_EXPLICITA.search(texto)
        if not m:
            return None
        palabras = [p.capitalize() for p in m.group(1).split()]
    while palabras and palabras[-1].lower() in ("de", "del", "la", "y"):
        palabras.pop()
    if not palabras or _sin_acentos(palabras[0]).lower() in _NO_NOMBRES:
        return None
    return " ".join(palabras)[:60]


async def buscar_contacto_crm(user_id: str, wa_id: str, *, sb_get, get_org_context) -> dict | None:
    """The team's existing CRM contact for this phone, if any (oldest first).

    Searches the whole organization, not only the user who connected the
    number: a colleague may have saved the contact.
    """
    clave = clave_telefono(wa_id)
    if len(clave) != 10:
        return None
    try:
        ctx = await get_org_context(user_id)
    except Exception:
        ctx = None
    org_id = (ctx or {}).get("org_id")
    params = {
        "or": f"(tel_norm.eq.{clave},wa_norm.eq.{clave})",
        "select": "id,nombre,apellido,tipo,etiquetas,notas,descripcion_privada,created_at",
        "order": "created_at.asc", "limit": "1",
    }
    params["org_id" if org_id else "user_id"] = f"eq.{org_id or user_id}"
    filas = await sb_get("contactos", params)
    return filas[0] if filas else None


def contexto_para_ia(contacto_wa2: dict, fila_crm: dict | None) -> str:
    """What the AI must know about the sender (empty for unknown senders)."""
    nombre = (contacto_wa2.get("nombre") or "").strip() if contacto_wa2.get("name_source") else ""
    lineas = []
    if fila_crm:
        clase = clase_de_contacto(fila_crm)
        lineas.append(f"QUIÉN ESCRIBE: contacto que el asesor ya tiene en su CRM. Tipo: {clase}.")
        if nombre:
            lineas.append(f"Nombre del contacto: {nombre}.")
        historial = " ".join(str(fila_crm.get(c) or "").strip()
                             for c in ("descripcion_privada", "notas")).strip()
        if historial:
            lineas.append("Historial con el asesor (resumen): " + historial[-700:])
        if clase != "prospecto":
            lineas.append("NO lo trates como prospecto: no le preguntes presupuesto ni lo califiques.")
    elif nombre:
        lineas.append(f"Nombre del contacto (de su perfil o porque él lo dijo): {nombre}.")
    if not nombre:
        lineas.append("No conoces el nombre de quien escribe: no uses ningún nombre al saludar "
                      "(ej. '¡Hola! ¿En qué te puedo ayudar?').")
    return "\n".join(lineas)


# "Hola Agustín", "¡Buenas tardes, Carlos!", "Qué tal María".
_SALUDO_CON_NOMBRE = re.compile(
    r"^(?P<pre>\s*[¡!]?\s*(?:hola|buen(?:os|as)?\s+(?:d[ií]as|tardes|noches)|buen\s+d[ií]a|qu[eé]\s+tal)"
    r"(?:\s+hola)?)(?P<sep>\s*,?\s+)"
    r"(?P<nombre>[A-ZÁÉÍÓÚÑ][a-záéíóúñü]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñü]+){0,2})(?P<post>\s*[!¡,.]*)",
    re.IGNORECASE,
)
_NO_ES_NOMBRE_SALUDO = {"que", "como", "gracias", "bienvenido", "bienvenida", "buen", "buenos", "buenas",
                        "soy", "te", "le", "me", "con", "de", "y", "a", "si", "claro", "por", "un", "una"}


def quitar_nombre_no_confirmado(respuesta: str | None, nombre_conocido: str | None) -> str:
    """Drop a name from the reply's greeting unless it is the contact's known name.

    Last line of defense: even if the model ignores the prompt and answers
    "Hola Agustín" to someone who wrote "Hola Agustín", the message that
    leaves is "¡Hola! …".
    """
    texto = respuesta or ""
    m = _SALUDO_CON_NOMBRE.match(texto)
    if not m:
        return texto
    nombre = m.group("nombre")
    primera = _sin_acentos(nombre.split()[0]).lower()
    if primera in _NO_ES_NOMBRE_SALUDO or not nombre[0].isupper():
        return texto
    conocidas = {_sin_acentos(p).lower() for p in (nombre_conocido or "").split()}
    if primera in conocidas:
        return texto
    pre = m.group("pre").strip()
    if not pre.startswith(("¡", "!")):
        pre = "¡" + pre[0].upper() + pre[1:]
    resto = texto[m.end():].lstrip(" ,")
    return (pre + "!" + (" " + resto if resto else "")).replace("!!", "!")
