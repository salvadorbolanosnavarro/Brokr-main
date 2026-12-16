"""WhatsApp advisor-mode Anthropic orchestration."""
from __future__ import annotations


async def _broq_asesor_core(item: dict, numero: dict, user_id: str, *,
                            _entrenamiento_de, sb_get, HISTORY_LIMIT,
                            _fmt_fecha_larga, _hora_local, httpx,
                            ANTHROPIC_BASE, ANTHROPIC_API_KEY, WA2_MODEL,
                            ASESOR_TOOLS, log, _asesor_ejecutar_tool,
                            _wa_send_text, _guardar_mensaje,
                            _contrato_tool=None, CONTRATO_TOOLS=None,
                            _responder_voz=None):
    from routers.whatsapp_advisor_contrato import NOMBRES_CONTRATO_TOOLS, resumen_borrador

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
        if _contrato_tool is not None:
            ctx_txt += resumen_borrador(ctx.get("contrato"))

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

    con_contratos = _contrato_tool is not None and bool(CONTRATO_TOOLS)
    tools = list(ASESOR_TOOLS) + (list(CONTRATO_TOOLS) if con_contratos else [])
    por_voz = (item.get("texto") or "").lstrip().lower().startswith("[nota de voz")
    instr_contratos = (
        "\nCONTRATOS: también armas contratos de ARRENDAMIENTO y PROMESA DE COMPRAVENTA y se los "
        "mandas en PDF listo para imprimir por este mismo WhatsApp. Cuando te pida uno: guarda con "
        "contrato_guardar_datos TODO lo que ya te dijo (aunque venga revuelto en una nota de voz), "
        "luego pregúntale lo que falte de 2 en 2 o de 3 en 3, en el orden que te devuelve la "
        "herramienta, y guarda cada respuesta en cuanto llegue. Si te dice que algo lo saques de "
        "una propiedad o contacto del CRM, búscalo primero. Las fechas que dicte ('el primero de "
        "enero', 'por un año') conviértelas tú a AAAA-MM-DD contando desde hoy. Infiere el sexo "
        "de cada parte por su nombre. En cuanto ya no falte nada, llama contrato_generar sin "
        "pedir confirmación y dile que ya le llegó. NUNCA digas que lo mandaste si la herramienta "
        "no lo confirmó."
    ) if con_contratos else ""
    instr_voz = (
        "\nEl asesor te habló con NOTA DE VOZ (puede ir manejando): tu respuesta también se le va a "
        "leer en voz alta, así que contesta en frases cortas y naturales, sin listas, viñetas, "
        "ids ni ligas, y pregunta máximo 2 o 3 datos a la vez."
    ) if por_voz else ""
    system = (
        "Eres CeciliA (antes Broq), la asistente personal del asesor inmobiliario DENTRO de su propio WhatsApp. "
        "Quien te escribe es EL ASESOR dueño del número (NO un cliente): te escribe desde su número "
        "personal, por texto o nota de voz, para dictarte acciones rápidas en Broquer.\n"
        f"Hoy es {_fmt_fecha_larga(_hora_local(zona))} ({_hora_local(zona).date().isoformat()}). Español mexicano, directo, mensajes cortos de "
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
        + instr_contratos + instr_voz
        + ctx_txt
    )

    reply = ""
    try:
        async with httpx.AsyncClient(timeout=120) as c:
            for _vuelta in range(8):
                r = await c.post(f"{ANTHROPIC_BASE}/messages",
                                 headers={"x-api-key": ANTHROPIC_API_KEY,
                                          "anthropic-version": "2023-06-01",
                                          "Content-Type": "application/json"},
                                 json={"model": WA2_MODEL, "max_tokens": 1500, "system": system,
                                       "messages": messages, "tools": tools})
                if r.status_code != 200:
                    log.error("Modo asesor: Anthropic %s %s", r.status_code, r.text[:200])
                    break
                data = r.json()
                content = data.get("content", []) or []
                texto_turno = "".join(b.get("text", "") for b in content
                                      if b.get("type") == "text").strip()
                if texto_turno:
                    reply = texto_turno
                if data.get("stop_reason") != "tool_use":
                    break
                messages.append({"role": "assistant", "content": content})
                resultados = []
                for b in content:
                    if b.get("type") != "tool_use":
                        continue
                    try:
                        if con_contratos and b.get("name") in NOMBRES_CONTRATO_TOOLS:
                            res = await _contrato_tool(b.get("name"), b.get("input") or {},
                                                       item=item, numero=numero, user_id=user_id,
                                                       zona=zona)
                        else:
                            res = await _asesor_ejecutar_tool(user_id, b.get("name"),
                                                              b.get("input") or {}, zona,
                                                              item["conversacion_id"])
                    except Exception as e:
                        res = f"La herramienta falló: {str(e)[:120]}"
                    resultados.append({"type": "tool_result", "tool_use_id": b.get("id"),
                                       "content": res})
                messages.append({"role": "user", "content": resultados})
    except Exception as e:
        log.exception("Modo asesor reventó: %s", e)

    if not reply:
        reply = "No pude procesar tu instrucción ahorita. Mándamela de nuevo en un momento."
    wamid = await _wa_send_text(numero, item["wa_id"], reply)
    await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid,
                          "out", "ia", reply)
    # Le habló con nota de voz: también le contesta hablando (va manejando).
    # El texto ya salió; si la voz falla, no pasa nada.
    if por_voz and _responder_voz is not None:
        try:
            await _responder_voz(numero, item, user_id, reply)
        except Exception as e:
            log.warning("Modo asesor: no salió la nota de voz: %s", e)
