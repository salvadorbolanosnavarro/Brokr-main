"""WhatsApp templates with a photo, video or document header and buttons.

Meta asks for a sample of the header file when the template is created
(uploaded through its Resumable Upload API, which returns a "handle"). At
send time it needs the actual file: Broquer keeps the file the advisor chose
in its private bucket (table ``wa2_plantilla_medios``) and sends a signed
link, so chat sends and campaigns carry the photo automatically. Templates
created directly in Meta fall back to the sample Meta keeps.

Also the media library used by templates and flows: the advisor uploads a
file once and gets back a ``ruta`` inside their own folder of the bucket.
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import time
import uuid

from routers.whatsapp_inbox_adjuntos import EnvioRechazado, preparar_envio

log = logging.getLogger("broquer.whatsapp2")

ENCABEZADOS = {"imagen": "IMAGE", "video": "VIDEO", "documento": "DOCUMENT"}
TIPO_ENVIO = {"IMAGE": "image", "VIDEO": "video", "DOCUMENT": "document"}
# What each header accepts (Meta): JPG/PNG photo, MP4 video, PDF document.
ENCABEZADO_ACEPTA = {"imagen": ("image",), "video": ("video",), "documento": ("document",)}
MAX_BOTONES = 10
SEGUNDOS_LIGA = 3600
_CACHE_META: dict[tuple, tuple[float, dict | None]] = {}


# ── Media library ───────────────────────────────────────────────────────────
async def subir_medio_core(contenido: bytes, nombre: str | None, mime: str | None, user_id: str, *,
                           upload_object, bucket: str) -> dict:
    """Validate/convert one file and keep it in the user's library folder."""
    envio = await preparar_envio(contenido, nombre, mime)
    sello = int(datetime.now(timezone.utc).timestamp() * 1000)
    ruta = f"{user_id}/biblioteca/{sello}-{uuid.uuid4().hex[:10]}.{envio.extension}"
    await upload_object(bucket, ruta, envio.contenido, content_type=envio.mime, timeout=60)
    return {"ruta": ruta, "tipo": envio.tipo, "mime": envio.mime, "nombre": envio.nombre,
            "tamano": len(envio.contenido)}


def ruta_es_de(ruta: str | None, user_ids) -> bool:
    """A library file can only be used by its owner (or their team)."""
    if not ruta or ".." in ruta:
        return False
    ids = [user_ids] if isinstance(user_ids, str) else list(user_ids or [])
    return any(ruta.startswith(f"{u}/biblioteca/") for u in ids if u)


def tipo_por_ruta(ruta: str) -> str:
    ext = ruta.rsplit(".", 1)[-1].lower()
    if ext in ("jpg", "jpeg", "png"):
        return "image"
    if ext in ("mp4", "3gp"):
        return "video"
    if ext in ("ogg", "mp3", "m4a", "aac", "amr"):
        return "audio"
    return "document"


# ── Template creation ───────────────────────────────────────────────────────
def botones_para_meta(botones: list[dict] | None) -> list[dict]:
    """Advisor's buttons -> Meta's BUTTONS component (with WhatsApp's rules)."""
    salida, urls, telefonos = [], 0, 0
    for b in (botones or [])[:MAX_BOTONES + 1]:
        tipo = str((b or {}).get("tipo") or "respuesta").strip().lower()
        texto = str((b or {}).get("texto") or "").strip()
        if not texto:
            continue
        if len(texto) > 25:
            raise EnvioRechazado(f"El botón «{texto}» es muy largo: máximo 25 letras.")
        if tipo == "liga":
            url = str(b.get("url") or "").strip()
            if not url.lower().startswith("https://"):
                raise EnvioRechazado(f"La liga del botón «{texto}» debe empezar con https://")
            urls += 1
            salida.append({"type": "URL", "text": texto, "url": url[:2000]})
        elif tipo == "llamar":
            tel = "".join(c for c in str(b.get("telefono") or "") if c.isdigit())
            if len(tel) == 10:
                tel = "52" + tel
            if len(tel) < 11:
                raise EnvioRechazado(f"El teléfono del botón «{texto}» está incompleto (incluye lada).")
            telefonos += 1
            salida.append({"type": "PHONE_NUMBER", "text": texto, "phone_number": "+" + tel})
        else:
            salida.append({"type": "QUICK_REPLY", "text": texto})
    if len(salida) > MAX_BOTONES:
        raise EnvioRechazado("WhatsApp permite hasta 10 botones por plantilla.")
    if urls > 2:
        raise EnvioRechazado("WhatsApp permite hasta 2 botones de liga por plantilla.")
    if telefonos > 1:
        raise EnvioRechazado("WhatsApp permite un solo botón de llamar por plantilla.")
    # Meta requires quick replies grouped together (not mixed between links).
    rapidas = [b for b in salida if b["type"] == "QUICK_REPLY"]
    otras = [b for b in salida if b["type"] != "QUICK_REPLY"]
    return rapidas + otras


def componentes_creacion(cuerpo: str, variables_ejemplo: list[str] | None, footer: str | None,
                         encabezado_tipo: str | None = None, encabezado_texto: str | None = None,
                         handle: str | None = None, botones: list[dict] | None = None) -> list[dict]:
    componentes: list[dict] = []
    tipo = (encabezado_tipo or "").strip().lower()
    if tipo == "texto" and (encabezado_texto or "").strip():
        texto = encabezado_texto.strip()
        if len(texto) > 60:
            raise EnvioRechazado("El título puede tener hasta 60 letras.")
        componentes.append({"type": "HEADER", "format": "TEXT", "text": texto})
    elif tipo in ENCABEZADOS:
        if not handle:
            raise EnvioRechazado("Falta subir el archivo del encabezado.")
        componentes.append({"type": "HEADER", "format": ENCABEZADOS[tipo],
                            "example": {"header_handle": [handle]}})
    body: dict = {"type": "BODY", "text": cuerpo}
    if variables_ejemplo:
        body["example"] = {"body_text": [variables_ejemplo]}
    componentes.append(body)
    if footer:
        componentes.append({"type": "FOOTER", "text": footer[:60]})
    meta_botones = botones_para_meta(botones)
    if meta_botones:
        componentes.append({"type": "BUTTONS", "buttons": meta_botones})
    return componentes


async def subir_ejemplo_a_meta(numero: dict, contenido: bytes, mime: str, nombre: str, *,
                               httpx, GRAPH_API: str, app_id: str) -> str:
    """Resumable Upload API: returns the handle Meta wants as header sample."""
    token = numero.get("access_token")
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(f"{GRAPH_API}/{app_id}/uploads",
                         params={"file_name": nombre, "file_length": len(contenido), "file_type": mime,
                                 "access_token": token})
        sesion = (r.json() or {}).get("id") if r.status_code < 400 else None
        if not sesion:
            log.warning("Meta no abrió la subida del ejemplo: %s", getattr(r, "text", "")[:300])
            raise EnvioRechazado("Meta no aceptó el archivo de ejemplo. Intenta con otro.", 502)
        r2 = await c.post(f"{GRAPH_API}/{sesion}",
                          headers={"Authorization": f"OAuth {token}", "file_offset": "0"},
                          content=contenido)
        handle = (r2.json() or {}).get("h") if r2.status_code < 400 else None
    if not handle:
        log.warning("Meta no regresó el handle del ejemplo: %s", getattr(r2, "text", "")[:300])
        raise EnvioRechazado("Meta no aceptó el archivo de ejemplo. Intenta con otro.", 502)
    return handle


# ── Template sending ────────────────────────────────────────────────────────
def resumen_plantilla(componentes_meta: list[dict]) -> dict:
    """What the UI needs to know about a template: header kind and buttons."""
    encabezado = None
    botones = []
    for c in componentes_meta or []:
        if c.get("type") == "HEADER":
            encabezado = {"IMAGE": "imagen", "VIDEO": "video", "DOCUMENT": "documento",
                          "TEXT": "texto"}.get(c.get("format"), None)
        elif c.get("type") == "BUTTONS":
            botones = [b.get("text") for b in c.get("buttons") or [] if b.get("text")]
    return {"encabezado": encabezado, "botones": botones}


async def _plantilla_en_meta(numero: dict, nombre: str, idioma: str, *, httpx, GRAPH_API) -> dict | None:
    clave = (numero.get("waba_id"), nombre, idioma)
    hit = _CACHE_META.get(clave)
    if hit and time.monotonic() - hit[0] < 600:
        return hit[1]
    plantilla = None
    if numero.get("waba_id") and numero.get("access_token"):
        try:
            async with httpx.AsyncClient(timeout=20) as c:
                r = await c.get(f"{GRAPH_API}/{numero['waba_id']}/message_templates",
                                params={"access_token": numero["access_token"], "name": nombre,
                                        "fields": "name,language,components", "limit": 20})
            if r.status_code < 400:
                for t in (r.json() or {}).get("data", []):
                    if t.get("name") == nombre and (t.get("language") == idioma or plantilla is None):
                        plantilla = t
        except Exception as exc:  # pragma: no cover
            log.warning("No se pudo leer la plantilla %s de Meta: %s", nombre, exc)
    _CACHE_META[clave] = (time.monotonic(), plantilla)
    return plantilla


async def encabezado_para_envio(numero: dict, nombre: str, idioma: str, *, sb_get, httpx, GRAPH_API,
                                firmar) -> dict | None:
    """Header component for sending, or None when the template has no media header."""
    plantilla = await _plantilla_en_meta(numero, nombre, idioma, httpx=httpx, GRAPH_API=GRAPH_API)
    header = next((c for c in (plantilla or {}).get("components", []) if c.get("type") == "HEADER"), None)
    formato = (header or {}).get("format")
    filas = await sb_get("wa2_plantilla_medios", {"numero_id": f"eq.{numero.get('id')}",
                                                  "nombre": f"eq.{nombre}", "select": "tipo,ruta,idioma",
                                                  "order": "created_at.desc", "limit": "5"})
    fila = next((f for f in filas if f.get("idioma") == idioma), filas[0] if filas else None)
    if fila and not formato:
        formato = ENCABEZADOS.get(fila.get("tipo"))
    if formato not in TIPO_ENVIO:
        return None
    tipo = TIPO_ENVIO[formato]
    link = None
    if fila and fila.get("ruta"):
        link = await firmar(fila["ruta"])
    if not link:
        ejemplo = ((header or {}).get("example") or {}).get("header_handle") or []
        link = ejemplo[0] if ejemplo else None
    if not link:
        return None
    return {"type": "header", "parameters": [{"type": tipo, tipo: {"link": link}}]}


async def componentes_envio(numero: dict, nombre: str, idioma: str, variables: list[str] | None, *,
                            sb_get, httpx, GRAPH_API, firmar) -> list[dict]:
    componentes: list[dict] = []
    try:
        cab = await encabezado_para_envio(numero, nombre, idioma, sb_get=sb_get, httpx=httpx,
                                          GRAPH_API=GRAPH_API, firmar=firmar)
    except Exception as exc:  # never block a text-only template
        log.warning("No se pudo preparar el encabezado de %s: %s", nombre, exc)
        cab = None
    if cab:
        componentes.append(cab)
    if variables:
        componentes.append({"type": "body", "parameters": [{"type": "text", "text": v} for v in variables]})
    return componentes
