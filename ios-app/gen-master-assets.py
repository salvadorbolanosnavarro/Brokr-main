#!/usr/bin/env python3
# =============================================================================
# Cecil · ÚNICO LUGAR QUE DEFINE EL ICONO.
#
# La fuente es ios-app/cecil-icon.png: aleta blanca (con su franja) sobre
# naranja #FC5701. De ella sale todo:
#
#   python3 ios-app/gen-master-assets.py [carpeta]
#       Masters de la app de iOS (no se versionan; Codemagic los genera en cada
#       build y de ahí saca los tamaños que Apple pide, incluido el de 1024):
#         icon.png         1024x1024, aleta centrada, RGB sin alpha
#         splash*.png      2732x2732, aleta naranja centrada sobre blanco
#
#   python3 ios-app/gen-master-assets.py --marca
#       Iconos versionados del resto de Cecil (correr tras cambiar la fuente;
#       tests/test_ios_cecil.py avisa si quedaron desactualizados):
#         cecil_api/marca/icon.png, icon.svg, favicon.ico   API, MCP (Claude)
#         cecil_api/marca/touch-icon.png                    cecilapp.co (apple-touch, manifest)
#         cecil_api/marca/monograma.png, monograma.svg      cecilapp.co (pestaña y logo, sin fondo)
#         zapier/cecil/logo.png                             app de Zapier (256x256)
#
# Editar los PNG de AppIcon.appiconset a mano NO sirve: Codemagic los pisa.
# ALPHA: Apple rechaza el icono de 1024 si trae transparencia (ITMS-90717).
# Los iconos con fondo se guardan en RGB, sin alpha, a propósito.
# =============================================================================
import base64
import io
import sys
from pathlib import Path

from PIL import Image

RAIZ = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / "assets"
FUENTE = Path(__file__).resolve().parent / "cecil-icon.png"
MARCA = RAIZ / "cecil_api" / "marca"
ZAPIER_LOGO = RAIZ / "zapier" / "cecil" / "logo.png"

NARANJA = (0xFC, 0x57, 0x01)  # #FC5701, fondo de la fuente
BLANCO = (255, 255, 255)
SPLASH_PCT = 0.20             # lado mayor de la aleta en el splash, sobre el lienzo
MONOGRAMA_MARGEN = 0.04       # margen del monograma (sin fondo) por lado


def aleta():
    """Máscara (L) de la aleta recortada a su caja y su tamaño relativo en la fuente.

    La fuente es naranja + blanco: el canal verde va de 0x57 (naranja) a 255
    (blanco), así que da la opacidad de la aleta con todo y antialias.
    """
    if not FUENTE.exists():
        raise SystemExit(f"✖ No encuentro {FUENTE}. Ese archivo ES el icono de Cecil.")
    im = Image.open(FUENTE).convert("RGB")
    if im.width != im.height:
        raise SystemExit(f"✖ {FUENTE.name} debe ser cuadrado ({im.width}x{im.height}).")
    g = im.getchannel("G")
    mascara = g.point(lambda v: max(0, min(255, round((v - NARANJA[1]) * 255 / (255 - NARANJA[1])))))
    caja = mascara.point(lambda v: 255 if v > 24 else 0).getbbox()
    if not caja:
        raise SystemExit(f"✖ {FUENTE.name} no trae la aleta blanca.")
    recorte = mascara.crop(caja)
    return recorte, max(recorte.size) / im.width


def _escala(mascara, lado_mayor):
    f = lado_mayor / max(mascara.size)
    return mascara.resize((max(1, round(mascara.width * f)), max(1, round(mascara.height * f))), Image.LANCZOS)


def lienzo(mascara, lado, fondo, tinta, lado_mayor):
    """La aleta centrada (por su caja) en un lienzo cuadrado. fondo=None → RGBA sin fondo."""
    m = _escala(mascara, lado_mayor)
    pos = ((lado - m.width) // 2, (lado - m.height) // 2)
    if fondo is None:
        im = Image.new("RGBA", (lado, lado), tinta + (0,))
        alfa = Image.new("L", (lado, lado), 0)
        alfa.paste(m, pos)
        im.putalpha(alfa)
        return im
    im = Image.new("RGB", (lado, lado), fondo)
    im.paste(Image.new("RGB", m.size, tinta), pos, m)
    return im


def icono(lado):
    """Icono con fondo naranja: misma proporción de aleta que la fuente, centrada."""
    mascara, rel = aleta()
    return lienzo(mascara, lado, NARANJA, BLANCO, lado * rel)


def monograma(lado=256):
    mascara, _ = aleta()
    return lienzo(mascara, lado, None, NARANJA, lado * (1 - 2 * MONOGRAMA_MARGEN))


def _png(im):
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _svg(im, lado=120):
    data = base64.b64encode(_png(im)).decode("ascii")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {lado} {lado}" role="img" aria-label="Cecil">'
            f'<image width="{lado}" height="{lado}" href="data:image/png;base64,{data}"/></svg>\n')


def _guarda(im, ruta):
    ruta.write_bytes(_png(im))
    print(f"✔ {ruta.relative_to(RAIZ) if ruta.is_relative_to(RAIZ) else ruta}  {im.width}x{im.height}  {im.mode}")


def main(out=OUT):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    mascara, _ = aleta()
    _guarda(icono(1024), out / "icon.png")  # RGB: el icono del App Store NO puede llevar alpha.
    for name in ("splash.png", "splash-dark.png"):
        _guarda(lienzo(mascara, 2732, BLANCO, NARANJA, 2732 * SPLASH_PCT), out / name)


def marca(marca_dir=MARCA, zapier_logo=ZAPIER_LOGO):
    marca_dir, zapier_logo = Path(marca_dir), Path(zapier_logo)
    marca_dir.mkdir(parents=True, exist_ok=True)
    grande = icono(512)
    _guarda(grande, marca_dir / "icon.png")
    (marca_dir / "icon.svg").write_text(_svg(grande), encoding="utf-8")
    grande.save(marca_dir / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    _guarda(icono(180), marca_dir / "touch-icon.png")
    mono = monograma(256)
    _guarda(mono, marca_dir / "monograma.png")
    (marca_dir / "monograma.svg").write_text(_svg(mono), encoding="utf-8")
    _guarda(icono(256), zapier_logo)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--marca"]:
        marca()
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else OUT)  # carpeta opcional, para las pruebas
