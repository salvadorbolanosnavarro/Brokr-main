"""Convenio AMPI Morelia: Cecil Max sin Stripe, solo con el código correcto."""
import asyncio
import dataclasses
import unittest
from unittest import mock

from fastapi import HTTPException

import routers.convenios as conv


class _Req:
    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


def run(coro):
    return asyncio.run(coro)


class ConvenioActivarTests(unittest.TestCase):
    def setUp(self):
        conv._FALLOS.clear()
        self.env = mock.patch.object(conv, "settings", dataclasses.replace(conv.settings, convenio_ampi_morelia_codigo="MORELIA2026"))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.posted = []

        async def fake_post(table, row, **kw):
            self.posted.append((table, row))
            return []

        patches = {
            "require_user_id": mock.AsyncMock(return_value="u1"),
            "get_rows": mock.AsyncMock(return_value=[{"id": "u1", "activo": True}]),
            "get_org_id_for_user": mock.AsyncMock(return_value="org1"),
            "find_latest_subscription": mock.AsyncMock(return_value=None),
            "post_rows": fake_post,
        }
        for name, value in patches.items():
            p = mock.patch.object(conv, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_codigo_correcto_deja_cecil_max_activo_sin_stripe(self):
        out = run(conv.convenio_activar("ampi-morelia", _Req({"codigo": " morelia2026 "})))
        self.assertTrue(out["ok"])
        table, row = self.posted[0]
        self.assertEqual(table, "suscripciones")
        self.assertEqual(row["plan_id"], "max")
        self.assertEqual(row["status"], "active")
        self.assertEqual(row["plan_nombre"], "Cecil Max · AMPI Morelia")
        self.assertEqual(row["org_id"], "org1")
        self.assertNotIn("stripe_subscription_id", row)

    def test_codigo_incorrecto_no_activa_y_frena_tras_varios_intentos(self):
        for _ in range(conv._MAX_FALLOS_POR_HORA):
            with self.assertRaises(HTTPException) as e:
                run(conv.convenio_activar("ampi-morelia", _Req({"codigo": "otro"})))
            self.assertEqual(e.exception.status_code, 403)
        with self.assertRaises(HTTPException) as e:
            run(conv.convenio_activar("ampi-morelia", _Req({"codigo": "MORELIA2026"})))
        self.assertEqual(e.exception.status_code, 429)
        self.assertEqual(self.posted, [])

    def test_sin_variable_el_convenio_esta_cerrado(self):
        with mock.patch.object(conv, "settings", dataclasses.replace(conv.settings, convenio_ampi_morelia_codigo="")):
            with self.assertRaises(HTTPException) as e:
                run(conv.convenio_activar("ampi-morelia", _Req({"codigo": ""})))
        self.assertEqual(e.exception.status_code, 503)

    def test_convenio_desconocido(self):
        with self.assertRaises(HTTPException) as e:
            run(conv.convenio_activar("otro", _Req({"codigo": "MORELIA2026"})))
        self.assertEqual(e.exception.status_code, 404)

    def test_no_toca_una_suscripcion_pagada_con_tarjeta(self):
        conv.find_latest_subscription.return_value = {
            "status": "active", "plan_nombre": "Broquer Max", "stripe_subscription_id": "sub_1"}
        out = run(conv.convenio_activar("ampi-morelia", _Req({"codigo": "MORELIA2026"})))
        self.assertTrue(out["pago_propio"])
        self.assertEqual(self.posted, [])

    def test_repetir_el_canje_no_duplica(self):
        conv.find_latest_subscription.return_value = {
            "status": "active", "plan_nombre": "Cecil Max · AMPI Morelia"}
        out = run(conv.convenio_activar("ampi-morelia", _Req({"codigo": "MORELIA2026"})))
        self.assertTrue(out["ya_activo"])
        self.assertEqual(self.posted, [])

    def test_cuenta_desactivada(self):
        conv.get_rows.return_value = [{"id": "u1", "activo": False}]
        with self.assertRaises(HTTPException) as e:
            run(conv.convenio_activar("ampi-morelia", _Req({"codigo": "MORELIA2026"})))
        self.assertEqual(e.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
