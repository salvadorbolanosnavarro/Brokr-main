"""Cómo le habla CeciliA a los colegas que le comparten propiedades por WhatsApp.

Regla del dueño (2026-12-08), solo en las cuentas con el alta automática
encendida (``wa2_cuenta_flags.auto_alta_colegas``, hoy únicamente
navarrodireccionmx@gmail.com):

  * Los colegas comparten propiedades para que el asesor se las ofrezca a sus
    clientes directos. NO se anuncian ni se publican en ningún lado y el colega
    no debe pensar que se hará. Al pedir datos se dice que son "para
    ofrecérsela / compartírsela / enviársela a mi cliente".
  * Hay palabras que NUNCA van en un mensaje a un colega (``PALABRAS_PROHIBIDAS``).
    Antes de mandarle algo se revisa: si trae alguna, se regenera una vez con
    la instrucción reforzada; si vuelve a fallar no se manda, el chat pasa a
    manual y se le avisa al asesor.
  * Si el colega pregunta si la vamos a anunciar o publicar, la respuesta es
    ``RESPUESTA_NO_PUBLICAMOS``.

Solo cambia lo que se le DICE al colega. Lo interno (notificaciones, notas y
pantallas del asesor) puede seguir diciendo "alta", "propiedad de colega", etc.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Awaitable, Callable

# Tal cual las pidió el dueño.
PALABRAS_PROHIBIDAS = (
    "dar de alta", "alta", "subir", "registrar", "capturar", "publicar", "anunciar", "promocionar",
    "difundir", "ficha", "listado", "sistema", "plataforma", "base de datos", "catálogo", "inventario",
    "cartera", "portal", "CRM",
)

# Cada palabra con sus formas comunes (sin acentos, en minúsculas). Los verbos
# se buscan por raíz: "súbela", "la publico", "anuncio", "registrada"...
_PATRONES: dict[str, str] = {
    "dar de alta": r"\b(?:dar|doy|dare|damos|darla|darlas|darlo|darlos|dando|dada|dadas|dado|dados)\s+de\s+alta\b",
    "alta": r"\baltas?\b",
    "subir": r"\bsub(?:ir\w*|[oei]|es|en|imos|id[oa]s?|iendo|el[oa]s?|amos)\b",
    "registrar": r"\bregistr\w*",
    "capturar": r"\bcaptur\w*",
    "publicar": r"\bpublic(?:ar|o|a|an|as|amos|ad[oa]s?|ando|aci\w*|ar\w+|ad\w*)\b|\bpubliqu\w*",
    "anunciar": r"\banunci\w*",
    "promocionar": r"\bpromocion\w*",
    "difundir": r"\bdifund\w*|\bdifusion\w*",
    "ficha": r"\bfichas?\b",
    "listado": r"\blistad[oa]s?\b",
    "sistema": r"\bsistemas?\b",
    "plataforma": r"\bplataformas?\b",
    "base de datos": r"\bbases?\s+de\s+datos\b",
    "catálogo": r"\bcatalogos?\b",
    "inventario": r"\binventarios?\b",
    "cartera": r"\bcarteras?\b",
    "portal": r"\bportal(?:es)?\b",
    "CRM": r"\bcrm\b",
}
_REGEX = {palabra: re.compile(p) for palabra, p in _PATRONES.items()}

RESPUESTA_NO_PUBLICAMOS = ("No, para nada. Es solo para ofrecérsela directamente a mi cliente; "
                           "no la publicamos en ningún lado.")

MENSAJE_CONFIRMACION = "Perfecto, con esto ya se la puedo compartir a mi cliente. ¡Gracias!"

INSTRUCCION_COLEGAS = (
    "COLEGAS QUE COMPARTEN PROPIEDADES — REGLAS DURAS:\n"
    "- Los colegas te comparten propiedades para que el agente se las ofrezca a sus clientes directos. "
    "Nosotros NO anunciamos ni publicamos propiedades de colegas en ningún lado, y el colega no debe "
    "pensar que lo haremos. Cuando pidas datos, siempre di que los necesitas para compartírsela o "
    "enviársela a tu cliente.\n"
    "- En un mensaje a un colega NUNCA uses estas palabras (ni sus variantes): "
    + ", ".join(PALABRAS_PROHIBIDAS) + ".\n"
    "- Ejemplos correctos: \"¡Gracias por compartirla! Para poder ofrecérsela a mi cliente me faltan la "
    "colonia y los m² de construcción. ¿Me los pasas?\" · \"Para enviársela a mi cliente me ayudarías con "
    "unas fotos más del interior.\" · \"Perfecto, con esto ya se la puedo compartir a mi cliente. ¡Gracias!\"\n"
    "- Si el colega pregunta si la vamos a anunciar, publicar o poner en algún lado, contesta claro y corto: "
    f"\"{RESPUESTA_NO_PUBLICAMOS}\" Nunca prometas ni insinúes que se va a publicar.\n"
)

INSTRUCCION_REFORZADA = (
    "(Mensaje del sistema, no del colega) Tu respuesta anterior usaba palabras que NO se le dicen a un "
    "colega: {palabras}. Reescríbela con el mismo sentido sin ninguna de estas palabras ni sus variantes: "
    + ", ".join(PALABRAS_PROHIBIDAS) + ". Recuerda: la propiedad es solo para ofrecérsela directamente a "
    "nuestro cliente; no se anuncia ni se publica en ningún lado. Respeta el mismo formato de antes."
)


def _plano(t: str) -> str:
    t = unicodedata.normalize("NFD", str(t or ""))
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower()


# Frases que el dueño dictó tal cual y que sí se valen, aunque traigan una
# raíz prohibida (es la negación que el colega necesita oír).
_FRASES_PERMITIDAS = ("no la publicamos en ningun lado",)


def palabras_prohibidas(texto: str | None) -> list[str]:
    """Las palabras prohibidas que trae el texto (en el orden de la lista del dueño)."""
    plano = _plano(texto or "")
    for frase in _FRASES_PERMITIDAS:
        plano = plano.replace(frase, " ")
    return [p for p, rx in _REGEX.items() if rx.search(plano)]


def es_limpio(texto: str | None) -> bool:
    return not palabras_prohibidas(texto)


_VERBO_PUBLICAR = re.compile(
    r"\b(?:sub(?:ir\w*|[eo]n?|es|imos|el[oa]s?)|public\w*|publiqu\w*|anunci\w*|promocion\w*|difund\w*)\b")
_LUGAR_PUBLICAR = re.compile(
    r"\b(?:en|a)\s+(?:(?:sus?|tus?|el|la|los|las)\s+)?(?:portal(?:es)?|redes(?:\s+sociales)?|facebook|instagram|"
    r"marketplace|inmuebles\s*24|lamudi|vivanuncios|easy\s*broker|mercado\s*libre|pagina(?:\s+web)?|web)\b")
_PREGUNTA = re.compile(r"[?¿]|\b(?:van|vas|va|piensan|pueden|puedes)\s+a\b")


def pregunta_si_publicamos(texto: str | None) -> bool:
    """¿El colega pregunta si la vamos a anunciar / publicar / subir a portales?"""
    plano = _plano(texto or "")
    if not plano or plano.startswith("["):
        return False
    return bool(_VERBO_PUBLICAR.search(plano) or _LUGAR_PUBLICAR.search(plano)) and bool(_PREGUNTA.search(plano))


async def mensaje_seguro(texto: str, regenerar: Callable[[str], Awaitable[str | None]]) -> tuple[str | None, list[str]]:
    """Filtro antes de enviar a un colega.

    Si ``texto`` está limpio, se regresa tal cual. Si trae palabras prohibidas
    se llama UNA vez a ``regenerar(instruccion_reforzada)``; si el nuevo texto
    también falla (o no hay), regresa ``(None, palabras)``: no se manda.
    """
    malas = palabras_prohibidas(texto)
    if not malas:
        return texto, []
    try:
        otro = await regenerar(INSTRUCCION_REFORZADA.format(palabras=", ".join(malas)))
    except Exception:
        otro = None
    malas2 = palabras_prohibidas(otro) if otro else malas
    if otro and not malas2:
        return otro, []
    return None, sorted(set(malas) | set(malas2), key=list(_PATRONES).index)


async def bloquear_y_avisar(*, user_id: str, contacto_id: str | None, conversacion_id: str | None,
                            quien: str, palabras: list[str], sb_patch, enviar_push,
                            guardar_nota=None) -> None:
    """El mensaje no pasó el filtro dos veces: no se manda, el chat queda manual y se avisa."""
    if conversacion_id:
        await sb_patch("wa2_conversaciones", {"id": f"eq.{conversacion_id}"},
                       {"ai_enabled": False, "ia_modo": "off"})
    lista = ", ".join(f"\"{p}\"" for p in palabras)
    if guardar_nota and contacto_id and conversacion_id:
        try:
            await guardar_nota(user_id, contacto_id, conversacion_id,
                               f"⏸️ CeciliA no le mandó su respuesta a {quien}: usaba palabras que no se le "
                               f"dicen a un colega ({lista}) y al reescribirla siguió igual. El chat quedó "
                               "en manual: contéstale tú.")
        except Exception:
            pass
    await enviar_push(user_id, f"CeciliA no le contestó a {quien}",
                      f"Su mensaje usaba palabras que no se le dicen a un colega ({lista}). "
                      "El chat quedó en manual: contéstale tú.",
                      datos={"tipo": "whatsapp", "conversation_id": conversacion_id})


__all__ = [
    "PALABRAS_PROHIBIDAS", "RESPUESTA_NO_PUBLICAMOS", "MENSAJE_CONFIRMACION", "INSTRUCCION_COLEGAS",
    "INSTRUCCION_REFORZADA", "palabras_prohibidas", "es_limpio", "pregunta_si_publicamos",
    "mensaje_seguro", "bloquear_y_avisar",
]
