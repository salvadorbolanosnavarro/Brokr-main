"""Audit log of every name or temperature change the AI makes on a contact.

Each row keeps the value before and after and the WhatsApp message that
caused it, so the advisor can see why it happened and undo it with one click
from the contact's card.
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging

from fastapi import APIRouter, HTTPException, Request

from routers.whatsapp_access import _ids_visibles, _require_user
from routers.whatsapp_data import sb_get, sb_patch, sb_post
from routers.whatsapp_utils import in_filter as _in_filter


log = logging.getLogger("broquer.whatsapp2")
router = APIRouter(prefix="/whatsapp2", tags=["whatsapp2"])
CAMPOS = ("nombre", "temperatura")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def registrar_cambio_ia(sb_post_fn, *, user_id: str, contacto: dict, campo: str,
                              antes, despues, item: dict, log=log) -> None:
    """Store one AI change. Never breaks the reply if the table is missing."""
    if campo not in CAMPOS:
        return
    try:
        await sb_post_fn("wa2_cambios_ia", {
            "user_id": contacto.get("user_id") or user_id,
            "wa2_contacto_id": contacto.get("id") or item.get("contacto_id"),
            "contacto_crm_id": contacto.get("contacto_crm_id"),
            "conversacion_id": item.get("conversacion_id"),
            "campo": campo,
            "valor_anterior": None if antes is None else str(antes),
            "valor_nuevo": None if despues is None else str(despues),
            "mensaje_wamid": item.get("wa_message_id"),
            "mensaje_texto": (item.get("texto") or "")[:1000],
            "created_at": _now(),
        })
    except Exception as exc:  # pragma: no cover
        log.warning("No se pudo registrar el cambio de la IA (%s): %s", campo, exc)


@router.get("/cambios-ia")
async def listar_cambios_ia(request: Request, contacto_crm_id: str | None = None,
                            wa2_contacto_id: str | None = None):
    user_id = await _require_user(request)
    ids = await _ids_visibles(user_id)
    if not contacto_crm_id and not wa2_contacto_id:
        raise HTTPException(status_code=400, detail="Falta el contacto.")
    params = {"user_id": _in_filter(ids), "select": "*", "order": "created_at.desc", "limit": "50"}
    if contacto_crm_id:
        params["contacto_crm_id"] = f"eq.{contacto_crm_id}"
    else:
        params["wa2_contacto_id"] = f"eq.{wa2_contacto_id}"
    return {"cambios": await sb_get("wa2_cambios_ia", params)}


@router.post("/cambios-ia/{cambio_id}/revertir")
async def revertir_cambio_ia(cambio_id: str, request: Request):
    user_id = await _require_user(request)
    ids = await _ids_visibles(user_id)
    filas = await sb_get("wa2_cambios_ia", {"id": f"eq.{cambio_id}", "user_id": _in_filter(ids),
                                            "select": "*", "limit": "1"})
    if not filas:
        raise HTTPException(status_code=404, detail="No encontré ese cambio.")
    cambio = filas[0]
    if cambio.get("revertido_at"):
        return {"ok": True, "ya_revertido": True}
    antes = cambio.get("valor_anterior")
    if cambio["campo"] == "nombre":
        await sb_patch("wa2_contactos", {"id": f"eq.{cambio['wa2_contacto_id']}"},
                       {"nombre": antes, "nombre_chat": None, "name_source": "manual" if antes else None,
                        "updated_at": _now()})
        # The CRM only took the name when it had none: give it back the same way.
        if cambio.get("contacto_crm_id") and cambio.get("valor_nuevo"):
            crm = await sb_get("contactos", {"id": f"eq.{cambio['contacto_crm_id']}",
                                             "select": "nombre,telefono", "limit": "1"})
            if crm and (crm[0].get("nombre") or "").strip().upper() == cambio["valor_nuevo"].strip().upper():
                await sb_patch("contactos", {"id": f"eq.{cambio['contacto_crm_id']}"},
                               {"nombre": (antes or crm[0].get("telefono") or "").upper(),
                                "updated_at": _now()})
    else:
        await sb_patch("wa2_contactos", {"id": f"eq.{cambio['wa2_contacto_id']}"},
                       {"temperatura": antes, "updated_at": _now()})
    await sb_patch("wa2_cambios_ia", {"id": f"eq.{cambio_id}"},
                   {"revertido_at": _now(), "revertido_por": user_id})
    return {"ok": True}
