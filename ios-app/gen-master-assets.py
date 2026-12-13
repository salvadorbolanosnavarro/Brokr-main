#!/usr/bin/env python3
# =============================================================================
# Cecil · Genera el icon master 1024x1024 y el splash master 2732x2732 (iOS).
#
# ESTE ES EL ÚNICO LUGAR QUE DEFINE EL ICONO DE LA APP.
# La fuente es la aleta de Cecil: cecil_api/marca/icon.svg (el mismo icono de
# cecilapp.co, la API y Zapier): aleta blanca sobre naranja #FC5701. De aquí
# Codemagic saca los tamaños que Apple pide, incluido el de 1024 del App Store.
# Editar los PNG de AppIcon.appiconset a mano NO sirve: este script los pisa
# en cada build.
#
#  - Icono: idéntico al icon.svg (fondo naranja, aleta blanca, mismo encuadre).
#  - Splash: aleta naranja sobre blanco, centrada y chica.
#  - ALPHA: Apple rechaza el icono de 1024 si trae transparencia (ITMS-90717).
#    Todo se guarda en RGB, sin alpha, a propósito.
# =============================================================================
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

SRC = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / "assets"
FUENTE = SRC / "cecil_api" / "marca" / "icon.svg"

NARANJA = (0xFC, 0x57, 0x01)  # #FC5701, fondo del icon.svg
BLANCO = (255, 255, 255)
SPLASH_PCT = 0.20             # alto de la aleta en el splash, sobre el lienzo
SUPER = 4                     # sobremuestreo para bordes suaves


def aleta(svg_text):
    """Polígonos de la aleta (el icon.svg solo usa M, L y Z absolutos) y el viewBox."""
    vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', svg_text).group(1).split()]
    paths = re.findall(r'<path\b[^>]*\bd="([^"]+)"', svg_text)
    if not paths:
        raise SystemExit(f"✖ {FUENTE} no trae la aleta (<path>).")
    polys = []
    for d in paths:
        if re.search(r'[^MLZmlz0-9.,\s-]', d) or re.search(r'[mlz]', d):
            raise SystemExit("✖ La aleta usa comandos SVG que este script no dibuja (solo M, L, Z).")
        for sub in re.split(r'(?=M)', d):
            pts = [(float(x), float(y)) for x, y in re.findall(r'(-?[\d.]+)[ ,]+(-?[\d.]+)', sub)]
            if len(pts) >= 3:
                polys.append(pts)
    return vb, polys


def bbox(polys):
    xs = [x for p in polys for x, _ in p]
    ys = [y for p in polys for _, y in p]
    return min(xs), min(ys), max(xs), max(ys)


def dibuja(polys, lienzo, fondo, tinta, escala, dx, dy, out_path):
    big = lienzo * SUPER
    im = Image.new("RGB", (big, big), fondo)
    draw = ImageDraw.Draw(im)
    for p in polys:
        draw.polygon([((x * escala + dx) * SUPER, (y * escala + dy) * SUPER) for x, y in p], fill=tinta)
    im = im.resize((lienzo, lienzo), Image.LANCZOS)
    im.save(out_path, "PNG", optimize=True)  # RGB: el icono del App Store NO puede llevar alpha.
    print(f"✔ {out_path.name}  {lienzo}x{lienzo}  (fondo {fondo}, sin alpha)")


def main(out=OUT):
    out = Path(out)
    if not FUENTE.exists():
        raise SystemExit(f"✖ No encuentro {FUENTE}. Ese archivo ES el icono de la app.")
    out.mkdir(parents=True, exist_ok=True)
    vb, polys = aleta(FUENTE.read_text(encoding="utf-8"))

    # Icono: el viewBox completo del icon.svg ocupa los 1024 px (mismo encuadre).
    s = 1024 / vb[2]
    dibuja(polys, 1024, NARANJA, BLANCO, s, -vb[0] * s, -vb[1] * s, out / "icon.png")

    # Splash: la aleta centrada sobre blanco.
    x0, y0, x1, y1 = bbox(polys)
    lienzo = 2732
    s = lienzo * SPLASH_PCT / max(x1 - x0, y1 - y0)
    dx = (lienzo - (x1 - x0) * s) / 2 - x0 * s
    dy = (lienzo - (y1 - y0) * s) / 2 - y0 * s
    for name in ("splash.png", "splash-dark.png"):
        dibuja(polys, lienzo, BLANCO, NARANJA, s, dx, dy, out / name)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else OUT)  # carpeta opcional, para las pruebas
