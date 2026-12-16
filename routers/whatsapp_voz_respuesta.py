"""CeciliA contesta con nota de voz cuando el asesor le habló con nota de voz.

Pensado para cuando el asesor va manejando: le dicta a CeciliA y ella le
contesta hablando (qué dato le falta, qué ya quedó), así no tiene que leer la
pantalla. El texto se sigue mandando siempre — la nota de voz es un extra y,
si algo falla (sin llave de Gemini, sin ffmpeg, Meta la rechaza), simplemente
no sale y el texto ya llegó.

Voz: Gemini TTS (la misma llave GEMINI_API_KEY que ya usa la plataforma).
Devuelve PCM 16-bit 24 kHz mono; ffmpeg lo pasa a OGG/Opus, que es el formato
que WhatsApp muestra como nota de voz.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import re
import shutil

import httpx

from core.config import settings

log = logging.getLogger("broquer.whatsapp2.voz")
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
# Se prueban en orden: si Google retira o renombra uno, la voz no se apaga.
TTS_MODELOS = ("gemini-2.5-flash-preview-tts", "gemini-2.5-flash-tts", "gemini-2.5-pro-preview-tts")
TTS_VOZ = "Kore"  # voz femenina, clara: la de CeciliA
MAX_CARACTERES = 700


def es_nota_de_voz(texto: str) -> bool:
    return (texto or "").lstrip().lower().startswith("[nota de voz")


def texto_para_hablar(texto: str) -> str:
    """Quita lo que suena mal leído en voz alta: ligas, viñetas, markdown, ids."""
    t = re.sub(r"https?://\S+", "", texto or "")
    t = re.sub(r"\bid=\S+", "", t)
    t = re.sub(r"[*_`#>•]", "", t)
    t = re.sub(r"\s*\n+\s*", ". ", t)
    t = re.sub(r"\.\s*\.", ".", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" .")
    if len(t) > MAX_CARACTERES:
        corte = t[:MAX_CARACTERES].rsplit(". ", 1)[0]
        t = corte if len(corte) > 200 else t[:MAX_CARACTERES]
    return t


async def sintetizar(texto: str) -> bytes | None:
    """Texto → PCM 24 kHz con Gemini TTS. None si no hay llave o falla."""
    llave = settings.gemini_api_key
    if not llave or not texto:
        return None
    cuerpo = {
        "contents": [{"parts": [{"text": "Dilo en español de México, tono cálido, claro y a buen ritmo: "
                                         + texto}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": TTS_VOZ}}},
        },
    }
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            for modelo in TTS_MODELOS:
                r = await c.post(f"{GEMINI_BASE}/models/{modelo}:generateContent",
                                 headers={"x-goog-api-key": llave, "Content-Type": "application/json"},
                                 json=cuerpo)
                if r.status_code >= 400:
                    log.warning("Gemini TTS %s %s: %s", modelo, r.status_code, r.text[:200])
                    if r.status_code in (400, 404):
                        continue  # modelo retirado o renombrado: el siguiente
                    return None
                for cand in r.json().get("candidates") or []:
                    for parte in (cand.get("content") or {}).get("parts") or []:
                        datos = (parte.get("inlineData") or parte.get("inline_data") or {}).get("data")
                        if datos:
                            return base64.b64decode(datos)
                return None
    except Exception as e:
        log.warning("Gemini TTS falló: %s", e)
    return None


async def pcm_a_ogg(pcm: bytes, frecuencia: int = 24000) -> bytes | None:
    if not pcm or not shutil.which("ffmpeg"):
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(frecuencia),
            "-ac", "1", "-i", "pipe:0", "-c:a", "libopus", "-b:a", "32k", "-ar", "48000",
            "-application", "voip", "-f", "ogg", "pipe:1",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        salida, err = await asyncio.wait_for(proc.communicate(pcm), timeout=60)
        if proc.returncode != 0 or not salida:
            log.warning("ffmpeg no pudo convertir la voz: %s", (err or b"")[:200])
            return None
        return salida
    except Exception as e:
        log.warning("ffmpeg falló: %s", e)
        return None


async def responder_con_voz(numero: dict, wa_id: str, texto: str, *,
                            enviar_audio) -> tuple[str | None, bytes | None]:
    """Sintetiza y manda la nota de voz. Devuelve (wamid, ogg) o (None, None). Nunca levanta."""
    hablado = texto_para_hablar(texto)
    if not hablado:
        return None, None
    pcm = await sintetizar(hablado)
    ogg = await pcm_a_ogg(pcm) if pcm else None
    if not ogg:
        return None, None
    try:
        return await enviar_audio(numero, wa_id, ogg), ogg
    except Exception as e:
        log.warning("No se pudo mandar la nota de voz: %s", e)
        return None, None
