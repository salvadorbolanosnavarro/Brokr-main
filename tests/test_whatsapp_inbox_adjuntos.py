"""Files, photos, video, voice notes and buttons from the WhatsApp inbox."""
from __future__ import annotations

import asyncio
import base64
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from routers.whatsapp_inbox_adjuntos import (
    EnvioRechazado, cuerpo_de_botones, cuerpo_para_bandeja, mandar_a_meta, mensaje_de_botones,
    preparar_envio,
)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _correr(coro):
    return asyncio.run(coro)


class _Convertidor:
    def __init__(self, salida=b"OggS-convertido"):
        self.llamadas = []
        self.salida = salida

    async def __call__(self, contenido, entrada, salida, args, timeout=90):
        self.llamadas.append((entrada, salida))
        return self.salida


class PrepararEnvio(unittest.TestCase):
    def test_foto_va_como_imagen(self):
        e = _correr(preparar_envio(PNG, "casa.png", "image/png"))
        self.assertEqual((e.tipo, e.mime), ("image", "image/png"))
        self.assertEqual(cuerpo_para_bandeja(e, "Mira"), "[foto] Mira")

    def test_pdf_va_como_documento_con_su_nombre(self):
        e = _correr(preparar_envio(PDF, "Ficha Altozano.pdf", "application/pdf"))
        self.assertEqual(e.tipo, "document")
        self.assertEqual(cuerpo_para_bandeja(e, ""), "[documento] Ficha Altozano.pdf")

    def test_nota_de_voz_se_convierte_a_ogg(self):
        conv = _Convertidor()
        e = _correr(preparar_envio(b"OggS" + b"\0" * 60, "grabacion.ogg", "audio/ogg", voz=True, convertir=conv))
        self.assertEqual(conv.llamadas, [("ogg", "ogg")])
        self.assertTrue(e.voz)
        self.assertEqual((e.tipo, e.mime), ("audio", "audio/ogg"))
        self.assertEqual(cuerpo_para_bandeja(e, ""), "[nota de voz]")

    def test_nota_de_voz_que_no_se_pudo_convertir_avisa(self):
        with self.assertRaises(EnvioRechazado):
            _correr(preparar_envio(b"OggS" + b"\0" * 60, "x.ogg", "audio/ogg", voz=True,
                                   convertir=_Convertidor(salida=None)))

    def test_programas_no_se_mandan(self):
        with self.assertRaises(EnvioRechazado):
            _correr(preparar_envio(b"MZ\x90\x00" + b"\0" * 100, "virus.exe", "application/octet-stream"))

    def test_foto_de_mas_de_5_mb_se_rechaza_con_explicacion(self):
        grande = PNG + b"\0" * (5 * 1024 * 1024)
        with self.assertRaises(EnvioRechazado) as ctx:
            _correr(preparar_envio(grande, "enorme.png", "image/png"))
        self.assertIn("5 MB", ctx.exception.mensaje)

    def test_vacio(self):
        with self.assertRaises(EnvioRechazado):
            _correr(preparar_envio(b"", "x.png", "image/png"))


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg no está instalado")
class ConversionReal(unittest.TestCase):
    def test_grabacion_webm_queda_en_ogg_opus_y_mov_en_mp4(self):
        with tempfile.TemporaryDirectory() as tmp:
            webm, mov = Path(tmp, "v.webm"), Path(tmp, "v.mov")
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=1", "-c:a", "libopus", str(webm)], check=True)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            "testsrc=duration=1:size=160x120:rate=10", str(mov)], check=True)
            voz = _correr(preparar_envio(webm.read_bytes(), "v.webm", "audio/webm", voz=True))
            video = _correr(preparar_envio(mov.read_bytes(), "v.mov", "video/quicktime"))
        self.assertTrue(voz.contenido.startswith(b"OggS"))
        self.assertEqual((video.tipo, video.mime, video.nombre), ("video", "video/mp4", "v.mp4"))


class Botones(unittest.TestCase):
    def test_hasta_tres_botones_de_respuesta(self):
        m = mensaje_de_botones("¿Te interesa verla?", ["Sí, agendar", "Más fotos", "No, gracias"], None, None)
        self.assertEqual(m["type"], "button")
        self.assertEqual([b["reply"]["title"] for b in m["action"]["buttons"]],
                         ["Sí, agendar", "Más fotos", "No, gracias"])
        self.assertEqual(cuerpo_de_botones(m), "¿Te interesa verla?\n[Sí, agendar] [Más fotos] [No, gracias]")

    def test_boton_con_liga(self):
        m = mensaje_de_botones("Aquí está la ficha", [], "Ver ficha", "https://broquer.app/p/1")
        self.assertEqual(m["type"], "cta_url")
        self.assertEqual(m["action"]["parameters"], {"display_text": "Ver ficha", "url": "https://broquer.app/p/1"})

    def test_reglas_de_whatsapp(self):
        for texto, botones, url in [("", ["Sí"], None), ("Hola", [], None), ("Hola", ["a", "b", "c", "d"], None),
                                    ("Hola", ["Un botón larguísimo de verdad"], None), ("Hola", ["Sí", "sí"], None),
                                    ("Hola", [], "javascript:alert(1)")]:
            with self.assertRaises(EnvioRechazado):
                mensaje_de_botones(texto, botones, "Ver", url)


class _Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


class _Httpx:
    def __init__(self, respuestas):
        self.respuestas, self.posts = list(respuestas), []

    def AsyncClient(self, timeout=None):
        httpx = self

        class _C:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, headers=None, **kw):
                httpx.posts.append((url, kw))
                return httpx.respuestas.pop(0)
        return _C()


class MandarAMeta(unittest.TestCase):
    NUMERO = {"access_token": "t", "phone_number_id": "PN"}

    def test_sube_el_archivo_y_lo_manda_por_id(self):
        e = _correr(preparar_envio(PDF, "ficha.pdf", "application/pdf"))
        h = _Httpx([_Resp(200, {"id": "MEDIA1"}), _Resp(200, {"messages": [{"id": "wamid.X"}]})])
        wamid, err = _correr(mandar_a_meta(self.NUMERO, "524431234567", httpx=h, GRAPH_API="G",
                                           envio=e, texto="Te la mando"))
        self.assertEqual((wamid, err), ("wamid.X", None))
        self.assertEqual(h.posts[0][0], "G/PN/media")
        cuerpo = h.posts[1][1]["json"]
        self.assertEqual(cuerpo["document"], {"id": "MEDIA1", "caption": "Te la mando", "filename": "ficha.pdf"})

    def test_ventana_cerrada_regresa_el_error_de_meta(self):
        m = mensaje_de_botones("Hola", ["Sí"], None, None)
        h = _Httpx([_Resp(400, {"error": {"code": 131047, "message": "Re-engagement"}})])
        wamid, err = _correr(mandar_a_meta(self.NUMERO, "52443", httpx=h, GRAPH_API="G", interactivo=m))
        self.assertIsNone(wamid)
        self.assertEqual(err["code"], 131047)


if __name__ == "__main__":
    unittest.main()
