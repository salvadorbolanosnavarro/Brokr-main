from __future__ import annotations

from routers.whatsapp_alta_colegas import alta_activa
from routers.whatsapp_cambios_ia import registrar_cambio_ia
from routers.whatsapp_colegas_lenguaje import INSTRUCCION_COLEGAS, bloquear_y_avisar, mensaje_seguro
from routers.whatsapp_contexto import historial_previo
from routers.whatsapp_herramientas import por_ids
from routers.whatsapp_identidad import (
    clase_de_contacto, contexto_para_ia, es_prospecto, nombre_autopresentado, nombre_crm,
    quitar_nombre_no_confirmado, sin_ia,
)


async def _responder_conversacion_core(item: dict, numero: dict, user_id: str, *,
                                       sb_get, _entrenamiento_de, _parse_ts, datetime,
                                       timezone, sb_patch, _ia_decide, _en_horario,
                                       _wa_marcar_leido, _wa_send_text, _guardar_mensaje,
                                       enviar_push, WA2_TOPE_IA, HISTORY_LIMIT,
                                       _perfil_agente, recepcion2_responde, _now,
                                       _sincronizar_contacto_crm, _parsear_presupuesto,
                                       _buscar_inmuebles, asyncio, _generar_ficha_pdf,
                                       _propiedad_para_ficha, _texto_inmueble,
                                       _wa_send_document_link, _resolver_inmueble_id,
                                       sb_post, _fecha_hora_utc_iso, _construir_ics,
                                       _wa_send_document, _alta_inmueble, log, _money,
                                       _guardar_nota_sistema=None, _abrir_tanda_alta=None):
    conv_rows = await sb_get("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}", "select": "*", "limit": "1"})
    conv = conv_rows[0] if conv_rows else {}
    contacto_rows = await sb_get("wa2_contactos", {"id": f"eq.{item['contacto_id']}", "select": "*", "limit": "1"})
    contacto = contacto_rows[0] if contacto_rows else {}

    # (El aviso al celular ya se mandó en _procesar_en_segundo_plano.)

    entren = await _entrenamiento_de(user_id, numero["id"])
    if not entren.get("activo", True):
        return

    # ── Contacto conocido del CRM ────────────────────────────────────────
    # Colegas y contactos con la etiqueta "no IA" nunca los atiende la IA:
    # el chat pasa a manual y se le avisa al asesor (una sola vez).
    fila_crm = None
    if contacto.get("contacto_crm_id"):
        filas_crm = await sb_get("contactos", {
            "id": f"eq.{contacto['contacto_crm_id']}",
            "select": "id,nombre,apellido,tipo,etiquetas,notas,descripcion_privada", "limit": "1"})
        fila_crm = filas_crm[0] if filas_crm else None
    if sin_ia(fila_crm):
        if conv.get("ai_enabled") or (conv.get("ia_modo") or "auto") != "off":
            await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                           {"ai_enabled": False, "ia_modo": "off"})
            quien = contacto.get("nombre") or nombre_crm(fila_crm) or item["wa_id"]
            motivo = ("es tu colega" if clase_de_contacto(fila_crm) == "colega"
                      else "tiene la etiqueta \"no IA\"")
            if _guardar_nota_sistema:
                await _guardar_nota_sistema(user_id, item["contacto_id"], item["conversacion_id"],
                    f"⏸️ La IA no contesta en este chat: {quien} {motivo} en tu CRM. Lo atiendes tú.")
            await enviar_push(user_id, f"Te escribió {quien}",
                              f"La IA no le contestó porque {motivo}. Atiéndelo tú: {item['texto'][:80]}",
                              datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})
        return

    # ── Respondió a un mensaje de un grupo (o de un estado) ─────────────
    # Meta nunca comparte qué decía ese mensaje, así que la IA no sabe de qué
    # propiedad le hablan: no contesta nada y el chat pasa de inmediato al
    # asesor, que sí sabe qué publicó.
    if item.get("cita_invisible"):
        quien = contacto.get("nombre") or item["wa_id"]
        await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                       {"ai_enabled": False, "ia_modo": "off"})
        if _guardar_nota_sistema:
            await _guardar_nota_sistema(user_id, item["contacto_id"], item["conversacion_id"],
                f"⏸️ {quien} respondió a un mensaje tuyo de un grupo (o de tu estado). WhatsApp no deja ver "
                "qué decía, así que la IA no contestó y el chat es tuyo. Enciéndela de nuevo desde el "
                "control de IA cuando quieras.")
        await enviar_push(user_id, f"{quien} respondió a un mensaje de un grupo",
                          f"La IA no contestó: atiéndelo tú. Escribió: {item['texto'][:80]}",
                          datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})
        return

    # ── Sesión de "cliente nuevo" (para el modo global "solo_nuevos") ──────
    # Cliente nuevo = número que nunca había escrito, o que llevaba más de
    # `nuevos_meses` sin escribir. La sesión se abre aquí y se cierra en
    # cuanto el agente responde a mano (el chat ya es suyo).
    if "prev_inbound_at" in item and not conv.get("ia_sesion_nueva"):
        prev_dt = _parse_ts(item.get("prev_inbound_at"))
        try:
            meses = int(entren.get("nuevos_meses") or 3)
        except Exception:
            meses = 3
        if prev_dt is None or (datetime.now(timezone.utc) - prev_dt).days >= meses * 30:
            conv["ia_sesion_nueva"] = True
            await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                           {"ia_sesion_nueva": True})

    if not _ia_decide(conv, entren, numero):
        return  # el humano tiene el control (modo del chat, pausa o modo global)
    if not _en_horario(entren):
        msg_fuera = entren.get("fuera_horario_msg") or "Gracias por tu mensaje, en cuanto abramos te contesto."
        await _wa_marcar_leido(numero, item.get("wa_message_id"))
        wamid = await _wa_send_text(numero, item["wa_id"], msg_fuera)
        await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid,
                              "out", "ia", msg_fuera)
        return

    palabras = entren.get("escalar_palabras") or []
    if isinstance(palabras, str):
        palabras = [p.strip() for p in palabras.split(",") if p.strip()]
    if any(p.lower() in item["texto"].lower() for p in palabras if p):
        await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                       {"ai_enabled": False, "ia_modo": "off"})
        if _guardar_nota_sistema:
            await _guardar_nota_sistema(user_id, item["contacto_id"], item["conversacion_id"],
                "⏸️ La IA se apagó en este chat: el prospecto pidió hablar con una persona. "
                "Enciéndela de nuevo desde el control de IA cuando quieras.")
        await enviar_push(user_id, "Un prospecto pidió hablar contigo",
                          f"{contacto.get('nombre') or item['wa_id']}: {item['texto'][:100]}",
                          datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})
        return

    # El tope del entrenamiento manda solo si es MÁS estricto que el tope duro.
    # Un 0 guardado (que antes significaba "ilimitado") ahora cae al tope duro.
    max_msj = entren.get("max_mensajes_ia") or 0
    if max_msj <= 0 or max_msj > WA2_TOPE_IA:
        max_msj = WA2_TOPE_IA
    conteo = await sb_get("wa2_mensajes", {"conversacion_id": f"eq.{item['conversacion_id']}",
                                           "sender": "eq.ia", "select": "id"})
    if len(conteo) >= max_msj:
        # Antes esto apagaba la IA y se salía en silencio: el prospecto se
        # quedaba escribiendo al vacío y el agente nunca se enteraba de que
        # ahora le tocaba a él. Ahora se le avisa.
        await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                       {"ai_enabled": False, "ia_modo": "off"})
        if _guardar_nota_sistema:
            await _guardar_nota_sistema(user_id, item["contacto_id"], item["conversacion_id"],
                "⏸️ La IA se apagó en este chat: llegó al máximo de mensajes que puede mandar "
                "en una sola conversación. Ya te toca seguirla tú, o enciéndela de nuevo desde "
                "el control de IA.")
        await enviar_push(user_id, "Un prospecto te está esperando",
                          f"{contacto.get('nombre') or item['wa_id']} lleva rato platicando con la IA. "
                          "Ya te toca a ti seguir la conversación.",
                          datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})
        return

    # Ya se decidió que la IA sí va a contestar: hasta ahora se vale poner la
    # palomita azul y el "escribiendo…" del lado del prospecto.
    await _wa_marcar_leido(numero, item.get("wa_message_id"))

    historial_rows = await sb_get("wa2_mensajes", {
        "conversacion_id": f"eq.{item['conversacion_id']}", "select": "sender,body",
        "order": "created_at.desc", "limit": str(HISTORY_LIMIT)})
    historial_rows.reverse()
    history = [{"role": "assistant" if m["sender"] in ("ia", "agente") else "user", "content": m.get("body") or ""}
              for m in historial_rows]

    agente = await _perfil_agente(user_id)
    contexto = conv.get("property_ctx") or (
        f"Atiendes prospectos de {agente['nombre']}, asesor inmobiliario"
        f"{(' en ' + agente['zona']) if agente['zona'] else ''}. "
        "Si no sabes por qué propiedad escribe, pregúntale qué busca.")
    contexto = contexto + "\n" + contexto_para_ia(contacto, fila_crm)
    # Lo que ya platicaban antes de conectar el número a Broquer (Meta lo
    # manda al conectar): sin esto la IA trata como desconocido a un cliente
    # de meses.
    try:
        contexto = contexto + "\n" + await historial_previo(numero["id"], item["wa_id"], sb_get=sb_get)
    except Exception as e:
        log.warning("No se pudo leer el historial previo: %s", e)
    # Cuentas con el alta automática de colegas: CeciliA sabe que lo que un
    # colega comparte es para ofrecérselo a un cliente directo, nunca para
    # publicarlo (y hay palabras que no se le dicen).
    lenguaje_colegas = await alta_activa(user_id, sb_get)
    if lenguaje_colegas:
        contexto = contexto + "\n" + INSTRUCCION_COLEGAS
    resultado = await recepcion2_responde(history, contexto, agente, entren, user_id=user_id)

    reply = resultado.get("reply") or "Gracias por tu mensaje."
    nombre_seguro = (contacto.get("nombre") or "") if contacto.get("name_source") else ""
    reply = quitar_nombre_no_confirmado(reply, nombre_seguro)
    bloqueado = False
    if lenguaje_colegas and await _habla_con_colega(resultado, fila_crm, user_id, item, sb_get):
        # Filtro antes de enviar: palabras prohibidas → se regenera una vez con
        # la instrucción reforzada; si vuelve a fallar no se manda nada.
        async def _regenerar(instruccion: str):
            otra = await recepcion2_responde(history, contexto + "\n" + instruccion, agente, entren,
                                             user_id=user_id)
            if otra.get("_falla_tecnica") or not otra.get("reply"):
                return None
            return quitar_nombre_no_confirmado(otra["reply"], nombre_seguro)

        limpio, malas = await mensaje_seguro(reply, _regenerar)
        if limpio is None:
            bloqueado = True
            await bloquear_y_avisar(user_id=user_id, contacto_id=item["contacto_id"],
                                    conversacion_id=item["conversacion_id"],
                                    quien=contacto.get("nombre") or item["wa_id"], palabras=malas,
                                    sb_patch=sb_patch, enviar_push=enviar_push,
                                    guardar_nota=_guardar_nota_sistema)
        else:
            reply = limpio
    if not bloqueado:
        wamid = await _wa_send_text(numero, item["wa_id"], reply)
        await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid, "out", "ia", reply)

    if resultado.get("_falla_tecnica"):
        # La IA no pudo pensar la respuesta (la API venía caída o saturada).
        # Se le pasa la conversación al humano y se le avisa: un prospecto
        # esperando a un bot descompuesto es un prospecto perdido.
        await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                       {"ai_enabled": False, "ia_modo": "off"})
        motivo_llave = resultado.get("_falla_llave_propia")
        if _guardar_nota_sistema:
            if motivo_llave:
                # Su IA propia falló: no se contesta con la llave del servidor.
                nota = ("⏸️ La IA se apagó en este chat: " + motivo_llave + " Contéstale tú. Cuando "
                        "arregles tu cuenta en Recepción IA, enciende la IA de nuevo desde el control de IA.")
            else:
                nota = ("⏸️ La IA se apagó en este chat: tuvo una falla técnica y no pudo generar una "
                        "respuesta. Contéstale tú, o enciéndela de nuevo desde el control de IA.")
            await _guardar_nota_sistema(user_id, item["contacto_id"], item["conversacion_id"], nota)
        await enviar_push(user_id, "La IA no pudo contestar",
                          f"{contacto.get('nombre') or item['wa_id']} está esperando respuesta. "
                          "Entra a la conversación tú.",
                          datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})
        return

    # Actualiza la ficha del prospecto con lo que la IA acaba de calificar
    notas_actuales = contacto.get("notas") or []
    if resultado.get("nota"):
        notas_actuales = notas_actuales + [{"texto": resultado["nota"], "autor": "ia", "fecha": _now()}]
    # El nombre NUNCA sale de lo que la IA lea en el mensaje: solo cuando la
    # persona se presenta explícitamente ("soy X", "me llamo X") y el
    # contacto no tenía nombre. La temperatura es solo para prospectos.
    resultado.pop("nombre", None)
    prospecto = es_prospecto(contacto, fila_crm)
    temperatura = contacto.get("temperatura") or ("Nuevo" if prospecto else None)
    if prospecto and resultado.get("temperatura"):
        temperatura = resultado["temperatura"]
    else:
        resultado.pop("temperatura", None)
    update_contacto = {
        "temperatura": temperatura,
        "score": resultado.get("score") if resultado.get("score") is not None else contacto.get("score", 0),
        "presupuesto": resultado.get("presupuesto") or contacto.get("presupuesto"),
        "forma_pago": resultado.get("forma_pago") or contacto.get("forma_pago"),
        "busca": resultado.get("busca") or contacto.get("busca"),
        "resumen": resultado.get("resumen") or contacto.get("resumen"),
        "notas": notas_actuales,
        "updated_at": _now(),
    }
    presentado = nombre_autopresentado(item.get("texto"))
    if presentado and not (contacto.get("nombre") or "").strip():
        update_contacto["nombre_chat"] = presentado
        update_contacto["nombre"] = presentado
        update_contacto["name_source"] = "self_reported"
        resultado["nombre"] = presentado   # el CRM solo lo toma si no tenía nombre
    cambios_ia = []
    if update_contacto.get("nombre") and update_contacto["nombre"] != contacto.get("nombre"):
        cambios_ia.append(("nombre", contacto.get("nombre"), update_contacto["nombre"]))
    if prospecto and temperatura != contacto.get("temperatura"):
        cambios_ia.append(("temperatura", contacto.get("temperatura"), temperatura))
    guardado = await sb_patch("wa2_contactos", {"id": f"eq.{item['contacto_id']}"}, update_contacto)
    if not guardado and "name_source" in update_contacto:
        update_contacto.pop("name_source", None)   # migración pendiente
        await sb_patch("wa2_contactos", {"id": f"eq.{item['contacto_id']}"}, update_contacto)
    for campo, antes, despues in cambios_ia:
        await registrar_cambio_ia(sb_post, user_id=user_id, contacto=contacto, campo=campo,
                                  antes=antes, despues=despues, item=item, log=log)
    await _sincronizar_contacto_crm(user_id, dict(contacto, **update_contacto), resultado)

    accion = resultado.get("accion")
    if bloqueado and isinstance(accion, dict) and accion.get("tipo") != "registrar_inmueble":
        accion = None   # el chat quedó en manual: la IA ya no le manda nada más
    if isinstance(accion, dict):
        tipo = accion.get("tipo")
        if tipo == "enviar_inmuebles":
            filtros_ia = accion.get("filtros") or {}
            if not filtros_ia.get("precio_max"):
                # Respaldo: la IA no mandó precio_max en esta acción, pero si
                # el prospecto ya dio su presupuesto antes (queda en su ficha),
                # se usa de todos modos — no se le ofrece algo fuera de su rango
                # solo porque el mensaje más reciente no repitió el monto.
                respaldo = _parsear_presupuesto(resultado.get("presupuesto") or contacto.get("presupuesto") or "")
                if respaldo:
                    filtros_ia = {**filtros_ia, "precio_max": respaldo}
            # La IA ya consultó el inventario y eligió cuáles mandar: se mandan
            # exactamente esos. Si no, la búsqueda por filtros de siempre.
            elegidos = (await por_ids(user_id, accion.get("ids") or [], sb_get=sb_get)
                        if accion.get("ids") else [])
            if elegidos:
                props, zona_sin_resultados = elegidos, False
            else:
                props, zona_sin_resultados = await _buscar_inmuebles(user_id, filtros_ia)
            if props:
                enviados = []
                # Las fichas se arman EN PARALELO. En serie eran hasta 45
                # segundos por cada una: el prospecto leía "ahorita te las
                # comparto" y las recibía dos minutos y medio después, cuando
                # ya se había ido a otro anuncio.
                fichas = await asyncio.gather(
                    *[_generar_ficha_pdf(_propiedad_para_ficha(p)) for p in props[:3]],
                    return_exceptions=True)
                for idx, p in enumerate(props[:3]):
                    # Antes se mandaba foto+texto Y la ficha técnica (redundante,
                    # la ficha ya trae fotos y datos). Ahora solo la ficha.
                    resumen = _texto_inmueble(p).replace("\n", " · ")
                    ficha = fichas[idx] if idx < len(fichas) else None
                    url_pdf, filename = ficha if isinstance(ficha, tuple) else (None, None)
                    if url_pdf:
                        wamid = await _wa_send_document_link(
                            numero, item["wa_id"], url_pdf, filename or "ficha.pdf", resumen)
                        await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid,
                                              "out", "ia", f"[ficha técnica] {resumen}", url_pdf)
                    else:
                        # Si por lo que sea no se pudo armar el PDF a tiempo, que
                        # al menos le llegue la info en texto, no que no reciba nada.
                        wamid = await _wa_send_text(numero, item["wa_id"], _texto_inmueble(p))
                        await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid,
                                              "out", "ia", _texto_inmueble(p))
                    enviados.append({"id": p.get("id"), "titulo": p.get("titulo") or p.get("tipo") or "propiedad"})
                # Se recuerdan aquí (no en el historial de mensajes) para poder
                # adjuntar la propiedad correcta a la tarea si más adelante agenda una visita.
                await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                              {"ultimas_propiedades": enviados})
            elif zona_sin_resultados:
                # De verdad no hay nada en la zona que pidió: se le dice tal
                # cual, NUNCA se le manda una propiedad de otra ubicación
                # como si fuera lo que preguntó.
                zona_txt = (filtros_ia.get("colonia") or filtros_ia.get("zona_amplia")
                           or filtros_ia.get("ciudad") or "esa zona").strip()
                aviso = (f"Por ahora no tengo nada disponible en {zona_txt}. "
                         "Le aviso a mi asesor para que revise si tiene algo que no esté "
                         "publicado, o si prefieres te comparto opciones en otra zona cercana.")
                wamid2 = await _wa_send_text(numero, item["wa_id"], aviso)
                await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid2, "out", "ia", aviso)
                await enviar_push(user_id, "Un prospecto busca algo que no tienes publicado",
                                  f"{contacto.get('nombre') or item['wa_id']} pidió {zona_txt} y no hay inventario ahí.",
                                  datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})
            else:
                aviso = "Por ahora no tengo una opción exacta, pero le aviso a mi asesor para que te comparta algo a la medida."
                wamid2 = await _wa_send_text(numero, item["wa_id"], aviso)
                await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid2, "out", "ia", aviso)

        elif tipo == "agendar_visita":
            fecha = accion.get("fecha"); hora = accion.get("hora")
            if fecha and hora:
                nombre_prospecto = contacto.get("nombre") or item["wa_id"]
                inmueble_txt = (accion.get("inmueble") or "").strip()
                titulo = f"Visita con {nombre_prospecto} (WhatsApp)"
                if inmueble_txt:
                    titulo += f" — {inmueble_txt}"
                crm_id = contacto.get("contacto_crm_id")
                propiedad_id = _resolver_inmueble_id(inmueble_txt, conv.get("ultimas_propiedades") or [])
                creada = await sb_post("tareas", {
                    "user_id": user_id, "titulo": titulo,
                    "fecha_entrega": _fecha_hora_utc_iso(fecha, hora, entren.get("zona_horaria")),
                    "notas": inmueble_txt or None,
                    "propiedad_id": propiedad_id,
                    "contacto_id": crm_id})
                if creada and crm_id:
                    await sb_post("tareas_contactos", {
                        "user_id": user_id, "tarea_id": creada[0]["id"], "contacto_id": crm_id})
                if creada and propiedad_id:
                    await sb_post("tareas_propiedades", {
                        "user_id": user_id, "tarea_id": creada[0]["id"], "propiedad_id": propiedad_id})
                await sb_patch("wa2_contactos", {"id": f"eq.{item['contacto_id']}"}, {"etapa": "Cita"})
                ics = _construir_ics(fecha, hora, titulo, inmueble_txt, entren.get("zona_horaria"))
                await _wa_send_document(numero, item["wa_id"], ics.encode("utf-8"),
                                       "cita.ics", "Toca el archivo para agregarla a tu calendario.")
                await enviar_push(user_id, "Nueva cita agendada",
                                  f"{nombre_prospecto} — {fecha} {hora} (revísala en Tareas)",
                                  datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})

        elif tipo == "registrar_inmueble":
            # Ya NO se crea nada en Mis Inmuebles desde aquí. En las cuentas con
            # el alta automática encendida se abre la tanda del colega (se
            # evalúa a los 15 min, completa o pidiendo lo que falta); en las
            # demás solo se le avisa al asesor.
            datos = accion.get("datos") or {}
            if _abrir_tanda_alta:
                await _abrir_tanda_alta({**item, "numero": numero})
            if not bloqueado:
                gracias = "¡Muchas gracias!"
                wamid3 = await _wa_send_text(numero, item["wa_id"], gracias)
                await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"],
                                       wamid3, "out", "ia", gracias)
            etiqueta = " · ".join(x for x in [datos.get("tipo"), datos.get("colonia"),
                                              _money(datos.get("precio"))] if x)
            await enviar_push(user_id, "Te ofrecieron un inmueble por WhatsApp",
                              f"{contacto.get('nombre') or item['wa_id']}: {etiqueta or 'un inmueble'}. "
                              "Revisa la conversación.",
                              datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})

        elif tipo == "pasar_a_humano":
            await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                           {"ai_enabled": False, "ia_modo": "off"})
            motivo = accion.get("motivo") or "La IA te pasó esta conversación."
            if _guardar_nota_sistema:
                await _guardar_nota_sistema(user_id, item["contacto_id"], item["conversacion_id"],
                    f"⏸️ La IA te pasó este chat: {motivo}")
            await enviar_push(user_id, "Un prospecto necesita de ti", motivo,
                              datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})


async def _habla_con_colega(resultado: dict, fila_crm: dict | None, user_id: str, item: dict, sb_get) -> bool:
    """¿Esta respuesta va para un colega que comparte propiedades?

    Sí cuando la IA detectó que le ofrecen un inmueble, el contacto es colega en
    el CRM, o ese número ya tiene propiedades compartidas (borradores) o una
    tanda abierta.
    """
    accion = resultado.get("accion")
    if isinstance(accion, dict) and accion.get("tipo") == "registrar_inmueble":
        return True
    if clase_de_contacto(fila_crm) == "colega":
        return True
    try:
        if await sb_get("wa2_borradores_propiedad", {"user_id": f"eq.{user_id}", "wa_id": f"eq.{item['wa_id']}",
                                                     "select": "id", "limit": "1"}):
            return True
        if await sb_get("wa2_alta_tandas", {"conversacion_id": f"eq.{item['conversacion_id']}",
                                            "estado": "eq.abierta", "select": "id", "limit": "1"}):
            return True
    except Exception:
        return False
    return False
