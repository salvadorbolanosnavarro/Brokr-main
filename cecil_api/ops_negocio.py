"""Operaciones de WhatsApp, estadísticas, finanzas, cierres y campañas.

Casi todas llaman al endpoint que ya usa la app (dentro del mismo proceso y
con la sesión del usuario), así que los números son idénticos a los que se
ven en pantalla y los permisos de empresa se respetan igual.
"""
from __future__ import annotations

import asyncio

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from core.facebook_insights import FB_BREAKDOWNS, FB_DATE_PRESETS

from cecil_api.catalogo import (DESPLAZAMIENTO, FECHA, ID, LIMITE, entero, numero, operacion, opciones,
                                texto)
from cecil_api.errores import ErrorCecil
from cecil_api.util import ZONA, fecha, leer_todo, momento, solo, uuid_valido

# ═══════════════════════════════════════════════════════════════════════════
# WHATSAPP
# ═══════════════════════════════════════════════════════════════════════════


@operacion(nombre="whatsapp_conversaciones", titulo="Conversaciones de WhatsApp",
           descripcion="Conversaciones de WhatsApp de tus números conectados (y las de tu equipo si tu rol lo permite), con el último mensaje y si hay mensajes sin leer.",
           modulo="whatsapp", accion="leer", metodo="GET", ruta="/whatsapp/conversaciones",
           propiedades={"numero_id": texto("Solo las de este número conectado.")},
           zapier=({"tipo": "trigger", "clave": "whatsapp_conversacion", "etiqueta": "Actividad en WhatsApp",
                    "descripcion": "Se dispara cuando una conversación de WhatsApp recibe un mensaje nuevo.",
                    "lista": "conversaciones", "args": {}, "id_compuesto": "last_message_at"},))
async def whatsapp_conversaciones(c, a):
    datos = await c.interno("GET", "/whatsapp2/conversaciones", params=solo(a, {"numero_id"}))
    if isinstance(datos, dict) and isinstance(datos.get("conversaciones"), list):
        return datos
    return {"conversaciones": datos if isinstance(datos, list) else []}


@operacion(nombre="whatsapp_mensajes", titulo="Mensajes de una conversación",
           descripcion="Mensajes de una conversación de WhatsApp, del más reciente hacia atrás. Usa 'antes' con la fecha del mensaje más viejo para leer más.",
           modulo="whatsapp", accion="leer", metodo="GET", ruta="/whatsapp/conversaciones/{conversacion_id}/mensajes",
           propiedades={"conversacion_id": texto("Id de la conversación."),
                        "limite": entero("Cuántos mensajes (1-100).", minimum=1, maximum=100, default=30),
                        "antes": texto("Mensajes anteriores a esta fecha-hora ISO.")},
           requeridos=("conversacion_id",))
async def whatsapp_mensajes(c, a):
    return await c.interno("GET", "/whatsapp2/mensajes", params={
        "conversacion_id": a["conversacion_id"], "limit": a["limite"], "before": a.get("antes")})


@operacion(nombre="whatsapp_enviar", titulo="Enviar WhatsApp",
           descripcion="Envía un mensaje de texto en una conversación de WhatsApp existente, desde el número conectado. WhatsApp solo permite texto libre dentro de las 24 h posteriores al último mensaje del cliente. ESTO SALE AL CLIENTE: confirma el texto antes de mandarlo.",
           modulo="whatsapp", accion="escribir", metodo="POST", ruta="/whatsapp/conversaciones/{conversacion_id}/mensajes",
           propiedades={"conversacion_id": texto("Id de la conversación."), "texto": texto("Mensaje a enviar.")},
           requeridos=("conversacion_id", "texto"), externa=True,
           zapier=({"tipo": "accion", "clave": "enviar_whatsapp", "etiqueta": "Enviar WhatsApp en una conversación",
                    "descripcion": "Responde en una conversación de WhatsApp abierta (ventana de 24 h)."},))
async def whatsapp_enviar(c, a):
    return await c.interno("POST", "/whatsapp2/mensajes", json={"conversacion_id": a["conversacion_id"], "texto": a["texto"]})


# ═══════════════════════════════════════════════════════════════════════════
# ESTADÍSTICAS
# ═══════════════════════════════════════════════════════════════════════════

_PERIODOS = {"semana": 7, "mes": 30, "trimestre": 91, "anio": 365, "todo": None}


def _rango(a: dict) -> tuple[str | None, str | None, str]:
    if a.get("desde") or a.get("hasta"):
        return momento(a.get("desde"), "desde"), momento(a.get("hasta"), "hasta", fin=True), "personalizado"
    dias = _PERIODOS[a["periodo"]]
    if dias is None:
        return None, None, "todo"
    inicio = datetime.now(timezone.utc) - timedelta(days=dias)
    return inicio.isoformat(), None, a["periodo"]


def _en_rango(valor: str | None, desde: str | None, hasta: str | None) -> bool:
    if not valor:
        return False
    if desde and valor < desde:
        return False
    if hasta and valor > hasta:
        return False
    return True


def _top(contador: Counter, n: int = 15) -> list[dict]:
    return [{"valor": k, "cantidad": v} for k, v in contador.most_common(n)]


_MAXIMO_ESTADISTICAS = 200_000


@operacion(nombre="estadisticas_crm", titulo="Estadísticas del negocio",
           descripcion="Resumen del negocio en un periodo: leads nuevos por fuente, etapa y agente; avance del embudo; inventario activo por operación y tipo; valor del inventario; tareas pendientes y vencidas; inmuebles con más interesados. Respeta lo que puedes ver (tuyo o de tu equipo).",
           modulo="estadisticas", accion="leer", metodo="GET", ruta="/estadisticas",
           propiedades={"periodo": opciones("Periodo hacia atrás desde hoy.", list(_PERIODOS), default="mes"),
                        "desde": texto(f"Inicio personalizado ({FECHA} u ISO)."),
                        "hasta": texto(f"Fin personalizado ({FECHA} u ISO)."),
                        "asignado_a": texto("Solo lo asignado a este agente (user id).")})
async def estadisticas_crm(c, a):
    desde, hasta, etiqueta = _rango(a)
    filtro: dict[str, str] = {}
    if a.get("asignado_a"):
        filtro["asignado_a"] = f"eq.{uuid_valido(a['asignado_a'], 'asignado_a')}"
    contactos, propiedades, tareas, intereses = await asyncio.gather(
        leer_todo(c, "contactos", {**filtro, "select": "id,estatus,fuente,tipo,es_potencial,asignado_a,user_id,created_at"}, maximo=_MAXIMO_ESTADISTICAS),
        leer_todo(c, "propiedades", {**filtro, "select": "id,titulo,archivada,operacion,tipo,precio,precio_renta,moneda,estatus,created_at,fecha_cierre,comision_real"}, maximo=_MAXIMO_ESTADISTICAS),
        leer_todo(c, "tareas", {**filtro, "select": "id,completada,fecha_entrega,fecha_completada,created_at"}, maximo=_MAXIMO_ESTADISTICAS),
        leer_todo(c, "contactos_propiedades", {"relacion": "eq.interes", "select": "id,propiedad_id,created_at"}, maximo=_MAXIMO_ESTADISTICAS),
    )

    nuevos = [x for x in contactos if _en_rango(x.get("created_at"), desde, hasta)] if desde or hasta else contactos
    avanzados = [x for x in nuevos if (x.get("estatus") or "nuevo").lower() not in ("nuevo", "")]
    activos = [p for p in propiedades if not p.get("archivada")]
    ahora = datetime.now(timezone.utc).isoformat()
    pendientes = [t for t in tareas if not t.get("completada")]
    completadas_periodo = [t for t in tareas if t.get("completada") and _en_rango(t.get("fecha_completada"), desde, hasta)] if desde or hasta else [t for t in tareas if t.get("completada")]
    valor_venta = Counter()
    for p in activos:
        if "venta" in str(p.get("operacion") or "") and p.get("precio"):
            valor_venta[p.get("moneda") or "MXN"] += float(p["precio"])
    cerrados = [p for p in propiedades if _en_rango(p.get("fecha_cierre"), desde, hasta)] if (desde or hasta) else [p for p in propiedades if p.get("fecha_cierre")]
    titulos = {p["id"]: p.get("titulo") for p in propiedades}
    interes_periodo = [i for i in intereses if _en_rango(i.get("created_at"), desde, hasta)] if desde or hasta else intereses
    top_interes = Counter(i["propiedad_id"] for i in interes_periodo if i.get("propiedad_id"))
    return {
        "periodo": {"nombre": etiqueta, "desde": desde, "hasta": hasta},
        "contactos": {
            "total": len(contactos),
            "nuevos_en_periodo": len(nuevos),
            "avanzaron_de_etapa": len(avanzados),
            "pct_avance": round(100 * len(avanzados) / len(nuevos), 1) if nuevos else 0,
            "potenciales": sum(1 for x in contactos if x.get("es_potencial")),
            "por_fuente": _top(Counter((x.get("fuente") or "Sin fuente") for x in nuevos)),
            "por_etapa": _top(Counter((x.get("estatus") or "nuevo").lower() for x in nuevos)),
            "por_tipo": _top(Counter((x.get("tipo") or "sin tipo").lower() for x in nuevos)),
            "por_agente": _top(Counter((x.get("asignado_a") or x.get("user_id")) for x in nuevos)),
            "embudo_actual": _top(Counter((x.get("estatus") or "nuevo").lower() for x in contactos), 30),
        },
        "inventario": {
            "total": len(propiedades),
            "activos": len(activos),
            "nuevos_en_periodo": sum(1 for p in propiedades if _en_rango(p.get("created_at"), desde, hasta)) if desde or hasta else len(propiedades),
            "por_operacion": _top(Counter((p.get("operacion") or "sin operación") for p in activos)),
            "por_tipo": _top(Counter((p.get("tipo") or "sin tipo").lower() for p in activos)),
            "por_estatus": _top(Counter((p.get("estatus") or "sin estatus").lower() for p in propiedades)),
            "valor_en_venta": dict(valor_venta),
            "cierres_en_periodo": len(cerrados),
            "comision_real_en_periodo": round(sum(float(p.get("comision_real") or 0) for p in cerrados), 2),
            "mas_interesados": [{"propiedad_id": pid, "titulo": titulos.get(pid), "interesados": n} for pid, n in top_interes.most_common(10)],
        },
        "tareas": {
            "pendientes": len(pendientes),
            "vencidas": sum(1 for t in pendientes if t.get("fecha_entrega") and t["fecha_entrega"] < ahora),
            "completadas_en_periodo": len(completadas_periodo),
        },
    }


@operacion(nombre="estadisticas_whatsapp", titulo="Estadísticas de WhatsApp",
           descripcion="Métricas de WhatsApp: conversaciones, mensajes, tiempos de respuesta y actividad por ventana de tiempo, como en el panel de Estadísticas.",
           modulo="estadisticas", accion="leer", metodo="GET", ruta="/estadisticas/whatsapp",
           propiedades={"zona": texto("Zona horaria IANA (por defecto America/Mexico_City).")})
async def estadisticas_whatsapp(c, a):
    return await c.interno("GET", "/whatsapp2/estadisticas", params=solo(a, {"zona"}))


@operacion(nombre="estadisticas_respuesta", titulo="Tiempo de primera respuesta",
           descripcion="Tiempo de primera respuesta a leads por agente y por canal (bandeja de entrada).",
           modulo="estadisticas", accion="leer", metodo="GET", ruta="/estadisticas/respuesta",
           propiedades={"desde": texto(FECHA), "hasta": texto(FECHA)})
async def estadisticas_respuesta(c, a):
    return await c.interno("GET", "/buzon/estadisticas", params={"desde": fecha(a.get("desde"), "desde"),
                                                                "hasta": fecha(a.get("hasta"), "hasta")})


# ═══════════════════════════════════════════════════════════════════════════
# FINANZAS
# ═══════════════════════════════════════════════════════════════════════════


@operacion(nombre="finanzas_resumen", titulo="Resumen de finanzas",
           descripcion="Ingresos, gastos, utilidad, desglose por categoría, cuenta e inmueble en un periodo. Por defecto el mes en curso.",
           modulo="finanzas", accion="leer", metodo="GET", ruta="/finanzas/resumen",
           propiedades={"desde": texto(FECHA), "hasta": texto(FECHA)})
async def finanzas_resumen(c, a):
    return await c.interno("GET", "/finanzas/resumen", params={"desde": fecha(a.get("desde"), "desde"),
                                                              "hasta": fecha(a.get("hasta"), "hasta")})


@operacion(nombre="finanzas_movimientos", titulo="Movimientos de finanzas",
           descripcion="Ingresos y gastos registrados, del más reciente al más antiguo, con filtros.",
           modulo="finanzas", accion="leer", metodo="GET", ruta="/finanzas/movimientos",
           propiedades={"desde": texto(FECHA), "hasta": texto(FECHA),
                        "tipo": opciones("Tipo.", ["ingreso", "gasto"]),
                        "categoria_id": texto("Categoría."), "cuenta_id": texto("Cuenta."),
                        "propiedad_id": texto("Inmueble."), "q": texto("Texto en el concepto."),
                        "limite": LIMITE, "desplazamiento": DESPLAZAMIENTO},
           zapier=({"tipo": "trigger", "clave": "movimiento_nuevo", "etiqueta": "Nuevo ingreso o gasto",
                    "descripcion": "Se dispara cuando se registra un movimiento en Finanzas.", "lista": "movimientos",
                    "args": {"limite": 50}},))
async def finanzas_movimientos(c, a):
    params = solo(a, {"tipo", "categoria_id", "cuenta_id", "propiedad_id", "q"})
    params.update({"desde": fecha(a.get("desde"), "desde"), "hasta": fecha(a.get("hasta"), "hasta"),
                   "limit": a["limite"], "offset": a["desplazamiento"]})
    return await c.interno("GET", "/finanzas/movimientos", params=params)


@operacion(nombre="finanzas_cuentas", titulo="Cuentas de finanzas",
           descripcion="Cuentas (bancos, efectivo, tarjetas) configuradas en Finanzas.",
           modulo="finanzas", accion="leer", metodo="GET", ruta="/finanzas/cuentas")
async def finanzas_cuentas(c, a):
    return await c.interno("GET", "/finanzas/cuentas")


@operacion(nombre="finanzas_categorias", titulo="Categorías de finanzas",
           descripcion="Categorías de ingresos y gastos.",
           modulo="finanzas", accion="leer", metodo="GET", ruta="/finanzas/categorias")
async def finanzas_categorias(c, a):
    return await c.interno("GET", "/finanzas/categorias")


@operacion(nombre="finanzas_comisiones_pendientes", titulo="Comisiones sin registrar",
           descripcion="Inmuebles vendidos o rentados con comisión capturada que todavía no tienen su ingreso en Finanzas.",
           modulo="finanzas", accion="leer", metodo="GET", ruta="/finanzas/comisiones-pendientes")
async def finanzas_comisiones_pendientes(c, a):
    return await c.interno("GET", "/finanzas/comisiones-pendientes")


@operacion(nombre="finanzas_registrar", titulo="Registrar ingreso o gasto",
           descripcion="Registra un ingreso o un gasto en Finanzas.",
           modulo="finanzas", accion="escribir", metodo="POST", ruta="/finanzas/movimientos",
           propiedades={"tipo": opciones("Tipo.", ["ingreso", "gasto"]), "monto": numero("Monto (positivo)."),
                        "fecha": texto(f"{FECHA}. Por defecto hoy."), "concepto": texto("Concepto."),
                        "notas": texto("Notas."), "categoria_id": texto("Categoría (ver finanzas_categorias)."),
                        "cuenta_id": texto("Cuenta (ver finanzas_cuentas)."), "propiedad_id": texto("Inmueble ligado."),
                        "contacto_id": texto("Contacto ligado.")},
           requeridos=("tipo", "monto"),
           zapier=({"tipo": "accion", "clave": "registrar_movimiento", "etiqueta": "Registrar ingreso o gasto",
                    "descripcion": "Registra un movimiento en Finanzas de Cecil."},))
async def finanzas_registrar(c, a):
    if a["monto"] <= 0:
        raise ErrorCecil(400, "El monto debe ser mayor que cero.")
    cuerpo = solo(a, {"tipo", "monto", "concepto", "notas", "categoria_id", "cuenta_id", "propiedad_id", "contacto_id"})
    cuerpo["fecha"] = fecha(a.get("fecha")) or datetime.now(ZONA).date().isoformat()
    cuerpo.setdefault("concepto", "")
    return await c.interno("POST", "/finanzas/movimientos", json=cuerpo)


# ═══════════════════════════════════════════════════════════════════════════
# CIERRES
# ═══════════════════════════════════════════════════════════════════════════


@operacion(nombre="cierres_reporte", titulo="Reporte de cierres",
           descripcion="Cierres (ventas y rentas) con precio, comisión, agente y cobranza, como el reporte de Estadísticas. Requiere permiso de ver comisiones en tu empresa.",
           modulo="cierres", accion="leer", metodo="GET", ruta="/cierres",
           propiedades={"desde": texto(FECHA), "hasta": texto(FECHA), "agente": texto("Solo este agente (user id).")})
async def cierres_reporte(c, a):
    return await c.interno("GET", "/cierres/reporte", params={"desde": fecha(a.get("desde"), "desde") or "",
                                                             "hasta": fecha(a.get("hasta"), "hasta") or "",
                                                             "agente": a.get("agente") or ""})


@operacion(nombre="cierres_por_cobrar", titulo="Comisiones por cobrar",
           descripcion="Comisiones de cierres que aún no se cobran.",
           modulo="cierres", accion="leer", metodo="GET", ruta="/cierres/por-cobrar")
async def cierres_por_cobrar(c, a):
    return await c.interno("GET", "/cierres/por-cobrar")


# ═══════════════════════════════════════════════════════════════════════════
# CAMPAÑAS
# ═══════════════════════════════════════════════════════════════════════════

_PRESETS = sorted(FB_DATE_PRESETS)


async def _cuenta_publicitaria(c, a) -> str:
    if a.get("cuenta_publicitaria"):
        return a["cuenta_publicitaria"]
    conexion = await c.interno("GET", "/facebook/connection")
    cuenta = (conexion or {}).get("ad_account_id") if isinstance(conexion, dict) else None
    if not cuenta:
        raise ErrorCecil(409, "No hay una cuenta publicitaria de Facebook seleccionada en Cecil. Conéctala en Marketing → Facebook.")
    return cuenta


@operacion(nombre="campanas_facebook", titulo="Campañas de Facebook e Instagram",
           descripcion="Campañas de tu cuenta publicitaria de Meta con sus métricas (gasto, alcance, clics, leads, costo por resultado) en el periodo.",
           modulo="campanas", accion="leer", metodo="GET", ruta="/campanas/facebook",
           propiedades={"periodo": opciones("Periodo de Meta.", _PRESETS, default="last_30d"),
                        "cuenta_publicitaria": texto("act_… (por defecto, la seleccionada en Cecil).")})
async def campanas_facebook(c, a):
    cuenta = await _cuenta_publicitaria(c, a)
    return await c.interno("GET", "/facebook/campaigns", params={"account_id": cuenta, "date_preset": a["periodo"]})


@operacion(nombre="campanas_facebook_metricas", titulo="Métricas detalladas de Meta",
           descripcion="Métricas de una cuenta, campaña, conjunto o anuncio, con desgloses opcionales (edad, género, plataforma, región…).",
           modulo="campanas", accion="leer", metodo="GET", ruta="/campanas/facebook/metricas",
           propiedades={"objeto_id": texto("Id de la campaña/conjunto/anuncio, o act_… para la cuenta (por defecto la cuenta)."),
                        "nivel": opciones("Nivel.", ["account", "campaign", "adset", "ad"], default="campaign"),
                        "periodo": opciones("Periodo de Meta.", _PRESETS, default="last_30d"),
                        "desgloses": {"type": "array", "items": {"type": "string", "enum": sorted(FB_BREAKDOWNS)},
                                      "description": "Desgloses."}})
async def campanas_facebook_metricas(c, a):
    objeto = a.get("objeto_id") or await _cuenta_publicitaria(c, {})
    if objeto.isdigit() and a["nivel"] == "account":
        objeto = f"act_{objeto}"
    return await c.interno("GET", "/facebook/insights", params={
        "object_id": objeto, "level": a["nivel"], "date_preset": a["periodo"],
        "breakdowns": ",".join(a.get("desgloses") or [])})


@operacion(nombre="campanas_whatsapp", titulo="Campañas de WhatsApp",
           descripcion="Las últimas campañas masivas de WhatsApp con su avance (enviados, entregados, leídos, fallidos).",
           modulo="campanas", accion="leer", metodo="GET", ruta="/campanas/whatsapp")
async def campanas_whatsapp(c, a):
    return await c.interno("GET", "/whatsapp2/campanas")


@operacion(nombre="campana_whatsapp_ver", titulo="Ver campaña de WhatsApp",
           descripcion="Detalle de una campaña de WhatsApp, incluidos los envíos que fallaron y por qué.",
           modulo="campanas", accion="leer", metodo="GET", ruta="/campanas/whatsapp/{id}",
           propiedades={"id": ID}, requeridos=("id",))
async def campana_whatsapp_ver(c, a):
    return await c.interno("GET", f"/whatsapp2/campanas/{uuid_valido(a['id'])}")
