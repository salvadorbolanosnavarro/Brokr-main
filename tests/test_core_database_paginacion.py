"""get_rows pagina hasta traer todo (Supabase corta cada respuesta en 1000)."""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

import httpx

from core import database as D

MAX_ROWS = 1000


def servidor(filas, *, sin_id=False, peticiones=None):
    """PostgREST de juguete: respeta order/limit/offset y corta en MAX_ROWS."""
    def handler(request: httpx.Request) -> httpx.Response:
        q = dict(request.url.params)
        if peticiones is not None:
            peticiones.append(q)
        if request.headers.get("Prefer") == "count=exact":
            return httpx.Response(206, headers={"Content-Range": f"0-0/{len(filas)}"}, json=filas[:1])
        datos = list(filas)
        if q.get("order") == "id.asc":
            if sin_id:
                return httpx.Response(400, json={"code": "42703", "message": "column t.id does not exist"})
            datos.sort(key=lambda f: f["id"])
        off = int(q.get("offset", 0))
        lim = min(int(q.get("limit", MAX_ROWS)), MAX_ROWS)
        return httpx.Response(200, json=datos[off:off + lim])
    return handler


class Paginacion(unittest.TestCase):
    def correr(self, filas, params, **kw):
        peticiones: list = []
        transporte = httpx.MockTransport(servidor(filas, peticiones=peticiones, **kw))
        original = httpx.AsyncClient

        def cliente(*a, **k):
            k["transport"] = transporte
            return original(*a, **k)

        with mock.patch.object(D.httpx, "AsyncClient", cliente), \
             mock.patch.object(D, "service_headers", lambda **k: {"Prefer": k.get("prefer")} if k.get("prefer") else {}), \
             mock.patch.object(D, "rest_url", lambda t: f"https://sb.test/rest/v1/{t}"):
            return asyncio.run(D.get_rows("t", params)), peticiones

    def test_trae_todo_sin_limit(self):
        filas = [{"id": i} for i in range(2500)]
        out, pet = self.correr(list(reversed(filas)), {"select": "id"})
        self.assertEqual(len(out), 2500)
        self.assertEqual(sorted(f["id"] for f in out), list(range(2500)))   # sin repetidos ni huecos
        self.assertTrue(all(p.get("order") == "id.asc" for p in pet[1:]))  # orden estable al paginar

    def test_limit_mayor_a_mil_ya_no_se_corta(self):
        out, _ = self.correr([{"id": i} for i in range(20000)], {"select": "id", "limit": "5000"})
        self.assertEqual(len(out), 5000)

    def test_resultado_chico_es_una_sola_peticion(self):
        out, pet = self.correr([{"id": i} for i in range(10)], {"select": "id", "limit": "1"})
        self.assertEqual((len(out), len(pet)), (1, 1))
        out, pet = self.correr([{"id": i} for i in range(999)], {"select": "id"})
        self.assertEqual((len(out), len(pet)), (999, 1))

    def test_exactamente_mil_pide_una_pagina_mas_y_para(self):
        out, pet = self.correr([{"id": i} for i in range(1000)], {"select": "id"})
        self.assertEqual(len(out), 1000)
        self.assertLessEqual(len(pet), 3)

    def test_respeta_order_y_offset_del_llamador(self):
        filas = [{"id": i} for i in range(3000)]
        out, pet = self.correr(filas, {"select": "id", "order": "created_at.desc", "offset": "500"})
        self.assertEqual(len(out), 2500)
        self.assertEqual(out[0]["id"], 500)
        self.assertTrue(all(p.get("order") == "created_at.desc" for p in pet))

    def test_tabla_sin_id_pagina_sin_orden(self):
        out, _ = self.correr([{"id": i} for i in range(1500)], {"select": "id"}, sin_id=True)
        self.assertEqual(len(out), 1500)

    def test_count_rows_lee_content_range(self):
        transporte = httpx.MockTransport(servidor([{"id": i} for i in range(4321)]))
        original = httpx.AsyncClient
        with mock.patch.object(D.httpx, "AsyncClient", lambda *a, **k: original(*a, **{**k, "transport": transporte})), \
             mock.patch.object(D, "service_headers", lambda **k: {"Prefer": k.get("prefer")}), \
             mock.patch.object(D, "rest_url", lambda t: f"https://sb.test/rest/v1/{t}"):
            self.assertEqual(asyncio.run(D.count_rows("t", {"org_id": "eq.x", "limit": "5"})), 4321)


class SinLimitesFijosEnEasyBroker(unittest.TestCase):
    def test_no_quedan_limits_fijos(self):
        import re
        from pathlib import Path
        raiz = Path(__file__).resolve().parents[1]
        for f in [*raiz.glob("routers/easybroker_*.py"), *raiz.glob("core/easybroker*.py")]:
            self.assertIsNone(re.search(r'"limit": "\d{4,}"', f.read_text()), f.name)


if __name__ == "__main__":
    unittest.main()
