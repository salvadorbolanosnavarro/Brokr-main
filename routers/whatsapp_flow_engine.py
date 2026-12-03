from __future__ import annotations

import httpx as _httpx

from routers.whatsapp_cloud_api import GRAPH_API as _GRAPH_API
from routers.whatsapp_inbox_adjuntos import mandar_a_meta, menu_interactivo
from routers.whatsapp_plantillas_media import ruta_es_de, tipo_por_ruta


async def _flujo_ejecutar_core(auto: dict, item: dict, numero: dict, user_id: str,
                               desde: int = 0, datos: dict | None = None, *,
                               WA_MAX_TEXTO, _wa_marcar_leido, _wa_send_text,
                               _guardar_mensaje, _FLUJO_MAX_PASOS_POR_TURNO,
                               sb_get, sb_patch, _now, log, enviar_push,
                               _flujo_estado_borrar, _flujo_nota_final,
                               _flujo_estado_guardar, _flujo_menu_texto) -> bool:
    """Ejecuta los pasos del flujo a partir de `desde`. Devuelve True si el
    flujo consumió la conversación (respondió algo o quedó esperando
    respuesta); False si la IA normal debe seguir con este mismo mensaje."""
    acciones = auto.get("acciones") or []
    datos = dict(datos or {})
    i = max(0, desde)
    respondio = False
    ejecutados = 0
    marcado_leido = False

    async def _enviar(texto: str) -> None:
        nonlocal respondio, marcado_leido
        if not marcado_leido:
            await _wa_marcar_leido(numero, item.get("wa_message_id"))
            marcado_leido = True
        wamid = await _wa_send_text(numero, item["wa_id"], texto[:WA_MAX_TEXTO])
        await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"],
                              wamid, "out", "ia", texto[:WA_MAX_TEXTO])
        respondio = True

    async def _marcar():
        nonlocal marcado_leido
        if not marcado_leido:
            await _wa_marcar_leido(numero, item.get("wa_message_id"))
            marcado_leido = True

    async def _enviar_menu(paso: dict) -> None:
        """Menú con botones de WhatsApp; si no se puede, como texto numerado."""
        nonlocal respondio
        await _marcar()
        texto_menu = _flujo_menu_texto(paso)
        inter = menu_interactivo(paso.get("valor") or "", [o.get("texto") or "" for o in paso.get("opciones") or []])
        wamid = None
        if inter:
            wamid, err = await mandar_a_meta(numero, item["wa_id"], httpx=_httpx, GRAPH_API=_GRAPH_API,
                                             interactivo=inter)
            if err:
                log.warning("Menú con botones no salió (%s); va como texto.", err.get("code"))
        if wamid:
            await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid, "out", "ia",
                                   (paso.get("valor") or "") + "\n" + " ".join(
                                       f"[{o.get('texto')}]" for o in paso.get("opciones") or []))
            respondio = True
        else:
            await _enviar(texto_menu)

    async def _enviar_archivo(paso: dict) -> None:
        nonlocal respondio
        ruta = paso.get("ruta") or ""
        if not ruta_es_de(ruta, [auto.get("user_id"), user_id]):
            log.warning("Paso de archivo con una ruta ajena: se omite.")
            return
        from routers.whatsapp_template_api import _firmar
        link = await _firmar(ruta)
        if not link:
            return
        await _marcar()
        tipo = tipo_por_ruta(ruta)
        caption = (paso.get("valor") or "").strip()
        wamid, err = await mandar_a_meta(numero, item["wa_id"], httpx=_httpx, GRAPH_API=_GRAPH_API,
                                         link=link, link_tipo=tipo, link_nombre=paso.get("nombre"),
                                         texto=caption)
        if err:
            log.warning("Paso de archivo del flujo falló: %s", err.get("message"))
            return
        etiqueta = {"image": "[foto]", "video": "[video]", "audio": "[audio]"}.get(
            tipo, f"[documento] {paso.get('nombre') or ''}".strip())
        await _guardar_mensaje(user_id, item["contacto_id"], item["conversacion_id"], wamid, "out", "ia",
                               f"{etiqueta} {caption}".strip(), None, ruta)
        respondio = True
        if tipo == "audio" and caption:
            await _enviar(caption)

    while i < len(acciones) and ejecutados < _FLUJO_MAX_PASOS_POR_TURNO:
        ejecutados += 1
        a = acciones[i] or {}
        tipo = a.get("tipo")
        valor = a.get("valor") or ""

        if tipo == "mensaje" and valor:
            await _enviar(valor)
            i += 1
        elif tipo == "etiqueta" and valor:
            try:
                rows = await sb_get("wa2_contactos", {"id": f"eq.{item['contacto_id']}",
                                                      "select": "etiquetas", "limit": "1"})
                tags = (rows[0].get("etiquetas") or []) if rows else []
                if valor not in tags:
                    await sb_patch("wa2_contactos", {"id": f"eq.{item['contacto_id']}"},
                                   {"etiquetas": (tags + [valor])[:20], "updated_at": _now()})
            except Exception as e:
                log.warning("Paso etiqueta del flujo falló: %s", e)
            i += 1
        elif tipo == "humano":
            await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                           {"ai_enabled": False, "ia_modo": "off"})
            await enviar_push(user_id, "Un flujo te pasó un chat",
                              f"El flujo '{auto.get('nombre')}' apagó la IA. Ya te toca a ti.",
                              datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})
            await _flujo_estado_borrar(item["conversacion_id"])
            await _flujo_nota_final(user_id, item["contacto_id"], auto.get("nombre") or "", datos)
            return True
        elif tipo == "ia":
            await sb_patch("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}"},
                           {"ia_modo": "on", "ai_enabled": True, "ia_pausada_hasta": None})
            await _flujo_estado_borrar(item["conversacion_id"])
            await _flujo_nota_final(user_id, item["contacto_id"], auto.get("nombre") or "", datos)
            return False
        elif tipo == "pregunta" and valor:
            await _enviar(valor)
            await _flujo_estado_guardar(user_id, item["conversacion_id"], auto["id"], i, datos)
            return True
        elif tipo == "archivo":
            await _enviar_archivo(a)
            i += 1
        elif tipo == "opciones" and (a.get("opciones") or []):
            await _enviar_menu(a)
            datos["_intentos"] = 0
            await _flujo_estado_guardar(user_id, item["conversacion_id"], auto["id"], i, datos)
            return True
        else:
            i += 1

    await _flujo_estado_borrar(item["conversacion_id"])
    await _flujo_nota_final(user_id, item["contacto_id"], auto.get("nombre") or "", datos)
    return respondio
