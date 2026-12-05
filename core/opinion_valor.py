"""Opinión de valor en vivo: la matemática.

Funciones puras (sin red ni base de datos) que convierten una lista de
anuncios ya leídos de los portales en un valor sugerido con rango y sello de
confianza. Todo es aritmética fija: la misma entrada da siempre el mismo
resultado. La IA nunca calcula nada aquí.

Pasos (en este orden):
1. ``limpiar``: quita anuncios sin precio o sin m², de otra operación o de
   otro tipo, y los que se salen de ±40 % del tamaño del sujeto.
2. ``deduplicar``: la misma propiedad publicada en varios portales cuenta una
   sola vez (misma liga, o mismos m², recámaras y precio casi igual).
3. ``elegir_anillo``: misma colonia → 1 km → 3 km → municipio. Se queda con el
   primer anillo que junta al menos ``MIN_COMPARABLES``.
4. ``quitar_atipicos``: precios por m² fuera de rango (método IQR).
5. ``calcular``: ajuste por tamaño y edad, mediana ponderada por cercanía y
   parecido, descuento de negociación, rango P25–P75 y confianza.

La búsqueda en portales vive en ``routers/opinion_valor.py``.
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Tuple

TIPOS = ("casa", "departamento", "terreno", "local")
OPERACIONES = ("venta", "renta")

MIN_COMPARABLES = 8          # por debajo se amplía la zona
MIN_PARA_VALOR = 3           # con menos no se da número
TOLERANCIA_TAMANO = 0.40     # ±40 % del tamaño del sujeto
DESCUENTO_DEFECTO = 5.0      # % de negociación sobre precio de oferta
# Estado de conservación del sujeto (mismos valores que el Análisis comparativo).
CONSERVACION_PCT = {"excelente": 5.0, "bueno": 0.0, "regular": -7.0, "remodelar": -15.0}

# Anillos de búsqueda: (clave, etiqueta para la persona, radio en metros).
ANILLOS = (
    ("colonia", "Misma colonia", None),
    ("1km", "A 1 km o menos", 1_000.0),
    ("3km", "A 3 km o menos", 3_000.0),
    ("municipio", "Todo el municipio", None),
)

# Ajuste por tamaño: el precio por m² baja cuando el inmueble es más grande.
# precio_m2 ∝ superficie^(−ELASTICIDAD). Tope ±10 %.
ELASTICIDAD_TAMANO = 0.20
TOPE_TAMANO = 0.15
# Ajuste por edad: 0.6 % por año de diferencia, tope ±20 %. Si el anuncio no
# dice su edad ni su estado, se supone EDAD_TIPICA.
PCT_POR_ANIO = 0.006
TOPE_EDAD = 0.20
EDAD_TIPICA = 15

# Rango de precio por m² que se considera posible (MXN). Sirve sólo para
# tirar basura evidente (un precio de renta capturado como venta, un m² mal
# escrito); el filtro fino es el IQR.
PPM2_MIN = {"venta": 1_000.0, "renta": 5.0}
PPM2_MAX = {"venta": 400_000.0, "renta": 2_500.0}


# ── Utilidades ─────────────────────────────────────────────────────────────

def normalizar(texto: Any) -> str:
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\b(colonia|col|fraccionamiento|fracc|barrio|residencial)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def numero(valor: Any) -> Optional[float]:
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return float(valor) if math.isfinite(valor) and valor > 0 else None
    texto = re.sub(r"[^0-9.]", "", str(valor).replace(",", ""))
    try:
        n = float(texto)
    except ValueError:
        return None
    return n if math.isfinite(n) and n > 0 else None


def distancia_m(lat1: Any, lng1: Any, lat2: Any, lng2: Any) -> Optional[float]:
    try:
        a1, o1, a2, o2 = (float(x) for x in (lat1, lng1, lat2, lng2))
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (a1, o1, a2, o2)):
        return None
    r = 6_371_000.0
    p1, p2 = math.radians(a1), math.radians(a2)
    dp, dl = math.radians(a2 - a1), math.radians(o2 - o1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def superficie(c: Dict[str, Any], tipo: str) -> Optional[float]:
    """m² con los que se compara: terreno para terrenos, construcción para
    lo demás. Un departamento sin m² de construcción usa el que traiga (los
    portales a veces ponen la superficie total en «terreno»)."""
    if tipo == "terreno":
        return numero(c.get("m2_terreno"))
    m2c = numero(c.get("m2_construccion"))
    if m2c:
        return m2c
    if tipo == "departamento":
        return numero(c.get("m2_terreno"))
    return None


def percentil_ponderado(pares: List[Tuple[float, float]], p: float) -> Optional[float]:
    """Percentil p (0–1) de (valor, peso) con interpolación por peso acumulado."""
    pares = sorted((v, w) for v, w in pares if w > 0 and math.isfinite(v))
    if not pares:
        return None
    if len(pares) == 1:
        return pares[0][0]
    total = sum(w for _, w in pares)
    # Punto medio de cada peso: así la mediana de [a, b] con pesos iguales es (a+b)/2.
    acumulado, puntos = 0.0, []
    for v, w in pares:
        puntos.append(((acumulado + w / 2) / total, v))
        acumulado += w
    if p <= puntos[0][0]:
        return puntos[0][1]
    if p >= puntos[-1][0]:
        return puntos[-1][1]
    for (p0, v0), (p1, v1) in zip(puntos, puntos[1:]):
        if p0 <= p <= p1:
            return v0 if p1 == p0 else v0 + (v1 - v0) * (p - p0) / (p1 - p0)
    return puntos[-1][1]


def _cuartiles(valores: List[float]) -> Tuple[float, float]:
    v = sorted(valores)

    def q(p: float) -> float:
        k = (len(v) - 1) * p
        f, c = math.floor(k), math.ceil(k)
        return v[f] if f == c else v[f] + (v[c] - v[f]) * (k - f)

    return q(0.25), q(0.75)


def redondear(valor: Optional[float], operacion: str) -> Optional[float]:
    if valor is None:
        return None
    paso = 1_000.0 if operacion == "venta" else 100.0
    if operacion == "venta" and valor >= 1_000_000:
        paso = 10_000.0
    return round(valor / paso) * paso


def base_comparable(sujeto: Dict[str, Any], c: Dict[str, Any]) -> Optional[Tuple[float, float, float, str]]:
    """(m² equivalentes para el cálculo, m² del anuncio con que se mide el
    tamaño, m² del sujeto en esa misma medida, "construccion"|"terreno").

    Muchos portales sólo muestran el lote en la lista de casas. Si la casa
    no trae m² de construcción pero sí de lote, y el sujeto tiene ambos, se
    compara por lote: sus m² equivalentes de construcción salen de la misma
    proporción construcción/lote del sujeto (es lo mismo que valuar por
    precio de m² de lote)."""
    tipo = sujeto["tipo"]
    s_area = superficie(sujeto, tipo)
    if not s_area:
        return None
    area = superficie(c, tipo)
    if area:
        return area, area, s_area, ("terreno" if tipo == "terreno" else "construccion")
    if tipo in ("casa", "local"):
        s_m2t, c_m2t = numero(sujeto.get("m2_terreno")), numero(c.get("m2_terreno"))
        if s_m2t and c_m2t:
            return c_m2t * s_area / s_m2t, c_m2t, s_m2t, "terreno"
    return None


# Remates bancarios, cesiones de derechos y litigios se anuncian a una
# fracción del valor de mercado: no son comparables de una venta normal.
_REMATE = re.compile(
    r"\b(remates?|rematamos|cesion(es)? de derechos?|adjudicad[ao]s?|recuperacion (bancaria|hipotecaria)|"
    r"litigio(so)?s?|juicio hipotecario|subasta|cartera vencida|derechos litigiosos|recuperacion de cartera)\b")


def es_remate(c: Dict[str, Any]) -> bool:
    return bool(_REMATE.search(normalizar(f'{c.get("titulo") or ""} {c.get("descripcion") or ""}')))


# ── 1. Limpieza ────────────────────────────────────────────────────────────

def limpiar(sujeto: Dict[str, Any], anuncios: Iterable[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Deja sólo anuncios del mismo tipo y operación, con precio, con m² y
    de tamaño parecido. Devuelve también cuántos se fueron por cada motivo."""
    tipo, op = sujeto["tipo"], sujeto["operacion"]
    s_area = superficie(sujeto, tipo)
    motivos = {"otro_tipo_u_operacion": 0, "remate": 0, "sin_precio": 0, "sin_m2": 0, "tamano": 0,
               "precio_imposible": 0}
    salida = []
    for a in anuncios:
        if a.get("tipo") != tipo or a.get("operacion") != op:
            motivos["otro_tipo_u_operacion"] += 1
            continue
        if es_remate(a):
            motivos["remate"] += 1
            continue
        precio = numero(a["precio_mxn"]) if "precio_mxn" in a else numero(a.get("precio"))
        if not precio:
            motivos["sin_precio"] += 1
            continue
        base = base_comparable(sujeto, a)
        if not base:
            motivos["sin_m2"] += 1
            continue
        area, area_vs, area_suj, tipo_base = base
        if abs(area_vs / area_suj - 1) > TOLERANCIA_TAMANO:
            motivos["tamano"] += 1
            continue
        ppm2 = precio / area
        if not (PPM2_MIN[op] <= ppm2 <= PPM2_MAX[op]):
            motivos["precio_imposible"] += 1
            continue
        c = dict(a)
        c["precio_mxn"] = precio
        c["m2_base"] = area
        c["base"] = tipo_base
        c["m2_mostrado"] = area_vs
        c["precio_m2"] = ppm2
        c["precio_m2_mostrado"] = precio / area_vs
        salida.append(c)
    return salida, motivos


# ── 2. Duplicados ──────────────────────────────────────────────────────────

def _url_canonica(url: Any) -> str:
    u = str(url or "").strip().lower()
    u = re.sub(r"^https?://(www\.)?", "", u)
    return u.split("?")[0].split("#")[0].rstrip("/")


def _banda(precio: float) -> int:
    return int(math.floor(math.log(precio) / math.log(1.04)))


def _huellas(c: Dict[str, Any]) -> List[str]:
    """Misma casa en otro portal: mismos m² (redondeados), recámaras y
    precio dentro de ±3 %. Se revisan las bandas vecinas para no perder un
    duplicado que cae justo en el borde."""
    m2c = numero(c.get("m2_construccion"))
    m2t = numero(c.get("m2_terreno"))
    base = "|".join([
        c.get("tipo") or "", c.get("operacion") or "",
        str(round(m2c)) if m2c else "", str(round(m2t)) if m2t else "",
        str(int(numero(c.get("recamaras")) or 0)),
    ])
    b = _banda(c["precio_mxn"])
    return [f"{base}|{b}", f"{base}|{b - 1}", f"{base}|{b + 1}"]


def _llave_gemela(c: Dict[str, Any]) -> Optional[str]:
    col = normalizar(c.get("colonia"))
    if not col or not c.get("m2_base"):
        return None
    return f'{col}|{round(c["m2_base"])}|{round(math.log(c["precio_mxn"]) / math.log(1.004))}'


def _riqueza(c: Dict[str, Any]) -> int:
    return sum(1 for k in ("lat", "foto_url", "recamaras", "banos", "antiguedad", "colonia", "m2_terreno")
               if c.get(k) not in (None, "", 0))


def deduplicar(comps: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
    """Quita repetidos. Se queda con el anuncio más completo y anota en qué
    otros portales apareció."""
    orden = sorted(comps, key=lambda c: -_riqueza(c))
    vistos_url: Dict[str, Dict[str, Any]] = {}
    vistos_huella: Dict[str, Dict[str, Any]] = {}
    vistos_gemela: Dict[str, Dict[str, Any]] = {}
    salida: List[Dict[str, Any]] = []
    quitados = 0
    for c in orden:
        u = _url_canonica(c.get("url"))
        previo = vistos_url.get(u) if u else None
        if previo is None:
            for h in _huellas(c):
                cand = vistos_huella.get(h)
                # Sólo entre portales distintos: dentro de un mismo portal la
                # liga ya distingue, y en un fraccionamiento hay casas
                # idénticas al mismo precio que sí son inmuebles diferentes.
                if cand is None:
                    continue
                dif = abs(cand["precio_mxn"] / c["precio_mxn"] - 1)
                otro_portal = (cand.get("portal") != c.get("portal") and dif <= 0.03
                               and (not cand.get("colonia") or not c.get("colonia") or misma_colonia(cand, c)))
                # En el mismo portal, la misma casa publicada por dos
                # inmobiliarias: mismos m², misma colonia y mismo precio.
                mismo_portal = (cand.get("portal") == c.get("portal") and dif <= 0.005
                                and bool(cand.get("colonia")) and misma_colonia(cand, c))
                if otro_portal or mismo_portal:
                    previo = cand
                    break
        if previo is None:
            # La misma casa con datos capturados distinto (una inmobiliaria pone
            # el terreno o las recámaras y otra no): misma colonia, mismos m²
            # de comparación y el mismo precio.
            llave = _llave_gemela(c)
            if llave and llave in vistos_gemela:
                previo = vistos_gemela[llave]
        if previo is not None:
            quitados += 1
            if u and u == _url_canonica(previo.get("url")):
                continue  # la misma liga leída dos veces (página de colonia y de municipio)
            otros = previo.setdefault("tambien_en", [])
            etiqueta = c.get("portal") if c.get("portal") != previo.get("portal") else f'otro anuncio en {c.get("portal")}'
            if etiqueta and etiqueta not in otros:
                otros.append(etiqueta)
            continue
        llave = _llave_gemela(c)
        if llave:
            vistos_gemela[llave] = c
        if u:
            vistos_url[u] = c
        vistos_huella[_huellas(c)[0]] = c
        salida.append(c)
    return salida, quitados


# Piso y techo contra todo lo leído del municipio: los remates suelen venir
# en racimo en una colonia (el IQR de esa colonia no los ve) pero quedan muy
# por debajo del precio por m² típico de la ciudad.
PISO_MERCADO = 0.35
TECHO_MERCADO = 3.0


def filtrar_fuera_de_mercado(comps: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    if len(comps) < MIN_COMPARABLES:
        return comps, []
    ref = percentil_ponderado([(c["precio_m2"], 1.0) for c in comps], 0.5)
    dentro = [c for c in comps if PISO_MERCADO * ref <= c["precio_m2"] <= TECHO_MERCADO * ref]
    fuera = [c for c in comps if not (PISO_MERCADO * ref <= c["precio_m2"] <= TECHO_MERCADO * ref)]
    return dentro, fuera


# ── 3. Zona ────────────────────────────────────────────────────────────────

def misma_colonia(sujeto: Dict[str, Any], c: Dict[str, Any]) -> bool:
    a, b = normalizar(sujeto.get("colonia")), normalizar(c.get("colonia"))
    if not a or not b:
        return False
    return a == b or (len(a) >= 5 and len(b) >= 5 and (a in b or b in a))


def ubicar(sujeto: Dict[str, Any], comps: List[Dict[str, Any]]) -> None:
    """Distancia al sujeto de cada comparable (si ambos tienen coordenadas)."""
    for c in comps:
        d = distancia_m(sujeto.get("lat"), sujeto.get("lng"), c.get("lat"), c.get("lng"))
        c["distancia_m"] = round(d) if d is not None else None
        c["misma_colonia"] = misma_colonia(sujeto, c)


def en_anillo(c: Dict[str, Any], anillo: str) -> bool:
    if anillo == "municipio":
        return True
    if anillo == "colonia":
        return bool(c.get("misma_colonia"))
    radio = dict((k, r) for k, _, r in ANILLOS)[anillo]
    d = c.get("distancia_m")
    if d is None:
        return bool(c.get("misma_colonia"))
    return d <= radio or bool(c.get("misma_colonia"))


def elegir_anillo(comps: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Primer anillo con al menos MIN_COMPARABLES (ya sin atípicos).
    Devuelve (anillo, usados, atípicos de ese anillo)."""
    for clave, _, _ in ANILLOS:
        dentro = [c for c in comps if en_anillo(c, clave)]
        buenos, atipicos = quitar_atipicos(dentro)
        if len(buenos) >= MIN_COMPARABLES or clave == "municipio":
            return clave, buenos, atipicos
    return "municipio", [], []  # pragma: no cover


# ── 4. Atípicos ────────────────────────────────────────────────────────────

def quitar_atipicos(comps: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Método IQR sobre el precio por m²: fuera lo que queda más de 1.5
    rangos intercuartiles abajo del cuartil 1 o arriba del cuartil 3."""
    if len(comps) < 4:
        return list(comps), []
    q1, q3 = _cuartiles([c["precio_m2"] for c in comps])
    iqr = q3 - q1
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    buenos = [c for c in comps if lo <= c["precio_m2"] <= hi]
    fuera = [c for c in comps if not (lo <= c["precio_m2"] <= hi)]
    return buenos, fuera


# ── 5. Cálculo ─────────────────────────────────────────────────────────────

def parece_el_mismo(sujeto: Dict[str, Any], c: Dict[str, Any]) -> bool:
    """Mismos m² (±1.5 %) en la misma colonia o a menos de 150 m: casi seguro
    es el anuncio de la propiedad que se está valuando."""
    s_area = superficie(sujeto, sujeto["tipo"])
    if not s_area or c.get("base") == "terreno" and sujeto["tipo"] != "terreno":
        return False
    if abs(c["m2_base"] / s_area - 1) > 0.015:
        return False
    d = c.get("distancia_m")
    return bool(c.get("misma_colonia")) or (d is not None and d <= 150)


def ajuste_tamano(s_area: float, c_area: float) -> float:
    """Factor que lleva el precio/m² del comparable al tamaño del sujeto."""
    f = (c_area / s_area) ** ELASTICIDAD_TAMANO
    return max(1 - TOPE_TAMANO, min(1 + TOPE_TAMANO, f))


_NUEVA = re.compile(r"\b(a estrenar|para estrenar|nueva|nuevas|preventa|recien construida|obra nueva)\b")
_REMODELADA = re.compile(r"\b(remodelada|recien remodelada|totalmente remodelada|renovada|remodelacion reciente)\b")
_POR_REMODELAR = re.compile(r"\b(para remodelar|a remodelar|por remodelar|requiere remodelacion|necesita remodelacion|"
                            r"para demoler|ideal para remodelar|original|requiere mantenimiento|para reparar)\b")
_ANIO = re.compile(r"\b(?:construida|construccion|construido|edificada|ano de construccion)\D{0,12}((?:19|20)\d\d)\b")


def edad_del_anuncio(c: Dict[str, Any], anio_actual: int = 2026) -> Optional[float]:
    """Edad que declara el anuncio, o la que se deduce de su estado."""
    n = numero(c.get("antiguedad"))
    if n is not None and n < 150:
        return n
    texto = normalizar(f'{c.get("titulo") or ""} {c.get("descripcion") or ""}')
    m = _ANIO.search(texto)
    if m and 1900 <= int(m.group(1)) <= anio_actual:
        return float(anio_actual - int(m.group(1)))
    if _POR_REMODELAR.search(texto):
        return 40.0
    if _REMODELADA.search(texto):
        return 5.0
    if _NUEVA.search(texto):
        return 0.0
    return None


def ajuste_edad(s_edad: Any, c_edad: Any) -> float:
    """Un comparable más nuevo que el sujeto vale de más: se le baja."""
    if s_edad is None or c_edad is None:
        return 1.0
    try:
        dif = float(s_edad) - float(c_edad)  # positivo = comparable más nuevo
    except (TypeError, ValueError):
        return 1.0
    return max(1 - TOPE_EDAD, min(1 + TOPE_EDAD, 1 - PCT_POR_ANIO * dif))


def peso(sujeto: Dict[str, Any], c: Dict[str, Any]) -> float:
    """Cercanía × parecido. Ambos entre 0 y 1."""
    d = c.get("distancia_m")
    if d is not None:
        cercania = 1 / (1 + d / 1_000.0)
    else:
        cercania = 0.6 if c.get("misma_colonia") else 0.25
    tipo = sujeto["tipo"]
    s_area = superficie(sujeto, tipo) or c["m2_base"]
    parecido = math.exp(-abs(math.log(c["m2_base"] / s_area)) / 0.25)
    for campo, paso in (("recamaras", 0.10), ("banos", 0.07)):
        sv, cv = numero(sujeto.get(campo)), numero(c.get(campo))
        if sv and cv:
            parecido *= max(0.6, 1 - paso * abs(sv - cv))
    return max(0.01, cercania) * max(0.01, parecido)


def _confianza(n: int, dispersion: Optional[float]) -> str:
    if n < MIN_PARA_VALOR or dispersion is None:
        return "sin_datos"
    if n >= 10 and dispersion <= 0.20:
        return "alta"
    if n >= 6 and dispersion <= 0.35:
        return "media"
    return "baja"


def calcular(sujeto: Dict[str, Any], anuncios: List[Dict[str, Any]],
             descuento_pct: float = DESCUENTO_DEFECTO) -> Dict[str, Any]:
    """Todo el proceso, de anuncios crudos a valor sugerido."""
    tipo, op = sujeto["tipo"], sujeto["operacion"]
    s_area = superficie(sujeto, tipo)
    limpios, motivos = limpiar(sujeto, anuncios)
    unicos, duplicados = deduplicar(limpios)
    unicos, fuera_mercado = filtrar_fuera_de_mercado(unicos)
    ubicar(sujeto, unicos)
    # El anuncio de la propia casa no es comparable de sí misma: se aparta y
    # se enseña aparte como «ya está anunciada en…».
    # Si muchos coinciden (casas modelo de un fraccionamiento), no se sabe
    # cuál es: no se aparta ninguno.
    propio = [c for c in unicos if parece_el_mismo(sujeto, c)]
    if len(propio) > 2:
        propio = []
    unicos = [c for c in unicos if not any(c is p for p in propio)]
    anillo, usados, atipicos = elegir_anillo(unicos)

    for c in usados:
        f_t = ajuste_tamano(s_area, c["m2_base"]) if s_area else 1.0
        c_edad = edad_del_anuncio(c)
        c["edad_estimada"] = c_edad
        f_e = ajuste_edad(sujeto.get("edad"), EDAD_TIPICA if c_edad is None else c_edad)
        c["ajuste_tamano"] = round(f_t, 4)
        c["ajuste_edad"] = round(f_e, 4)
        c["precio_m2_ajustado"] = c["precio_m2"] * f_t * f_e
        c["peso"] = peso(sujeto, c)
    total_peso = sum(c["peso"] for c in usados) or 1.0
    for c in usados:
        c["peso_pct"] = round(100 * c["peso"] / total_peso, 1)

    pares = [(c["precio_m2_ajustado"], c["peso"]) for c in usados]
    mediana = percentil_ponderado(pares, 0.5)
    p25 = percentil_ponderado(pares, 0.25)
    p75 = percentil_ponderado(pares, 0.75)
    dispersion = (p75 - p25) / mediana if (mediana and p25 is not None and p75 is not None) else None
    confianza = _confianza(len(usados), dispersion)
    factor = 1 - max(0.0, min(30.0, float(descuento_pct))) / 100.0
    conservacion = CONSERVACION_PCT.get(sujeto.get("conservacion") or "bueno", 0.0)
    factor *= 1 + conservacion / 100.0

    emitido = confianza != "sin_datos" and bool(s_area)
    valor = rango = None
    if emitido:
        valor = redondear(s_area * mediana * factor, op)
        rango = [redondear(s_area * p25 * factor, op), redondear(s_area * p75 * factor, op)]

    usados.sort(key=lambda c: -c["peso"])
    return {
        "emitido": emitido,
        "valor": valor,
        "rango": rango,
        "valor_oferta": redondear(s_area * mediana, op) if emitido else None,
        "precio_m2": round(mediana) if mediana else None,
        "precio_m2_rango": [round(p25), round(p75)] if emitido else None,
        "descuento_pct": max(0.0, min(30.0, float(descuento_pct))),
        "conservacion_pct": conservacion,
        "dispersion_pct": round(dispersion * 100, 1) if dispersion is not None else None,
        "confianza": confianza,
        "anillo": anillo,
        "anillo_texto": dict((k, t) for k, t, _ in ANILLOS)[anillo],
        "n_comparables": len(usados),
        "mismo_inmueble": propio,
        "comparables": usados,
        "atipicos": atipicos,
        "conteo": {
            "anuncios_leidos": len(anuncios),
            "utiles": len(limpios),
            "duplicados": duplicados,
            "fuera_de_mercado": len(fuera_mercado),
            "atipicos": len(atipicos),
            "descartados": motivos,
        },
    }
