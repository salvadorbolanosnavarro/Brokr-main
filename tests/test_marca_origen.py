"""Marca por dominio: lo que se genera para cecilapp.co sale como Cecil;
Broquer queda exactamente igual."""
import unittest

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient

from core import marca_documentos as md
from core.redirects import checkout_redirect


def _app():
    app = FastAPI()
    app.add_middleware(md.MarcaPorOrigen)

    @app.get("/html")
    def html():
        return HTMLResponse('<p style="color:#0A5DE0">Hecho con Broquer · '
                            '<a href="https://broquer.app">broquer.app</a> · api.broquer.app</p>')

    @app.get("/json")
    def json():
        return {"marca": md.marca_actual(), "url": md.url_app("https://broquer.app"),
                "texto": md.rebrand("Broquer Max"), "correo": md.correo(
                    {"from": "Broquer <hola@broquer.app>", "subject": "Tu cuenta de Broquer", "html": "<p>Broquer</p>"})}
    return TestClient(app)


class MarcaOrigenTests(unittest.TestCase):
    def test_origen(self):
        self.assertEqual(md.marca_de_origen("https://cecilapp.co"), "cecil")
        self.assertEqual(md.marca_de_origen("https://www.cecilapp.co"), "cecil")
        self.assertEqual(md.marca_de_origen(None, "https://cecilapp.co/firmar.html?t=1"), "cecil")
        self.assertEqual(md.marca_de_origen("https://broquer.app", "https://cecilapp.co/"), "broquer")
        self.assertEqual(md.marca_de_origen("https://cecilapp.co.evil.com"), "broquer")
        self.assertEqual(md.marca_de_origen(None, None), "broquer")

    def test_broquer_sin_cambios(self):
        c = _app()
        self.assertIn("Hecho con Broquer", c.get("/html").text)
        self.assertIn("#0A5DE0", c.get("/html").text)
        d = c.get("/json", headers={"Origin": "https://broquer.app"}).json()
        self.assertEqual(d["marca"], "broquer")
        self.assertEqual(d["url"], "https://broquer.app")
        self.assertEqual(d["texto"], "Broquer Max")
        self.assertEqual(d["correo"]["from"], "Broquer <hola@broquer.app>")
        self.assertNotIn("reply_to", d["correo"])

    def test_cecil(self):
        c = _app()
        r = c.get("/html", headers={"Origin": "https://cecilapp.co"})
        self.assertIn("Hecho con Cecil", r.text)
        self.assertIn('href="https://cecilapp.co"', r.text)
        self.assertIn("api.broquer.app", r.text, "API host is an identifier, not branding")
        self.assertIn("#F26A1B", r.text)
        self.assertEqual(int(r.headers["content-length"]), len(r.content))
        d = c.get("/json", headers={"Referer": "https://cecilapp.co/firmas.html"}).json()
        self.assertEqual(d["marca"], "cecil")
        self.assertEqual(d["url"], "https://cecilapp.co")
        self.assertEqual(d["texto"], "Cecil Max")
        self.assertEqual(d["correo"]["from"], "Cecil <hola@broquer.app>")
        self.assertEqual(d["correo"]["subject"], "Tu cuenta de Cecil")
        self.assertEqual(d["correo"]["reply_to"], "hola@cecilapp.co")

    def test_documento_html(self):
        t = md.fijar_marca("cecil")
        try:
            out = md.html_documento('<html><head><style>.a{color:#0a5de0;background:rgba(10,93,224,.1)}</style></head>'
                                    '<body>Generada por Broquer · broquer.app · BROQUER</body></html>')
        finally:
            md._marca_actual.reset(t)
        self.assertNotIn("roquer", out.replace("api.broquer", ""))
        self.assertIn("#F26A1B", out)
        self.assertIn("rgba(242,106,27", out)
        self.assertIn("Manrope", out)
        self.assertEqual(md.html_documento("<p>Broquer</p>"), "<p>Broquer</p>")

    def test_checkout_regresa_a_cecilapp(self):
        url = checkout_redirect("https://cecilapp.co/index.html?suscripcion=ok",
                                default_base="https://broquer.app", default_path="index.html")
        self.assertEqual(url, "https://cecilapp.co/index.html?suscripcion=ok")


if __name__ == "__main__":
    unittest.main()
