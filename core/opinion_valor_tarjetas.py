"""Lectores de tarjetas de anuncios, sin IA, para la Opinión de valor.

Cada portal pinta sus resultados con marcas estables en el HTML. Aquí se leen
directo del HTML de la página de resultados (20-30 anuncios por página), en
vez de pedirle a un modelo de lenguaje que los transcriba (que se queda en 5
a 10 por página y tarda más).

- Navent (Inmuebles24 y Vivanuncios): ``data-posting-type``, ``data-qa``.
- Lamudi: ``ds-snippet-*`` con ``data-test`` en cada dato y coordenadas en
  ``data-serp-map-hover-listing``.

Devuelven anuncios en la forma que entiende ``core.acm_mercado.
comparable_desde_anuncio`` (titulo, ubicacion, precio, moneda, m², recámaras,
baños, url, foto_url) más lat/lng cuando el portal las trae.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

try:
    from lxml import html as lxml_html
except ImportError:  # pragma: no cover - lxml viene en requirements
    lxml_html = None

_NUM = re.compile(r"(\d[\d,\.]*)")


def _numero(texto: str) -> Optional[float]:
    m = _NUM.search(texto or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _texto(el) -> str:
    return re.sub(r"\s+", " ", el.text_content() if el is not None else "").strip()


def _uno(el, xpath: str):
    r = el.xpath(xpath)
    return r[0] if r else None


def _doc(html: str):
    if not html or lxml_html is None:
        return None
    try:
        return lxml_html.fromstring(html)
    except (ValueError, TypeError):
        return None


def _moneda_precio(texto: str):
    t = (texto or "").upper()
    moneda = "USD" if ("USD" in t or "US$" in t or "DÓLAR" in t or "DOLAR" in t) else "MXN"
    return moneda, _numero(texto)


# ── Navent: Inmuebles24 y Vivanuncios ──────────────────────────────────────

def navent(html: str, base: str) -> List[Dict[str, Any]]:
    doc = _doc(html)
    if doc is None:
        return []
    salida = []
    for card in doc.xpath('//*[@data-posting-type]'):
        precio_el = _uno(card, './/*[@data-qa="POSTING_CARD_PRICE"]')
        if precio_el is None:
            continue
        moneda, precio = _moneda_precio(_texto(precio_el))
        if not precio:
            continue
        a: Dict[str, Any] = {"precio": precio, "moneda": moneda}
        liga = card.get("data-to-posting") or ""
        if liga:
            a["url"] = urljoin(base, liga)
        for span in card.xpath('.//*[@data-qa="POSTING_CARD_FEATURES"]/*'):
            t = _texto(span).lower()
            n = _numero(t)
            if not n:
                continue
            if "m²" in t or "m2" in t:
                if "lote" in t or "terreno" in t:
                    a["m2_terreno"] = n
                elif "cub" in t or "const" in t:
                    a["m2_construccion"] = n
                elif "tot" in t:
                    a["m2_total"] = n
                else:
                    a.setdefault("m2_total", n)
            elif "rec" in t:
                a["recamaras"] = n
            elif "baño" in t or "bano" in t:
                a["banos"] = n
            elif "estac" in t:
                a["estacionamientos"] = n
        bloque = _uno(card, './/*[@data-qa="POSTING_CARD_LOCATION"]')
        partes = []
        if bloque is not None:
            # Primero la zona (colonia, ciudad) y luego la calle o el
            # fraccionamiento: la colonia del anuncio se toma de lo primero
            # que no sea ciudad ni estado.
            partes.append(_texto(bloque))
            for s in bloque.getparent().xpath('./*'):
                t = _texto(s)
                if t and s is not bloque:
                    partes.append(t)
        a["ubicacion"] = ", ".join(p for p in partes if p)
        desc = _uno(card, './/*[@data-qa="POSTING_CARD_DESCRIPTION"]')
        a["titulo"] = (_texto(desc)[:120] if desc is not None else "") or (partes[0] if partes else "")
        a["descripcion"] = (_texto(desc) if desc is not None else "")[:600]
        img = _uno(card, './/img')
        if img is not None:
            src = img.get("src") or img.get("data-src") or ""
            if src.startswith("http") and "naventcdn" in src:
                a["foto_url"] = src.split("?")[0]
        salida.append(a)
    return salida


# ── Lamudi ─────────────────────────────────────────────────────────────────

def lamudi(html: str, base: str) -> List[Dict[str, Any]]:
    doc = _doc(html)
    if doc is None:
        return []
    salida = []
    for s in doc.xpath('//*[starts-with(local-name(), "ds-snippet")][@data-idanuncio or @data-alternateid]'):
        def slot(nombre):
            el = _uno(s, f'.//*[@slot="{nombre}"]')
            return _texto(el) if el is not None else ""

        moneda, precio = _moneda_precio(slot("price"))
        if not precio:
            continue
        a: Dict[str, Any] = {"precio": precio, "moneda": moneda, "titulo": slot("title"), "ubicacion": slot("address"),
                             "descripcion": f'{slot("tags")} {slot("description")}'.strip()[:600]}
        for am in s.xpath('.//*[@data-test]'):
            dt = am.get("data-test") or ""
            v = am.get("value") or _texto(am)
            if dt == "bedrooms-value":
                a["recamaras"] = _numero(v)
            elif dt == "full-bathrooms-value":
                a["banos"] = _numero(v)
            elif dt == "area-value":
                a["m2_lamudi"] = _numero(v)
        enlace = s.getparent()
        while enlace is not None and enlace.tag != "a":
            enlace = enlace.getparent()
        href = (enlace.get("href") if enlace is not None else "") or ""
        if not href and s.get("data-alternateid"):
            href = f"/detalle/{s.get('data-alternateid')}"
        if href:
            a["url"] = urljoin(base, href)
        img = _uno(s, './/*[@slot="image"]')
        if img is not None:
            src = img.get("src") or img.get("data-fallback-src") or ""
            if src.startswith("http"):
                a["foto_url"] = src.split("?")[0] if "lamudi" not in src else src
        try:
            geo = json.loads(s.get("data-serp-map-hover-listing") or "{}")
            if geo.get("latitude") and geo.get("longitude"):
                a["lat"], a["lng"] = float(geo["latitude"]), float(geo["longitude"])
                a["ubicacion_exacta"] = bool(geo.get("exactLocation"))
        except (ValueError, TypeError):
            pass
        salida.append(a)
    return salida


def leer(portal: str, html: str, base: str, tipo: str) -> List[Dict[str, Any]]:
    """Anuncios de la página según el portal, con los m² puestos donde van
    para el tipo de inmueble buscado."""
    if portal in ("inmuebles24", "vivanuncios"):
        lista = navent(html, base)
    elif portal == "lamudi":
        lista = lamudi(html, base)
    else:
        return []
    for a in lista:
        total = a.pop("m2_total", None)
        lam = a.pop("m2_lamudi", None)
        if lam:
            if tipo == "terreno":
                a.setdefault("m2_terreno", lam)
            else:
                a.setdefault("m2_construccion", lam)
        if total:
            if tipo in ("departamento", "local"):
                a.setdefault("m2_construccion", total)
            else:
                a.setdefault("m2_terreno", total)
    return lista
