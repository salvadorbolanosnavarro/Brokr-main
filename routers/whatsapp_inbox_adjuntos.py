"""Files, photos, videos, voice notes and buttons from the WhatsApp inbox.

The advisor can send them while the 24-hour window is open (outside it,
WhatsApp only accepts templates). Every file is:
  1. validated by content (same rules as what prospects send us),
  2. converted when WhatsApp would reject the format (browser voice notes
     come as WebM: they become OGG/Opus so they arrive as a voice note;
     MOV/WebM videos become MP4 H.264/AAC),
  3. uploaded to Meta and sent,
  4. stored in our private bucket so the inbox shows it like WhatsApp.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import os
import shutil
import tempfile

from core.file_validation import ArchivoRechazado, validar_archivo
from routers.whatsapp_send_errors import explicar as _explicar_error, limpiar_error, registrar_error

MB = 1024 * 1024
# Meta's limits per type (https://developers.facebook.com/docs/whatsapp/cloud-api/reference/media).
LIMITE = {"image": 5 * MB, "video": 16 * MB, "audio": 16 * MB, "document": 100 * MB}
ETIQUETA = {"image": "[foto]", "video": "[video]", "audio": "[audio]", "voz": "[nota de voz]",
            "document": "[documento]"}
MAX_BOTONES = 3
MAX_TITULO_BOTON = 20


@dataclass
class Envio:
    tipo: str            # image | video | audio | document
    contenido: bytes
    mime: str
    nombre: str          # file name the client sees (documents)
    extension: str
    voz: bool = False


class EnvioRechazado(ValueError):
    def __init__(self, mensaje: str, status_code: int = 400):
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.status_code = status_code


async def _ffmpeg(contenido: bytes, entrada: str, salida: str, args: list[str], timeout: int = 90) -> bytes | None:
    if not shutil.which("ffmpeg"):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in." + entrada)
        dst = os.path.join(tmp, "out." + salida)
        with open(src, "wb") as f:
            f.write(contenido)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-loglevel", "error", "-i", src, *args, dst,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        try:
            await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return None
        if proc.returncode != 0 or not os.path.exists(dst):
            return None
        with open(dst, "rb") as f:
            return f.read()


A_VOZ = ["-vn", "-ac", "1", "-ar", "48000", "-c:a", "libopus", "-b:a", "32k", "-application", "voip"]
A_MP4 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-vf", "scale='min(1280,iw)':-2",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart"]


async def preparar_envio(contenido: bytes, nombre: str | None, mime: str | None, voz: bool = False,
                         convertir=_ffmpeg) -> Envio:
    """Validate and, when needed, convert a file so WhatsApp accepts it."""
    if not contenido:
        raise EnvioRechazado("El archivo viene vacío.")
    try:
        val = validar_archivo(contenido, nombre or "archivo", "whatsapp_media", content_type=mime)
    except ArchivoRechazado as exc:
        raise EnvioRechazado(exc.mensaje, exc.status_code) from exc
    ext = val.extension
    nombre_visible = val.nombre_original or f"archivo.{ext}"

    if voz:
        # Recorded in the browser (WebM on Chrome/Android, MP4 on iPhone, OGG on
        # Firefox): OGG/Opus is the format WhatsApp shows as a voice note.
        salida = await convertir(contenido, ext, "ogg", A_VOZ)
        if not salida:
            raise EnvioRechazado("No se pudo preparar la nota de voz. Intenta grabarla otra vez.")
        return _con_limite(Envio("audio", salida, "audio/ogg", "nota-de-voz.ogg", "ogg", voz=True))
    if ext == "ogg":
        return _con_limite(Envio("audio", contenido, "audio/ogg", nombre_visible, "ogg"))
    if ext == "wav" or (ext == "webm" and (mime or "").startswith("audio")):
        salida = await convertir(contenido, ext, "ogg", A_VOZ)
        if not salida:
            raise EnvioRechazado("No se pudo convertir el audio. Mándalo en MP3 o como archivo.")
        return _con_limite(Envio("audio", salida, "audio/ogg", os.path.splitext(nombre_visible)[0] + ".ogg", "ogg"))
    if ext in ("jpg", "png"):
        return _con_limite(Envio("image", contenido, val.mime, nombre_visible, ext))
    if ext in ("mp4", "3gp"):
        return _con_limite(Envio("video", contenido, val.mime, nombre_visible, ext))
    if ext in ("mov", "webm"):
        salida = await convertir(contenido, ext, "mp4", A_MP4, timeout=180)
        if not salida:
            raise EnvioRechazado("No se pudo convertir el video. Mándalo en MP4 o como archivo.")
        return _con_limite(Envio("video", salida, "video/mp4", os.path.splitext(nombre_visible)[0] + ".mp4", "mp4"))
    if ext in ("mp3", "m4a", "aac", "amr"):
        mime_audio = {"mp3": "audio/mpeg", "m4a": "audio/mp4", "aac": "audio/aac", "amr": "audio/amr"}[ext]
        return _con_limite(Envio("audio", contenido, mime_audio, nombre_visible, ext))
    # WebP, GIF, HEIC, PDF, Office, ZIP, TXT, CSV: as a document (keeps the original).
    return _con_limite(Envio("document", contenido, val.mime, nombre_visible, ext))


def _con_limite(envio: Envio) -> Envio:
    tope = LIMITE[envio.tipo]
    if len(envio.contenido) > tope:
        nombres = {"image": "fotos", "video": "videos", "audio": "audios", "document": "archivos"}
        raise EnvioRechazado(f"WhatsApp solo deja mandar {nombres[envio.tipo]} de hasta {tope // MB} MB. "
                             "Este pesa más: compártelo como liga o redúcelo.", 413)
    return envio


def cuerpo_para_bandeja(envio: Envio, texto: str) -> str:
    etiqueta = ETIQUETA["voz" if envio.voz else envio.tipo]
    if envio.tipo == "document":
        etiqueta = f"{etiqueta} {envio.nombre}"
    return f"{etiqueta} {texto}".strip()


def mensaje_de_botones(texto: str, botones: list[str] | None, enlace_titulo: str | None,
                       enlace_url: str | None) -> dict:
    """WhatsApp interactive payload: up to 3 reply buttons, or one link button."""
    texto = (texto or "").strip()
    if not texto:
        raise EnvioRechazado("Escribe el mensaje que acompaña a los botones.")
    if len(texto) > 1024:
        raise EnvioRechazado("El mensaje con botones puede tener hasta 1024 caracteres.")
    if enlace_url:
        url = enlace_url.strip()
        if not url.lower().startswith(("https://", "http://")):
            raise EnvioRechazado("La liga del botón debe empezar con https://")
        titulo = (enlace_titulo or "Ver más").strip()[:MAX_TITULO_BOTON]
        return {"type": "cta_url", "body": {"text": texto},
                "action": {"name": "cta_url", "parameters": {"display_text": titulo, "url": url}}}
    limpios = [b.strip() for b in (botones or []) if b and b.strip()]
    if not limpios:
        raise EnvioRechazado("Agrega al menos un botón.")
    if len(limpios) > MAX_BOTONES:
        raise EnvioRechazado("WhatsApp permite hasta 3 botones por mensaje.")
    largos = [b for b in limpios if len(b) > MAX_TITULO_BOTON]
    if largos:
        raise EnvioRechazado(f"Cada botón puede tener hasta {MAX_TITULO_BOTON} letras: «{largos[0]}» es muy largo.")
    if len({b.lower() for b in limpios}) != len(limpios):
        raise EnvioRechazado("Hay dos botones con el mismo texto.")
    return {"type": "button", "body": {"text": texto},
            "action": {"buttons": [{"type": "reply", "reply": {"id": f"b{i + 1}", "title": b}}
                                   for i, b in enumerate(limpios)]}}


def cuerpo_de_botones(interactivo: dict) -> str:
    texto = interactivo["body"]["text"]
    if interactivo["type"] == "cta_url":
        p = interactivo["action"]["parameters"]
        return f"{texto}\n[botón: {p['display_text']} → {p['url']}]"
    return texto + "\n" + " ".join(f"[{b['reply']['title']}]" for b in interactivo["action"]["buttons"])


async def _post_meta(httpx, url: str, numero: dict, **kwargs) -> tuple[dict | None, dict | None]:
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(url, headers={"Authorization": f"Bearer {numero['access_token']}"}, **kwargs)
    try:
        data = r.json()
    except Exception:
        data = {}
    if r.status_code >= 400:
        err = (data or {}).get("error") or {}
        return None, {"code": err.get("code"), "message": err.get("message") or "WhatsApp rechazó el envío."}
    return data, None


async def mandar_a_meta(numero: dict, wa_id: str, *, httpx, GRAPH_API: str, envio: Envio | None = None,
                        texto: str = "", interactivo: dict | None = None, link: str | None = None,
                        link_tipo: str | None = None, link_nombre: str | None = None,
                        revisar_token=None) -> tuple[str | None, dict | None]:
    """Upload (if a file) and send. Returns (wamid, error)."""
    if not numero.get("access_token"):
        err = {"code": 190, "message": "Este número no tiene un token de acceso válido."}
        registrar_error(err)
        return None, err
    base = f"{GRAPH_API}/{numero['phone_number_id']}"
    cuerpo: dict = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": wa_id}
    if envio is not None:
        subido, err = await _post_meta(
            httpx, f"{base}/media", numero, data={"messaging_product": "whatsapp", "type": envio.mime},
            files={"file": (envio.nombre, envio.contenido, envio.mime)})
        if err:
            registrar_error(err)
            if revisar_token:
                await revisar_token(numero, err)
            return None, err
        medio: dict = {"id": subido.get("id")}
        if envio.tipo in ("image", "video", "document") and texto:
            medio["caption"] = texto[:1024]
        if envio.tipo == "document":
            medio["filename"] = envio.nombre
        cuerpo.update({"type": envio.tipo, envio.tipo: medio})
    elif link:
        medio = {"link": link}
        if link_tipo in ("image", "video", "document") and texto:
            medio["caption"] = texto[:1024]
        if link_tipo == "document":
            medio["filename"] = link_nombre or "archivo"
        cuerpo.update({"type": link_tipo, link_tipo: medio})
    else:
        cuerpo.update({"type": "interactive", "interactive": interactivo})
    data, err = await _post_meta(httpx, f"{base}/messages", numero, json=cuerpo)
    if err:
        registrar_error(err)
        if revisar_token:
            await revisar_token(numero, err)
        return None, err
    limpiar_error()
    mensajes = (data or {}).get("messages") or []
    return (mensajes[0].get("id") if mensajes else None), None


async def _conversacion(conversacion_id, request, *, _require_user, _ids_visibles, sb_get, _in_filter,
                        HTTPException):
    user_id = await _require_user(request)
    ids = await _ids_visibles(user_id)
    conv_rows = await sb_get("wa2_conversaciones", {"id": f"eq.{conversacion_id}", "user_id": _in_filter(ids),
                                                    "select": "*", "limit": "1"})
    if not conv_rows:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    conv = conv_rows[0]
    contacto_rows = await sb_get("wa2_contactos", {"id": f"eq.{conv['contacto_id']}", "select": "*", "limit": "1"})
    numero_rows = await sb_get("wa2_numeros", {"id": f"eq.{conv['numero_id']}", "select": "*", "limit": "1"})
    if not numero_rows:
        raise HTTPException(status_code=404, detail="Número no encontrado")
    return user_id, conv, (contacto_rows[0] if contacto_rows else {}), numero_rows[0]


def _error_http(error: dict, HTTPException):
    if error.get("code") == 131047:
        return HTTPException(status_code=409, detail={
            "ventana_cerrada": True,
            "mensaje": "Pasaron más de 24 horas desde el último mensaje del prospecto. "
                       "WhatsApp ya no deja mandar archivos ni botones — usa una plantilla para reabrir la conversación."})
    return HTTPException(status_code=502, detail=_explicar_error(error))


async def wa2_enviar_adjunto_core(conversacion_id: str, contenido: bytes, nombre: str | None, mime: str | None,
                                  texto: str, voz: bool, request, *, _require_user, _ids_visibles, sb_get,
                                  _in_filter, HTTPException, httpx, GRAPH_API, _guardar_mensaje,
                                  _guardar_archivo, _pausar_por_respuesta_manual, revisar_token=None):
    autor_id, conv, contacto, numero = await _conversacion(
        conversacion_id, request, _require_user=_require_user, _ids_visibles=_ids_visibles, sb_get=sb_get,
        _in_filter=_in_filter, HTTPException=HTTPException)
    texto = (texto or "").strip()[:1024]
    try:
        envio = await preparar_envio(contenido, nombre, mime, voz=voz)
    except EnvioRechazado as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.mensaje)
    wamid, error = await mandar_a_meta(numero, contacto.get("wa_id"), httpx=httpx, GRAPH_API=GRAPH_API,
                                       envio=envio, texto=texto, revisar_token=revisar_token)
    if error:
        raise _error_http(error, HTTPException)
    if envio.tipo == "audio" and texto:
        # WhatsApp audios have no caption: the text goes right after.
        from routers.whatsapp_cloud_api import send_text_detallado
        wamid_texto, _ = await send_text_detallado(numero, contacto.get("wa_id"), texto)
    else:
        wamid_texto = None
    media_url, media_path = await _guardar_archivo(conv["user_id"], conv["id"], envio.contenido,
                                                   envio.mime, f"enviado.{envio.extension}")
    await _guardar_mensaje(conv["user_id"], conv["contacto_id"], conv["id"], wamid, "out", "agente",
                           cuerpo_para_bandeja(envio, "" if wamid_texto else texto), media_url, media_path, autor_id=autor_id)
    if wamid_texto:
        await _guardar_mensaje(conv["user_id"], conv["contacto_id"], conv["id"], wamid_texto, "out", "agente", texto, autor_id=autor_id)
    pausa = await _pausar_por_respuesta_manual(conv, numero)
    return {"ok": True, "tipo": "voz" if envio.voz else envio.tipo, **pausa}


async def wa2_enviar_botones_core(req, request, *, _require_user, _ids_visibles, sb_get, _in_filter,
                                  HTTPException, httpx, GRAPH_API, _guardar_mensaje,
                                  _pausar_por_respuesta_manual, revisar_token=None):
    autor_id, conv, contacto, numero = await _conversacion(
        req.conversacion_id, request, _require_user=_require_user, _ids_visibles=_ids_visibles, sb_get=sb_get,
        _in_filter=_in_filter, HTTPException=HTTPException)
    try:
        interactivo = mensaje_de_botones(req.texto, req.botones, req.enlace_titulo, req.enlace_url)
    except EnvioRechazado as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.mensaje)
    wamid, error = await mandar_a_meta(numero, contacto.get("wa_id"), httpx=httpx, GRAPH_API=GRAPH_API,
                                       interactivo=interactivo, revisar_token=revisar_token)
    if error:
        raise _error_http(error, HTTPException)
    await _guardar_mensaje(conv["user_id"], conv["contacto_id"], conv["id"], wamid, "out", "agente",
                           cuerpo_de_botones(interactivo), autor_id=autor_id)
    pausa = await _pausar_por_respuesta_manual(conv, numero)
    return {"ok": True, **pausa}


def menu_interactivo(pregunta: str, opciones: list[str]) -> dict | None:
    """A flow menu as real WhatsApp buttons (up to 3 short options) or a list
    (up to 10). None when it can't be shown that way (then it goes as text)."""
    pregunta = (pregunta or "").strip() or "Elige una opción:"
    ops = [o.strip() for o in opciones if o and o.strip()]
    if not 2 <= len(ops) <= 10 or len(pregunta) > 1024:
        return None
    if len(ops) <= MAX_BOTONES and all(len(o) <= MAX_TITULO_BOTON for o in ops):
        return {"type": "button", "body": {"text": pregunta},
                "action": {"buttons": [{"type": "reply", "reply": {"id": f"op{i + 1}", "title": o}}
                                       for i, o in enumerate(ops)]}}
    def _corto(o: str) -> str:
        # Cut on a word: the reply must still be contained in the option's
        # text so the flow recognizes it.
        return o if len(o) <= 24 else (o[:24].rsplit(" ", 1)[0] or o[:24]).rstrip(" ,.")
    filas = [{"id": f"op{i + 1}", "title": _corto(o), **({"description": o[:72]} if len(o) > 24 else {})}
             for i, o in enumerate(ops)]
    return {"type": "list", "body": {"text": pregunta},
            "action": {"button": "Ver opciones", "sections": [{"title": "Opciones", "rows": filas}]}}
