"""Alta automática de propiedades que un colega comparte por WhatsApp.

Reglas del dueño (2026-12-04):
  * Solo corre en las cuentas con ``wa2_cuenta_flags.auto_alta_colegas = true``
    (hoy, únicamente navarrodireccionmx@gmail.com). En las demás no se crea
    nada en ``propiedades``.
  * Juntar antes de decidir: los mensajes de un mismo número se juntan en una
    "tanda" y no se evalúa nada hasta que pasan 15 minutos sin mensajes nuevos
    de ese número. Una tanda puede traer varias propiedades: cada una es un
    borrador distinto. Las fotos de fichas o flyers se leen con visión.
  * Solo se crea la propiedad si está completa (operación, tipo, precio,
    colonia, ciudad, m², recámaras y baños si es casa/depa, 5+ fotos subidas a
    Broquer, nombre y teléfono del colega). Si falta algo, el borrador queda
    en ``wa2_borradores_propiedad`` y Cecilia le manda al colega UN solo
    mensaje pidiendo exactamente lo que falta. A las 72 h sin completar pasa a
    "Propiedades de colegas por completar".
  * Lo que se le DICE al colega (2026-12-08): la propiedad es para ofrecérsela
    a un cliente directo, nunca para anunciarla ni publicarla. Todo mensaje al
    colega pasa por ``whatsapp_colegas_lenguaje`` (palabras prohibidas, una
    regeneración y, si no, chat manual + aviso). Lo interno no cambia.
  * El nombre del colega sale del CRM o del perfil de WhatsApp, NUNCA del
    texto del mensaje. El teléfono es su número de WhatsApp a 10 dígitos.
  * Antes de crear se busca un duplicado (tipo, colonia, precio ±5 %, m²,
    fotos parecidas); si existe, se agrega al colega como corredor adicional.
"""
from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import io
import json
import re
import unicodedata
from typing import Any, Awaitable, Callable

from core.alcance_datos import fijar_usuario
from routers.whatsapp_colegas_lenguaje import (
    MENSAJE_CONFIRMACION, RESPUESTA_NO_PUBLICAMOS, bloquear_y_avisar, mensaje_seguro, pregunta_si_publicamos,
)
from routers.whatsapp_identidad import clase_de_contacto, nombre_crm

ESPERA_TANDA = timedelta(minutes=15)
PLAZO_COLEGA = timedelta(hours=72)
MIN_FOTOS = 5
MAX_IMAGENES_IA = 30
VENTANA_WHATSAPP = timedelta(hours=23)
DESCRIPCION_PRIVADA = "Alta automática desde WhatsApp. Datos de tercero sin verificar."
AUTOR = "Cecilia"

_MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
_TIPOS_CON_RECAMARAS = ("casa", "departamento", "depa", "residencia", "townhouse", "villa", "duplex", "dúplex")
_TIPOS_TERRENO = ("terreno", "lote", "predio")
# Contactos que WhatsApp creó solos (o sin tipo útil): se vuelven "colega"
# cuando resulta que comparten inventario. Un tipo puesto a mano se respeta.
_TIPOS_AUTOMATICOS = {"", "otro", "prospecto", "comprador"}


# ─────────────────────────────────────────────────────────────────────────
# Reglas puras (sin red ni base)
# ─────────────────────────────────────────────────────────────────────────

def _sin_acentos(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn")


def _norm(t) -> str:
    return re.sub(r"\s+", " ", _sin_acentos(str(t or "")).lower()).strip()


def fecha_corta(dt: datetime) -> str:
    """4 de diciembre de 2026 -> '4dic26'."""
    return f"{dt.day}{_MESES[dt.month - 1]}{dt.year % 100:02d}"


def telefono_legible(wa_id: str) -> str:
    """'5214431023624' -> '443 102 3624' (los 10 dígitos nacionales)."""
    d = re.sub(r"\D", "", str(wa_id or ""))[-10:]
    if len(d) < 10:
        return d
    return f"{d[:3]} {d[3:6]} {d[6:]}"


def nombre_del_colega(fila_crm: dict | None, contacto_wa2: dict | None) -> str:
    """CRM primero; si no, el nombre de perfil de WhatsApp. Nunca el texto."""
    crm = nombre_crm(fila_crm)
    if crm:
        return crm
    c = contacto_wa2 or {}
    if c.get("name_source") in (None, "", "whatsapp_profile", "crm", "manual"):
        nombre = (c.get("nombre") or "").strip()
        if nombre and not re.fullmatch(r"[\d\s+()-]+", nombre) and nombre != "Tú · Broq":
            return nombre
    return ""


def _num(v) -> float | None:
    if v in (None, "", "null"):
        return None
    try:
        n = float(str(v).replace(",", "").replace("$", "").strip())
        return n if n > 0 else None
    except Exception:
        return None


def _es_terreno(tipo: str) -> bool:
    return any(t in _norm(tipo) for t in _TIPOS_TERRENO)


def _lleva_recamaras(tipo: str) -> bool:
    return any(t in _norm(tipo) for t in _TIPOS_CON_RECAMARAS)


NOMBRE_FALTANTE = "tu nombre"


def faltantes(datos: dict, n_fotos: int, colega_nombre: str, colega_tel: str) -> list[str]:
    """Lo que le falta al borrador para poder darse de alta, en lenguaje de chat."""
    d = datos or {}
    falta: list[str] = []
    tipo = (d.get("tipo") or "").strip()
    if not tipo:
        falta.append("el tipo de inmueble")
    if _norm(d.get("operacion")) not in ("venta", "renta"):
        falta.append("si es venta o renta")
    if _num(d.get("precio")) is None:
        falta.append("el precio")
    if not (d.get("colonia") or "").strip():
        falta.append("la colonia")
    if not (d.get("ciudad") or "").strip():
        falta.append("la ciudad")
    if _es_terreno(tipo):
        if _num(d.get("m2_terreno")) is None:
            falta.append("los m² de terreno")
    elif _num(d.get("m2_terreno")) is None and _num(d.get("m2_construccion")) is None:
        falta.append("los m² de construcción")
    if _lleva_recamaras(tipo):
        if _num(d.get("recamaras")) is None:
            falta.append("las recámaras")
        if _num(d.get("banos")) is None:
            falta.append("los baños")
    if n_fotos < MIN_FOTOS:
        falta.append("fotos (al menos 5)" if n_fotos == 0 else
                     f"{MIN_FOTOS - n_fotos} foto{'s' if MIN_FOTOS - n_fotos > 1 else ''} más (necesito al menos 5)")
    if not colega_nombre:
        falta.append(NOMBRE_FALTANTE)
    if not colega_tel:
        falta.append("tu teléfono")
    return falta


def _enumera(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " y " + items[-1]


def _etiqueta_inmueble(d: dict) -> str:
    tipo = (d.get("tipo") or "propiedad").strip().lower()
    lugar = (d.get("colonia") or d.get("ciudad") or "").strip()
    return f"la {tipo}" if not lugar else f"la {tipo} en {lugar}"


def mensaje_faltantes(pendientes: list[tuple[dict, list[str]]], seguro: bool = False) -> str:
    """UN solo mensaje amable con lo que falta (de una o varias propiedades).

    Se le pide "para ofrecérsela a mi cliente": nunca "darla de alta" ni nada
    que suene a publicarla. ``seguro=True`` es la versión de respaldo cuando el
    filtro encuentra una palabra prohibida en un dato que mandó el colega (p. ej.
    una colonia "Portales"): nombra las propiedades por número, sin su ubicación.
    """
    pendientes = [(d, f) for d, f in pendientes if f]
    if not pendientes:
        return ""
    # El nombre es del colega, no de la propiedad: se pregunta una vez, al final y con cortesía.
    sin_nombre = any(NOMBRE_FALTANTE in f for _, f in pendientes)
    quien = " ¿Con quién tengo el gusto?" if sin_nombre else ""
    pendientes = [(d, [x for x in f if x != NOMBRE_FALTANTE]) for d, f in pendientes]
    pendientes = [(d, f) for d, f in pendientes if f]
    if not pendientes:
        return "¡Gracias por compartirla!" + quien
    if len(pendientes) == 1:
        falta = pendientes[0][1]
        cierre = "¿Me las pasas?" if all("foto" in x for x in falta) else "¿Me los pasas?"
        return (f"¡Gracias por compartirla! Para poder ofrecérsela a mi cliente me faltan {_enumera(falta)}. "
                f"{cierre}{quien}")
    partes = [f"de {f'la propiedad {i}' if seguro else _etiqueta_inmueble(d)}, {_enumera(f)}"
              for i, (d, f) in enumerate(pendientes, 1)]
    return ("¡Gracias por compartirlas! Para poder ofrecérselas a mi cliente me faltan: " + "; ".join(partes)
            + ". ¿Me los pasas?" + quien)


def notas_de_alta(fecha: datetime, nombre: str, telefono: str,
                  comision: str | None = None, condiciones: str | None = None) -> str:
    lineas = [f"{fecha_corta(fecha)}: {AUTOR} ", f"*Corredor: {nombre} - {telefono}"]
    if (comision or "").strip():
        lineas.append(f"*Comisión compartida: {comision.strip()}")
    if (condiciones or "").strip():
        lineas.append(f"*Condiciones: {condiciones.strip()}")
    return "\n".join(lineas)


def linea_corredor_adicional(nombre: str, telefono: str) -> str:
    return f"*Corredor adicional: {nombre} - {telefono}"


_TEL = re.compile(r"(?:\+?\d[\d\s().-]{7,}\d)")


def limpiar_descripcion(texto: str | None, nombre_colega: str = "") -> str:
    """Descripción pública: sin teléfonos ni el nombre del colega."""
    t = _TEL.sub("", texto or "")
    if nombre_colega:
        for parte in sorted({nombre_colega, *nombre_colega.split()}, key=len, reverse=True):
            if len(parte) >= 2:
                t = re.sub(r"(?<!\w)" + re.escape(parte) + r"(?!\w)", "", t, flags=re.IGNORECASE)
        t = re.sub(r"\b(informes|contacto|llamar|whats(app)?)\s+(con|al|a)?\s*(?=[.,;\n]|$)", "", t,
                   flags=re.IGNORECASE)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = t.strip(" \n,;:-")
    t = re.sub(r"[\s.]*\.$", ".", t)
    return t + ("." if t and not t.endswith((".", "!", "?")) else "")


_OFERTA = re.compile(
    r"\b(se\s+vende|se\s+renta|vendo|rento|en\s+venta|en\s+renta|venta|renta|comparto|compartida|"
    r"comisi[oó]n|disponible|precio|exclusiva|m2|m²|mts|metros|rec[aá]maras?|ba[ñn]os?|terreno|"
    r"construcci[oó]n|ficha)\b", re.IGNORECASE)
_BUSCA = re.compile(
    r"\b(busco|buscamos|buscando|solicitamos|necesito|me\s+interesa|est[aá]\s+disponible\?|"
    r"tienes\s+algo|tendr[aá]s|informes\s+de|cu[aá]nto\s+cuesta|qu[eé]\s+precio)\b|¿", re.IGNORECASE)
_PRECIO = re.compile(r"(\$\s?\d|\d\s?(mdp|millones|mill[oó]n|mil\b|k\b)|\d{1,3}(?:[,.]\d{3}){1,3})",
                     re.IGNORECASE)


def parece_propiedad_compartida(texto: str) -> bool:
    """¿Este texto es alguien OFRECIENDO un inmueble (no buscándolo)?

    Hace falta precio y al menos dos señales de oferta, y nada de lenguaje de
    búsqueda ("busco", "me interesa", preguntas). Así un comprador que dice
    "busco casa en venta de 2 millones" no abre un borrador.
    """
    t = texto or ""
    if t.startswith("["):          # [foto], [audio]...: lo decide la tanda
        return False
    if _BUSCA.search(t):
        return False
    return bool(_PRECIO.search(t)) and len(set(m.group(0).lower() for m in _OFERTA.finditer(t))) >= 2


def _cerca(a, b, tolerancia: float) -> bool:
    a, b = _num(a), _num(b)
    if a is None or b is None:
        return False
    return abs(a - b) <= tolerancia * max(a, b)


def _mismo_tipo(a, b) -> bool:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    alias = {"depa": "departamento", "depto": "departamento", "lote": "terreno"}
    a, b = alias.get(a, a), alias.get(b, b)
    return a == b or a in b or b in a


def _misma_colonia(a, b) -> bool:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    return a == b or a in b or b in a


def _m2_compatibles(d: dict, p: dict) -> bool:
    """m² parecidos (±10 %) donde ambos los tengan; si nadie los tiene, no estorban."""
    for campo in ("m2_construccion", "m2_terreno"):
        if _num(d.get(campo)) is not None and _num(p.get(campo)) is not None:
            if not _cerca(d.get(campo), p.get(campo), 0.10):
                return False
    return True


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def fotos_parecidas(nuevas: list[int], existentes: list[int], umbral: int = 8) -> bool:
    if not nuevas or not existentes:
        return False
    iguales = sum(1 for h in nuevas if any(hamming(h, e) <= umbral for e in existentes))
    return iguales >= min(2, len(nuevas), len(existentes))


def es_duplicado(d: dict, p: dict, hashes_nuevos: list[int] | None = None,
                 hashes_existentes: list[int] | None = None) -> bool:
    """Mismo tipo y precio ±5 %, y además (misma colonia con m² parecidos) o fotos parecidas."""
    if not _mismo_tipo(d.get("tipo"), p.get("tipo")):
        return False
    if not _cerca(d.get("precio"), p.get("precio"), 0.05):
        return False
    if _misma_colonia(d.get("colonia"), p.get("colonia")) and _m2_compatibles(d, p):
        return True
    return fotos_parecidas(hashes_nuevos or [], hashes_existentes or [])


def dhash(contenido: bytes) -> int | None:
    """Huella perceptual de 64 bits (dHash) para comparar fotos."""
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(contenido)).convert("L").resize((9, 8))
        px = list(img.tobytes())
        bits = 0
        for fila in range(8):
            for col in range(8):
                bits = (bits << 1) | (1 if px[fila * 9 + col] > px[fila * 9 + col + 1] else 0)
        return bits
    except Exception:
        return None


def reducir_imagen(contenido: bytes, lado: int = 1280) -> tuple[bytes, str]:
    """JPEG chico para la visión (más barato y bajo el tope de tamaño)."""
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(contenido))
        img = img.convert("RGB")
        img.thumbnail((lado, lado))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=82)
        return out.getvalue(), "image/jpeg"
    except Exception:
        return contenido, "image/jpeg"


def titulo_de(d: dict) -> str:
    tipo = (d.get("tipo") or "Propiedad").strip()
    tipo = tipo[:1].upper() + tipo[1:].lower()
    op = _norm(d.get("operacion")) or "venta"
    lugar = (d.get("colonia") or "").strip()
    return f"{tipo} en {op}" + (f" en {lugar}" if lugar else "")


def _money(n) -> str:
    try:
        return "$" + f"{int(round(float(n))):,}"
    except Exception:
        return ""


def es_foto(mensaje: dict) -> bool:
    return bool(mensaje.get("media_path")) and (mensaje.get("body") or "").lower().startswith("[foto")


def _ts(v) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────
# Visión: lee textos e imágenes de la tanda y separa las propiedades
# ─────────────────────────────────────────────────────────────────────────

PROMPT_EXTRACCION = """Eres Cecilia, asistente de una inmobiliaria en México. Un COLEGA (otro asesor \
inmobiliario) le mandó por WhatsApp una o varias propiedades: textos, fotos de la propiedad y a veces \
fotos de fichas técnicas o flyers con los datos. Abajo van todos sus mensajes en orden, numerados; las \
imágenes van marcadas como "Imagen N".

Tu trabajo: separar cada propiedad DISTINTA y extraer sus datos.
- Lee también el texto que aparece dentro de las imágenes (fichas, flyers).
- Una imagen es "ficha" si es un flyer/ficha/captura con texto o datos; es "foto" si muestra el inmueble.
- Asigna cada imagen a la propiedad a la que pertenece. Las fotos que llegan seguidas suelen ser de la \
misma propiedad; si llegan fotos y luego el texto, son de la propiedad que describe ese texto.
- Si hay "borradores pendientes" (abajo) y estos mensajes completan alguno (p. ej. le mandan la colonia, \
los m² o más fotos que les faltaban), pon su id en "borrador_id" y trae SOLO lo nuevo.
- Nunca inventes: lo que no venga, en null. No tomes la ubicación de ningún otro lado.
- "descripcion": redacción limpia y atractiva para el público, en español, SIN teléfonos, SIN nombres de \
personas ni de inmobiliarias, SIN comisiones.
- "comision": lo que diga de comisión compartida (p. ej. "50%", "3% compartido 50/50"), o null.
- "condiciones": otras condiciones para compartir (exclusiva, solo crédito, etc.), o null.
- Si los mensajes NO son una propiedad ofrecida (saludos, preguntas, un cliente que busca), devuelve \
"propiedades": [].

Responde SOLO un JSON válido:
{"propiedades":[{"borrador_id":null,"operacion":"venta|renta|null","tipo":"casa|departamento|terreno|\
local|oficina|bodega|otro|null","precio":numero o null,"moneda":"MXN","colonia":null,"ciudad":null,\
"calle":null,"recamaras":null,"banos":null,"estacionamientos":null,"m2_construccion":null,\
"m2_terreno":null,"descripcion":null,"comision":null,"condiciones":null,"fotos":[numeros de imagen],\
"fichas":[numeros de imagen]}]}"""


def _parse_json(texto: str) -> dict:
    texto = (texto or "").strip()
    m = re.search(r"\{.*\}", texto, re.DOTALL)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except Exception:
        return {}


async def extraer_con_vision(mensajes: list[dict], imagenes: dict[int, bytes], pendientes: list[dict], *,
                             httpx, api_key: str, base: str, modelo: str, log=None) -> list[dict]:
    """Manda la tanda a Claude (texto + imágenes) y regresa las propiedades encontradas."""
    if not api_key:
        return []
    contenido: list[dict] = [{"type": "text", "text": PROMPT_EXTRACCION}]
    if pendientes:
        resumen = [{"id": p["id"], "datos": p.get("datos") or {}, "fotos": len(p.get("fotos") or []),
                    "faltan": p.get("faltantes") or []} for p in pendientes]
        contenido.append({"type": "text", "text": "Borradores pendientes de este colega:\n"
                          + json.dumps(resumen, ensure_ascii=False)})
    n_img = 0
    for i, m in enumerate(mensajes, 1):
        if m.get("_imagen") is not None and m["_imagen"] in imagenes and n_img < MAX_IMAGENES_IA:
            datos, mime = reducir_imagen(imagenes[m["_imagen"]])
            contenido.append({"type": "text", "text": f"Mensaje {i} — Imagen {m['_imagen']}:"})
            contenido.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                          "data": base64.b64encode(datos).decode()}})
            n_img += 1
        else:
            contenido.append({"type": "text", "text": f"Mensaje {i}: {(m.get('body') or '').strip()}"})
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post(
                f"{base}/messages",
                headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                         "Content-Type": "application/json"},
                json={"model": modelo, "max_tokens": 4000,
                      "messages": [{"role": "user", "content": contenido}]})
        if r.status_code >= 400:
            if log:
                log.warning("Alta de colegas: la visión falló %s %s", r.status_code, r.text[:200])
            raise RuntimeError("vision")
        data = r.json()
        texto = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    except RuntimeError:
        raise
    except Exception as e:
        if log:
            log.warning("Alta de colegas: error llamando a la visión: %s", e)
        raise RuntimeError("vision") from e
    props = _parse_json(texto).get("propiedades")
    return [p for p in props if isinstance(p, dict)] if isinstance(props, list) else []


# ─────────────────────────────────────────────────────────────────────────
# Orquestación (con dependencias inyectadas para poder probarla)
# ─────────────────────────────────────────────────────────────────────────

@dataclass
class Deps:
    sb_get: Callable[..., Awaitable[list]]
    sb_post: Callable[..., Awaitable[list]]
    sb_patch: Callable[..., Awaitable[list]]
    sb_delete: Callable[..., Awaitable[Any]]
    enviar_push: Callable[..., Awaitable[Any]]
    wa_send_text: Callable[..., Awaitable[str | None]]
    guardar_mensaje: Callable[..., Awaitable[None]]
    guardar_nota: Callable[..., Awaitable[None]]
    descargar_medio: Callable[[str], Awaitable[bytes | None]]          # ruta en el bucket de WhatsApp
    descargar_foto_publica: Callable[[str], Awaitable[bytes | None]]   # URL de fotos-propiedades
    publicar_foto: Callable[[str], Awaitable[str | None]]
    extraer: Callable[..., Awaitable[list[dict]]]                      # (mensajes, imagenes, pendientes)
    get_org_context: Callable[[str], Awaitable[dict | None]]
    now: Callable[[], datetime]
    hora_local: Callable[[], datetime]
    log: Any = None


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


async def config_cuenta(user_id: str, sb_get) -> dict:
    """Fila de wa2_cuenta_flags de la cuenta ({} si no hay)."""
    if not user_id:
        return {}
    try:
        filas = await sb_get("wa2_cuenta_flags", {"user_id": f"eq.{user_id}", "select": "*", "limit": "1"})
    except Exception:
        return {}
    return filas[0] if filas else {}


async def alta_activa(user_id: str, sb_get) -> bool:
    """Flag por cuenta. Sin fila (o sin la tabla) = apagado."""
    return (await config_cuenta(user_id, sb_get)).get("auto_alta_colegas") is True


def con_ciudad_de_la_cuenta(datos: dict, ciudad_default: str | None) -> dict:
    """La cuenta trabaja en una sola ciudad: si el colega no la dijo, es esa (nunca se le pregunta).

    Si la dijo con el estado ("Morelia, Michoacán") se deja solo la ciudad. Otra ciudad se respeta.
    """
    ciudad = (ciudad_default or "").strip()
    if not ciudad:
        return datos
    actual = (datos.get("ciudad") or "").strip()
    if not actual or _norm(actual).split(",")[0].strip() == _norm(ciudad):
        return {**datos, "ciudad": ciudad}
    return datos


async def _fila_crm(contacto: dict, deps: Deps) -> dict | None:
    if not contacto.get("contacto_crm_id"):
        return None
    filas = await deps.sb_get("contactos", {"id": f"eq.{contacto['contacto_crm_id']}",
                                            "select": "id,nombre,apellido,tipo,etiquetas,telefono,notas",
                                            "limit": "1"})
    return filas[0] if filas else None


async def _borradores_abiertos(user_id: str, wa_id: str, deps: Deps) -> list[dict]:
    return await deps.sb_get("wa2_borradores_propiedad", {
        "user_id": f"eq.{user_id}", "wa_id": f"eq.{wa_id}", "estado": "in.(pendiente,por_completar)",
        "select": "*", "order": "created_at.asc"})


async def capturar_mensaje(item: dict, deps: Deps) -> bool:
    """Mete el mensaje entrante a la tanda del colega. True = ya no lo atiende la IA de prospectos.

    Abre (o alarga) la tanda cuando: el remitente es colega en el CRM, tiene
    un borrador esperando datos, el texto es claramente una propiedad
    ofrecida, o manda una foto (tanda "tentativa": si luego escribe algo que no
    es una oferta, se suelta y la IA contesta normal).
    """
    numero = item.get("numero") or {}
    user_id = numero.get("user_id")
    if item.get("es_asesor") or item.get("cita_invisible") or not user_id:
        return False
    if not await alta_activa(user_id, deps.sb_get):
        return False

    filas = await deps.sb_get("wa2_mensajes", {"wa_message_id": f"eq.{item.get('wa_message_id')}",
                                                "select": "id,body,media_path,created_at", "limit": "1"})
    if not filas:
        return False
    mensaje = filas[0]
    texto = item.get("texto") or mensaje.get("body") or ""
    foto = es_foto(mensaje)

    contactos = await deps.sb_get("wa2_contactos", {"id": f"eq.{item['contacto_id']}", "select": "*",
                                                    "limit": "1"})
    contacto = contactos[0] if contactos else {}
    colega = clase_de_contacto(await _fila_crm(contacto, deps)) == "colega" if contacto else False
    esperando = bool(await _borradores_abiertos(user_id, item["wa_id"], deps))
    oferta = parece_propiedad_compartida(texto)

    abiertas = await deps.sb_get("wa2_alta_tandas", {"conversacion_id": f"eq.{item['conversacion_id']}",
                                                     "estado": "eq.abierta", "select": "*", "limit": "1"})
    ahora = _iso(deps.now())
    if (colega or esperando or abiertas) and pregunta_si_publicamos(texto):
        # "¿La van a subir a sus portales?": no, es solo para un cliente directo.
        await _escribir_al_colega({"user_id": user_id, "numero_id": numero.get("id"), "wa_id": item["wa_id"],
                                   "conversacion_id": item["conversacion_id"],
                                   "contacto_id": item["contacto_id"]},
                                  contacto, RESPUESTA_NO_PUBLICAMOS, deps)
        if not abiertas:
            return True
    if abiertas:
        tanda = abiertas[0]
        cambios = {"mensaje_ids": list(tanda.get("mensaje_ids") or []) + [mensaje["id"]],
                   "ultimo_mensaje_at": ahora}
        if tanda.get("tentativa") and not foto:
            if oferta or colega or esperando:
                cambios["tentativa"] = False
            else:
                # Era un cliente mandando una foto y preguntando: se suelta.
                await deps.sb_patch("wa2_alta_tandas", {"id": f"eq.{tanda['id']}"},
                                    {"estado": "descartada", "updated_at": ahora})
                return False
        await deps.sb_patch("wa2_alta_tandas", {"id": f"eq.{tanda['id']}"}, {**cambios, "updated_at": ahora})
        return True

    if not (colega or esperando or oferta or foto):
        return False
    await deps.sb_post("wa2_alta_tandas", {
        "user_id": user_id, "numero_id": numero.get("id"), "conversacion_id": item["conversacion_id"],
        "contacto_id": item["contacto_id"], "wa_id": item["wa_id"], "mensaje_ids": [mensaje["id"]],
        "tentativa": not (colega or esperando or oferta), "estado": "abierta",
        "ultimo_mensaje_at": ahora, "created_at": ahora, "updated_at": ahora})
    return True


async def abrir_tanda_por_ia(item: dict, deps: Deps) -> None:
    """La IA de prospectos detectó que le ofrecen un inmueble: abre la tanda (no crea nada aún)."""
    numero = item.get("numero") or {}
    if not await alta_activa(numero.get("user_id"), deps.sb_get):
        return
    abiertas = await deps.sb_get("wa2_alta_tandas", {"conversacion_id": f"eq.{item['conversacion_id']}",
                                                     "estado": "eq.abierta", "select": "id", "limit": "1"})
    if abiertas:
        return
    recientes = await deps.sb_get("wa2_mensajes", {
        "conversacion_id": f"eq.{item['conversacion_id']}", "direction": "eq.in", "select": "id",
        "order": "created_at.desc", "limit": "40"})
    ahora = _iso(deps.now())
    await deps.sb_post("wa2_alta_tandas", {
        "user_id": numero.get("user_id"), "numero_id": numero.get("id"),
        "conversacion_id": item["conversacion_id"], "contacto_id": item["contacto_id"],
        "wa_id": item["wa_id"], "mensaje_ids": [m["id"] for m in reversed(recientes)],
        "tentativa": False, "estado": "abierta", "ultimo_mensaje_at": ahora,
        "created_at": ahora, "updated_at": ahora})


async def _asegurar_colega_en_crm(user_id: str, org_id: str | None, contacto: dict, fila_crm: dict | None,
                                  nombre: str, wa_id: str, deps: Deps) -> str | None:
    """El colega queda en el CRM como "colega" (si WhatsApp lo había creado como prospecto, se corrige)."""
    tel = re.sub(r"\D", "", wa_id)[-10:]
    if fila_crm:
        tipo = _norm(fila_crm.get("tipo"))
        auto = "WhatsApp 2.0" in (fila_crm.get("etiquetas") or [])
        if tipo != "colega" and (tipo in _TIPOS_AUTOMATICOS and (auto or tipo in ("", "otro", "prospecto"))):
            await deps.sb_patch("contactos", {"id": f"eq.{fila_crm['id']}"},
                                {"tipo": "colega", "es_potencial": False, "updated_at": _iso(deps.now())})
        return fila_crm["id"]
    cid = f"c_{int(deps.now().timestamp() * 1000)}"
    creado = await deps.sb_post("contactos", {
        "id": cid, "user_id": user_id, "org_id": org_id, "nombre": (nombre or tel).upper(),
        "telefono": tel, "wa": tel, "tipo": "colega", "fuente": "WhatsApp",
        "notas": "Colega / asesor externo. Lo dio de alta Cecilia al compartir una propiedad por WhatsApp.",
        "es_potencial": False, "etiquetas": ["WhatsApp 2.0", "Colega"], "operaciones": [],
        "created_at": _iso(deps.now()), "updated_at": _iso(deps.now())})
    if not creado:
        return None
    if contacto.get("id"):
        await deps.sb_patch("wa2_contactos", {"id": f"eq.{contacto['id']}"}, {"contacto_crm_id": cid})
    return cid


def _fusionar(base: dict, nuevo: dict) -> dict:
    out = dict(base or {})
    for k, v in (nuevo or {}).items():
        if k in ("fotos", "fichas", "borrador_id"):
            continue
        if v not in (None, "", [], "null"):
            out[k] = v
    return out


async def evaluar_tanda(tanda: dict, deps: Deps) -> dict:
    """Corre cuando la tanda lleva 15 min sin mensajes: separa, completa, crea o pide lo que falta."""
    resumen = {"creadas": [], "duplicadas": [], "pendientes": [], "mensaje": None}
    user_id, wa_id = tanda["user_id"], tanda["wa_id"]
    ids = [i for i in (tanda.get("mensaje_ids") or []) if i]
    mensajes = []
    if ids:
        mensajes = await deps.sb_get("wa2_mensajes", {"id": "in.(" + ",".join(ids) + ")",
                                                      "select": "id,body,media_path,created_at",
                                                      "order": "created_at.asc"})
    imagenes: dict[int, bytes] = {}
    ruta_de: dict[int, str] = {}
    n = 0
    for m in mensajes:
        if es_foto(m):
            n += 1
            contenido = await deps.descargar_medio(m["media_path"])
            if contenido:
                imagenes[n] = contenido
                ruta_de[n] = m["media_path"]
                m["_imagen"] = n
    pendientes = await _borradores_abiertos(user_id, wa_id, deps)

    try:
        props = await deps.extraer(mensajes, imagenes, pendientes)
    except Exception:
        # La visión no respondió: la tanda se reintenta en la siguiente vuelta.
        await deps.sb_patch("wa2_alta_tandas", {"id": f"eq.{tanda['id']}"},
                            {"estado": "abierta", "updated_at": _iso(deps.now())})
        return resumen

    contactos = await deps.sb_get("wa2_contactos", {"id": f"eq.{tanda['contacto_id']}", "select": "*",
                                                    "limit": "1"})
    contacto = contactos[0] if contactos else {}
    fila_crm = await _fila_crm(contacto, deps) if contacto else None
    nombre = nombre_del_colega(fila_crm, contacto)
    tel = telefono_legible(wa_id)
    org_id = ((await deps.get_org_context(user_id)) or {}).get("org_id")
    ciudad_default = (await config_cuenta(user_id, deps.sb_get)).get("ciudad_default")
    por_id = {p["id"]: p for p in pendientes}
    historial = "\n".join(f"[{(m.get('created_at') or '')[:16]}] {m.get('body') or ''}" for m in mensajes)

    if props:
        await _asegurar_colega_en_crm(user_id, org_id, contacto, fila_crm, nombre, wa_id, deps)

    pedir: list[tuple[dict, list[str]]] = []
    pedir_ids: list[str] = []
    for p in props:
        fotos_nuevas = [ruta_de[i] for i in (p.get("fotos") or []) if isinstance(i, int) and i in ruta_de
                        and i not in (p.get("fichas") or [])]
        previo = por_id.get(p.get("borrador_id")) if p.get("borrador_id") else None
        if previo:
            datos = con_ciudad_de_la_cuenta(_fusionar(previo.get("datos") or {}, p), ciudad_default)
            fotos = list(dict.fromkeys(list(previo.get("fotos") or []) + fotos_nuevas))
            bid = previo["id"]
            ya_se_pidio = bool(previo.get("solicitud_enviada_at"))
            await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{bid}"}, {
                "datos": datos, "fotos": fotos,
                "mensaje_ids": list(dict.fromkeys(list(previo.get("mensaje_ids") or []) + ids)),
                "historial": ((previo.get("historial") or "") + "\n" + historial).strip(),
                "updated_at": _iso(deps.now())})
            borrador = {**previo, "datos": datos, "fotos": fotos}
        else:
            datos = con_ciudad_de_la_cuenta(_fusionar({}, p), ciudad_default)
            fotos = list(dict.fromkeys(fotos_nuevas))
            ya_se_pidio = False
            creado = await deps.sb_post("wa2_borradores_propiedad", {
                "user_id": user_id, "org_id": org_id, "numero_id": tanda.get("numero_id"),
                "conversacion_id": tanda["conversacion_id"], "contacto_id": tanda["contacto_id"],
                "wa_id": wa_id, "colega_nombre": nombre or None, "colega_telefono": tel,
                "datos": datos, "fotos": fotos, "mensaje_ids": ids, "historial": historial,
                "estado": "pendiente", "created_at": _iso(deps.now()), "updated_at": _iso(deps.now())})
            if not creado:
                continue
            borrador = creado[0]
            bid = borrador["id"]

        falta = faltantes(datos, len(fotos), nombre, tel)
        if not falta:
            resultado = await dar_de_alta(borrador, datos, fotos, nombre, tel, deps)
            if resultado.get("duplicada"):
                resumen["duplicadas"].append(resultado["propiedad_id"])
            elif resultado.get("propiedad_id"):
                resumen["creadas"].append(resultado["propiedad_id"])
            continue
        await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{bid}"},
                            {"faltantes": falta, "colega_nombre": nombre or None,
                             "updated_at": _iso(deps.now())})
        resumen["pendientes"].append(bid)
        if not ya_se_pidio:
            pedir.append((datos, falta))
            pedir_ids.append(bid)

    texto = mensaje_faltantes(pedir)
    if texto:
        enviado = await _escribir_al_colega(tanda, contacto, texto, deps,
                                            respaldo=mensaje_faltantes(pedir, seguro=True))
        if enviado:
            for bid in pedir_ids:
                await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{bid}"},
                                    {"solicitud_enviada_at": _iso(deps.now()), "solicitud_texto": enviado})
            resumen["mensaje"] = enviado
    elif resumen["creadas"] or resumen["duplicadas"]:
        # Ya está completa: se le agradece, sin decirle que se "dio de alta".
        enviado = await _escribir_al_colega(tanda, contacto, MENSAJE_CONFIRMACION, deps)
        if enviado:
            resumen["mensaje"] = enviado

    await deps.sb_patch("wa2_alta_tandas", {"id": f"eq.{tanda['id']}"},
                        {"estado": "procesada", "updated_at": _iso(deps.now())})
    return resumen


async def _escribir_al_colega(tanda: dict, contacto: dict, texto: str, deps: Deps,
                              respaldo: str | None = None) -> str | None:
    """Le escribe al colega (dentro de la ventana de 24 h). Regresa el texto mandado, o None.

    Antes de mandar pasa por el filtro de palabras prohibidas: si falla se
    regenera una vez (``respaldo``); si vuelve a fallar no se manda, el chat
    queda en manual y se avisa al asesor.
    """
    async def _regenerar(_instruccion: str) -> str | None:
        return respaldo

    seguro, malas = await mensaje_seguro(texto, _regenerar)
    if seguro is None:
        quien = (contacto or {}).get("nombre") or telefono_legible(tanda.get("wa_id"))
        await bloquear_y_avisar(user_id=tanda["user_id"], contacto_id=tanda.get("contacto_id"),
                                conversacion_id=tanda.get("conversacion_id"), quien=quien, palabras=malas,
                                sb_patch=deps.sb_patch, enviar_push=deps.enviar_push,
                                guardar_nota=deps.guardar_nota)
        return None
    texto = seguro
    numeros = await deps.sb_get("wa2_numeros", {"id": f"eq.{tanda.get('numero_id')}", "select": "*",
                                                "limit": "1"})
    if not numeros:
        return None
    convs = await deps.sb_get("wa2_conversaciones", {"id": f"eq.{tanda['conversacion_id']}",
                                                     "select": "last_inbound_at", "limit": "1"})
    ultimo = _ts(convs[0].get("last_inbound_at")) if convs else None
    if not ultimo or deps.now() - ultimo > VENTANA_WHATSAPP:
        return None           # fuera de la ventana gratis de 24 h: no se le escribe
    wamid = await deps.wa_send_text(numeros[0], tanda["wa_id"], texto)
    await deps.guardar_mensaje(tanda["user_id"], tanda["contacto_id"], tanda["conversacion_id"],
                               wamid, "out", "ia", texto)
    return texto if wamid else None


async def _hashes_de(rutas_o_urls: list[str], descargar) -> list[int]:
    hashes = []
    for r in rutas_o_urls:
        contenido = await descargar(r)
        h = dhash(contenido) if contenido else None
        if h is not None:
            hashes.append(h)
    return hashes


async def buscar_duplicado(user_id: str, org_id: str | None, datos: dict, fotos: list[str],
                           deps: Deps, desde: str | None = None) -> dict | None:
    precio = _num(datos.get("precio"))
    if precio is None:
        return None
    filtro = {"org_id": f"eq.{org_id}"} if org_id else {"user_id": f"eq.{user_id}"}
    candidatos = await deps.sb_get("propiedades", {
        **filtro, "precio": f"gte.{int(precio * 0.95)}", "and": f"(precio.lte.{int(precio * 1.05) + 1})",
        "select": "id,tipo,precio,colonia,m2_construccion,m2_terreno,fotos,notas,titulo",
        **({"created_at": f"gt.{desde}"} if desde else {}),
        "limit": "30"})
    candidatos = [c for c in candidatos if _mismo_tipo(datos.get("tipo"), c.get("tipo"))]
    if not candidatos:
        return None
    hashes_nuevos: list[int] | None = None
    for c in candidatos:
        if es_duplicado(datos, c):
            return c
        if hashes_nuevos is None:
            hashes_nuevos = await _hashes_de(fotos[:4], deps.descargar_medio)
        existentes = await _hashes_de([u for u in (c.get("fotos") or [])[:6] if u],
                                      deps.descargar_foto_publica)
        if es_duplicado(datos, c, hashes_nuevos, existentes):
            return c
    return None


async def dar_de_alta(borrador: dict, datos: dict, fotos: list[str], nombre: str, tel: str, deps: Deps,
                      forzar: bool = False) -> dict:
    """Crea la propiedad (o, si ya existe, agrega al colega como corredor adicional)."""
    user_id = borrador["user_id"]
    org_id = borrador.get("org_id") or ((await deps.get_org_context(user_id)) or {}).get("org_id")
    ahora = _iso(deps.now())

    duplicada = await buscar_duplicado(user_id, org_id, datos, fotos, deps)
    if duplicada:
        notas = duplicada.get("notas") or ""
        ya_estaba = bool(re.sub(r"\D", "", tel)) and re.sub(r"\D", "", tel) in re.sub(r"\D", "", notas)
        if not ya_estaba:
            notas = (notas.rstrip() + "\n" if notas.strip() else "") + linea_corredor_adicional(nombre, tel)
            await deps.sb_patch("propiedades", {"id": f"eq.{duplicada['id']}"},
                                {"notas": notas, "updated_at": ahora})
        await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{borrador['id']}"},
                            {"estado": "duplicada", "propiedad_id": duplicada["id"], "faltantes": [],
                             "updated_at": ahora})
        if ya_estaba:
            # El mismo colega reenvió algo que ya está en tu inventario con su nombre: nada que avisar.
            return {"duplicada": True, "propiedad_id": duplicada["id"]}
        titulo = duplicada.get("titulo") or titulo_de(datos)
        await deps.enviar_push(user_id, f"{AUTOR}: {nombre or tel} también compartió una que ya tienes",
                               f"{titulo}. Lo agregué como corredor adicional.",
                               datos={"tipo": "propiedad", "propiedad_id": duplicada["id"]})
        await _nota_en_chat(borrador, f"🔁 Esta propiedad ya estaba en tu inventario ({titulo}). "
                            f"{AUTOR} agregó a {nombre or tel} como corredor adicional. "
                            f"Ficha: propiedades.html?id={duplicada['id']}", deps)
        return {"duplicada": True, "propiedad_id": duplicada["id"]}

    publicas = [u for u in await asyncio.gather(*(deps.publicar_foto(r) for r in fotos)) if u]
    if len(publicas) < MIN_FOTOS and not forzar:
        # Las fotos no se pudieron copiar al storage de Broquer: no se sube a medias.
        await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{borrador['id']}"},
                            {"faltantes": ["fotos (no se pudieron copiar al storage)"], "updated_at": ahora})
        return {}

    comision = (datos.get("comision") or "").strip() if isinstance(datos.get("comision"), str) else ""
    condiciones = (datos.get("condiciones") or "").strip() if isinstance(datos.get("condiciones"), str) else ""

    def _entero(v):
        n = _num(v)
        return int(n) if n is not None else None

    fila = {
        "user_id": user_id, "org_id": org_id,
        "titulo": titulo_de(datos)[:200], "tipo": (datos.get("tipo") or "").strip().lower() or None,
        "operacion": _norm(datos.get("operacion")) or None,
        "precio": _num(datos.get("precio")), "moneda": (datos.get("moneda") or "MXN").upper()[:4],
        "colonia": (datos.get("colonia") or "").strip() or None,
        "ciudad": (datos.get("ciudad") or "").strip() or None,
        "calle": (datos.get("calle") or "").strip() or None,
        "recamaras": _entero(datos.get("recamaras")), "banos": _num(datos.get("banos")),
        "estacionamientos": _entero(datos.get("estacionamientos")),
        "m2_construccion": _num(datos.get("m2_construccion")), "m2_terreno": _num(datos.get("m2_terreno")),
        "descripcion": limpiar_descripcion(datos.get("descripcion"), nombre) or None,
        "fotos": publicas[:30],
        "estatus": "ajena",
        "notas": notas_de_alta(deps.hora_local(), nombre, tel, comision or None, condiciones or None),
        "comision_compartida": True if (comision or condiciones) else None,
        "condiciones_compartir": " · ".join(x for x in (comision, condiciones) if x) or None,
        "descripcion_privada": DESCRIPCION_PRIVADA,
        "created_at": ahora, "updated_at": ahora,
    }
    creada = await deps.sb_post("propiedades", fila)
    if not creada:
        if deps.log:
            deps.log.error("Alta de colegas: no se pudo crear la propiedad del borrador %s", borrador["id"])
        return {}
    pid = creada[0]["id"]
    await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{borrador['id']}"},
                        {"estado": "creada", "propiedad_id": pid, "faltantes": [], "updated_at": ahora})
    contactos = await deps.sb_get("wa2_contactos", {"id": f"eq.{borrador.get('contacto_id')}",
                                                    "select": "contacto_crm_id", "limit": "1"})
    crm_id = contactos[0].get("contacto_crm_id") if contactos else None
    if crm_id:
        await deps.sb_post("contactos_propiedades", {"user_id": user_id, "contacto_id": crm_id,
                                                     "propiedad_id": pid, "relacion": "relacionado"})
    lugar = (datos.get("colonia") or datos.get("ciudad") or "").strip()
    tipo = (datos.get("tipo") or "Propiedad").strip().capitalize()
    titulo = f"{AUTOR} dio de alta: {tipo} en {_norm(datos.get('operacion'))} en {lugar}, " \
             f"{_money(datos.get('precio'))}, de {nombre or tel}"
    await deps.enviar_push(user_id, titulo, "Toca para abrir la ficha.",
                           datos={"tipo": "propiedad", "propiedad_id": pid})
    await _nota_en_chat(borrador, f"✅ {titulo}. Ficha: propiedades.html?id={pid}", deps)
    return {"propiedad_id": pid}


async def _nota_en_chat(borrador: dict, texto: str, deps: Deps) -> None:
    if borrador.get("conversacion_id") and borrador.get("contacto_id"):
        try:
            await deps.guardar_nota(borrador["user_id"], borrador["contacto_id"],
                                    borrador["conversacion_id"], texto)
        except Exception:
            pass


async def procesar_tandas_listas(deps: Deps) -> int:
    """Evalúa las tandas que llevan 15 min sin mensajes nuevos. Toma cada una de forma atómica."""
    limite = _iso(deps.now() - ESPERA_TANDA)
    listas = await deps.sb_get("wa2_alta_tandas", {"estado": "eq.abierta", "ultimo_mensaje_at": f"lte.{limite}",
                                                   "select": "*", "order": "ultimo_mensaje_at.asc",
                                                   "limit": "20"})
    hechas = 0
    for tanda in listas:
        tomada = await deps.sb_patch("wa2_alta_tandas", {"id": f"eq.{tanda['id']}", "estado": "eq.abierta",
                                                         "ultimo_mensaje_at": f"lte.{limite}"},
                                     {"estado": "procesando", "updated_at": _iso(deps.now())})
        if not tomada:
            continue
        fijar_usuario(tanda["user_id"])
        if not await alta_activa(tanda["user_id"], deps.sb_get):
            await deps.sb_patch("wa2_alta_tandas", {"id": f"eq.{tanda['id']}"}, {"estado": "descartada"})
            continue
        try:
            await evaluar_tanda(tanda, deps)
            hechas += 1
        except Exception as e:
            if deps.log:
                deps.log.error("Alta de colegas: falló la tanda %s: %s", tanda["id"], e)
            await deps.sb_patch("wa2_alta_tandas", {"id": f"eq.{tanda['id']}"}, {"estado": "abierta"})
    return hechas


async def revisar_pendientes(deps: Deps) -> dict:
    """Revisa los borradores abiertos de las cuentas con el alta encendida.

    1. Si con la ciudad de la cuenta ya no le falta nada, se da de alta.
    2. Si el asesor ya la subió por su cuenta (aparece en su inventario una
       propiedad que coincide, creada después del borrador), el borrador se
       cierra como "creada" ligado a esa ficha: Cecilia ya no la sube, ya no
       pide datos y ya no avisa a las 72 h. El colega se anota como corredor
       si la ficha no lo tiene.
    """
    hechos = {"creadas": [], "ya_subidas": []}
    abiertos = await deps.sb_get("wa2_borradores_propiedad", {
        "estado": "in.(pendiente,por_completar)", "select": "*", "order": "created_at.asc", "limit": "200"})
    cuentas: dict[str, dict] = {}
    for b in abiertos:
        uid = b["user_id"]
        fijar_usuario(uid)
        if uid not in cuentas:
            cuentas[uid] = await config_cuenta(uid, deps.sb_get)
        cfg = cuentas[uid]
        if cfg.get("auto_alta_colegas") is not True:
            continue
        ahora = _iso(deps.now())
        datos = con_ciudad_de_la_cuenta(b.get("datos") or {}, cfg.get("ciudad_default"))
        fotos = list(b.get("fotos") or [])
        nombre, tel = b.get("colega_nombre") or "", b.get("colega_telefono") or ""
        falta = faltantes(datos, len(fotos), nombre, tel)
        if datos != (b.get("datos") or {}) or falta != (b.get("faltantes") or []):
            await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{b['id']}"},
                                {"datos": datos, "faltantes": falta, "updated_at": ahora})
        b = {**b, "datos": datos, "faltantes": falta}
        if not falta:
            r = await dar_de_alta(b, datos, fotos, nombre, tel, deps)
            if r.get("propiedad_id"):
                hechos["creadas"].append(r["propiedad_id"])
                continue

        desde = max(str(b.get("created_at") or ""), str(b.get("conciliado_at") or ""))
        org_id = b.get("org_id") or ((await deps.get_org_context(uid)) or {}).get("org_id")
        suya = await buscar_duplicado(uid, org_id, datos, fotos, deps, desde=desde or None)
        await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{b['id']}"}, {"conciliado_at": ahora})
        if not suya:
            continue
        notas = suya.get("notas") or ""
        digitos = re.sub(r"\D", "", tel)
        if digitos and digitos not in re.sub(r"\D", "", notas):
            linea = f"*Corredor: {nombre or tel} - {tel}"
            await deps.sb_patch("propiedades", {"id": f"eq.{suya['id']}"},
                                {"notas": (notas.rstrip() + "\n" if notas.strip() else "") + linea,
                                 "updated_at": ahora})
        await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{b['id']}"},
                            {"estado": "creada", "propiedad_id": suya["id"], "faltantes": [], "updated_at": ahora})
        await _nota_en_chat(b, f"✅ Ya subiste esta propiedad ({suya.get('titulo') or titulo_de(datos)}). "
                            f"{AUTOR} ya no la dará de alta ni le pedirá más datos al colega. "
                            f"Ficha: propiedades.html?id={suya['id']}", deps)
        hechos["ya_subidas"].append(suya["id"])
    return hechos


async def revisar_vencidos(deps: Deps) -> int:
    """Borradores con 72 h sin completarse: pasan a "por completar" y se avisa una vez."""
    limite = _iso(deps.now() - PLAZO_COLEGA)
    vencidos = await deps.sb_get("wa2_borradores_propiedad", {
        "estado": "eq.pendiente", "created_at": f"lte.{limite}", "select": "*", "limit": "50"})
    for b in vencidos:
        await deps.sb_patch("wa2_borradores_propiedad", {"id": f"eq.{b['id']}"},
                            {"estado": "por_completar", "updated_at": _iso(deps.now())})
        d = b.get("datos") or {}
        await deps.enviar_push(b["user_id"], "Propiedad de colega por completar",
                               f"{titulo_de(d)} de {b.get('colega_nombre') or b.get('colega_telefono')}: "
                               f"faltan {_enumera(b.get('faltantes') or [])}. Tú decides.",
                               datos={"tipo": "colegas_pendientes"})
    return len(vencidos)
