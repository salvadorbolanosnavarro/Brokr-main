"""Modo asesor de WhatsApp: el dueño del número le dicta acciones a la IA.

Usa SOLO la IA propia del usuario (Claude o ChatGPT), nunca la llave del
servidor. Sin IA propia, la orden queda guardada en la bandeja sin procesar.
"""
from __future__ import annotations

from routers.whatsapp_ia_propia import conversar, es_falla_de_llave

NO_PUDE = "No pude procesar tu instrucción ahorita. Mándamela de nuevo en un momento."


async def _broq_asesor_core(item: dict, numero: dict, user_id: str, *,
                            _entrenamiento_de, sb_get, HISTORY_LIMIT,
                            _fmt_fecha_larga, _hora_local, httpx,
                            ASESOR_TOOLS, log, _asesor_ejecutar_tool,
                            _wa_send_text, _guardar_mensaje,
                            llave_de, on_llave_falla=None):
    try:
        llave = await llave_de(user_id)
    except Exception as e:
        log.warning("Modo asesor: no se pudo leer la IA propia de %s: %s", user_id, e)
        llave = None
    if not llave:
        # Sin IA propia no se gasta la llave del servidor: el mensaje ya quedó
        # guardado en la bandeja y no se procesa (sin error).
        log.info("Modo asesor: %s no tiene IA propia; la orden queda sin procesar", user_id)
        return
    entren = await _entrenamiento_de(user_id, numero["id"])
    zona = entren.get("zona_horaria")

    conv_rows = await sb_get("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}",
                                                    "select": "asesor_ctx", "limit": "1"})
    ctx = (conv_rows[0].get("asesor_ctx") or {}) if conv_rows else {}
    ctx_txt = ""
    if ctx:
        partes_ctx = []
        if ctx.get("ultima_tarea_id"):
            partes_ctx.append(f"la última tarea creada o tocada es id={ctx['ultima_tarea_id']} "
                              f"('{ctx.get('ultima_tarea_titulo') or ''}')")
        for d in ("contacto", "propiedad", "tarea"):
            if ctx.get(f"ultimo_{d}_id"):
                partes_ctx.append(f"el último {d} tocado es id={ctx[f'ultimo_{d}_id']} "
                                  f"('{ctx.get(f'ultimo_{d}_nombre') or ''}')")
        if partes_ctx:
            ctx_txt = ("\nMEMORIA DE ESTA CHARLA: " + "; ".join(partes_ctx) +
                       ". Cuando el asesor diga 'esa misma tarea', 'ese contacto', 'esa casa', "
                       "usa ESTOS ids directo, sin volver a buscar.")

    hist = await sb_get("wa2_mensajes", {"conversacion_id": f"eq.{item['conversacion_id']}",
                                         "select": "direction,body",
                                         "order": "created_at.desc", "limit": str(HISTORY_LIMIT)})
    hist.reverse()
    crudos = [{"role": "user" if m.get("direction") == "in" else "assistant",
               "content": m.get("body") or ""} for m in hist if (m.get("body") or "").strip()]
    while crudos and crudos[0]["role"] != "user":
        crudos.pop(0)
    if not crudos:
        crudos = [{"role": "user", "content": item["texto"]}]
    # Mensajes seguidos del mismo lado se funden en uno: la API exige turnos.
    messages: list = []
    for m in crudos:
        if messages and messages[-1]["role"] == m["role"] and isinstance(messages[-1]["content"], str):
            messages[-1]["content"] += "\n" + m["content"]
        else:
            messages.append(dict(m))

    system = (
        "Eres Broq, el asistente personal del asesor inmobiliario DENTRO de su propio WhatsApp. "
        "Quien te escribe es EL ASESOR dueño del número (NO un cliente): te escribe desde su número "
        "personal, por texto o nota de voz, para dictarte acciones rápidas en Broquer.\n"
        f"Hoy es {_fmt_fecha_larga(_hora_local(zona))}. Español mexicano, directo, mensajes cortos de "
        "WhatsApp, sin emojis.\n"
        "Tus herramientas: buscar contactos, tareas y propiedades; agregar comentarios con fecha a un "
        "contacto, una tarea o una propiedad; y crear tareas nuevas (con vínculo opcional a un contacto "
        "y/o inmueble). Antes de agregar un comentario o vincular algo, BUSCA para usar el id exacto; si "
        "varios coinciden, pregunta cuál en una línea. Si no encuentras nada, dilo tal cual — NUNCA "
        "inventes contactos, tareas, propiedades ni ids. NUNCA digas que algo quedó registrado si el "
        "resultado de la herramienta no lo confirmó.\n"
        "Después de ejecutar, confirma en UNA línea qué quedó registrado y EN QUIÉN o EN QUÉ (el nombre "
        "viene en el tool_result). Si el asesor pide algo fuera de tus herramientas, dile que eso se hace "
        "en la app de Broquer y en qué módulo."
        + ctx_txt
    )

    async def _ejecutar(nombre: str, args: dict) -> str:
        try:
            return await _asesor_ejecutar_tool(user_id, nombre, args or {}, zona, item["conversacion_id"])
        except Exception as e:
            return f"La herramienta falló: {str(e)[:120]}"

    reply = ""
    try:
        status, texto, err = await conversar(llave, system, messages, 900, httpx=httpx,
                                             herramientas=ASESOR_TOOLS, ejecutar=_ejecutar, max_rondas=5)
        if status >= 400:
            log.error("Modo asesor: la IA propia respondió %s %s", status, (err or "")[:200])
            if on_llave_falla and es_falla_de_llave(status, err):
                await on_llave_falla(llave, status, err)
        else:
            reply = texto
    except Exception as e:
        log.exception("Modo asesor reventó: %s", e)

    if not reply:
        reply = NO_PUDE
    wamid = await _wa_send_text(numero, item["wa_id"], reply)
    await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid,
                          "out", "ia", reply)
