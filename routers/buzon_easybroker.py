"""Revisión de EasyBroker: red de seguridad del Buzón.

Los leads de EasyBroker entran al Buzón al momento, por Zapier. Cada hora esta
revisión lee las solicitudes recientes de EasyBroker y registra sólo las que no
llegaron (un flujo apagado, Cecil caído, etc.).

Apagada por defecto. Se enciende por organización con estas variables:
  EB_REVISION_ORGS   ids de organización separados por coma
  EB_REVISION_DESDE  fecha ISO con zona; nunca se registra nada anterior
  EB_REVISION_REGISTRAR  1 para registrar; sin ella sólo escribe en el log
                         qué solicitudes registraría
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter

from core import buzon as B
from core.config import settings
from core.database import get_rows
from core.easybroker import EB_BASE, _eb_get_reintentos, eb_headers

router = APIRouter()
log = logging.getLogger("broquer.buzon")

VENTANA = timedelta(hours=48)     # alcanza para cubrir una caída de un día
GRACIA = timedelta(minutes=20)    # lo que tarda, con holgura, el camino de Zapier
MARGEN = timedelta(minutes=10)    # diferencia de relojes entre EasyBroker y Cecil
MAX_PAGINAS = 20

_PORTALES = re.compile(
    r"pincali|propiedades\.com|proppit|lamudi|inmuebles24|vivanuncios|mercado\s?libre|"
    r"casas y terrenos|icasas|clasco|mitula|trovit", re.I)


def _fecha(v: Any) -> Optional[datetime]:
    try:
        f = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return f if f.tzinfo else f.replace(tzinfo=timezone.utc)


def _momento(solicitud: dict) -> Optional[datetime]:
    return _fecha(solicitud.get("happened_at") or solicitud.get("created_at"))


_CHAT = re.compile(r"app\.manychat\.com/\S+?/chat/(\d+)")


def _chat_directo(s: dict) -> Optional[str]:
    """Id de ManyChat de un "WhatsApp directo": sus flujos registran a la persona
    con canal zapier y referencia manychat-<id>; aquí se usa la misma clave."""
    if (s.get("source") or "").strip() != "WhatsApp directo":
        return None
    m = _CHAT.search(s.get("message") or "")
    return m.group(1) if m else None


def canal_de(fuente: str) -> str:
    return "portal" if _PORTALES.search(fuente or "") else "easybroker"


def referencia_de(s: dict) -> str:
    """Misma forma que usa el flujo de Zapier: una persona por inmueble."""
    if _chat_directo(s):
        return f"manychat-{_chat_directo(s)}"
    if s.get("contact_id"):
        return f"eb-{s['contact_id']}-{s.get('property_id') or 'sin-inmueble'}"
    return f"eb-solicitud-{s.get('id')}"


def ya_esta(s: dict, leads: List[dict]) -> bool:
    """¿El Buzón ya tiene esta solicitud? Misma persona, mismo inmueble (si
    ambos lo dicen) y actividad desde que se hizo la solicitud. Un contacto
    viejo que vuelve a preguntar NO cuenta como registrado."""
    momento = _momento(s)
    tel, correo = B.tel10(s.get("phone")), (s.get("email") or "").strip().lower()
    prop, ref = s.get("property_id") or "", referencia_de(s)
    for l in leads:
        visto = _fecha(l.get("ultimo_mensaje_en") or l.get("created_at"))
        if not visto or not momento or visto < momento - MARGEN:
            continue
        if l.get("referencia") == ref:
            return True
        if l.get("canal") == "whatsapp":   # chat del número de Cecil: es otra conversación
            continue
        misma_persona = (tel and B.tel10(l.get("telefono")) == tel) or (
            correo and (l.get("email") or "").strip().lower() == correo)
        prop_lead = (l.get("datos") or {}).get("propiedad") or ""
        if misma_persona and (not prop or not prop_lead or prop == prop_lead):
            return True
    return False


def faltantes(solicitudes: List[dict], leads: List[dict], desde: datetime, hasta: datetime) -> List[dict]:
    """Solicitudes de [desde, hasta] que no están en el Buzón, de vieja a nueva
    y sin repetir a la misma persona por el mismo inmueble."""
    salida: Dict[str, dict] = {}
    for s in sorted((x for x in solicitudes if _momento(x)), key=_momento):
        if not desde <= _momento(s) <= hasta:
            continue
        if not (B.tel10(s.get("phone")) or (s.get("email") or "").strip()):
            continue
        if not ya_esta(s, leads):
            salida[referencia_de(s)] = s
    return list(salida.values())


async def _solicitudes(llave: str, desde: datetime) -> List[dict]:
    filas: List[dict] = []
    async with httpx.AsyncClient(timeout=30) as client:
        for pagina in range(1, MAX_PAGINAS + 1):
            r = await _eb_get_reintentos(client, f"{EB_BASE}/contact_requests", eb_headers(llave),
                                         {"limit": 50, "page": pagina, "happened_after": desde.isoformat()})
            if r is None or r.status_code != 200:
                raise RuntimeError(f"EasyBroker respondió {r.status_code if r is not None else 'sin conexión'}")
            data = r.json()
            filas.extend(data.get("content") or [])
            if not (data.get("pagination") or {}).get("next_page"):
                break
    return filas


async def _leads_recientes(org_id: str, desde: datetime) -> List[dict]:
    filas: List[dict] = []
    while True:   # PostgREST corta en 1000 por página
        lote = await get_rows("buzon_leads", {
            "org_id": f"eq.{org_id}", "ultimo_mensaje_en": f"gte.{(desde - MARGEN).isoformat()}",
            "select": "id,canal,telefono,email,referencia,datos,ultimo_mensaje_en,created_at",
            "order": "id.asc", "limit": "1000", "offset": str(len(filas))})
        filas.extend(lote)
        if len(lote) < 1000:
            return filas


async def revisar_org(org_id: str, inicio: datetime, ahora: Optional[datetime] = None, registrar: bool = False) -> int:
    ahora = ahora or datetime.now(timezone.utc)
    desde, hasta = max(inicio, ahora - VENTANA), ahora - GRACIA
    if desde >= hasta:
        return 0
    llaves = await get_rows("user_integrations", {"org_id": f"eq.{org_id}", "provider": "eq.easybroker",
                                                  "select": "api_key", "limit": "1"})
    llave = ((llaves[0].get("api_key") if llaves else "") or "").strip()
    if not llave:
        raise RuntimeError("la organización no tiene llave de EasyBroker")
    solicitudes = await _solicitudes(llave, desde)
    pendientes = faltantes(solicitudes, await _leads_recientes(org_id, desde), desde, hasta)
    # warning y no info: el servidor no muestra los registros info.
    if not registrar:   # sin datos personales: el folio basta para ubicarla en EasyBroker
        for s in pendientes:
            log.warning("Revisión EasyBroker (sólo ver): registraría la solicitud %s de %s, fuente %s, inmueble %s",
                        s.get("id"), s.get("happened_at"), s.get("source"), s.get("property_id"))
        return len(pendientes)
    if not pendientes:
        return 0
    duenos = await get_rows("organizacion_miembros", {"org_id": f"eq.{org_id}", "rol_org": "eq.owner",
                                                      "activo": "eq.true", "select": "user_id", "limit": "1"})
    if not duenos:
        raise RuntimeError("la organización no tiene dueño activo")
    n = 0
    for s in pendientes:
        try:
            prop, fuente = s.get("property_id") or "", (s.get("source") or "").strip()
            filas = await get_rows("propiedades", {"eb_public_id": f"eq.{prop}", "org_id": f"eq.{org_id}",
                                                   "select": "id", "limit": "1"}) if prop else []
            await B.registrar_lead(
                org_id=org_id, user_id=duenos[0]["user_id"], canal="zapier" if _chat_directo(s) else canal_de(fuente),
                nombre=(s.get("name") or "").strip(), telefono=(s.get("phone") or "").strip(),
                email=(s.get("email") or "").strip(), mensaje=(s.get("message") or "").strip(),
                fuente=fuente or "EasyBroker", propiedad_id=filas[0]["id"] if filas else None,
                referencia=referencia_de(s),
                datos={"propiedad": prop, "solicitud_eb": s.get("id"), "origen": "revision_easybroker"})
            n += 1
        except Exception as e:   # uno malo no detiene a los demás; se reintenta en una hora
            log.warning("Revisión EasyBroker: no se registró la solicitud %s: %s", s.get("id"), e)
    return n


def configuracion() -> tuple[List[str], Optional[datetime]]:
    orgs = [o.strip() for o in settings.eb_revision_orgs.split(",") if o.strip()]
    return orgs, _fecha(settings.eb_revision_desde)


async def _ciclo(orgs: List[str], inicio: datetime) -> None:
    while True:
        for org_id in orgs:
            try:
                n = await revisar_org(org_id, inicio, registrar=settings.eb_revision_registrar)
                log.warning("Revisión EasyBroker de %s: %d leads %s", org_id, n,
                         "recuperados" if settings.eb_revision_registrar else "faltantes (sólo ver)")
            except Exception as e:
                log.error("Falló la revisión EasyBroker de %s: %s", org_id, e)
        await asyncio.sleep(3600)


_tarea: Optional[asyncio.Task] = None


@router.on_event("startup")
async def _iniciar_revision() -> None:
    global _tarea
    if _tarea:   # FastAPI ejecuta dos veces el arranque de cada router
        return
    orgs, inicio = configuracion()
    if not orgs or not settings.reminders_enabled:   # sólo en UNA instancia, como las alertas
        return
    if not inicio:
        log.error("Revisión EasyBroker apagada: falta EB_REVISION_DESDE.")
        return
    _tarea = asyncio.create_task(_ciclo(orgs, inicio))
