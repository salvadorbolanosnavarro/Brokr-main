"""Remember why Meta rejected the last send and explain it in plain Spanish.

The automatic senders (Recepción, flujos, campañas, asesor) only get back a
wamid or None. Without this, a rejected message was stored as if it had gone
out and the inbox showed it as sent. The send functions record Meta's error
here (per asyncio task, so concurrent conversations never mix errors) and
guardar_mensaje reads it to mark the message as failed with a clear reason.
"""
from __future__ import annotations

from contextvars import ContextVar


_ultimo_error: ContextVar[dict | None] = ContextVar("wa2_ultimo_error_envio", default=None)

FALLA_GENERICA = "WhatsApp no aceptó este mensaje: el cliente no lo recibió."

_EXPLICACIONES = {
    190: "Este número perdió la conexión con Meta. Ve a WhatsApp → Números y vuelve a conectarlo.",
    102: "Este número perdió la conexión con Meta. Ve a WhatsApp → Números y vuelve a conectarlo.",
    131047: "Pasaron más de 24 horas desde el último mensaje del cliente. Para escribirle hay que usar una plantilla.",
    470: "Pasaron más de 24 horas desde el último mensaje del cliente. Para escribirle hay que usar una plantilla.",
    131026: "Este número no puede recibir mensajes (no tiene WhatsApp, o no aceptó las condiciones nuevas de WhatsApp).",
    131021: "No se puede mandar un mensaje al mismo número que lo envía.",
    131030: "Este número no está en la lista de prueba de Meta.",
    131031: "Meta bloqueó temporalmente la cuenta de WhatsApp de este número. Revisa tu Administrador comercial de Meta.",
    131042: "Meta rechazó el envío por un problema de pago en tu cuenta. Revisa el método de pago en tu Administrador comercial de Meta.",
    131049: "Meta decidió no entregar este mensaje para cuidar la experiencia del cliente (le llegaron muchos mensajes de empresas). Intenta más tarde.",
    131050: "El cliente pidió dejar de recibir mensajes de marketing de este número.",
    131051: "WhatsApp no acepta este tipo de mensaje.",
    131052: "No se pudo descargar el archivo que mandó el cliente.",
    131053: "No se pudo subir el archivo: revisa que no sea muy pesado y que sea un formato que WhatsApp acepta.",
    131056: "Se mandaron demasiados mensajes seguidos a este cliente. Espera un momento y vuelve a intentar.",
    130429: "Se mandaron demasiados mensajes en poco tiempo desde este número. Espera un momento y vuelve a intentar.",
    131048: "Meta limitó los envíos de este número porque varios clientes lo bloquearon o reportaron.",
    368: "Meta bloqueó temporalmente este número por incumplir sus reglas.",
    133010: "Este número no está dado de alta en Meta. Vuelve a conectarlo desde WhatsApp → Números.",
    132000: "Los datos de la plantilla no coinciden con lo que Meta aprobó.",
    132001: "La plantilla no existe o todavía no está aprobada por Meta.",
    132005: "El texto de la plantilla quedó demasiado largo.",
    132007: "La plantilla no cumple las reglas de Meta.",
    132015: "La plantilla está pausada por Meta por baja calidad.",
    132016: "La plantilla fue desactivada por Meta.",
}


def explicar(error: dict | None) -> str:
    """Plain-Spanish reason for a Meta error ({code, message})."""
    if not error:
        return FALLA_GENERICA
    try:
        code = int(error.get("code")) if error.get("code") is not None else None
    except (TypeError, ValueError):
        code = None
    if code in _EXPLICACIONES:
        return _EXPLICACIONES[code]
    detalle = (error.get("message") or "").strip()
    return f"{FALLA_GENERICA} Meta respondió: {detalle}"[:300] if detalle else FALLA_GENERICA


def es_ventana_cerrada(error: dict | None) -> bool:
    return bool(error) and str(error.get("code")) in ("131047", "470")


def registrar_error(error: dict | None) -> None:
    _ultimo_error.set(error)


def limpiar_error() -> None:
    _ultimo_error.set(None)


def tomar_error() -> dict | None:
    """Return and clear the last send error of this task."""
    error = _ultimo_error.get()
    _ultimo_error.set(None)
    return error


def campos_de_envio(direction: str, sender: str, wamid: str | None) -> dict:
    """Status columns for a message about to be stored.

    Outgoing messages from Recepción or the advisor carry Meta's id when Meta
    accepted them. Without one, Meta rejected the send: store it as failed,
    with the reason, so the inbox never shows it as sent.
    """
    if direction != "out" or sender not in ("ia", "agente"):
        return {}
    if wamid:
        limpiar_error()
        return {"status": "enviado"}
    return {"status": "fallido", "entrega_error": explicar(tomar_error())}


# Meta reports each outgoing message as sent → delivered → read (or failed).
# Webhooks can arrive out of order, so a state only moves forward: the filter
# lists the states it may replace.
_AVANCE = {
    "sent": ("enviado", "(status.is.null)"),
    "delivered": ("entregado", "(status.is.null,status.eq.enviado)"),
    "read": ("leido", "(status.is.null,status.in.(enviado,entregado))"),
}


def cambio_por_acuse(acuse: dict) -> tuple[dict, dict] | None:
    """(filter params, body) to store one Meta status webhook, or None."""
    wamid = acuse.get("id")
    estado = acuse.get("status")
    if not wamid:
        return None
    filtro = {"wa_message_id": f"eq.{wamid}"}
    if estado == "failed":
        errores = acuse.get("errors") or [{}]
        error = errores[0] if errores else {}
        detalle = ((error.get("error_data") or {}).get("details")
                   or error.get("message") or error.get("title") or "")
        return filtro, {"status": "fallido",
                        "entrega_error": explicar({"code": error.get("code"), "message": detalle})}
    if estado in _AVANCE:
        nuevo, permitidos = _AVANCE[estado]
        return {**filtro, "or": permitidos}, {"status": nuevo}
    return None
