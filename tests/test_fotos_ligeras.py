"""Versión ligera de las fotos: nombre, reducción, una sola vez y sin repetir."""
import asyncio
import io
import unittest
from unittest import mock

from PIL import Image

from core import fotos_ligeras as fl
from core.storage import cache_control_for

BASE = "https://sb.test/storage/v1/object/public/fotos-propiedades/"


def foto(w, h, modo="RGB", fmt="JPEG"):
    b = io.BytesIO()
    Image.effect_noise((w, h), 60).convert(modo).save(b, fmt)
    return b.getvalue()


class FotosLigeras(unittest.TestCase):
    def test_solo_nombres_simples_de_foto(self):
        self.assertEqual(fl.ruta_ligera("prop_1_a.jpg"), "mini/prop_1_a.jpg.webp")
        for malo in ("", "../x.jpg", "mini/a.jpg", "a%2Fb.jpg", "foto.heic", "foto.svg", "x" * 200 + ".jpg"):
            self.assertIsNone(fl.ruta_ligera(malo), malo)

    def test_reduce_sin_deformar_ni_agrandar(self):
        grande = foto(2400, 1600)
        chica = fl.reducir(grande)
        with Image.open(io.BytesIO(chica)) as im:
            self.assertEqual((im.format, im.size), ("WEBP", (720, 480)))
        self.assertLess(len(chica), len(grande) / 4)
        with Image.open(io.BytesIO(fl.reducir(foto(300, 200, "RGBA", "PNG")))) as im:
            self.assertEqual(im.size, (300, 200))

    def test_dos_pedidos_a_la_vez_hacen_una(self):
        baja, sube = mock.AsyncMock(return_value=foto(900, 600)), mock.AsyncMock(return_value="ok")

        async def dos():
            return await asyncio.gather(fl.hacer_ligera("prop_a.jpg"), fl.hacer_ligera("prop_a.jpg"))
        with mock.patch.object(fl, "download_object", baja), mock.patch.object(fl, "upload_object", sube):
            a, b = asyncio.run(dos())
        self.assertEqual(a, b)
        self.assertEqual((baja.await_count, sube.await_count), (1, 1))
        self.assertEqual(sube.call_args.args[:2], ("fotos-propiedades", "mini/prop_a.jpg.webp"))

    def test_al_dia_empieza_por_portadas_y_salta_hechas_y_ajenas(self):
        db = mock.Mock(get=mock.AsyncMock(return_value=[
            {"id": "1", "fotos": [BASE + "portada1.jpg", BASE + "interior1.jpg", "https://otro.com/x.jpg"]},
            {"id": "2", "fotos": [BASE + "portada2.jpg", BASE + "hecha.jpg"]}, {"id": "3", "fotos": None}]))
        hechas, imposibles = [], set()

        async def hacer(nombre):
            hechas.append(nombre)
            if nombre == "portada2.jpg":
                raise ValueError("dañada")
        with mock.patch.object(fl, "settings", mock.Mock(supabase_url="https://sb.test")), \
             mock.patch.object(fl, "_hechas", mock.AsyncMock(return_value={"hecha.jpg"})), \
             mock.patch.object(fl, "object_path_from_url", lambda b, u: u.rsplit("/", 1)[1]), \
             mock.patch.object(fl, "hacer_ligera", hacer):
            n = asyncio.run(fl.ponerse_al_dia(db, pausa=0, imposibles=imposibles))
        self.assertEqual(hechas, ["portada1.jpg", "portada2.jpg", "interior1.jpg"])
        self.assertEqual((n, imposibles), (2, {"portada2.jpg"}))

    def test_las_fotos_se_guardan_en_el_navegador(self):
        self.assertIn("max-age=31536000", cache_control_for("fotos-propiedades"))
        self.assertIn("no-store", cache_control_for("wa-media"))


if __name__ == "__main__":
    unittest.main()
