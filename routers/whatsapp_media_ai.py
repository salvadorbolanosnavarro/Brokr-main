"""AI processing for WhatsApp voice notes and images.

Las fotos se leen con la IA propia del usuario; las notas de voz con Groq
(llave del servidor, registrada en usage_logs)."""
from __future__ import annotations

import asyncio
import logging

import httpx

from core.config import settings
from core.telemetry import track_audio_usage


log = logging.getLogger("broquer.whatsapp2")
GROQ_API_KEY = settings.groq_api_key
GROQ_BASE = settings.groq_base


async def transcribir_audio(contenido: bytes, mime: str, user_id: str = "") -> str:
    if not GROQ_API_KEY or not contenido:
        return ""
    ext = "ogg"
    if "mp4" in mime or "m4a" in mime:
        ext = "m4a"
    elif "mpeg" in mime or "mp3" in mime:
        ext = "mp3"
    elif "wav" in mime:
        ext = "wav"
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{GROQ_BASE}/audio/transcriptions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
                data={
                    "model": "whisper-large-v3",
                    "language": "es",
                    "response_format": "verbose_json",
                    "timestamp_granularities[]": "segment",
                },
                files={"file": (f"nota.{ext}", contenido, mime or "audio/ogg")},
            )
        if response.status_code >= 400:
            log.warning("Whisper falló: %s %s", response.status_code, response.text[:200])
            return ""
        data = response.json()
        if user_id:
            duracion = 0.0
            try:
                duracion = float(data.get("duration") or 0)
                if duracion <= 0:
                    duracion = max(
                        (float(segmento.get("end") or 0) for segmento in (data.get("segments") or [])),
                        default=0.0,
                    )
            except Exception:
                duracion = 0.0
            asyncio.create_task(
                track_audio_usage(
                    user_id=user_id,
                    modulo="whatsapp",
                    herramienta="nota-voz-transcripcion",
                    modelo="whisper-large-v3",
                    audio_seconds=duracion,
                )
            )
        return (data.get("text") or "").strip()
    except Exception as exc:
        log.warning("Error transcribiendo audio: %s", exc)
        return ""


async def describir_imagen(contenido: bytes, mime: str, user_id: str = "") -> str | None:
    """Lee la foto con la IA propia del usuario (Claude o ChatGPT), nunca con la
    llave del servidor. None = no tiene IA propia: la foto queda sin analizar."""
    from routers.whatsapp_cloud_runtime import _describir_imagen_core
    from routers.whatsapp_data import sb_get, sb_patch
    from routers.whatsapp_ia_propia import llave_de, marcar_falla

    try:
        llave = await llave_de(user_id or None, sb_get=sb_get)
    except Exception as exc:
        log.warning("No se pudo leer la IA propia de %s: %s", user_id, exc)
        llave = None

    async def _falla(cfg: dict, status: int, err: str) -> None:
        try:
            from push import enviar_push
        except Exception:  # pragma: no cover
            async def enviar_push(*a, **k):
                return False
        await marcar_falla(cfg, status, err, sb_patch=sb_patch, enviar_push=enviar_push, log=log)

    return await _describir_imagen_core(contenido, mime, llave=llave, httpx=httpx, log=log,
                                        on_llave_falla=_falla)
