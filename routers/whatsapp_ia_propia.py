"""IA propia: cada usuario puede conectar su cuenta de Claude (Anthropic) o de
ChatGPT (OpenAI) para que lo que gasta la IA de su WhatsApp se cobre a su cuenta.

- La llave se guarda cifrada (misma protección que los tokens de WhatsApp) en
  `ia_llaves`, tabla sin acceso desde el navegador: nunca se devuelve completa,
  solo los últimos 4 caracteres.
- Al guardarla se prueba contra el proveedor y se escoge el modelo.
- Todo lo que la IA hace en su WhatsApp (contestar, leer fotos, alta de
  colegas, modo asesor) usa SOLO esa llave. Si la llave deja de servir (la
  borraron, se quedó sin saldo) NO se usa la del servidor: la llave se marca
  con el problema, se le avisa al usuario y el chat pasa a manual.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException, Request
from pydantic import BaseModel

from core.whatsapp_secrets import cifrar_token, descifrar_token

PROVEEDORES = ("anthropic", "openai")
NOMBRE = {"anthropic": "Claude", "openai": "ChatGPT"}
OPENAI_BASE = "https://api.openai.com/v1"
ANTHROPIC_BASE_DEFAULT = "https://api.anthropic.com/v1"
# De mejor a peor relación calidad/costo para contestar WhatsApp.
PREFERENCIA_OPENAI = ("gpt-5-mini", "gpt-5", "gpt-4.1-mini", "gpt-4.1", "gpt-4o-mini", "gpt-4o")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def elegir_modelo(proveedor: str, disponibles: list[str], preferido: str = "") -> str | None:
    ids = [i for i in disponibles if isinstance(i, str)]
    if proveedor == "anthropic":
        if preferido and preferido in ids:
            return preferido
        for familia in ("sonnet", "opus", "haiku"):
            candidatos = sorted((i for i in ids if familia in i), reverse=True)
            if candidatos:
                return candidatos[0]
        return ids[0] if ids else None
    for p in PREFERENCIA_OPENAI:
        if p in ids:
            return p
    candidatos = sorted((i for i in ids if i.startswith("gpt-") and "audio" not in i and "realtime" not in i),
                        reverse=True)
    return candidatos[0] if candidatos else None


def sumar_uso(uso: dict | None, proveedor: str, data: dict) -> None:
    """Acumula los tokens de una respuesta (para registrar lo que se gasta)."""
    if uso is None or not isinstance(data, dict):
        return
    u = data.get("usage") or {}
    try:
        if proveedor == "openai":
            ti, to = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        else:
            ti = int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0) \
                + int(u.get("cache_creation_input_tokens") or 0)
            to = int(u.get("output_tokens") or 0)
    except Exception:
        return
    uso["tokens_in"] = uso.get("tokens_in", 0) + ti
    uso["tokens_out"] = uso.get("tokens_out", 0) + to


def es_falla_de_llave(status: int, error: str) -> bool:
    """Errores que no se arreglan reintentando: llave mala, sin permiso o sin saldo."""
    e = (error or "").lower()
    if status in (401, 403, 404):
        return True
    if status == 429 and ("insufficient_quota" in e or "quota" in e):
        return True
    if status == 400 and ("credit balance" in e or "billing" in e):
        return True
    return False


def motivo_legible(proveedor: str, status: int, error: str) -> str:
    e = (error or "").lower()
    quien = NOMBRE.get(proveedor, "tu IA")
    if status in (401, 403):
        return f"La llave de {quien} ya no es válida (la borraron o le quitaron permisos)."
    if "quota" in e or "credit" in e or "billing" in e:
        return f"Tu cuenta de {quien} se quedó sin saldo."
    if status == 404:
        return f"Tu cuenta de {quien} no tiene acceso al modelo que se estaba usando."
    return f"Tu cuenta de {quien} rechazó la petición."


async def llamar_modelo(cfg: dict, system: str, msgs: list, max_tokens: int, *, httpx,
                        uso: dict | None = None) -> tuple[int, str, str]:
    """Una llamada al proveedor. Devuelve (status, texto, error)."""
    async with httpx.AsyncClient(timeout=45) as c:
        if cfg.get("proveedor") == "openai":
            r = await c.post(f"{OPENAI_BASE}/chat/completions",
                             headers={"Authorization": f"Bearer {cfg['llave']}", "Content-Type": "application/json"},
                             json={"model": cfg["modelo"], "max_completion_tokens": max_tokens,
                                   "response_format": {"type": "json_object"},
                                   "messages": [{"role": "system", "content": system}] + list(msgs)})
            if r.status_code >= 400:
                return r.status_code, "", r.text[:300]
            d = r.json()
            sumar_uso(uso, "openai", d)
            try:
                texto = d["choices"][0]["message"]["content"] or ""
            except Exception:
                texto = ""
            return r.status_code, texto.strip(), ""
        r = await c.post(f"{cfg.get('base') or ANTHROPIC_BASE_DEFAULT}/messages",
                         headers={"x-api-key": cfg["llave"], "anthropic-version": "2023-06-01",
                                  "Content-Type": "application/json"},
                         json={"model": cfg["modelo"], "max_tokens": max_tokens, "system": system, "messages": msgs})
        if r.status_code >= 400:
            return r.status_code, "", r.text[:300]
        d = r.json()
        sumar_uso(uso, "anthropic", d)
        texto = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
        return r.status_code, texto.strip(), ""


# Los modelos de razonamiento de OpenAI gastan parte del tope en "pensar":
# con un tope chico pueden regresar la respuesta vacía.
MIN_TOKENS_OPENAI = 2000


async def llamar_vision(cfg: dict, partes: list[dict], max_tokens: int, *, httpx,
                        timeout: float = 60) -> tuple[int, str, str]:
    """Una llamada con texto e imágenes a la cuenta del usuario (Claude o ChatGPT).

    ``partes``: [{"texto": "..."} | {"imagen": bytes, "mime": "image/jpeg"}].
    Devuelve (status, texto, error). Respuesta en texto libre (sin forzar JSON).
    """
    import base64
    openai = cfg.get("proveedor") == "openai"
    contenido: list[dict] = []
    for p in partes:
        if p.get("imagen") is not None:
            mime = p.get("mime") or "image/jpeg"
            b64 = base64.b64encode(p["imagen"]).decode()
            if openai:
                contenido.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            else:
                contenido.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
        elif p.get("texto"):
            contenido.append({"type": "text", "text": p["texto"]})
    async with httpx.AsyncClient(timeout=timeout) as c:
        if openai:
            r = await c.post(f"{OPENAI_BASE}/chat/completions",
                             headers={"Authorization": f"Bearer {cfg['llave']}", "Content-Type": "application/json"},
                             json={"model": cfg["modelo"], "max_completion_tokens": max(max_tokens, MIN_TOKENS_OPENAI),
                                   "messages": [{"role": "user", "content": contenido}]})
            if r.status_code >= 400:
                return r.status_code, "", r.text[:300]
            try:
                texto = r.json()["choices"][0]["message"]["content"] or ""
            except Exception:
                texto = ""
            return r.status_code, texto.strip(), ""
        r = await c.post(f"{cfg.get('base') or ANTHROPIC_BASE_DEFAULT}/messages",
                         headers={"x-api-key": cfg["llave"], "anthropic-version": "2023-06-01",
                                  "Content-Type": "application/json"},
                         json={"model": cfg["modelo"], "max_tokens": max_tokens,
                               "messages": [{"role": "user", "content": contenido}]})
        if r.status_code >= 400:
            return r.status_code, "", r.text[:300]
        d = r.json()
        texto = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
        return r.status_code, texto.strip(), ""


async def conversar(cfg: dict, system: str, msgs: list, max_tokens: int, *, httpx, herramientas=None,
                    ejecutar=None, max_rondas: int = 4, uso: dict | None = None) -> tuple[int, str, str]:
    """Como llamar_modelo, pero la IA puede consultar herramientas (varias
    rondas) antes de dar su respuesta final. Sin herramientas es una sola llamada."""
    if not herramientas or not ejecutar:
        return await llamar_modelo(cfg, system, msgs, max_tokens, httpx=httpx, uso=uso)
    import json as _json
    openai = cfg.get("proveedor") == "openai"
    if openai:
        mensajes = [{"role": "system", "content": system}] + list(msgs)
        tools = [{"type": "function", "function": {"name": h["name"], "description": h["description"],
                                                   "parameters": h["input_schema"]}} for h in herramientas]
    else:
        mensajes = list(msgs)
    async with httpx.AsyncClient(timeout=60) as c:
        for ronda in range(max_rondas + 1):
            ultima = ronda == max_rondas      # en la última ya no se vale consultar: tiene que contestar
            if openai:
                r = await c.post(f"{OPENAI_BASE}/chat/completions",
                                 headers={"Authorization": f"Bearer {cfg['llave']}", "Content-Type": "application/json"},
                                 json={"model": cfg["modelo"], "max_completion_tokens": max_tokens,
                                       "messages": mensajes, "tools": tools,
                                       "tool_choice": "none" if ultima else "auto"})
            else:
                r = await c.post(f"{cfg.get('base') or ANTHROPIC_BASE_DEFAULT}/messages",
                                 headers={"x-api-key": cfg["llave"], "anthropic-version": "2023-06-01",
                                          "Content-Type": "application/json"},
                                 json={"model": cfg["modelo"], "max_tokens": max_tokens, "system": system,
                                       "messages": mensajes, "tools": herramientas,
                                       "tool_choice": {"type": "none" if ultima else "auto"}})
            if r.status_code >= 400:
                return r.status_code, "", r.text[:300]
            d = r.json()
            sumar_uso(uso, "openai" if openai else "anthropic", d)
            if openai:
                try:
                    msg = d["choices"][0]["message"]
                except Exception:
                    return r.status_code, "", "respuesta sin mensaje"
                llamadas = msg.get("tool_calls") or []
                if not llamadas:
                    return r.status_code, (msg.get("content") or "").strip(), ""
                mensajes.append({"role": "assistant", "content": msg.get("content"), "tool_calls": llamadas})
                for ll in llamadas:
                    fn = ll.get("function") or {}
                    try:
                        args = _json.loads(fn.get("arguments") or "{}")
                    except Exception:
                        args = {}
                    mensajes.append({"role": "tool", "tool_call_id": ll.get("id"),
                                     "content": await ejecutar(fn.get("name"), args)})
            else:
                bloques = d.get("content") or []
                usos = [b for b in bloques if b.get("type") == "tool_use"]
                if not usos:
                    texto = "".join(b.get("text", "") for b in bloques if b.get("type") == "text")
                    return r.status_code, texto.strip(), ""
                mensajes.append({"role": "assistant", "content": bloques})
                mensajes.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": u.get("id"),
                     "content": await ejecutar(u.get("name"), u.get("input") or {})} for u in usos]})
    return 200, "", "la IA no terminó de contestar"


async def probar_llave(proveedor: str, llave: str, *, httpx, preferido: str = "") -> tuple[str | None, str]:
    """Prueba la llave pidiendo la lista de modelos. Devuelve (modelo, error)."""
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            if proveedor == "openai":
                r = await c.get(f"{OPENAI_BASE}/models", headers={"Authorization": f"Bearer {llave}"})
            else:
                r = await c.get(f"{ANTHROPIC_BASE_DEFAULT}/models?limit=100",
                                headers={"x-api-key": llave, "anthropic-version": "2023-06-01"})
    except Exception:
        return None, f"No se pudo conectar con {NOMBRE[proveedor]}. Intenta de nuevo en un momento."
    if r.status_code in (401, 403):
        return None, f"{NOMBRE[proveedor]} dice que esa llave no es válida. Revisa que la copiaste completa."
    if r.status_code >= 400:
        return None, f"{NOMBRE[proveedor]} no aceptó la llave (error {r.status_code})."
    ids = [m.get("id") for m in (r.json().get("data") or []) if isinstance(m, dict)]
    modelo = elegir_modelo(proveedor, ids, preferido)
    if not modelo:
        return None, f"Esa cuenta de {NOMBRE[proveedor]} no tiene ningún modelo que sirva para contestar WhatsApp."
    return modelo, ""


async def estado_llave(user_id: str | None, *, sb_get) -> tuple[str, dict | None, str]:
    """En qué situación está la IA propia del usuario.

    Devuelve (estado, cfg, motivo):
    - ("propia", cfg, "")    la llave sirve: cfg listo para usarse.
    - ("rota", None, motivo) conectó una llave pero ya no sirve (o no se puede leer).
    - ("ninguna", None, "")  nunca conectó una.
    """
    if not user_id:
        return "ninguna", None, ""
    filas = await sb_get("ia_llaves", {"user_id": f"eq.{user_id}", "select": "*", "limit": "1"})
    if not filas:
        return "ninguna", None, ""
    fila = filas[0]
    nombre = NOMBRE.get(fila.get("proveedor"), "tu IA")
    if not fila.get("valida"):
        return "rota", None, fila.get("error") or f"Tu cuenta de {nombre} dejó de funcionar."
    llave = descifrar_token(fila.get("llave") or "")
    if not llave or fila.get("proveedor") not in PROVEEDORES or not fila.get("modelo"):
        return "rota", None, f"No se pudo usar tu cuenta de {nombre}. Vuelve a conectarla."
    return "propia", {"user_id": user_id, "proveedor": fila["proveedor"], "llave": llave,
                      "modelo": fila["modelo"]}, ""


async def llave_de(user_id: str | None, *, sb_get) -> dict | None:
    """La llave lista para usarse, o None si el usuario no tiene (o no sirve)."""
    _estado_llave, cfg, _motivo = await estado_llave(user_id, sb_get=sb_get)
    return cfg


async def marcar_falla(cfg: dict, status: int, error: str, *, sb_patch, enviar_push, log) -> str:
    """Marca la llave como rota y le avisa al usuario. Devuelve el motivo legible."""
    motivo = motivo_legible(cfg["proveedor"], status, error)
    log.warning("IA propia de %s falló (%s): %s", cfg.get("user_id"), status, error[:200])
    try:
        await sb_patch("ia_llaves", {"user_id": f"eq.{cfg['user_id']}"},
                       {"valida": False, "error": motivo, "updated_at": _now()})
        await enviar_push(cfg["user_id"], "Tu IA propia dejó de funcionar",
                          motivo + " Mientras la arreglas, la IA no contesta ni lee fotos en tus WhatsApp: "
                          "los chats que te escriban pasan a manual.",
                          datos={"tipo": "whatsapp"})
    except Exception as e:  # el aviso nunca debe tumbar la respuesta al cliente
        log.warning("No se pudo marcar la falla de la IA propia: %s", e)
    return motivo


# ── Configuración (Recepción IA) ────────────────────────────────────────────
class IaPropiaReq(BaseModel):
    proveedor: str
    llave: str


def _estado(fila: dict | None) -> dict:
    if not fila:
        return {"conectada": False}
    llave = descifrar_token(fila.get("llave") or "") or ""
    return {"conectada": True, "proveedor": fila.get("proveedor"), "nombre": NOMBRE.get(fila.get("proveedor"), ""),
            "modelo": fila.get("modelo"), "valida": bool(fila.get("valida")), "error": fila.get("error"),
            "termina_en": llave[-4:] if len(llave) >= 8 else ""}


async def ia_propia_get_core(request: Request, *, _require_user, sb_get) -> dict:
    user_id = await _require_user(request)
    filas = await sb_get("ia_llaves", {"user_id": f"eq.{user_id}", "select": "*", "limit": "1"})
    return _estado(filas[0] if filas else None)


async def ia_propia_put_core(req: IaPropiaReq, request: Request, *, _require_user, sb_get, sb_patch, sb_post,
                             httpx, WA2_MODEL) -> dict:
    user_id = await _require_user(request)
    proveedor = (req.proveedor or "").strip().lower()
    llave = (req.llave or "").strip()
    if proveedor not in PROVEEDORES:
        raise HTTPException(status_code=400, detail="Elige Claude o ChatGPT.")
    if len(llave) < 20 or " " in llave:
        raise HTTPException(status_code=400, detail="Esa llave está incompleta. Cópiala completa desde tu cuenta.")
    modelo, error = await probar_llave(proveedor, llave, httpx=httpx, preferido=WA2_MODEL)
    if not modelo:
        raise HTTPException(status_code=400, detail=error)
    fila = {"proveedor": proveedor, "llave": cifrar_token(llave), "modelo": modelo, "valida": True,
            "error": None, "updated_at": _now()}
    existe = await sb_get("ia_llaves", {"user_id": f"eq.{user_id}", "select": "user_id", "limit": "1"})
    if existe:
        guardado = await sb_patch("ia_llaves", {"user_id": f"eq.{user_id}"}, fila)
    else:
        guardado = await sb_post("ia_llaves", dict(fila, user_id=user_id, created_at=_now()))
    if not guardado:
        raise HTTPException(status_code=500, detail="No se pudo guardar la llave. Intenta de nuevo en un momento.")
    filas = await sb_get("ia_llaves", {"user_id": f"eq.{user_id}", "select": "*", "limit": "1"})
    return _estado(filas[0] if filas else None)


async def ia_propia_delete_core(request: Request, *, _require_user, sb_delete) -> dict:
    user_id = await _require_user(request)
    await sb_delete("ia_llaves", {"user_id": f"eq.{user_id}"})
    return {"conectada": False}
