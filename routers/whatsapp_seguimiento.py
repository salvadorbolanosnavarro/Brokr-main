"""Seguimiento automático: la IA le vuelve a escribir al cliente que dejó de contestar.

Reglas (todas a propósito, para que nunca cueste ni moleste):
- Se enciende o apaga por número desde "Recepción IA". Viene apagado.
- Solo escribe DENTRO de las 24 horas desde el último mensaje del cliente:
  ahí WhatsApp deja mandar texto libre sin plantilla y sin cobro. Nunca manda
  plantillas pagadas.
- Solo si el último mensaje del chat es nuestro (el cliente no contestó) y ya
  pasaron las horas elegidas.
- Máximo 1 o 2 seguimientos por cada silencio; si el cliente contesta, el
  conteo vuelve a cero.
- Solo entre 9:00 y 20:00 de la zona horaria del número (y dentro del horario
  de atención si el asesor lo tiene activado).
- Nunca en chats donde la IA no contestaría (apagada, en pausa, modo global),
  ni a colegas o contactos "no IA", ni a quien se dio de baja, ni si hay un
  flujo esperando respuesta.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request
from pydantic import BaseModel

from core.alcance_datos import fijar_usuario
from routers.whatsapp_identidad import contexto_para_ia, marca_sin_ia_oculta, quitar_nombre_no_confirmado, sin_ia

HORAS_VALIDAS = (2, 4, 8, 12)
VENTANA_HORAS = 23          # margen antes de que Meta cierre las 24 h
HORA_DESDE, HORA_HASTA = 9, 20
TOPE_POR_VUELTA = 30        # máximo de seguimientos por número en cada revisión


def _ts(v):
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def config_de(entren: dict) -> dict:
    """Normaliza la configuración guardada en el entrenamiento del número."""
    try:
        horas = int(entren.get("seguimiento_horas") or 4)
    except Exception:
        horas = 4
    if horas not in HORAS_VALIDAS:
        horas = 4
    try:
        maximo = int(entren.get("seguimiento_max") or 1)
    except Exception:
        maximo = 1
    return {"activo": bool(entren.get("seguimiento_activo")), "horas": horas,
            "max": 2 if maximo >= 2 else 1}


def hora_de_mandar(local: datetime) -> bool:
    return HORA_DESDE <= local.hour < HORA_HASTA


def toca_seguimiento(conv: dict, mensajes: list, cfg: dict, ahora: datetime) -> int | None:
    """Si toca escribirle, devuelve cuántos seguimientos van (0 o 1); si no, None.

    `mensajes` va del más nuevo al más viejo."""
    ultimo_in = _ts(conv.get("last_inbound_at"))
    if not ultimo_in or ahora - ultimo_in >= timedelta(hours=VENTANA_HORAS):
        return None                      # sin ventana gratis: no se escribe
    reales = [m for m in mensajes if m.get("sender") != "sistema"]
    if not reales or reales[0].get("direction") != "out":
        return None                      # el cliente escribió al último: le toca a la IA o al asesor
    ultimo_out = _ts(reales[0].get("created_at"))
    if not ultimo_out or ahora - ultimo_out < timedelta(hours=cfg["horas"]):
        return None
    previo = _ts(conv.get("seguimiento_ultimo_at"))
    enviados = int(conv.get("seguimientos_enviados") or 0) if previo and previo > ultimo_in else 0
    if enviados >= cfg["max"]:
        return None
    return enviados


def instruccion(horas: int, enviados: int, maximo: int) -> str:
    texto = (f"(Aviso del sistema, NO lo escribió el prospecto: no ha contestado tu último mensaje desde hace "
             f"más de {horas} horas. Escribe UN solo mensaje breve de seguimiento para retomar la plática: "
             "amable, natural y sin presionar. No vuelvas a saludar ni a presentarte, no repitas lo que ya "
             "dijiste y no inventes nada nuevo. Si ya le habías mandado propiedades o propuesto una visita, "
             "pregúntale qué le parecieron o si le acomoda. Deja 'accion' en null.")
    if enviados + 1 >= maximo:
        texto += " Es el último seguimiento: hazlo ligero y déjale claro que aquí estás cuando lo necesite."
    return texto + ")"


async def generar_texto(conv: dict, contacto: dict, fila_crm, mensajes: list, numero: dict, entren: dict,
                        enviados: int, cfg: dict, *, recepcion2_responde, _perfil_agente) -> str | None:
    historial = [m for m in reversed(mensajes) if m.get("sender") != "sistema"]
    history = [{"role": "assistant" if m.get("sender") in ("ia", "agente") else "user",
                "content": m.get("body") or ""} for m in historial]
    history.append({"role": "user", "content": instruccion(cfg["horas"], enviados, cfg["max"])})
    agente = await _perfil_agente(numero["user_id"])
    contexto = conv.get("property_ctx") or (
        f"Atiendes prospectos de {agente.get('nombre')}, asesor inmobiliario"
        f"{(' en ' + agente['zona']) if agente.get('zona') else ''}.")
    contexto = contexto + "\n" + contexto_para_ia(contacto, fila_crm)
    resultado = await recepcion2_responde(history, contexto, agente, entren, user_id=numero["user_id"])
    if resultado.get("_falla_tecnica"):
        return None
    reply = (resultado.get("reply") or "").strip()
    if not reply:
        return None
    nombre_seguro = (contacto.get("nombre") or "") if contacto.get("name_source") else ""
    return quitar_nombre_no_confirmado(reply, nombre_seguro)


async def revisar_seguimientos(*, sb_get, sb_patch, _in_filter, _entrenamiento_de, _ia_decide, _en_horario,
                               _hora_local, recepcion2_responde, _perfil_agente, _wa_send_text,
                               _guardar_mensaje, _flujo_estado_de, _lock_conv, log, HISTORY_LIMIT=20,
                               ahora: datetime | None = None) -> int:
    """Una vuelta de revisión. Devuelve cuántos seguimientos se mandaron."""
    ahora = ahora or datetime.now(timezone.utc)
    activos = await sb_get("wa2_entrenamiento", {"seguimiento_activo": "eq.true",
                                                 "select": "user_id", "limit": "2000"})
    usuarios = sorted({f["user_id"] for f in activos if f.get("user_id")})
    if not usuarios:
        return 0
    numeros = await sb_get("wa2_numeros", {"user_id": _in_filter(usuarios), "select": "*", "limit": "2000"})
    mandados = 0
    for numero in numeros:
        if numero.get("ia_enabled") is False or numero.get("token_valido") is False:
            continue
        fijar_usuario(numero["user_id"])
        entren = await _entrenamiento_de(numero["user_id"], numero["id"])
        cfg = config_de(entren)
        if not cfg["activo"] or not entren.get("activo", True):
            continue
        try:
            local = _hora_local(entren.get("zona_horaria"))
        except Exception:
            continue
        if not hora_de_mandar(local) or not _en_horario(entren):
            continue
        desde = (ahora - timedelta(hours=VENTANA_HORAS)).isoformat()
        hasta = (ahora - timedelta(hours=cfg["horas"])).isoformat()
        convs = await sb_get("wa2_conversaciones", {
            "numero_id": f"eq.{numero['id']}",
            "and": f"(last_inbound_at.gte.{desde},last_inbound_at.lte.{hasta})",
            "select": "*", "order": "last_inbound_at.desc", "limit": "200"})
        en_este = 0
        for conv in convs:
            if en_este >= TOPE_POR_VUELTA:
                break
            try:
                if await _uno(conv, numero, entren, cfg, ahora, sb_get=sb_get, sb_patch=sb_patch,
                              _ia_decide=_ia_decide, recepcion2_responde=recepcion2_responde,
                              _perfil_agente=_perfil_agente, _wa_send_text=_wa_send_text,
                              _guardar_mensaje=_guardar_mensaje, _flujo_estado_de=_flujo_estado_de,
                              _lock_conv=_lock_conv, HISTORY_LIMIT=HISTORY_LIMIT):
                    en_este += 1
            except Exception as e:  # un chat con problemas no frena a los demás
                log.warning("Seguimiento del chat %s falló: %s", conv.get("id"), e)
        mandados += en_este
    return mandados


async def _ultimos(sb_get, conv_id: str, limite) -> list:
    return await sb_get("wa2_mensajes", {"conversacion_id": f"eq.{conv_id}",
                                         "select": "sender,body,direction,created_at",
                                         "order": "created_at.desc", "limit": str(limite)})


async def _uno(conv, numero, entren, cfg, ahora, *, sb_get, sb_patch, _ia_decide, recepcion2_responde,
               _perfil_agente, _wa_send_text, _guardar_mensaje, _flujo_estado_de, _lock_conv,
               HISTORY_LIMIT) -> bool:
    if not _ia_decide(conv, entren, numero):
        return False
    mensajes = await _ultimos(sb_get, conv["id"], HISTORY_LIMIT)
    if toca_seguimiento(conv, mensajes, cfg, ahora) is None:
        return False
    if await _flujo_estado_de(conv["id"]):
        return False
    filas = await sb_get("wa2_contactos", {"id": f"eq.{conv['contacto_id']}", "select": "*", "limit": "1"})
    contacto = filas[0] if filas else {}
    if not contacto.get("wa_id") or contacto.get("opt_out"):
        return False
    fila_crm = None
    if contacto.get("contacto_crm_id"):
        crm = await sb_get("contactos", {"id": f"eq.{contacto['contacto_crm_id']}",
                                         "select": "id,nombre,apellido,tipo,etiquetas,notas,descripcion_privada",
                                         "limit": "1"})
        fila_crm = crm[0] if crm else await marca_sin_ia_oculta(
            numero["user_id"], contacto["contacto_crm_id"], sb_get)
    if sin_ia(fila_crm):
        return False

    async with _lock_conv(conv["id"]):
        # Se vuelve a revisar con el candado puesto: el cliente pudo contestar
        # mientras tanto, o la IA ya le escribió.
        frescas = await sb_get("wa2_conversaciones", {"id": f"eq.{conv['id']}", "select": "*", "limit": "1"})
        conv = frescas[0] if frescas else conv
        mensajes = await _ultimos(sb_get, conv["id"], HISTORY_LIMIT)
        enviados = toca_seguimiento(conv, mensajes, cfg, ahora)
        if enviados is None or not _ia_decide(conv, entren, numero):
            return False
        # Se marca ANTES de mandar: si algo falla, no se reintenta cada 10 minutos.
        await sb_patch("wa2_conversaciones", {"id": f"eq.{conv['id']}"},
                       {"seguimientos_enviados": enviados + 1, "seguimiento_ultimo_at": ahora.isoformat()})
        texto = await generar_texto(conv, contacto, fila_crm, mensajes, numero, entren, enviados, cfg,
                                    recepcion2_responde=recepcion2_responde, _perfil_agente=_perfil_agente)
        if not texto:
            return False
        wamid = await _wa_send_text(numero, contacto["wa_id"], texto)
        if not wamid:
            return False
        await _guardar_mensaje(numero["user_id"], conv["contacto_id"], conv["id"], wamid, "out", "ia", texto)
        return True


# ── Configuración desde "Recepción IA" ──────────────────────────────────────
class SeguimientoReq(BaseModel):
    numero_id: str | None = None
    activo: bool = False
    horas: int = 4
    max: int = 1


async def _fila_entrenamiento(user_id: str, numero_id: str | None, *, sb_get, _ids_visibles, _in_filter):
    """Devuelve (dueño, fila propia o None, fila de la que hereda o None).

    Un número sin entrenamiento propio usa la plantilla general del dueño;
    se devuelve aparte para mostrar lo que de verdad aplica y para copiarla
    completa (identidad, conocimiento…) si hay que crearle su fila."""
    if numero_id:
        ids = await _ids_visibles(user_id)
        num = await sb_get("wa2_numeros", {"id": f"eq.{numero_id}", "user_id": _in_filter(ids),
                                           "select": "user_id", "limit": "1"})
        if not num:
            raise HTTPException(status_code=404, detail="Número no encontrado o no tienes permiso sobre él")
        dueno = num[0]["user_id"]
        filas = await sb_get("wa2_entrenamiento", {"numero_id": f"eq.{numero_id}", "select": "*", "limit": "1"})
        if filas:
            return dueno, filas[0], None
        base = await sb_get("wa2_entrenamiento", {"user_id": f"eq.{dueno}", "numero_id": "is.null",
                                                  "select": "*", "limit": "1"})
        return dueno, None, (base[0] if base else None)
    filas = await sb_get("wa2_entrenamiento", {"user_id": f"eq.{user_id}", "numero_id": "is.null",
                                               "select": "*", "limit": "1"})
    return user_id, (filas[0] if filas else None), None


async def seguimiento_get_core(request: Request, numero_id: str | None, *, _require_user, sb_get,
                               _ids_visibles, _in_filter) -> dict:
    user_id = await _require_user(request)
    _, fila, base = await _fila_entrenamiento(user_id, numero_id, sb_get=sb_get, _ids_visibles=_ids_visibles,
                                              _in_filter=_in_filter)
    return config_de(fila or base or {})


async def seguimiento_put_core(req: SeguimientoReq, request: Request, *, _require_user, sb_get, sb_patch,
                               sb_post, _ids_visibles, _in_filter, _now, TRAINING_DEFAULTS) -> dict:
    user_id = await _require_user(request)
    dueno, fila, base = await _fila_entrenamiento(user_id, req.numero_id, sb_get=sb_get,
                                            _ids_visibles=_ids_visibles, _in_filter=_in_filter)
    cfg = config_de({"seguimiento_activo": req.activo, "seguimiento_horas": req.horas,
                     "seguimiento_max": req.max})
    cambios = {"seguimiento_activo": cfg["activo"], "seguimiento_horas": cfg["horas"],
               "seguimiento_max": cfg["max"], "updated_at": _now()}
    if fila:
        guardado = await sb_patch("wa2_entrenamiento", {"id": f"eq.{fila['id']}"}, cambios)
    else:
        heredada = {k: v for k, v in (base or {}).items() if k not in ("id", "created_at", "updated_at")}
        nueva = dict(TRAINING_DEFAULTS, **heredada)
        nueva.update(cambios, user_id=dueno, numero_id=req.numero_id, created_at=_now())
        guardado = await sb_post("wa2_entrenamiento", nueva)
    if not guardado:
        raise HTTPException(status_code=500, detail="No se pudo guardar el seguimiento. Intenta de nuevo en un momento.")
    return cfg
