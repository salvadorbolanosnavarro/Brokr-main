"""Cuándo un chat de WhatsApp entra al pipeline.

Un chat nuevo crea su contacto con la etiqueta «Por calificar» y sin marcarlo
como potencial: se ve en Chats, en Buzón y en Contactos, pero no en el pipeline.
Entra como «Nuevo» al calificarse: Cecilia (o el agente) lo pone Tibio o
Caliente, o avanza de etapa (por ejemplo, una cita). El agente también puede
marcarlo a mano como potencial. La etiqueta se quita al entrar, así que si
después alguien lo saca del pipeline no vuelve solo.
"""
from __future__ import annotations

import logging

log = logging.getLogger("broquer.whatsapp2")

POR_CALIFICAR = "Por calificar"
_TEMPERATURAS = {"caliente", "tibio"}
_ETAPAS_SIN_CALIFICAR = {"", "nuevo", "propietario", "colega", "descartado", "perdido"}


def _t(v) -> str:
    return str(v or "").strip().lower()


def calificado(contacto_wa2: dict | None) -> bool:
    c = contacto_wa2 or {}
    return _t(c.get("temperatura")) in _TEMPERATURAS or _t(c.get("etapa")) not in _ETAPAS_SIN_CALIFICAR


def cambios_por_calificar(contacto_wa2: dict | None, fila_crm: dict | None) -> dict:
    """Lo que hay que cambiarle al contacto del CRM; vacío si no toca entrar."""
    etiquetas = (fila_crm or {}).get("etiquetas") or []
    if POR_CALIFICAR not in etiquetas or not calificado(contacto_wa2):
        return {}
    return {"es_potencial": True, "etiquetas": [e for e in etiquetas if e != POR_CALIFICAR]}


async def calificar_en_crm(contacto_id: str, *, sb_get, sb_patch) -> None:
    """Tras un cambio de temperatura o etapa del chat. Nunca detiene la acción."""
    try:
        chats = await sb_get("wa2_contactos", {"id": f"eq.{contacto_id}",
                                               "select": "temperatura,etapa,contacto_crm_id", "limit": "1"})
        crm_id = chats[0].get("contacto_crm_id") if chats else None
        if not crm_id or not calificado(chats[0]):
            return
        filas = await sb_get("contactos", {"id": f"eq.{crm_id}", "select": "etiquetas", "limit": "1"})
        cambios = cambios_por_calificar(chats[0], filas[0] if filas else None)
        if cambios:
            await sb_patch("contactos", {"id": f"eq.{crm_id}"}, cambios)
    except Exception as exc:
        log.warning("No se pudo pasar al pipeline el chat %s: %s", contacto_id, type(exc).__name__)
