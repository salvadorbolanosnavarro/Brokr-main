"""Marca de lo que genera el servidor (documentos, correos, enlaces).

Broquer y Cecil comparten backend. La marca sale del dominio desde el que se
usa la app: una petición que llega desde cecilapp.co (encabezado Origin, o
Referer en descargas directas) es de Cecil; todo lo demás sigue siendo
Broquer, igual que siempre. Un frontend también puede pedirla explícitamente
("brand": "cecil"). Solo cambia la presentación: nombre, logo, colores,
enlaces y textos; los datos guardados no se tocan.
"""
from __future__ import annotations

import base64
import contextvars
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

_ASSETS = Path(__file__).resolve().parent / "marca_assets"
_ROOT = Path(__file__).resolve().parents[1]

MARCAS = {
    "broquer": {
        "clave": "broquer",
        "nombre": "Broquer",
        "logo": _ROOT / "logotipo-white.png",
        "logo_sobre_foto_chip": False,
        "color": None,          # usa los tokens de brokr-theme.css
        "tinta": "#14213d",
        "fuentes": "",
        "css": "",
    },
    "cecil": {
        "clave": "cecil",
        "nombre": "Cecil",
        "logo": _ASSETS / "cecil-wordmark.png",
        # El wordmark es naranja: sobre la foto de portada va en una pastilla blanca.
        "logo_sobre_foto_chip": True,
        "color": "#F26A1B",
        "tinta": "#191C1F",
        # @import must open the stylesheet; the token overrides go after the theme.
        "fuentes": "@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&display=swap');\n",
        "css": (
            ":root{--sky-navy:#191C1F;--sky-navy-mid:#2B3137;--sky-navy-deep:#191C1F;"
            "--sky-blue:#F26A1B;--sky-blue-press:#D9550A;--sky-blue-lift:#FFC7A3;--sky-canvas:#FFF3EA;"
            "--forest:#F26A1B;--forest-2:#D9550A;--forest-soft:rgba(242,106,27,.10);--info:#F26A1B;"
            "--font-sans:'Manrope',-apple-system,BlinkMacSystemFont,system-ui,sans-serif;"
            "--font-display:'Manrope',-apple-system,BlinkMacSystemFont,system-ui,sans-serif}\n"
        ),
    },
}


CECIL_HOSTS = frozenset({"cecilapp.co", "www.cecilapp.co"})
CECIL_URL = "https://cecilapp.co"
CECIL_CORREO = "hola@cecilapp.co"

_marca_actual: contextvars.ContextVar[str] = contextvars.ContextVar("marca_actual", default="broquer")


def marca_de_origen(origin: str | None = None, referer: str | None = None) -> str:
    """"cecil" si la petición viene de cecilapp.co; si no, "broquer"."""
    for valor in (origin, referer):
        if not valor:
            continue
        try:
            host = (urlparse(str(valor).strip()).hostname or "").lower()
        except Exception:
            host = ""
        if host:
            return "cecil" if host in CECIL_HOSTS else "broquer"
    return "broquer"


def fijar_marca(clave: str):
    """Marca de la petición en curso (la fija el middleware)."""
    return _marca_actual.set("cecil" if clave == "cecil" else "broquer")


def marca_actual() -> str:
    return _marca_actual.get()


def es_cecil() -> bool:
    return _marca_actual.get() == "cecil"


def marca(valor: str | None = None) -> dict:
    """Marca pedida explícitamente o, sin valor, la de la petición en curso.
    Cualquier valor desconocido es Broquer."""
    clave = str(valor or "").strip().lower() or _marca_actual.get()
    return MARCAS.get(clave, MARCAS["broquer"])


# Nombre comercial suelto; nunca identificadores, rutas ni el host de la API.
_REGLAS = (
    (re.compile(r"(?<![\w@./-])Broquer(?![\w/-]|\.(?:app|com)\b)"), "Cecil"),
    (re.compile(r"(?<![\w@./-])BROQUER(?![\w/-]|\.(?:APP|COM|app|com)\b)"), "CECIL"),
    (re.compile(r"(?<![\w@./-])Broq(?![\w/-])"), "Cecil IA"),
    (re.compile(r"hola@broquer\.app"), CECIL_CORREO),
    (re.compile(r"https?://(?:www\.)?broquer\.app(?![\w.-])"), CECIL_URL),
    (re.compile(r"(?<![\w@./:-])(?:www\.)?broquer\.app(?![\w-])"), "cecilapp.co"),
)


def rebrand(texto, clave: str | None = None):
    """Texto (o HTML) con la marca de la petición. Broquer: sin cambios."""
    if not isinstance(texto, str) or (clave or _marca_actual.get()) != "cecil" or "roq" not in texto.lower():
        return texto
    for regla, nuevo in _REGLAS:
        texto = regla.sub(nuevo, texto)
    return texto


def url_app(base: str) -> str:
    """Base de los enlaces que se mandan a personas (firmar, invitaciones,
    expedientes): cecilapp.co para Cecil, la configurada para Broquer."""
    return CECIL_URL if es_cecil() else base


def correo(payload: dict) -> dict:
    """Correo saliente (Resend) con la marca de la petición: nombre del
    remitente, asunto y cuerpo. La dirección de envío no cambia (es el
    dominio verificado en Resend)."""
    if not es_cecil():
        return payload
    nuevo = dict(payload)
    remitente = str(nuevo.get("from") or "")
    m = re.match(r"\s*(.*?)\s*<([^>]+)>\s*$", remitente)
    if m:
        nombre = rebrand(m.group(1)) or "Cecil"
        nuevo["from"] = f"{nombre} <{m.group(2)}>"
    elif remitente:
        nuevo["from"] = f"Cecil <{remitente}>"
    for campo in ("subject", "html", "text"):
        if campo in nuevo:
            nuevo[campo] = rebrand(nuevo[campo])
    respuesta = nuevo.get("reply_to")
    if not respuesta or "broquer" in str(respuesta).lower():
        nuevo["reply_to"] = CECIL_CORREO
    return nuevo


@lru_cache(maxsize=8)
def _data_uri(path: str) -> str:
    try:
        return "data:image/png;base64," + base64.b64encode(Path(path).read_bytes()).decode()
    except Exception:
        return ""


def logo_data_uri(m: dict) -> str:
    return _data_uri(str(m["logo"]))


# Paleta azul de Broquer → tinta/naranja de Cecil (documentos HTML→PDF).
_COLORES = {
    "#00143b": "#191C1F", "#081c4e": "#191C1F", "#05203c": "#191C1F", "#0f1b2a": "#191C1F",
    "#050f2e": "#191C1F", "#14213d": "#191C1F", "#10307e": "#2B3137", "#165474": "#2B3137",
    "#1240a0": "#2B3137", "#0a5de0": "#F26A1B", "#084bb8": "#D9550A", "#6f9ff2": "#FFC7A3",
    "#9fd8f5": "#FFC7A3", "#8fb0f5": "#FFB585", "#e9f0fd": "#FFF3EA", "#e7f4fc": "#FFF3EA",
    "#e8f4fa": "#FFF3EA", "#edf2fb": "#FFF7F1", "#f4f7fd": "#FFF9F5",
}
_COLOR_RE = re.compile("|".join(re.escape(c) for c in _COLORES) + r"(?![0-9a-fA-F])", re.I)
_RGB = (("10,93,224", "242,106,27"), ("10, 93, 224", "242, 106, 27"), ("8,28,78", "25,28,31"),
        ("0,20,59", "25,28,31"), ("5,32,60", "25,28,31"))


def sin_azul(css: str, m: dict | None = None) -> str:
    """Colores azules de Broquer (hex y rgba) pasan a la paleta de Cecil."""
    if (m or marca())["clave"] != "cecil":
        return css
    css = _COLOR_RE.sub(lambda x: _COLORES[x.group(0).lower()], css)
    for viejo, nuevo in _RGB:
        css = css.replace(viejo, nuevo)
    return css


def html_documento(html: str) -> str:
    """HTML de un documento antes de volverlo PDF: con Cecil, nombre, enlaces,
    colores, tipografía y tokens de Cecil. Broquer: sin cambios."""
    if not es_cecil() or not isinstance(html, str):
        return html
    m = MARCAS["cecil"]
    html = sin_azul(rebrand(html), m)
    estilo = "<style>" + m["fuentes"] + m["css"] + "</style>"
    if "</head>" in html:
        return html.replace("</head>", estilo + "</head>", 1)
    return estilo + html


class MarcaPorOrigen:
    """Middleware ASGI: fija la marca de cada petición según su Origin o
    Referer, para que documentos, correos y enlaces salgan con la marca del
    dominio desde el que se usa la app."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        origin = referer = None
        for nombre, valor in scope.get("headers") or ():
            if nombre == b"origin":
                origin = valor.decode("latin-1")
            elif nombre == b"referer":
                referer = valor.decode("latin-1")
        clave = marca_de_origen(origin, referer)
        token = fijar_marca(clave)
        try:
            if clave != "cecil":
                return await self.app(scope, receive, send)
            return await self.app(scope, receive, _html_con_marca(send))
        finally:
            _marca_actual.reset(token)


_HTML_MAX = 5 * 1024 * 1024


def _html_con_marca(send):
    """Envoltura de `send` que reescribe respuestas text/html con la marca
    Cecil (nombre, enlaces y colores). Otras respuestas pasan intactas."""
    estado = {"inicio": None, "partes": [], "html": False, "tam": 0}

    async def enviar(mensaje):
        tipo = mensaje.get("type")
        if tipo == "http.response.start":
            cabeceras = dict((k.lower(), v) for k, v in mensaje.get("headers") or [])
            ctype = cabeceras.get(b"content-type", b"").decode("latin-1").lower()
            codif = cabeceras.get(b"content-encoding", b"")
            if ctype.startswith("text/html") and not codif:
                estado["html"], estado["inicio"] = True, mensaje
                return
            return await send(mensaje)
        if tipo == "http.response.body" and estado["html"]:
            estado["partes"].append(mensaje.get("body", b""))
            estado["tam"] += len(mensaje.get("body", b""))
            if mensaje.get("more_body") and estado["tam"] < _HTML_MAX:
                return
            cuerpo = b"".join(estado["partes"])
            if not mensaje.get("more_body"):
                try:
                    texto = cuerpo.decode("utf-8")
                    cuerpo = sin_azul(rebrand(texto, "cecil"), MARCAS["cecil"]).encode("utf-8")
                except UnicodeDecodeError:
                    pass
            inicio = estado["inicio"]
            cabeceras = [(k, v) for k, v in inicio.get("headers") or [] if k.lower() != b"content-length"]
            if not mensaje.get("more_body"):
                cabeceras.append((b"content-length", str(len(cuerpo)).encode()))
            await send({**inicio, "headers": cabeceras})
            estado["html"] = False
            return await send({"type": "http.response.body", "body": cuerpo, "more_body": bool(mensaje.get("more_body"))})
        return await send(mensaje)

    return enviar
