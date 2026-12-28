"""«Ver lo mismo que mis compañeros»: el backend filtra por empresa en core/database."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from core import alcance_datos as alcance
from core import database

RODRIGO = "c0000000-0000-4000-8000-000000000001"
COMPA = "c0000000-0000-4000-8000-000000000002"
GRUPO = "a0000000-0000-4000-8000-000000000001"
AJUSTES = SimpleNamespace(supabase_url="https://db.test", supabase_service_key="svc", supabase_anon_key="anon",
                          require_supabase_service=lambda: None, require_supabase_public=lambda: None)


class AlcanceDatosTests(unittest.TestCase):
    def setUp(self):
        self.eleccion = "equipo"
        self.org = GRUPO
        self.estado_tabla = 200
        self.pedidos = []
        real = httpx.AsyncClient

        def servidor(req: httpx.Request) -> httpx.Response:
            tabla = req.url.path.rsplit("/", 1)[-1]
            self.pedidos.append((req.method, tabla, dict(req.url.params)))
            if tabla == "elecciones_datos_empresa":
                return httpx.Response(self.estado_tabla, json=[{"user_id": RODRIGO, "eleccion": self.eleccion}])
            if tabla == "organizacion_miembros":
                return httpx.Response(200, json=[{"org_id": self.org}] if self.org else [])
            return httpx.Response(200, json=[], headers={"Content-Range": "*/0"})

        for p in (patch.object(httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(servidor))),
                  patch.object(alcance, "settings", AJUSTES), patch.object(database, "settings", AJUSTES)):
            p.start()
            self.addCleanup(p.stop)
        alcance.olvidar()
        self.addCleanup(alcance.olvidar)

    def _corre(self, *pasos, usuario=None):
        async def todo():
            alcance.fijar_usuario(usuario)
            for paso in pasos:
                await paso()
        asyncio.run(todo())
        return [(m, t, p) for m, t, p in self.pedidos
                if t not in ("elecciones_datos_empresa", "organizacion_miembros")]

    def test_filtra_lecturas_conteos_ediciones_y_borrados(self):
        q = {"id": "eq.x"}
        hechos = self._corre(
            lambda: database.get_rows("contactos", q), lambda: database.count_rows("propiedades", q),
            lambda: database.get_service_json("tareas", q), lambda: database.patch_rows("contactos", q, {"nombre": "n"}),
            lambda: database.patch_rows_no_response("actividades", q, {"texto": "n"}),
            lambda: database.delete_rows("tareas", q), usuario=RODRIGO)
        self.assertEqual(len(hechos), 6)
        for _, tabla, params in hechos:
            self.assertEqual(params["and"], f"(org_id.eq.{GRUPO})", tabla)

    def test_sin_sesion_se_reconoce_por_la_consulta(self):
        hechos = self._corre(lambda: database.get_rows("propiedades", {"user_id": f"eq.{RODRIGO}", "and": "(precio.gte.1)"}),
                             lambda: database.get_rows("propiedades", {"user_id": f"eq.{COMPA}"}))
        self.assertEqual(hechos[0][2]["and"], f"(org_id.eq.{GRUPO},and(precio.gte.1))")
        self.assertNotIn("and", hechos[1][2])

    def test_llaves_y_listas_admiten_filas_sin_empresa(self):
        hechos = self._corre(lambda: database.get_rows("user_integrations", {"user_id": f"eq.{RODRIGO}"}))
        self.assertEqual(hechos[0][2]["and"], f"(or(org_id.is.null,org_id.eq.{GRUPO}))")

    def test_conservar_o_sin_elegir_no_filtra(self):
        for eleccion in ("conservar", None):
            alcance.olvidar()
            self.pedidos.clear()
            self.eleccion = eleccion
            hechos = self._corre(lambda: database.get_rows("contactos", {"id": "eq.x"}), usuario=RODRIGO)
            self.assertNotIn("and", hechos[0][2])

    def test_la_eleccion_aplica_al_instante(self):
        self.eleccion = None

        async def elegir():
            self.eleccion = "equipo"
        lee = lambda: database.get_rows("contactos", {"id": "eq.x"})  # noqa: E731
        hechos = self._corre(lee, elegir, lee, usuario=RODRIGO)
        self.assertNotIn("and", hechos[0][2])
        self.assertIn(GRUPO, hechos[1][2]["and"])

    def test_los_demas_no_cambian_ni_consultan_de_mas(self):
        lee = lambda: database.get_rows("contactos", {"id": "eq.x"})  # noqa: E731
        hechos = self._corre(lee, lee, lee, usuario=COMPA)
        self.assertTrue(all(p[2] == {"id": "eq.x", "limit": "1000"} for p in hechos))
        self.assertEqual(sum(t == "elecciones_datos_empresa" for _, t, _ in self.pedidos), 1)

    def test_sin_la_tabla_todo_sigue_igual(self):
        self.estado_tabla = 404
        hechos = self._corre(lambda: database.get_rows("contactos", {"id": "eq.x"}), usuario=RODRIGO)
        self.assertNotIn("and", hechos[0][2])

    def test_si_no_se_puede_confirmar_no_muestra_nada(self):
        self.estado_tabla = 500
        with self.assertRaises(httpx.HTTPStatusError):
            self._corre(lambda: database.get_rows("contactos", {"id": "eq.x"}), usuario=RODRIGO)
        self.assertEqual([t for _, t, _ in self.pedidos], ["elecciones_datos_empresa"])

    def test_dado_de_baja_no_ve_nada(self):
        self.org = None
        hechos = self._corre(lambda: database.get_rows("contactos", {"id": "eq.x"}), usuario=RODRIGO)
        self.assertEqual(hechos[0][2]["and"], "(org_id.eq.00000000-0000-0000-0000-000000000000)")

    def test_bolsa_publica_y_baja_de_cuenta_no_se_filtran(self):
        async def baja():
            with alcance.alcance_completo():
                await database.get_rows("propiedades", {"user_id": f"eq.{RODRIGO}"})
        hechos = self._corre(lambda: database.get_rows("propiedades", {"en_bolsa": "eq.true"}), baja, usuario=RODRIGO)
        self.assertTrue(all("and" not in p for _, _, p in hechos))


if __name__ == "__main__":
    unittest.main()
