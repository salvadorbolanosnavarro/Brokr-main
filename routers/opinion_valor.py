"""Opinión de valor en vivo: comparativo de mercado para todo México.

POST /opinion-valor/estimar
    El asesor captura la propiedad (colonia o dirección, municipio, estado,
    tipo, operación, m², recámaras, baños y edad). En ese momento se buscan
    anuncios en Inmuebles24, Vivanuncios, Lamudi, Propiedades.com, Mercado
    Libre; se limpian; y ``core/opinion_valor.py`` calcula el
    valor con aritmética fija (la IA nunca calcula).

Cómo se buscan los anuncios (todo en paralelo, con reloj de ~50 s):
1. Buscador web (SerpAPI y los demás que ya tiene el servidor) con
   ``site:`` por portal, para la colonia y para el municipio completo.
2. Las páginas de Inmuebles24 van además por Apify (pasa su muro anti-bot
   y trae coordenadas exactas). Todas las páginas van por Firecrawl, que
   devuelve los anuncios ya estructurados.
3. Si un portal falla, se sigue con los demás; la respuesta dice cuáles
   respondieron.

Caché: cada búsqueda por zona se guarda 7 días en ``avm_scrape_cache`` (una
segunda consulta de la misma zona tarda segundos y no gasta crédito). Cada
anuncio encontrado se guarda en ``avm_listings`` (datos para el modelo v2) y
en ``mercado_comparables`` (base del Análisis comparativo).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core import acm_mercado as mercado
from core import opinion_valor as calc
from core import opinion_valor_tarjetas as tarjetas
from core.cache import cache_get, cache_set
from core.config import settings
from core.database import get_rows, post_rows, upsert_rows
try:  # staging trae el interruptor de efectos; producción no lo necesita
    from core.side_effects import is_staging, market_read_blocked
except ImportError:  # pragma: no cover - producción
    def is_staging() -> bool:
        return False

    def market_read_blocked(url: str) -> bool:
        return False
from core.auth import require_user_id
from core.subscriptions import require_paid_feature_access
from limites import exigir_cupo

router = APIRouter(prefix="/opinion-valor", tags=["opinion-valor"])
log = logging.getLogger("broquer.opinion_valor")

PRESUPUESTO_S = 50.0          # reloj total de la búsqueda (la respuesta < 60 s)
LIMITE_BUSQUEDA_S = 9.0       # buscador web
RESERVA_UBICAR_S = 5.0        # geocodificar colonias de los anuncios
CACHE_DIAS = 7
CACHE_ESTADO = "opinion_valor_v2"
MAX_PAGINAS_ZONA = 2          # por portal
MAX_PAGINAS_MUNICIPIO = 1     # por portal
FIRECRAWL_SIMULTANEAS = 5
APIFY_ACTOR = "azzouzana~inmuebles24-scraper-pro-by-search-url"
# Apagado: la cuenta de Apify es gratuita (5 corridas al día y 5 anuncios por
# corrida). Firecrawl ya lee 30 anuncios por página de Inmuebles24. Con un
# plan de pago de Apify basta con poner esto en True.
USAR_APIFY = False
APIFY_MAX_ANUNCIOS = 40
TIPO_CAMBIO_RESPALDO = 18.0

PORTALES = (
    # clave, nombre, dominio para site:
    ("inmuebles24", "Inmuebles24", "inmuebles24.com"),
    ("vivanuncios", "Vivanuncios", "vivanuncios.com.mx"),
    ("lamudi", "Lamudi", "lamudi.com.mx"),
    ("propiedades", "Propiedades.com", "propiedades.com"),
    ("mercadolibre", "Mercado Libre", "inmuebles.mercadolibre.com.mx"),
)
NOMBRE_PORTAL = {k: n for k, n, _ in PORTALES}

_TIPO_PLURAL = {"casa": "casas", "departamento": "departamentos", "terreno": "terrenos", "local": "locales comerciales"}
_SLUG_I24 = {"casa": "casas", "departamento": "departamentos", "terreno": "terrenos", "local": "locales-comerciales"}
_SLUG_ML = {"casa": "casas", "departamento": "departamentos", "terreno": "terrenos", "local": "locales"}
_SLUG_LAMUDI = {"casa": "casa", "departamento": "departamento", "terreno": "terreno", "local": "comercial"}
_SLUG_PROP = {"casa": "casas", "departamento": "departamentos", "terreno": "terrenos", "local": "locales"}

# Tareas en segundo plano (guardar caché y anuncios): se guardan las
# referencias para que Python no las recoja antes de terminar.
_TAREAS: set = set()


def _en_fondo(coro) -> None:
    t = asyncio.create_task(coro)
    _TAREAS.add(t)
    t.add_done_callback(_TAREAS.discard)


def _slug(texto: str) -> str:
    return re.sub(r"\s+", "-", calc.normalizar(texto)).strip("-")


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


# ── Entrada ────────────────────────────────────────────────────────────────

class ConsultaIn(BaseModel):
    direccion: str = ""
    colonia: str = ""
    municipio: str
    estado: str
    tipo: str = "casa"
    operacion: str = "venta"
    m2_construccion: Optional[float] = None
    m2_terreno: Optional[float] = None
    recamaras: Optional[float] = None
    banos: Optional[float] = None
    edad: Optional[float] = None
    conservacion: str = "bueno"       # excelente | bueno | regular | remodelar
    descuento_pct: Optional[float] = None
    lat: Optional[float] = None       # si la colonia vino del autocompletado
    lng: Optional[float] = None
    actualizar: bool = False          # ignora la caché de 7 días
    excluir: List[str] = []           # ligas que el asesor quitó (p. ej. su propia casa)


def _sujeto(body: ConsultaIn) -> Dict[str, Any]:
    tipo = {"depto": "departamento", "local comercial": "local"}.get(body.tipo.strip().lower(), body.tipo.strip().lower())
    op = body.operacion.strip().lower()
    if tipo not in calc.TIPOS:
        raise HTTPException(status_code=422, detail="Tipo de inmueble no válido: casa, departamento, terreno o local.")
    if op not in calc.OPERACIONES:
        raise HTTPException(status_code=422, detail="La operación debe ser venta o renta.")
    if not body.municipio.strip() or not body.estado.strip():
        raise HTTPException(status_code=422, detail="Escribe el municipio y el estado.")
    if not body.colonia.strip() and not body.direccion.strip():
        raise HTTPException(status_code=422, detail="Escribe la colonia o la dirección.")
    s = {
        "direccion": body.direccion.strip()[:200], "colonia": body.colonia.strip()[:120],
        "municipio": body.municipio.strip()[:120], "estado": body.estado.strip()[:80],
        "tipo": tipo, "operacion": op,
        "m2_construccion": calc.numero(body.m2_construccion), "m2_terreno": calc.numero(body.m2_terreno),
        "recamaras": calc.numero(body.recamaras), "banos": calc.numero(body.banos),
        "edad": body.edad if body.edad is not None and 0 <= body.edad <= 150 else None,
        "conservacion": body.conservacion if body.conservacion in calc.CONSERVACION_PCT else "bueno",
    }
    if body.lat and body.lng and -90 <= body.lat <= 90 and -180 <= body.lng <= 180:
        s["lat"], s["lng"], s["precision_ubicacion"] = body.lat, body.lng, "colonia"
    if not calc.superficie(s, tipo):
        falta = "m² de terreno" if tipo == "terreno" else "m² de construcción"
        raise HTTPException(status_code=422, detail=f"Falta {falta}: es la base del cálculo.")
    return s


# ── Ubicación ──────────────────────────────────────────────────────────────

async def _geocodificar(texto: str) -> Optional[Dict[str, Any]]:
    """Google Geocoding con caché en memoria. Devuelve lat/lng y la colonia
    y el municipio que Google reconoce."""
    if not texto or not settings.google_places_key:
        return None
    clave = "ov_geo_" + calc.normalizar(texto)
    previo = cache_get(clave)
    if previo is not None:
        return previo or None
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            r = await client.get("https://maps.googleapis.com/maps/api/geocode/json",
                                 params={"address": texto, "region": "mx", "language": "es",
                                         "key": settings.google_places_key})
        res = (r.json().get("results") or []) if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("[opinion-valor] geocodificación falló: %s", exc)
        return None
    if not res:
        cache_set(clave, {}, ttl=86400)
        return None
    loc = res[0].get("geometry", {}).get("location", {})
    comp = {}
    for c in res[0].get("address_components") or []:
        for t in c.get("types") or []:
            comp.setdefault(t, c.get("long_name"))
    tipos = set(res[0].get("types") or [])
    out = {
        "lat": loc.get("lat"), "lng": loc.get("lng"),
        "colonia": comp.get("sublocality_level_1") or comp.get("neighborhood") or comp.get("sublocality"),
        "municipio": comp.get("locality") or comp.get("administrative_area_level_2"),
        "precision": "colonia" if tipos & {"sublocality", "sublocality_level_1", "neighborhood", "street_address",
                                            "premise", "route", "postal_code"} else "ciudad",
    }
    cache_set(clave, out, ttl=7 * 86400)
    return out


async def _ubicar_sujeto(s: Dict[str, Any]) -> None:
    if s.get("lat") is not None and s.get("colonia"):
        return
    lugar = ", ".join(p for p in (s["direccion"] or s["colonia"], s["municipio"], s["estado"], "México") if p)
    g = await _geocodificar(lugar)
    if g and g.get("lat") is not None:
        s["lat"], s["lng"] = g["lat"], g["lng"]
        s["precision_ubicacion"] = g.get("precision")
        if not s["colonia"] and g.get("colonia"):
            s["colonia"] = g["colonia"]


async def _ubicar_anuncios(s: Dict[str, Any], anuncios: List[Dict[str, Any]], limite_s: float) -> None:
    """Coordenadas aproximadas (centro de la colonia que declara el anuncio)
    para los que no traen las suyas. Una consulta por colonia distinta."""
    colonias = {}
    for a in anuncios:
        if a.get("lat") is None and a.get("colonia"):
            colonias.setdefault(calc.normalizar(a["colonia"]), a["colonia"])
    if not colonias or limite_s <= 0.5:
        return
    nombres = list(colonias.items())[:30]

    async def una(nombre: str):
        return await _geocodificar(f"{nombre}, {s['municipio']}, {s['estado']}, México")

    try:
        res = await asyncio.wait_for(asyncio.gather(*[una(n) for _, n in nombres], return_exceptions=True),
                                     timeout=limite_s)
    except asyncio.TimeoutError:
        return
    puntos = {}
    for (clave, _), g in zip(nombres, res):
        if isinstance(g, dict) and g.get("lat") is not None and g.get("precision") == "colonia":
            puntos[clave] = (g["lat"], g["lng"])
    for a in anuncios:
        if a.get("lat") is None and a.get("colonia"):
            p = puntos.get(calc.normalizar(a["colonia"]))
            if p:
                a["lat"], a["lng"] = p
                a["precision_ubicacion"] = "colonia"


# ── Búsqueda de páginas por portal ─────────────────────────────────────────

async def _buscar_web(client: httpx.AsyncClient, query: str) -> List[Dict[str, Any]]:
    from routers import avm_websearch as avm
    for buscar in (avm._search_serpapi, avm._search_google_cse, avm._search_brave, avm._search_tavily,
                   avm._search_firecrawl):
        try:
            lote = await buscar(client, query, "MX")
        except Exception:  # un proveedor caído no tumba la búsqueda
            lote = []
        if lote:
            return lote
    return []


def _del_portal(url: str, dominio: str) -> bool:
    host = re.sub(r"^https?://", "", url.lower()).split("/")[0]
    return host == dominio or host.endswith("." + dominio) or (dominio.startswith("inmuebles.") and host.endswith("mercadolibre.com.mx"))


_VIVA = {  # (slug, categoría) de Vivanuncios
    ("casa", "venta"): ("casas-en-venta", 1293), ("departamento", "venta"): ("departamentos-en-venta", 1294),
    ("terreno", "venta"): ("venta-terrenos", 31), ("local", "venta"): ("venta-locales-comerciales", 1112),
    ("casa", "renta"): ("casas-en-renta", 1299), ("departamento", "renta"): ("departamentos-en-renta", 1300),
    ("local", "renta"): ("renta-locales-comerciales", 1276),
}
# Mercado Libre y Lamudi llaman «Distrito Federal» a la Ciudad de México.
_ESTADO_PORTAL = {"ciudad de mexico": "distrito-federal", "cdmx": "distrito-federal", "df": "distrito-federal",
                  "distrito federal": "distrito-federal"}


def urls_de_resultados(s: Dict[str, Any]) -> Dict[str, List[Tuple[str, str]]]:
    """Páginas de resultados de cada portal, armadas con el formato de liga
    de cada uno (verificado en los sitios): una de la colonia y una del
    municipio. Cada página trae de 20 a 30 anuncios."""
    t, op = s["tipo"], s["operacion"]
    col, mun = _slug(s.get("colonia") or ""), _slug(s["municipio"])
    edo = _ESTADO_PORTAL.get(calc.normalizar(s["estado"]), _slug(s["estado"]))
    op_en = "for-sale" if op == "venta" else "for-rent"
    out: Dict[str, List[Tuple[str, str]]] = {k: [] for k, _, _ in PORTALES}

    def agrega(portal: str, zona: Optional[str], municipio: str) -> None:
        if zona and col:
            out[portal].append((zona, "zona"))
        out[portal].append((municipio, "municipio"))

    i24 = f"{_SLUG_I24[t]}-en-{op}-en"
    agrega("inmuebles24", f"https://www.inmuebles24.com/{i24}-{col}.html",
           f"https://www.inmuebles24.com/{i24}-{mun}.html")
    viva = _VIVA.get((t, op))
    if viva:
        agrega("vivanuncios", f"https://www.vivanuncios.com.mx/s-{viva[0]}/{col}-{mun}/v1c{viva[1]}q0p1",
               f"https://www.vivanuncios.com.mx/s-{viva[0]}/{mun}/v1c{viva[1]}q0p1")
    lam = f"{_SLUG_LAMUDI[t]}/{op_en}/"
    agrega("lamudi", f"https://www.lamudi.com.mx/{edo}/{mun}/{col}/{lam}", f"https://www.lamudi.com.mx/{edo}/{mun}/{lam}")
    agrega("propiedades", f"https://propiedades.com/{col}-{mun}/{_SLUG_PROP[t]}-{op}",
           f"https://propiedades.com/{mun}/{_SLUG_PROP[t]}-{op}")
    ml = f"https://inmuebles.mercadolibre.com.mx/{_SLUG_ML[t]}/{op}/{edo}/{mun}/"
    agrega("mercadolibre", f"{ml}{col}/", ml)
    return out


async def _paginas_por_portal(s: Dict[str, Any]) -> Dict[str, List[Tuple[str, str]]]:
    """{portal: [(url, nivel)]}. Base: las páginas de resultados armadas;
    el buscador web agrega una página extra por portal cuando encuentra una
    de la colonia."""
    salida = urls_de_resultados(s)
    tipo_p = _TIPO_PLURAL[s["tipo"]]
    lugar = f'"{s["colonia"]}" {s["municipio"]}' if s["colonia"] else f'{s["municipio"]} {s["estado"]}'
    trabajos = [(clave, f"{tipo_p} en {s['operacion']} {lugar} site:{dominio}") for clave, _, dominio in PORTALES]
    dominios = {k: d for k, _, d in PORTALES}
    async with httpx.AsyncClient(timeout=LIMITE_BUSQUEDA_S, follow_redirects=True) as client:
        try:
            resultados = await asyncio.wait_for(
                asyncio.gather(*[_buscar_web(client, q) for _, q in trabajos], return_exceptions=True),
                timeout=LIMITE_BUSQUEDA_S + 1)
        except asyncio.TimeoutError:
            resultados = [[] for _ in trabajos]
    vistos = {mercado.url_canonica(u) for lista in salida.values() for u, _ in lista}
    for (clave, _), lote in zip(trabajos, resultados):
        tope = 1
        for item in lote if isinstance(lote, list) else []:
            url = str(item.get("url") or "")
            canon = mercado.url_canonica(url)
            if not canon or canon in vistos or not _del_portal(url, dominios[clave]):
                continue
            if not _es_listado(url):
                continue  # un anuncio suelto rinde 1 comparable; una página de resultados, 20-30
            vistos.add(canon)
            salida[clave].append((url, "zona"))
            tope -= 1
            if tope <= 0:
                break
    return salida


def _es_listado(url: str) -> bool:
    u = url.lower()
    return not any(p in u for p in ("/propiedades/clasificado/", "/detalle/", "/inmueble/", "/mlm-", "/a-", "-mlm"))


# ── Lectura de páginas ─────────────────────────────────────────────────────

def _zona(s: Dict[str, Any]) -> Dict[str, Any]:
    return {"colonia": s.get("colonia"), "ciudad": s.get("municipio"), "estado": s.get("estado"), "pais": "MX",
            "tipo": s.get("tipo"), "operacion": s.get("operacion")}


def _anuncios_de_texto(texto: str, url: str, portal: str, nivel: str, s: Dict[str, Any]) -> List[Dict[str, Any]]:
    salida = []
    for a in mercado.parse_anuncios_estructurados(texto):
        c = mercado.comparable_desde_anuncio(a, url_pagina=url, portal=NOMBRE_PORTAL.get(portal, portal),
                                             zona=_zona(s), moneda_defecto="MXN")
        if c:
            c["portal_clave"] = portal
            c["nivel"] = nivel
            c["foto_url"] = c.get("foto_url") or (a.get("foto_url") if str(a.get("foto_url", "")).startswith("http") else None)
            salida.append(c)
    return salida


PAGINA_CACHE_ESTADO = "opinion_valor_pagina_v3"
FIRECRAWL_TIMEOUT_S = 32.0
# Portales cuyas tarjetas se leen del HTML sin IA (core/opinion_valor_tarjetas.py).
PORTALES_CON_TARJETAS = {"inmuebles24", "vivanuncios", "lamudi"}


async def _leer_firecrawl(url: str, sem: asyncio.Semaphore, portal: str = "", tipo: str = "casa") -> Dict[str, Any]:
    """Lee una página de resultados con Firecrawl (pasa los muros anti-bot) y
    saca los anuncios: de Inmuebles24, Vivanuncios y Lamudi se leen las
    tarjetas del HTML sin IA; de los demás, con la extracción estructurada de
    Firecrawl. Caché de 7 días por liga en avm_scrape_cache."""
    from routers import avm_websearch as avm
    corte = (_ahora() - timedelta(days=CACHE_DIAS)).isoformat()
    try:
        filas = await get_rows("avm_scrape_cache", {
            "url": f"eq.{mercado.url_canonica(url) or url}", "fetch_status": f"eq.{PAGINA_CACHE_ESTADO}",
            "creado_en": f"gte.{corte}", "select": "page_text", "limit": "1"}, timeout=5)
        if filas:
            datos = json.loads(filas[0]["page_text"])
            return {"ok": True, "cache": True, **datos}
    except Exception:
        pass
    if not avm.FIRECRAWL_API_KEY:
        return {"ok": False, "error": "sin_llave"}
    con_tarjetas = portal in PORTALES_CON_TARJETAS
    formatos: List[Any] = [{"type": "rawHtml"}]
    if not con_tarjetas and avm.FIRECRAWL_STRUCTURED_EXTRACT:
        formatos.append({"type": "json", "prompt": avm._FIRECRAWL_LISTING_PROMPT, "schema": avm._FIRECRAWL_LISTING_SCHEMA})
    payload = {"url": url, "formats": formatos, "onlyMainContent": False, "proxy": "auto",
               "timeout": int(FIRECRAWL_TIMEOUT_S * 1000), "location": {"country": "MX", "languages": ["es-MX"]}}
    async with sem:
        for intento in range(3):
            try:
                async with httpx.AsyncClient(timeout=FIRECRAWL_TIMEOUT_S + 5) as client:
                    r = await client.post(avm.FIRECRAWL_SCRAPE_URL, json=payload,
                                          headers={"Authorization": f"Bearer {avm.FIRECRAWL_API_KEY}",
                                                   "Content-Type": "application/json"})
            except httpx.HTTPError as exc:
                return {"ok": False, "error": type(exc).__name__}
            if r.status_code != 429:
                break
            await asyncio.sleep(2 + 2 * intento)   # Firecrawl: demasiadas a la vez
    if r.status_code != 200:
        return {"ok": False, "error": f"http_{r.status_code}"}
    try:
        cuerpo = r.json() or {}
    except ValueError:
        return {"ok": False, "error": "respuesta_invalida"}
    if not cuerpo.get("success"):
        return {"ok": False, "error": str(cuerpo.get("error") or "no_success")[:60]}
    data = cuerpo.get("data") or {}
    final = (data.get("metadata") or {}).get("url") or (data.get("metadata") or {}).get("sourceURL") or url
    html = data.get("rawHtml") or data.get("html") or ""
    anuncios = tarjetas.leer(portal, html, final, tipo) + avm._anuncios_estructurados(data.get("json") or {})
    datos = {"anuncios": anuncios, "final": final, "largo_html": len(html)}
    if anuncios:
        _en_fondo(_guardar_pagina(url, datos))
    return {"ok": True, **datos}


async def _guardar_pagina(url: str, datos: Dict[str, Any]) -> None:
    try:
        await upsert_rows("avm_scrape_cache", {
            "url": mercado.url_canonica(url) or url, "host": "opinion-valor", "fetch_status": PAGINA_CACHE_ESTADO,
            "page_text": json.dumps(datos, ensure_ascii=False, default=str), "creado_en": _ahora().isoformat(),
        }, conflict="url", prefer="resolution=merge-duplicates,return=minimal", timeout=10)
    except Exception as exc:
        log.info("[opinion-valor] no se guardó la página en caché: %s", exc)


def fuera_del_municipio(ubicacion: str, s: Dict[str, Any]) -> bool:
    """Un anuncio cuya ubicación nombra ciudad y no es la nuestra (p. ej. el
    buscador de un portal confundió «Chapultepec Norte, Morelia» con
    Chapultepec, Cuernavaca). Sólo se decide cuando la ubicación trae al
    menos dos partes (colonia, ciudad)."""
    partes = [calc.normalizar(p) for p in str(ubicacion or "").split(",") if calc.normalizar(p)]
    if len(partes) < 2:
        return False
    texto = " ".join(partes)
    claves = {calc.normalizar(s.get("municipio")), calc.normalizar(s.get("estado"))}
    claves |= {"cdmx", "ciudad de mexico", "distrito federal"} if calc.normalizar(s.get("estado")) in (
        "ciudad de mexico", "cdmx") else set()
    claves |= {calc.normalizar(s.get("estado")).split(" de ")[0]}
    return not any(k and k in texto for k in claves)


def _anuncios_firecrawl(r: Dict[str, Any], url: str, portal: str, nivel: str, s: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Anuncios leídos de la página en la forma del comparable, sin repetir."""
    from urllib.parse import urljoin
    salida, vistos = [], set()
    base = r.get("final") or url
    for a in list(r.get("anuncios") or []):
        a = dict(a)
        if fuera_del_municipio(a.get("ubicacion"), s):
            continue
        liga = str(a.get("url") or "")
        if liga and not liga.startswith("http"):
            a["url"] = urljoin(base, liga)
        foto = str(a.get("foto_url") or "")
        if foto.startswith("//"):
            a["foto_url"] = "https:" + foto
        c = mercado.comparable_desde_anuncio(a, url_pagina=base, portal=NOMBRE_PORTAL.get(portal, portal),
                                             zona=_zona(s), moneda_defecto="MXN")
        if not c:
            continue
        clave = c.get("url") if c.get("url") and c.get("url") != mercado.url_canonica(base) else (
            c.get("precio"), c.get("m2_construccion"), c.get("m2_terreno"), c.get("titulo"))
        if clave in vistos:
            continue
        vistos.add(clave)
        c["portal_clave"] = portal
        c["nivel"] = nivel
        c["descripcion"] = str(a.get("descripcion") or "")[:600] or None
        c["foto_url"] = c.get("foto_url") or (a.get("foto_url") if str(a.get("foto_url", "")).startswith("http") else None)
        if isinstance(a.get("lat"), (int, float)) and isinstance(a.get("lng"), (int, float)):
            c["lat"], c["lng"] = float(a["lat"]), float(a["lng"])
            c["precision_ubicacion"] = "exacta" if a.get("ubicacion_exacta") else "colonia"
        salida.append(c)
    return salida


_M2 = re.compile(r"(\d[\d,\.]*)\s*m(?:²|2)\b", re.I)
_REC = re.compile(r"(\d+)\s*rec", re.I)
_BAN = re.compile(r"(\d+(?:\.\d)?)\s*bañ", re.I)


def _anuncio_apify(item: Dict[str, Any], s: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Fila del actor de Apify (Inmuebles24) a la forma del comparable."""
    titulo = str(item.get("generatedTitle") or item.get("house_name") or item.get("title") or "")
    precio = calc.numero(item.get("price_amount"))
    if not precio:
        return None
    moneda = "USD" if str(item.get("price_currency") or "").upper().startswith("US") else "MXN"
    op = mercado.operacion_de(item.get("operation_type"), "") or s["operacion"]
    tipo = mercado.familia_tipo(item.get("realEstateType_name") or "", titulo)
    tipo = {"oficina": "local"}.get(tipo, tipo)
    m2s = [calc.numero(x) for x in _M2.findall(titulo)]
    m2s = [x for x in m2s if x]
    m2c = m2t = None
    for k, v in item.items():
        kl = k.lower()
        if isinstance(v, (int, float)) and v > 0 and ("cubierta" in kl or "covered" in kl or "construc" in kl):
            m2c = float(v)
        if isinstance(v, (int, float)) and v > 0 and ("total" in kl and ("area" in kl or "superficie" in kl or "surface" in kl)):
            m2t = float(v)
    if not m2c and not m2t and m2s:
        # Inmuebles24 pone en el título la superficie total (el lote) en
        # casas y terrenos; en departamentos y locales es la construida.
        if tipo in ("terreno", "casa"):
            m2t = m2s[0]
        else:
            m2c = m2s[0]
    rec = _REC.search(titulo)
    ban = _BAN.search(titulo)
    lat = item.get("postingLocation_postingGeolocation_geolocation_latitude")
    lng = item.get("postingLocation_postingGeolocation_geolocation_longitude")
    imgs = item.get("images") if isinstance(item.get("images"), list) else []
    foto = item.get("house_image") or (imgs[0] if imgs else None)
    url = mercado.url_canonica(item.get("url"))
    c = {
        "fuente": "portal", "portal": "Inmuebles24", "portal_clave": "inmuebles24", "nivel": "zona",
        "url": url or None, "titulo": (item.get("title") or titulo)[:200], "tipo": tipo, "operacion": op,
        "precio": precio, "moneda": moneda, "m2_construccion": m2c, "m2_terreno": m2t,
        "recamaras": int(rec.group(1)) if rec else None, "banos": float(ban.group(1)) if ban else None,
        "antiguedad": None, "colonia": item.get("postingLocation_location_name"),
        "ciudad": s["municipio"], "estado": s["estado"], "pais": "MX",
        "foto_url": str(foto).split("?")[0] if foto else None,
        "lat": float(lat) if isinstance(lat, (int, float)) else None,
        "lng": float(lng) if isinstance(lng, (int, float)) else None,
    }
    if c["lat"] is not None:
        c["precision_ubicacion"] = "exacta"
    return c


def _es_busqueda_i24(url: str) -> bool:
    u = url.lower()
    return "inmuebles24.com" in u and "/propiedades/" not in u and u.split("?")[0].endswith(".html")


async def _leer_apify(url: str, limite_s: float, s: Dict[str, Any], nivel: str = "zona") -> Dict[str, Any]:
    if not settings.apify_api_key:
        return {"ok": False, "error": "sin_llave"}
    espera = int(max(10, min(45, limite_s - 2)))
    try:
        async with httpx.AsyncClient(timeout=espera + 5) as client:
            r = await client.post(
                f"https://api.apify.com/v2/acts/{APIFY_ACTOR}/run-sync-get-dataset-items",
                params={"token": settings.apify_api_key, "timeout": espera, "maxItems": APIFY_MAX_ANUNCIOS,
                        "format": "json", "clean": "true"},
                json={"startUrl": url, "maxItems": APIFY_MAX_ANUNCIOS, "fetchContacts": False},
            )
    except httpx.HTTPError as exc:
        return {"ok": False, "error": type(exc).__name__}
    if r.status_code not in (200, 201):
        log.warning("[opinion-valor] Apify http_%s: %s", r.status_code, r.text[:200])
        return {"ok": False, "error": f"http_{r.status_code}"}
    try:
        filas = r.json()
    except ValueError:
        return {"ok": False, "error": "respuesta_invalida"}
    anuncios = [a for a in (_anuncio_apify(f, s) for f in filas if isinstance(f, dict)) if a]
    for a in anuncios:
        a["nivel"] = nivel
    muestra = json.dumps(filas[0], ensure_ascii=False, default=str)[:600] if isinstance(filas, list) and filas else ""
    return {"ok": True, "anuncios": anuncios, "filas": len(filas) if isinstance(filas, list) else 0,
            "muestra_apify": muestra if not anuncios else ""}


async def buscar_en_vivo(s: Dict[str, Any], fin: float) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Anuncios de todos los portales y el estado de cada uno."""
    estados: Dict[str, Dict[str, Any]] = {k: {"portal": n, "estado": "sin_paginas", "anuncios": 0, "paginas": 0}
                                          for k, n, _ in PORTALES}
    paginas = await _paginas_por_portal(s)
    sem = asyncio.Semaphore(FIRECRAWL_SIMULTANEAS)
    tareas: List[Tuple[str, str, str, str, asyncio.Task]] = []

    def restante() -> float:
        return fin - time.monotonic()

    for clave, lista in paginas.items():
        for url, nivel in lista:
            if market_read_blocked(url):
                estados[clave]["estado"] = "bloqueado_pruebas"
                continue
            estados[clave]["paginas"] += 1
            if USAR_APIFY and clave == "inmuebles24" and settings.apify_api_key and _es_busqueda_i24(url):
                tareas.append((clave, nivel, url, "apify", asyncio.create_task(_leer_apify(url, restante(), s, nivel))))
            tareas.append((clave, nivel, url, "firecrawl",
                           asyncio.create_task(_leer_firecrawl(url, sem, clave, s["tipo"]))))

    if tareas:
        await asyncio.wait([t for *_, t in tareas], timeout=max(1.0, restante()))
    anuncios: List[Dict[str, Any]] = []
    for clave, nivel, url, via, t in tareas:
        e = estados[clave]
        if not t.done():
            t.cancel()
            e.setdefault("sin_tiempo", 0)
            e["sin_tiempo"] += 1
            continue
        try:
            r = t.result()
        except Exception as exc:  # pragma: no cover - defensivo
            r = {"ok": False, "error": type(exc).__name__}
        if not r.get("ok"):
            e.setdefault("errores", []).append(f"{via}:{r.get('error')}:{url[:90]}")
            continue
        e["leidas"] = e.get("leidas", 0) + 1
        if r.get("cache"):
            e["desde_cache"] = e.get("desde_cache", 0) + 1
        texto = ""
        if via == "apify":
            lote = r.get("anuncios") or []
            e["apify"] = e.get("apify", 0) + len(lote)
        else:
            lote = _anuncios_firecrawl(r, url, clave, nivel, s)
        anuncios.extend(lote)
        e["anuncios"] += len(lote)
        e.setdefault("detalle", []).append({
            "url": url[:160], "via": via, "n": len(lote), "filas": r.get("filas"),
            "crudos": len(r.get("anuncios") or []) if via == "firecrawl" else None,
            "largo": r.get("largo_html"), "muestra": r.get("muestra_apify") or "",
        })
    for e in estados.values():
        if e["estado"] == "bloqueado_pruebas":
            continue
        if e["anuncios"]:
            e["estado"] = "ok"
        elif e.get("leidas"):
            e["estado"] = "sin_anuncios"
        elif e.get("sin_tiempo"):
            e["estado"] = "sin_tiempo"
        elif e["paginas"]:
            e["estado"] = "fallo"
    return anuncios, estados


# ── Mantenimiento y aviso al dueño ─────────────────────────────────────────
# Si el lector de páginas (Firecrawl) se queda sin créditos o sin llave, el
# asesor ve sólo un mensaje de mantenimiento y el dueño recibe un correo con
# la causa real. Nunca se le dice al usuario qué servicio falló.

MENSAJE_MANTENIMIENTO = ("Por el momento el equipo de Cecil está dando mantenimiento a este módulo. "
                         "Por favor intenta más tarde y disculpa las molestias")
ALERTA_CADA_S = 3 * 3600          # a lo más un correo cada 3 horas por causa
ALERTA_EMAIL_DEFECTO = "hola@broquer.app"


def causa_de_falla(estados: Dict[str, Dict[str, Any]]) -> Optional[str]:
    """Causa de servicio (no de mercado) en los errores de los portales:
    créditos agotados, llave inválida o servicio caído. None si no hubo."""
    errores = " ".join(" ".join(e.get("errores") or []) for e in estados.values())
    if "http_402" in errores:
        return "Firecrawl sin créditos (HTTP 402): recarga créditos en firecrawl.dev"
    if "http_401" in errores or "http_403" in errores:
        return "Firecrawl rechazó la llave (HTTP 401/403): revisa FIRECRAWL_API_KEY en Railway"
    if "sin_llave" in errores:
        return "Falta FIRECRAWL_API_KEY en el servidor"
    if re.search(r"firecrawl:http_5\d\d", errores):
        return "Firecrawl está caído (HTTP 5xx)"
    return None


def todo_fallo(estados: Dict[str, Dict[str, Any]]) -> bool:
    """Ningún portal se pudo leer por error (no por falta de anuncios ni de tiempo)."""
    activos = [e for e in estados.values() if e.get("estado") not in ("sin_paginas", "bloqueado_pruebas")]
    return bool(activos) and all(e.get("estado") == "fallo" for e in activos)


def _alerta_html(causa: str, s: Dict[str, Any], total: bool) -> str:
    impacto = ("Los asesores están viendo el mensaje de mantenimiento: no se puede calcular ninguna opinión de valor."
               if total else "Algunos portales no se pudieron leer; las opiniones salen con menos comparables.")
    ejemplo = ", ".join(str(s.get(k) or "") for k in ("colonia", "municipio", "estado") if s.get(k))
    return (f"<p><b>Opinión de valor: {causa}.</b></p><p>{impacto}</p>"
            f"<p>Última consulta afectada: {ejemplo} ({s.get('tipo')}, {s.get('operacion')}).</p>"
            "<p>Este aviso se repite cada 3 horas mientras siga el problema.</p>")


async def avisar_al_dueno(causa: str, s: Dict[str, Any], total: bool) -> bool:
    """Correo al dueño (ALERTAS_EMAIL, o hola@broquer.app) por Resend, a lo
    más uno cada ALERTA_CADA_S por causa. Devuelve True si lo mandó."""
    llave = f"opinion-valor:alerta:{causa[:40]}"
    if cache_get(llave):
        return False
    cache_set(llave, True, ttl=ALERTA_CADA_S)
    log.error("[opinion-valor][ALERTA] %s (total=%s)", causa, total)
    if not settings.resend_api_key:
        return False
    import os
    para = [c.strip() for c in (os.getenv("ALERTAS_EMAIL") or ALERTA_EMAIL_DEFECTO).split(",") if c.strip()]
    asunto = ("🔴 Opinión de valor en mantenimiento: " if total else "🟠 Opinión de valor con fallas: ") + causa.split(" (")[0]
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post("https://api.resend.com/emails",
                                  headers={"Authorization": f"Bearer {settings.resend_api_key}",
                                           "Content-Type": "application/json"},
                                  json={"from": settings.resend_from, "to": para, "subject": asunto,
                                        "html": _alerta_html(causa, s, total)})
        if r.status_code not in (200, 201, 202):
            log.warning("[opinion-valor][ALERTA] Resend -> %s %s", r.status_code, r.text[:200])
            return False
    except Exception as exc:
        log.warning("[opinion-valor][ALERTA] Resend falló: %s", exc)
        return False
    return True


# ── Dinero ─────────────────────────────────────────────────────────────────

async def _tipo_cambio() -> float:
    previo = cache_get("ov_usd_mxn")
    if previo:
        return float(previo)
    tc = TIPO_CAMBIO_RESPALDO
    try:
        from routers.banxico import _banxico_fetch
        datos = await asyncio.wait_for(_banxico_fetch("SF43718"), timeout=4)
        if datos:
            tc = float(str(datos[-1]["dato"]).replace(",", ""))
    except Exception:
        pass
    cache_set("ov_usd_mxn", tc, ttl=12 * 3600)
    return tc


async def _a_pesos(anuncios: List[Dict[str, Any]]) -> Optional[float]:
    usd = [a for a in anuncios if a.get("moneda") == "USD"]
    tc = await _tipo_cambio() if usd else None
    for a in anuncios:
        if a.get("moneda") == "USD" and tc:
            a["precio_mxn"] = round(a["precio"] * tc)
        elif a.get("moneda") in (None, "", "MXN"):
            a["precio_mxn"] = a.get("precio")
        else:
            a["precio_mxn"] = None   # otra moneda: no entra al cálculo
    return tc


# ── Caché por zona ─────────────────────────────────────────────────────────

def clave_cache(s: Dict[str, Any]) -> str:
    partes = [calc.normalizar(s.get(k)) or "-" for k in ("estado", "municipio", "colonia", "tipo", "operacion")]
    return "opinion-valor://mx/" + "/".join(quote(p.replace(" ", "-")) for p in partes)


async def _leer_cache(s: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    corte = (_ahora() - timedelta(days=CACHE_DIAS)).isoformat()
    try:
        filas = await get_rows("avm_scrape_cache", {
            "url": f"eq.{clave_cache(s)}", "fetch_status": f"eq.{CACHE_ESTADO}",
            "creado_en": f"gte.{corte}", "select": "page_text,creado_en", "limit": "1",
        }, timeout=6)
    except Exception:
        return None
    if not filas:
        return None
    try:
        datos = json.loads(filas[0]["page_text"])
    except (ValueError, KeyError, TypeError):
        return None
    datos["creado_en"] = filas[0].get("creado_en")
    return datos


async def _guardar_cache(s: Dict[str, Any], anuncios: List[Dict[str, Any]], estados: Dict[str, Any]) -> None:
    campos = ("portal", "portal_clave", "nivel", "url", "titulo", "tipo", "operacion", "precio", "moneda",
              "m2_construccion", "m2_terreno", "recamaras", "banos", "estacionamientos", "antiguedad", "colonia",
              "foto_url", "lat", "lng", "precision_ubicacion", "descripcion")
    datos = {"anuncios": [{k: a.get(k) for k in campos} for a in anuncios], "portales": estados}
    try:
        await upsert_rows("avm_scrape_cache", {
            "url": clave_cache(s), "host": "opinion-valor", "colonia": s.get("colonia") or None,
            "ciudad": s.get("municipio") or None, "fetch_status": CACHE_ESTADO,
            "page_text": json.dumps(datos, ensure_ascii=False, default=str), "creado_en": _ahora().isoformat(),
        }, conflict="url", prefer="resolution=merge-duplicates,return=minimal", timeout=10)
    except Exception as exc:
        log.warning("[opinion-valor] no se guardó la caché de zona: %s", exc)


# ── Guardar anuncios para el modelo ────────────────────────────────────────

_TIPO_AVM = {"casa": "casa", "departamento": "depto", "terreno": "terreno", "local": "local"}


def _entero(v: Any) -> Optional[int]:
    n = calc.numero(v)
    return int(round(n)) if n is not None and n < 30000 else None


def fila_avm_listing(a: Dict[str, Any], s: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    tipo = _TIPO_AVM.get(a.get("tipo") or "")
    if not tipo or not a.get("url") or a.get("operacion") not in calc.OPERACIONES or not calc.numero(a.get("precio")):
        return None
    lat, lng = a.get("lat"), a.get("lng")
    return {
        "fuente": a.get("portal_clave") or "portal", "url": a["url"], "ultimo_visto": _ahora().isoformat(),
        "tipo": tipo, "operacion": a["operacion"], "precio": round(float(a["precio"]), 2),
        "moneda": a.get("moneda") or "MXN",
        "m2_construidos": calc.numero(a.get("m2_construccion")), "m2_terreno": calc.numero(a.get("m2_terreno")),
        "recamaras": _entero(a.get("recamaras")), "banos": _entero(a.get("banos")),
        "estacionamientos": _entero(a.get("estacionamientos")), "edad_anios": _entero(a.get("antiguedad")),
        "fotos": [a["foto_url"]] if a.get("foto_url") else [],
        "lat": lat, "lon": lng,
        "precision_ubicacion": ("exacta" if a.get("precision_ubicacion") == "exacta" else "aproximada") if lat is not None else None,
        "estado": s.get("estado"), "municipio": s.get("municipio"), "colonia": a.get("colonia"),
        "extra": {"titulo": a.get("titulo"), "origen": "opinion_valor"},
    }


async def _guardar_anuncios(s: Dict[str, Any], anuncios: List[Dict[str, Any]]) -> None:
    filas, vistos = [], set()
    for a in anuncios:
        f = fila_avm_listing(a, s)
        if f and f["url"] not in vistos:
            vistos.add(f["url"])
            filas.append(f)
    if filas:
        try:
            await upsert_rows("avm_listings", filas, conflict="url",
                              prefer="resolution=merge-duplicates,return=minimal", timeout=20)
        except Exception as exc:  # la tabla sólo existe donde corrió migracion-avm-v2.sql
            log.info("[opinion-valor] avm_listings no disponible: %s", exc)
    try:
        from routers.acm_datos import guardar_comparables
        acm = [{k: v for k, v in a.items() if k not in ("portal_clave", "nivel", "precio_mxn", "precision_ubicacion")}
               for a in anuncios if a.get("url")]
        if acm:
            await guardar_comparables(acm)
    except Exception as exc:
        log.info("[opinion-valor] mercado_comparables no disponible: %s", exc)


# ── Proceso completo ───────────────────────────────────────────────────────

async def estimar(s: Dict[str, Any], *, descuento_pct: Optional[float] = None, actualizar: bool = False,
                  excluir: Optional[List[str]] = None) -> Dict[str, Any]:
    inicio = time.monotonic()
    fin = inicio + PRESUPUESTO_S - RESERVA_UBICAR_S
    await _ubicar_sujeto(s)
    previo = None if actualizar else await _leer_cache(s)
    if previo:
        anuncios = previo.get("anuncios") or []
        estados = previo.get("portales") or {}
        origen = {"cache": True, "fecha": previo.get("creado_en")}
    else:
        anuncios, estados = await buscar_en_vivo(s, fin)
        origen = {"cache": False, "fecha": _ahora().isoformat()}
        if anuncios:
            _en_fondo(_guardar_cache(s, anuncios, estados))
            _en_fondo(_guardar_anuncios(s, [dict(a) for a in anuncios]))
    fuera = {calc._url_canonica(u) for u in (excluir or []) if u}
    quitados_a_mano = 0
    if fuera:
        antes = len(anuncios)
        anuncios = [a for a in anuncios if calc._url_canonica(a.get("url")) not in fuera]
        quitados_a_mano = antes - len(anuncios)
    tc = await _a_pesos(anuncios)
    await _ubicar_anuncios(s, anuncios, (inicio + PRESUPUESTO_S) - time.monotonic())
    desc = calc.DESCUENTO_DEFECTO if descuento_pct is None else descuento_pct
    r = calc.calcular(s, anuncios, desc)
    r["sujeto"] = {k: s.get(k) for k in ("direccion", "colonia", "municipio", "estado", "tipo", "operacion",
                                         "m2_construccion", "m2_terreno", "recamaras", "banos", "edad", "lat", "lng")}
    r["diagnostico"] = {k: {c: v.get(c) for c in ("detalle", "errores") if v.get(c)} for k, v in estados.items()}
    r["portales"] = [{c: v.get(c) for c in ("portal", "estado", "anuncios", "paginas", "leidas", "desde_cache")}
                     | {"clave": k} for k, v in estados.items()]
    r["origen"] = origen
    r["quitados_a_mano"] = quitados_a_mano
    r["tipo_cambio_usd"] = tc
    r["segundos"] = round(time.monotonic() - inicio, 1)
    r["comparables"] = [_publico(c) for c in r["comparables"]]
    if not origen["cache"]:
        causa = causa_de_falla(estados)
        total = todo_fallo(estados) and not anuncios
        if causa or total:
            _en_fondo(avisar_al_dueno(causa or "Ningún portal se pudo leer (causa desconocida, revisa los logs)",
                                      dict(s), total))
        if total:
            r["mantenimiento"] = True
            r["mensaje"] = MENSAJE_MANTENIMIENTO
            r["portales"] = []
    r["mismo_inmueble"] = [_publico(c) for c in r.get("mismo_inmueble") or []][:3]
    r["atipicos"] = [_publico(c) for c in r["atipicos"]][:20]
    return r


_CAMPOS_PUBLICOS = ("portal", "tambien_en", "url", "titulo", "foto_url", "precio", "moneda", "precio_mxn",
                    "m2_construccion", "m2_terreno", "m2_base", "recamaras", "banos", "antiguedad", "colonia",
                    "distancia_m", "misma_colonia", "precio_m2", "precio_m2_ajustado", "ajuste_tamano",
                    "ajuste_edad", "peso_pct", "precision_ubicacion", "base", "m2_mostrado",
                    "precio_m2_mostrado", "edad_estimada")


def _publico(c: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: c.get(k) for k in _CAMPOS_PUBLICOS if c.get(k) is not None}
    for k in ("precio_m2", "precio_m2_ajustado", "precio_mxn", "precio_m2_mostrado"):
        if k in out:
            out[k] = round(out[k])
    return out


@router.post("/estimar")
async def estimar_endpoint(body: ConsultaIn, request: Request):
    # En staging basta con haber iniciado sesión (las cuentas de prueba no
    # tienen suscripción); en producción es función de Broquer Max.
    if is_staging():
        uid = await require_user_id(request, detail="Inicia sesión para continuar.")
    else:
        uid = await require_paid_feature_access(request)
    exigir_cupo(request, uid)
    s = _sujeto(body)
    try:
        r = await asyncio.wait_for(estimar(s, descuento_pct=body.descuento_pct, actualizar=body.actualizar,
                                           excluir=body.excluir[:200]),
                                   timeout=PRESUPUESTO_S + 8)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="La búsqueda tardó demasiado. Intenta de nuevo en un momento.")
    r.pop("diagnostico", None)
    log.info("[opinion-valor] %s/%s %s %s: %s comparables (%s), %ss, cache=%s",
             s["colonia"], s["municipio"], s["tipo"], s["operacion"], r["n_comparables"], r["anillo"],
             r["segundos"], r["origen"]["cache"])
    return r


# ── Prueba automática en staging (temporal) ────────────────────────────────
# Corre una sola vez por ID al arrancar en staging y deja el resultado en los
# logs y en avm_scrape_cache. Sirve para validar las 7 ciudades sin sesión.

PRUEBA_ID = "2026-12-04g"
PRUEBA_CASOS = (
    {"colonia": "Chapultepec Norte", "municipio": "Morelia", "estado": "Michoacán", "tipo": "casa",
     "operacion": "venta", "m2_construccion": 200, "m2_terreno": 180, "recamaras": 3, "banos": 3, "edad": 20},
    {"colonia": "Del Valle Centro", "municipio": "Benito Juárez", "estado": "Ciudad de México", "tipo": "departamento",
     "operacion": "venta", "m2_construccion": 95, "recamaras": 2, "banos": 2, "edad": 10},
    {"colonia": "Providencia", "municipio": "Guadalajara", "estado": "Jalisco", "tipo": "casa",
     "operacion": "venta", "m2_construccion": 280, "m2_terreno": 250, "recamaras": 4, "banos": 3, "edad": 30},
    {"colonia": "Cumbres", "municipio": "Monterrey", "estado": "Nuevo León", "tipo": "casa",
     "operacion": "venta", "m2_construccion": 180, "m2_terreno": 160, "recamaras": 3, "banos": 2.5, "edad": 10},
    {"colonia": "Juriquilla", "municipio": "Querétaro", "estado": "Querétaro", "tipo": "terreno",
     "operacion": "venta", "m2_terreno": 300},
    {"colonia": "Temozón Norte", "municipio": "Mérida", "estado": "Yucatán", "tipo": "casa",
     "operacion": "venta", "m2_construccion": 220, "m2_terreno": 300, "recamaras": 3, "banos": 3, "edad": 2},
    {"colonia": "Zona Río", "municipio": "Tijuana", "estado": "Baja California", "tipo": "departamento",
     "operacion": "renta", "m2_construccion": 80, "recamaras": 2, "banos": 2},
)


async def correr_prueba() -> Dict[str, Any]:
    marca = f"opinion-valor://prueba/{PRUEBA_ID}"
    # Se aparta la marca ANTES de correr: con varias réplicas sólo una gana.
    try:
        await post_rows("avm_scrape_cache", {
            "url": marca, "host": "opinion-valor", "fetch_status": "prueba_en_curso", "page_text": "[]",
        }, prefer="return=minimal")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 409:   # otra réplica ya la está corriendo
            return {"omitida": True}
        log.warning("[opinion-valor][prueba] sin marca (%s); corre igual", exc.response.status_code)
    except Exception as exc:
        log.warning("[opinion-valor][prueba] sin marca (%s); corre igual", exc)
    resumen = []
    for caso in PRUEBA_CASOS:
        try:
            s = _sujeto(ConsultaIn(**caso))
            r = await asyncio.wait_for(estimar(s, actualizar=True), timeout=PRESUPUESTO_S + 8)
            fila = {
                "caso": f"{caso['colonia']}, {caso['municipio']}", "tipo": caso["tipo"], "operacion": caso["operacion"],
                "valor": r["valor"], "rango": r["rango"], "confianza": r["confianza"], "n": r["n_comparables"],
                "anillo": r["anillo"], "leidos": r["conteo"]["anuncios_leidos"], "segundos": r["segundos"],
                "precio_m2": r["precio_m2"],
                "portales": {p["clave"]: f"{p['estado']}:{p['anuncios']}" for p in r["portales"]},
                "ligas": [c.get("url") for c in r["comparables"][:3]],
                "descartados": r["conteo"],
            }
            log.warning("[opinion-valor][diagnostico] %s %s", fila["caso"],
                        json.dumps(r.get("diagnostico"), ensure_ascii=False, default=str)[:60000])
        except Exception as exc:
            fila = {"caso": f"{caso['colonia']}, {caso['municipio']}", "error": f"{type(exc).__name__}: {exc}"[:300]}
        resumen.append(fila)
        log.warning("[opinion-valor][prueba] %s", json.dumps(fila, ensure_ascii=False, default=str))
    try:
        await upsert_rows("avm_scrape_cache", {
            "url": marca, "host": "opinion-valor", "fetch_status": "prueba",
            "page_text": json.dumps(resumen, ensure_ascii=False, default=str), "creado_en": _ahora().isoformat(),
        }, conflict="url", prefer="resolution=merge-duplicates,return=minimal")
    except Exception as exc:
        log.warning("[opinion-valor][prueba] no se guardó el resumen: %s", exc)
    return {"resumen": resumen}


@router.on_event("startup")
async def _prueba_al_arrancar() -> None:
    if not is_staging():
        return

    async def _correr():
        await asyncio.sleep(20)
        try:
            await correr_prueba()
        except Exception as exc:  # pragma: no cover
            log.warning("[opinion-valor][prueba] falló: %s", exc)

    _en_fondo(_correr())
