"""Contexto para que Recepción entienda de qué le hablan, con todo lo que Meta manda.

- Mensaje citado ("responder" a un mensaje): Meta manda el id del mensaje
  citado. Si Broquer lo tiene (lo mandó la IA, el asesor o viene del historial
  previo), la IA ve el texto. Si no lo tiene —una publicación en un grupo o un
  estado, que Meta NUNCA comparte con ningún sistema— la IA sabe que el
  cliente responde a algo del asesor que ella no puede ver, y no lo trata
  como prospecto nuevo.
- Anuncio de Facebook/Instagram (click-to-WhatsApp): Meta manda de qué anuncio
  llegó; la IA atiende sobre ESE anuncio.
- Historial previo: al conectar un número con la app de WhatsApp Business,
  Meta manda los chats que ya tenía (hasta 6 meses). Se guardan aparte (no
  llenan la bandeja) y la IA los lee antes de contestar.
- Ecos del celular del asesor: documentos y fotos con su nombre o pie; los
  mensajes borrados y las reacciones no se guardan como si fueran texto.
"""
from __future__ import annotations

from datetime import datetime, timezone

CITA_DESCONOCIDA = ("↪ Respondiendo a una publicación o mensaje tuyo que Broquer no puede ver "
                    "(de un grupo, de tu estado o de antes de conectar el número)")
MAX_HISTORIAL_HILO = 60
MAX_HISTORIAL_PROMPT = 30

REGLAS_CONTEXTO = (
    "LEE EL CONTEXTO ANTES DE CONTESTAR — REGLAS DURAS:\n"
    "- Lee TODO el historial (y la conversación previa si viene arriba). Si el asesor ya estaba atendiendo "
    "o ya le mandó algo, continúa desde ahí: no te vuelvas a presentar, no reinicies la plática y no "
    "vuelvas a preguntar lo que ya se sabe.\n"
    "- Un mensaje que empieza con '↪ Respondiendo a «…»' es una respuesta citando ese mensaje: contesta "
    "sobre ESO.\n"
    "- Si empieza con '↪ Respondiendo a una publicación o mensaje tuyo que Broquer no puede ver', la "
    "persona contesta a algo que publicó el asesor (en un grupo o en su estado). NO es una solicitud nueva "
    "de cero: no le hagas preguntas de calificación. Contesta corto y amable, y pregúntale de qué propiedad "
    "o publicación se trata (o pídele que te la comparta). El sistema ya le avisó al asesor.\n"
    "- Si empieza con '📣 Llegó desde tu anuncio', atiende sobre ese anuncio en concreto.\n"
    "- Mensajes cortos como 'gracias', 'ok' o '👍' después de que el asesor mandó algo: contesta breve y "
    "cordial, sin preguntas nuevas.\n"
)


def _digitos(v) -> str:
    return "".join(ch for ch in str(v or "") if ch.isdigit())


def _mismo_numero(a, b) -> bool:
    a, b = _digitos(a), _digitos(b)
    return bool(a and b) and a[-10:] == b[-10:]


def _corto(t: str, n: int = 160) -> str:
    t = " ".join(str(t or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def resumen_de_mensaje(m: dict) -> str | None:
    """Texto legible de un mensaje de Meta (eco, historial). None = no se guarda."""
    tipo = m.get("type")
    if tipo in ("revoke", "reaction", "unsupported", "ephemeral", "system", "request_welcome"):
        return None
    if tipo == "text":
        return (m.get("text") or {}).get("body") or None
    if tipo in ("image", "video", "document", "audio", "sticker"):
        d = m.get(tipo) or {}
        nombre = {"image": "foto", "video": "video", "document": "documento", "audio": "audio",
                  "sticker": "sticker"}[tipo]
        detalle = " ".join(x for x in [d.get("filename"), d.get("caption")] if x).strip()
        return f"[{nombre}] {detalle}".strip()
    if tipo == "location":
        loc = m.get("location") or {}
        return "[ubicación] " + " · ".join(str(x) for x in [loc.get("name"), loc.get("address")] if x)
    if tipo == "contacts":
        return "[tarjeta de contacto]"
    if tipo in ("interactive", "button", "template"):
        return ((m.get("button") or {}).get("text")
                or ((m.get("interactive") or {}).get("button_reply") or {}).get("title")
                or ((m.get("interactive") or {}).get("list_reply") or {}).get("title")
                or "[mensaje con botones]")
    return f"[{tipo or 'mensaje'}]"


def texto_de_eco(eco: dict) -> str | None:
    """Lo que el asesor mandó desde su celular, como lo debe leer la IA."""
    r = resumen_de_mensaje(eco)
    if r is None:
        return None
    if eco.get("type") != "text":
        return r + " (enviado por el asesor desde su celular)"
    return r


def reaccion(msg: dict) -> str | None:
    if msg.get("type") != "reaction":
        return None
    emoji = (msg.get("reaction") or {}).get("emoji")
    return f"[reaccionó con {emoji}]" if emoji else "[quitó su reacción]"


def anuncio(msg: dict) -> tuple[str, str] | None:
    """(nota para el chat, contexto para la IA) si llegó desde un anuncio o publicación."""
    ref = msg.get("referral") or {}
    if not ref:
        return None
    origen = "anuncio" if ref.get("source_type") == "ad" else "publicación"
    partes = [ref.get("headline"), ref.get("body")]
    detalle = " — ".join(_corto(p, 300) for p in partes if p)
    nota = f"📣 Llegó desde tu {origen}" + (f": {detalle}" if detalle else "")
    if ref.get("source_url"):
        nota += f" ({ref['source_url']})"
    ctx = (f"Este prospecto escribió desde tu {origen} de Facebook/Instagram"
           + (f": «{detalle}»" if detalle else "") + ". Atiéndelo sobre ESA propiedad o promoción en concreto; "
           "no le preguntes qué busca como si no supieras de dónde viene.")
    return nota, ctx


async def cita(msg: dict, numero: dict, *, sb_get) -> tuple[str | None, bool]:
    """(línea a anteponer, ¿la cita es algo que Broquer no puede ver?)."""
    ctx = msg.get("context") or {}
    citado_id = ctx.get("id")
    if not citado_id or ctx.get("forwarded") or ctx.get("frequently_forwarded"):
        return None, False
    filas = await sb_get("wa2_mensajes", {"wa_message_id": f"eq.{citado_id}", "select": "body,sender",
                                          "limit": "1"})
    if not filas:
        filas = await sb_get("wa2_historial", {"numero_id": f"eq.{numero['id']}", "wa_message_id": f"eq.{citado_id}",
                                               "select": "body", "limit": "1"})
    if filas and filas[0].get("body"):
        return f"↪ Respondiendo a «{_corto(filas[0]['body'])}»", False
    return CITA_DESCONOCIDA, True


def filas_de_historial(numero: dict, bloque: dict) -> list[dict]:
    """Mensajes previos (webhook `history`) listos para `wa2_historial`."""
    filas = []
    negocio = numero.get("display_number") or ""
    for hilo in bloque.get("threads") or []:
        wa_id = _digitos(hilo.get("id"))
        if not wa_id:
            continue
        mensajes = sorted(hilo.get("messages") or [], key=lambda m: int(m.get("timestamp") or 0))
        for m in mensajes[-MAX_HISTORIAL_HILO:]:
            cuerpo = resumen_de_mensaje(m)
            if not cuerpo or not m.get("id"):
                continue
            try:
                cuando = datetime.fromtimestamp(int(m.get("timestamp") or 0), timezone.utc).isoformat()
            except Exception:
                continue
            filas.append({"user_id": numero["user_id"], "numero_id": numero["id"], "wa_id": wa_id,
                          "wa_message_id": m["id"],
                          "direction": "out" if _mismo_numero(m.get("from"), negocio) else "in",
                          "body": cuerpo[:2000], "created_at": cuando})
    return filas


async def historial_previo(numero_id: str, wa_id: str, *, sb_get) -> str:
    """Bloque de la conversación previa a Broquer para el prompt ('' si no hay)."""
    from core.telefonos import variantes_wa
    variantes = variantes_wa(wa_id) or [wa_id]
    filas = await sb_get("wa2_historial", {"numero_id": f"eq.{numero_id}",
                                           "wa_id": f"in.({','.join(variantes)})",
                                           "select": "direction,body,created_at",
                                           "order": "created_at.desc", "limit": str(MAX_HISTORIAL_PROMPT)})
    if not filas:
        return ""
    lineas = [("Asesor" if f.get("direction") == "out" else "Cliente") + ": " + _corto(f.get("body"), 400)
              for f in reversed(filas)]
    return ("CONVERSACIÓN PREVIA con esta persona (de antes de conectar Broquer; el asesor ya la conoce):\n"
            + "\n".join(lineas) + "\n")
