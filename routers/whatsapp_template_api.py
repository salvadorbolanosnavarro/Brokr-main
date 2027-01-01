from __future__ import annotations

from routers.whatsapp_inbox_adjuntos import EnvioRechazado
from routers.whatsapp_plantillas_media import (
    ENCABEZADO_ACEPTA, componentes_creacion, componentes_envio, resumen_plantilla, ruta_es_de,
    subir_ejemplo_a_meta,
)
from routers.whatsapp_send_errors import explicar as _explicar_error


async def _firmar(ruta: str) -> str | None:
    from core.storage import create_signed_object_urls
    from routers.whatsapp_media_storage import WA_MEDIA_BUCKET
    firmadas = await create_signed_object_urls(WA_MEDIA_BUCKET, [ruta], expires_in=3600)
    return firmadas.get(ruta)


async def wa2_plantillas_list_core(request, numero_id: str, *, _require_user, _ids_visibles,
                                   sb_get, _in_filter, HTTPException, httpx, GRAPH_API, log):
    user_id = await _require_user(request)
    ids = await _ids_visibles(user_id)
    numero_rows = await sb_get("wa2_numeros", {"id": f"eq.{numero_id}", "user_id": _in_filter(ids),
                                                "select": "*", "limit": "1"})
    if not numero_rows:
        raise HTTPException(status_code=404, detail="Número no encontrado")
    numero = numero_rows[0]
    if not numero.get("waba_id") or not numero.get("access_token"):
        return {"plantillas": []}
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(f"{GRAPH_API}/{numero['waba_id']}/message_templates",
                        params={"access_token": numero["access_token"], "limit": 100})
    if r.status_code >= 400:
        log.error("No se pudieron listar plantillas (%s): %s", numero["waba_id"], r.text[:300])
        raise HTTPException(status_code=502, detail="Meta no pudo listar las plantillas de este número.")
    plantillas = []
    for t in r.json().get("data", []):
        cuerpo = next((c.get("text") for c in t.get("components", []) if c.get("type") == "BODY"), "")
        plantillas.append({
            "nombre": t.get("name"), "idioma": t.get("language"), "estatus": t.get("status"),
            "categoria": t.get("category"), "cuerpo": cuerpo,
            **resumen_plantilla(t.get("components")),
        })
    return {"plantillas": plantillas}


async def wa2_plantilla_crear_core(req, request, *, _require_user, _ids_visibles, sb_get,
                                   _in_filter, HTTPException, re, httpx, GRAPH_API, log):
    user_id = await _require_user(request)
    ids = await _ids_visibles(user_id)
    numero_rows = await sb_get("wa2_numeros", {"id": f"eq.{req.numero_id}", "user_id": _in_filter(ids),
                                                "select": "*", "limit": "1"})
    if not numero_rows:
        raise HTTPException(status_code=404, detail="Número no encontrado")
    numero = numero_rows[0]
    if not numero.get("waba_id") or not numero.get("access_token"):
        raise HTTPException(status_code=400, detail="Este número todavía no está conectado del todo con Meta.")

    nombre = re.sub(r"[^a-z0-9_]", "_", req.nombre.strip().lower())
    tipo_cab = (getattr(req, "encabezado_tipo", None) or "").strip().lower()
    ruta_cab = getattr(req, "encabezado_ruta", None)
    handle = None
    if tipo_cab in ENCABEZADO_ACEPTA:
        # The file was uploaded to the advisor's library: it must be theirs
        # (or their team's) and of the right kind for this header.
        from core.storage import download_object
        from routers.whatsapp_media_storage import WA_MEDIA_BUCKET
        from routers.whatsapp_plantillas_media import tipo_por_ruta
        if not ruta_es_de(ruta_cab, ids):
            raise HTTPException(status_code=400, detail="Sube primero la foto, video o PDF del encabezado.")
        if tipo_por_ruta(ruta_cab) not in ENCABEZADO_ACEPTA[tipo_cab]:
            pide = {"imagen": "una foto JPG o PNG", "video": "un video MP4", "documento": "un PDF"}[tipo_cab]
            raise HTTPException(status_code=400, detail=f"Este encabezado necesita {pide}.")
        if tipo_cab == "documento" and not ruta_cab.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="El encabezado de documento solo acepta PDF.")
        from core.config import settings
        contenido = await download_object(WA_MEDIA_BUCKET, ruta_cab)
        mime = {"jpg": "image/jpeg", "png": "image/png", "mp4": "video/mp4", "3gp": "video/3gpp",
                "pdf": "application/pdf"}.get(ruta_cab.rsplit(".", 1)[-1].lower(), "application/octet-stream")
        try:
            handle = await subir_ejemplo_a_meta(numero, contenido, mime, ruta_cab.rsplit("/", 1)[-1],
                                                httpx=httpx, GRAPH_API=GRAPH_API, app_id=settings.wa2_meta_app_id)
        except EnvioRechazado as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.mensaje)
    try:
        componentes = componentes_creacion(
            req.cuerpo, req.variables_ejemplo, req.footer, tipo_cab or None,
            getattr(req, "encabezado_texto", None), handle, getattr(req, "botones", None))
    except EnvioRechazado as exc:
        raise HTTPException(status_code=400, detail=exc.mensaje)

    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(f"{GRAPH_API}/{numero['waba_id']}/message_templates",
                         headers={"Authorization": f"Bearer {numero['access_token']}"},
                         json={"name": nombre, "language": req.idioma,
                               "category": req.categoria, "components": componentes})
    if r.status_code >= 400:
        log.error("No se pudo crear la plantilla (%s): %s", numero["waba_id"], r.text[:300])
        try:
            err = r.json().get("error", {})
            msg = err.get("error_user_msg") or err.get("message")
        except Exception:
            msg = None
        raise HTTPException(status_code=502,
            detail=msg or "Meta rechazó la plantilla. Revisa que el texto no tenga datos personales sueltos "
                          "(usa {{1}}, {{2}}… para lo que cambie en cada envío) y que no repita mucho espacio o salto de línea.")
    if handle:
        # Keep the file so every send (chat, campaigns) carries it.
        from routers.whatsapp_data import sb_delete, sb_post
        try:
            await sb_delete("wa2_plantilla_medios", {"numero_id": f"eq.{numero['id']}", "nombre": f"eq.{nombre}",
                                                     "idioma": f"eq.{req.idioma}"})
            await sb_post("wa2_plantilla_medios", {"user_id": numero["user_id"], "numero_id": numero["id"],
                                                   "nombre": nombre, "idioma": req.idioma, "tipo": tipo_cab,
                                                   "ruta": ruta_cab})
        except Exception as exc:  # pragma: no cover
            log.warning("No se guardó el archivo de la plantilla %s: %s", nombre, exc)
    return {"ok": True, "nombre": nombre}


async def wa2_enviar_plantilla_core(req, request, *, _require_user, _ids_visibles, sb_get,
                                    _in_filter, HTTPException, httpx, GRAPH_API, log,
                                    _guardar_mensaje):
    user_id = await _require_user(request)
    ids = await _ids_visibles(user_id)
    conv_rows = await sb_get("wa2_conversaciones", {"id": f"eq.{req.conversacion_id}", "user_id": _in_filter(ids),
                                                    "select": "*", "limit": "1"})
    if not conv_rows:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    conv = conv_rows[0]
    contacto_rows = await sb_get("wa2_contactos", {"id": f"eq.{conv['contacto_id']}", "select": "*", "limit": "1"})
    contacto = contacto_rows[0] if contacto_rows else {}
    numero_rows = await sb_get("wa2_numeros", {"id": f"eq.{conv['numero_id']}", "select": "*", "limit": "1"})
    if not numero_rows:
        raise HTTPException(status_code=404, detail="Número no encontrado")
    numero = numero_rows[0]

    componentes = await componentes_envio(numero, req.nombre, req.idioma, req.variables,
                                          sb_get=sb_get, httpx=httpx, GRAPH_API=GRAPH_API, firmar=_firmar)

    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(f"{GRAPH_API}/{numero['phone_number_id']}/messages",
                         headers={"Authorization": f"Bearer {numero['access_token']}"},
                         json={"messaging_product": "whatsapp", "to": contacto.get("wa_id"), "type": "template",
                               "template": {"name": req.nombre, "language": {"code": req.idioma},
                                           "components": componentes}})
    if r.status_code >= 400:
        log.error("Envío de plantilla falló (%s): %s", numero["phone_number_id"], r.text[:300])
        try:
            err = r.json().get("error") or {}
        except Exception:
            err = {}
        raise HTTPException(status_code=502, detail=_explicar_error(
            {"code": err.get("code"), "message": err.get("message")}))

    d = r.json()
    msgs = d.get("messages") or []
    wamid = msgs[0].get("id") if msgs else None
    resumen = f"[Plantilla: {req.nombre}]" + (" " + " · ".join(req.variables) if req.variables else "")
    await _guardar_mensaje(conv["user_id"], conv["contacto_id"], conv["id"], wamid, "out", "agente", resumen, autor_id=user_id)
    return {"ok": True}
