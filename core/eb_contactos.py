"""Mapeo puro de contactos de EasyBroker a Cecil (sin red ni base de datos).

Se usa en /contactos/importar-eb y en la migración persistente, para que las
dos rutas den exactamente el mismo contacto.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Any, Optional

from core.telefonos import normalize_phone_mx


def _clave(texto: Any) -> str:
    t = unicodedata.normalize("NFD", str(texto or ""))
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(t.lower().split())


# Estatus de EasyBroker → (tipo de contacto en Cecil, etapa del pipeline).
# Los estatus de leads conservan tipo None: el tipo que ya tenga el contacto (o
# el default «otro» al crearlo) no se toca. Los que no son leads (Propietario,
# Agente, Valuador, Jurídico) cambian el tipo y no entran al pipeline.
ESTATUS_EB = {
    "nuevo": (None, "nuevo"),
    "contactado": (None, "contactado"),
    "activo": (None, "activo"),
    "futuro": (None, "futuro"),
    "cerrado": (None, "cerrado"),
    "descartado": (None, "descartado"),
    "basura": (None, "spam"),
    "propietario": ("arrendador", None),
    "agente": ("colega", None),
    "valuador": ("valuador", None),
    "juridico": ("juridico", None),
    "otros": ("otro", "nuevo"),
    "otro": ("otro", "nuevo"),
    "sin estatus": ("otro", "nuevo"),
    "": ("otro", "nuevo"),
}

# Los que entran al pipeline al importarse. Descartado, Basura, Otros y Sin
# estatus se quedan sólo en el Directorio: lo llenarían de quien ya no sigue.
EN_PIPELINE = frozenset({"nuevo", "contactado", "activo", "futuro", "cerrado"})


def mapear_estatus(status: Optional[str]) -> tuple[str, Optional[str]]:
    """(tipo, etapa) de Cecil para un estatus de EasyBroker.

    Un estatus que la agencia inventó y no está en la tabla se trata como
    «Otros»: tipo otro, etapa nuevo (no se pierde: queda en eb_estatus)."""
    tipo, etapa = ESTATUS_EB.get(_clave(status), ("otro", "nuevo"))
    return tipo or "", etapa


def instante(valor: Any) -> Optional[datetime]:
    """ISO-8601 (con o sin zona) → datetime con zona, para comparar fechas
    que llegan en distinto huso (EasyBroker -06:00, Supabase +00:00)."""
    if not valor:
        return None
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def fecha_alta(c: dict) -> Optional[str]:
    """generated_at (el día que llegó el lead, editable por el agente) manda
    sobre created_at (el día que se capturó)."""
    return c.get("generated_at") or c.get("created_at") or None


def correo_agente(c: dict) -> str:
    """Correo del agente asignado, venga del detalle de la API pública
    (agent.email) o del conector (assigned_to.email)."""
    for llave in ("assigned_to", "agent"):
        ag = c.get(llave)
        if isinstance(ag, dict) and ag.get("email"):
            return str(ag["email"]).strip().lower()
    return ""


def nombre_agente(c: dict) -> str:
    for llave in ("assigned_to", "agent"):
        ag = c.get(llave)
        if isinstance(ag, dict):
            nm = ag.get("full_name") or ag.get("name")
            if nm:
                return str(nm)
        elif isinstance(ag, str) and ag.strip():
            return ag
    return ""


def resolver_agente(c: dict, mapa: Optional[dict]) -> Optional[str]:
    """user_id del agente de Cecil: primero por correo, luego por nombre."""
    if not mapa:
        return None
    em = correo_agente(c)
    if em and em in mapa.get("por_email", {}):
        return mapa["por_email"][em]
    nrm = mapa.get("_nrm") or _clave
    nm = nrm(nombre_agente(c))
    if nm and nm in mapa.get("por_nombre", {}):
        return mapa["por_nombre"][nm]
    return None


_PROB = {"low": "baja", "medium": "media", "high": "alta"}


def _tel_wa(c: dict) -> tuple[str, str]:
    tel, wa = "", ""
    for p in (c.get("phones") or []):
        num = re.sub(r"[^+\d]", "", p.get("phone") or "")
        if not num:
            continue
        t = (p.get("type") or "").lower()
        if t == "whatsapp" and not wa:
            wa = num
        if not tel or t in ("mobile", "whatsapp"):
            tel = num
    if not tel and c.get("phone"):
        tel = re.sub(r"[^+\d]", "", str(c["phone"]))
    return tel[:20], wa[:20]


def _first_email(c: dict) -> str:
    for e in (c.get("emails") or []):
        if e.get("email"):
            return e["email"].strip().lower()[:120]
    if isinstance(c.get("email"), str) and c["email"].strip():
        return c["email"].strip().lower()[:120]
    return ""


def mapear_contacto(c: dict) -> dict:
    """Campos de Cecil que salen de un contacto de EasyBroker."""
    nombre = (c.get("full_name")
              or " ".join(x for x in [c.get("first_name"), c.get("last_name")] if x)
              or "").strip()[:120]
    tel, wa = _tel_wa(c)
    tel = normalize_phone_mx(tel) if tel else tel
    wa = normalize_phone_mx(wa) if wa else wa
    dirs = c.get("addresses") or []
    dom = dirs[0] if dirs else {}
    tipo, etapa = mapear_estatus(c.get("status"))
    return {
        "nombre": nombre,
        "telefono": tel,
        "wa": wa,
        "email": _first_email(c),
        "empresa": (c.get("company") or "")[:120],
        "notas": (c.get("private_description") or "")[:2000],
        "etiquetas": [t for t in (c.get("tags") or []) if t][:40],
        "fuente": (c.get("source") or None),
        "probabilidad": _PROB.get((c.get("probability") or "").lower()),
        "calle": (dom.get("street") or "")[:160],
        "mpio": (dom.get("city") or "")[:80],
        "cp": (dom.get("postal_code") or "")[:12],
        # Migración completa
        "eb_id": str(c["id"]) if c.get("id") is not None else "",
        "eb_estatus": (c.get("status") or "Sin estatus").strip()[:60],
        "tipo": tipo,
        "estatus": etapa or "",
        "fecha_alta": fecha_alta(c) or "",
    }


def fila_nueva(m: dict, *, org_id: Optional[str], user_id: str, agente_uid: Optional[str],
               ahora: str, contacto_id: str) -> dict:
    """Fila para insertar un contacto nuevo (sin vacíos)."""
    fila = {
        "id": contacto_id,
        "user_id": agente_uid or user_id,
        "asignado_a": agente_uid,
        "org_id": org_id,
        "created_at": m.get("fecha_alta") or ahora,
        "updated_at": ahora,
        **{k: v for k, v in m.items() if k != "fecha_alta"},
    }
    fila["tipo"] = m.get("tipo") or "otro"
    fila["es_potencial"] = _clave(m.get("eb_estatus")) in EN_PIPELINE
    fila["nombre"] = m["nombre"] or "Sin nombre"
    if fila.get("estatus"):
        fila["etapa_cambiada_en"] = fila["created_at"]
    return {k: v for k, v in fila.items() if v not in ("", None, [])}


CAMPOS_RELLENO = ("nombre", "telefono", "email", "wa", "empresa", "notas", "fuente",
                  "probabilidad", "calle", "mpio", "cp")


def nombre_real(nombre: Any) -> bool:
    """¿Es el nombre de alguien? No lo es un teléfono, un emoji ni un genérico."""
    n = _clave(nombre)
    return (len(re.findall(r"[^\W\d_]", n)) >= 2 and "@" not in n
            and n not in ("sin nombre", "contacto", "lead whatsapp", "no tenemos su nombre"))


def conviene_nombre_eb(existente: dict, nombre_eb: str) -> bool:
    """El nombre que el equipo escribió en EasyBroker manda sobre el que dejó
    WhatsApp (siempre en MAYÚSCULAS). Se respeta el de Cecil si alguien lo
    corrigió o si es el mismo nombre más completo."""
    actual = existente.get("nombre")
    if not nombre_real(nombre_eb) or existente.get("name_source") == "manual" or actual == nombre_eb:
        return False
    if not nombre_real(actual):
        return True
    if "WhatsApp 2.0" not in (existente.get("etiquetas") or []) or (existente.get("eb_id") and actual != actual.upper()):
        return False
    return not set(_clave(nombre_eb).split()) <= set(_clave(actual).split())


def parche_existente(existente: dict, m: dict, agente_uid: Optional[str], ahora: str) -> dict:
    """Qué cambiar en un contacto que ya estaba en Cecil.

    No pisa lo trabajado en Cecil: sólo llena vacíos y suma etiquetas. Lo de
    la migración (eb_id, eb_estatus) siempre se actualiza; la etapa y el tipo
    sólo si el contacto no tenía, o si tenía el «otro» genérico que puso un
    importador anterior; la fecha de alta sólo se adelanta (nunca se atrasa);
    el agente sólo si no tenía."""
    patch: dict = {}
    for campo in CAMPOS_RELLENO:
        if not existente.get(campo) and m.get(campo):
            patch[campo] = m[campo]
    if conviene_nombre_eb(existente, m.get("nombre") or ""):
        patch["nombre"] = m["nombre"]
    if m.get("etiquetas"):
        prev = existente.get("etiquetas") or []
        union = list(dict.fromkeys([*prev, *m["etiquetas"]]))
        if union != prev:
            patch["etiquetas"] = union
    for campo in ("eb_id", "eb_estatus"):
        if m.get(campo) and existente.get(campo) != m[campo]:
            patch[campo] = m[campo]
    if m.get("tipo") and existente.get("tipo") in (None, "", "otro") and existente.get("tipo") != m["tipo"]:
        patch["tipo"] = m["tipo"]
    if m.get("estatus") and not existente.get("estatus"):
        patch["estatus"] = m["estatus"]
    alta = m.get("fecha_alta")
    d_alta, d_prev = instante(alta), instante(existente.get("created_at"))
    if d_alta and (d_prev is None or d_alta < d_prev):
        patch["created_at"] = alta
    if agente_uid and not existente.get("asignado_a"):
        patch["asignado_a"] = agente_uid
    if patch:
        patch["updated_at"] = ahora
    return patch
