from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from routers import opinion_valor as ov


def _estados(errores, estado="fallo"):
    return {k: {"portal": n, "estado": estado, "anuncios": 0, "paginas": 2, "errores": list(errores)}
            for k, n, _ in ov.PORTALES}


SUJETO = {"colonia": "Chapultepec Oriente", "municipio": "Morelia", "estado": "Michoacán", "tipo": "casa",
          "operacion": "venta", "m2_construccion": 250, "m2_terreno": 200}


class CausaTest(unittest.TestCase):
    def test_sin_creditos(self):
        self.assertIn("sin créditos", ov.causa_de_falla(_estados(["firecrawl:http_402:https://x"])))

    def test_llave(self):
        self.assertIn("llave", ov.causa_de_falla(_estados(["firecrawl:http_401:https://x"])))

    def test_sin_errores_de_servicio(self):
        self.assertIsNone(ov.causa_de_falla(_estados([], estado="sin_anuncios")))

    def test_todo_fallo(self):
        self.assertTrue(ov.todo_fallo(_estados(["firecrawl:http_402:x"])))
        e = _estados(["firecrawl:http_402:x"])
        e["lamudi"]["estado"] = "ok"
        self.assertFalse(ov.todo_fallo(e))


class EstimarMantenimientoTest(unittest.TestCase):
    def _correr(self, estados, anuncios):
        avisos = []

        async def falso_aviso(causa, s, total):
            avisos.append((causa, total))
            return True

        async def vivo(s, fin):
            return anuncios, estados

        async def nada(*a, **k):
            return None

        with mock.patch.object(ov, "buscar_en_vivo", vivo), \
             mock.patch.object(ov, "_ubicar_sujeto", nada), \
             mock.patch.object(ov, "_leer_cache", nada), \
             mock.patch.object(ov, "_ubicar_anuncios", nada), \
             mock.patch.object(ov, "_a_pesos", nada), \
             mock.patch.object(ov, "avisar_al_dueno", falso_aviso):
            async def run():
                r = await ov.estimar(dict(SUJETO), actualizar=True)
                await asyncio.sleep(0)
                return r
            return asyncio.run(run()), avisos

    def test_sin_creditos_muestra_mantenimiento_y_avisa(self):
        r, avisos = self._correr(_estados(["firecrawl:http_402:https://x"]), [])
        self.assertTrue(r["mantenimiento"])
        self.assertIn("mantenimiento", r["mensaje"])
        self.assertNotIn("Firecrawl", r["mensaje"])
        self.assertEqual(r["portales"], [])
        self.assertEqual(len(avisos), 1)
        self.assertTrue(avisos[0][1])

    def test_sin_anuncios_de_mercado_no_es_mantenimiento(self):
        r, avisos = self._correr(_estados([], estado="sin_anuncios"), [])
        self.assertFalse(r.get("mantenimiento"))
        self.assertEqual(avisos, [])


class AvisoThrottleTest(unittest.TestCase):
    def test_un_correo_por_ventana(self):
        enviados = []

        class Resp:
            status_code = 200
            text = ""

        class Cliente:
            def __init__(self, *a, **k): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def post(self, url, **k):
                enviados.append(k["json"])
                return Resp()

        ov.cache_set("opinion-valor:alerta:prueba-throttle", None)
        with mock.patch.object(ov.httpx, "AsyncClient", Cliente), \
             mock.patch.object(ov, "settings", mock.Mock(resend_api_key="x", resend_from="Cecil <hola@broquer.app>", alertas_email="")):
            a = asyncio.run(ov.avisar_al_dueno("prueba-throttle", SUJETO, True))
            b = asyncio.run(ov.avisar_al_dueno("prueba-throttle", SUJETO, True))
        self.assertTrue(a)
        self.assertFalse(b)
        self.assertEqual(len(enviados), 1)
        self.assertIn("mantenimiento", enviados[0]["subject"])


if __name__ == "__main__":
    unittest.main()
