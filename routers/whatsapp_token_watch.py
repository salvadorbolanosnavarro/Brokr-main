"""Watch the expiry date of each WhatsApp number's Meta connection.

Meta's connection (access token) of a number can expire, typically 60 days
after connecting. Broquer stored the date but never looked at it, so when it
expired nothing warned anyone: Recepción's replies, the inbox and photos or
voice notes from clients silently stopped working until a send failed.

Once a day this checks every number: a week before expiry it sends a push so
the advisor reconnects in time, and once expired it marks the number as
disconnected (the WhatsApp page then shows the warning on that number).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging

from fastapi import APIRouter

from core.config import settings
from routers.whatsapp_data import sb_get, sb_patch

try:
    from push import enviar_push
except Exception:  # pragma: no cover
    async def enviar_push(*args, **kwargs):
        return False


log = logging.getLogger("broquer.whatsapp2")
router = APIRouter()
AVISO_DIAS = 7


def _fecha(valor: str | None) -> datetime | None:
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)


def accion_para(numero: dict, ahora: datetime) -> str | None:
    """'vencido', 'por_vencer' or None for one number."""
    vence = _fecha(numero.get("token_expires_at"))
    if not vence:
        return None
    if vence <= ahora:
        return None if numero.get("token_valido") is False else "vencido"
    if vence - ahora <= timedelta(days=AVISO_DIAS):
        return "por_vencer"
    return None


async def revisar_vencimientos(ahora: datetime | None = None) -> int:
    ahora = ahora or datetime.now(timezone.utc)
    numeros = await sb_get("wa2_numeros", {
        "select": "id,user_id,alias,display_number,token_expires_at,token_valido"})
    avisos = 0
    for numero in numeros:
        accion = accion_para(numero, ahora)
        if not accion:
            continue
        nombre = numero.get("alias") or numero.get("display_number") or "tu número"
        if accion == "vencido":
            await sb_patch("wa2_numeros", {"id": f"eq.{numero['id']}"},
                           {"token_valido": False, "token_error_at": ahora.isoformat()})
            titulo = f"WhatsApp {nombre} se desconectó"
            texto = ("Venció su conexión con Meta: Recepción ya no puede contestar ni se guardan "
                     "fotos o notas de voz. Entra a WhatsApp en Broquer y vuelve a conectarlo.")
        else:
            vence = _fecha(numero.get("token_expires_at"))
            titulo = f"WhatsApp {nombre} se va a desconectar"
            texto = (f"Su conexión con Meta vence el {vence:%d/%m/%Y}. Entra a WhatsApp en "
                     "Broquer y vuelve a conectarlo antes para que nada deje de llegar.")
        log.warning("Conexión de WhatsApp %s: %s", numero.get("id"), accion)
        try:
            await enviar_push(numero.get("user_id"), titulo, texto, datos={"tipo": "whatsapp"})
        except Exception as exc:  # pragma: no cover
            log.info("push de vencimiento no enviado: %s", exc)
        avisos += 1
    return avisos


async def _ciclo() -> None:
    while True:
        try:
            await revisar_vencimientos()
        except Exception as exc:
            log.error("Falló la revisión de vencimientos de WhatsApp: %s", exc)
        await asyncio.sleep(24 * 3600)


@router.on_event("startup")
async def _iniciar() -> None:
    # Manda push reales: igual que los recordatorios, sólo en UNA instancia.
    if not settings.reminders_enabled:
        return
    asyncio.create_task(_ciclo())
