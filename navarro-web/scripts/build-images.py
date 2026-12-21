"""Genera imágenes optimizadas (WebP, sin metadatos) para tarjetas y portada.
Uso: python3 -I scripts/build-images.py  (desde la raíz del proyecto)"""
import json, os, io, hashlib, urllib.request, concurrent.futures as cf
from PIL import Image
INV = json.load(open('src/data/inventory.json'))
CACHE = 'data-raw/img-cache'; OUT = 'public/media'
os.makedirs(CACHE, exist_ok=True); os.makedirs(OUT, exist_ok=True)
HERO = json.load(open('src/data/hero.json'))
def fetch(url):
    p = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + '.bin')
    if not os.path.exists(p):
        for i in range(4):
            try:
                b = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'NavarroWebBuild'}), timeout=40).read(); open(p, 'wb').write(b); break
            except Exception:
                if i == 3: raise
    return Image.open(p).convert('RGB')
def save(im, name, w, q=72):
    out = os.path.join(OUT, f'{name}-{w}.webp')
    if os.path.exists(out): return
    r = im.copy(); r.thumbnail((w, w * 2), Image.LANCZOS); r.save(out, 'WEBP', quality=q, method=5)  # sin EXIF
def card(l):
    if not l['images']: return
    try:
        im = fetch(l['images'][0])
        for w in (480, 800): save(im, l['id'], w)
    except Exception as e: print('fallo', l['key'], e)
with cf.ThreadPoolExecutor(6) as ex: list(ex.map(card, INV))
for h in HERO['images']:
    im = fetch(h['src'])
    if h.get('crop'): x0, y0, x1, y1 = h['crop']; W, H = im.size; im = im.crop((int(x0*W), int(y0*H), int(x1*W), int(y1*H)))
    for w in (768, 1280, 1920): save(im, 'hero-' + h['name'], w, 70)
print('ok', len(os.listdir(OUT)))
