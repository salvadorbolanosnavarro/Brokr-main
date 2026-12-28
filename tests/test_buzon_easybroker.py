"""Revisión de EasyBroker: registra sólo lo que no llegó al Buzón."""
from __future__ import annotations

import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import routers.buzon_easybroker as R

AHORA = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc)
DESDE = AHORA - timedelta(hours=48)


def sol(**k):
    return {"id": 1, "contact_id": 9, "name": "Ana", "phone": "+524431112233", "email": None, "message": "Hola",
            "property_id": "EB-AA1111", "source": "Pincali", "happened_at": "2026-12-26T09:00:00-06:00", **k}


def lead(**k):
    return {"canal": "meta", "telefono": "4431112233", "email": None, "referencia": "x",
            "datos": {"propiedad": "EB-AA1111"}, "ultimo_mensaje_en": "2026-12-26T15:01:00+00:00", **k}


class FaltantesTests(unittest.TestCase):
    def f(self, s, l):
        return R.faltantes(s, l, DESDE, AHORA - R.GRACIA)

    def test_falta_si_no_hay_nada(self):
        self.assertEqual(len(self.f([sol()], [])), 1)

    def test_ya_registrado_por_otro_flujo(self):
        self.assertEqual(self.f([sol()], [lead()]), [])
        self.assertEqual(self.f([sol()], [lead(datos=None)]), [])

    def test_contacto_viejo_que_vuelve_si_falta(self):
        self.assertEqual(len(self.f([sol()], [lead(ultimo_mensaje_en="2026-12-20T00:00:00+00:00")])), 1)

    def test_otro_inmueble_si_falta(self):
        self.assertEqual(len(self.f([sol()], [lead(datos={"propiedad": "EB-BB2222"})])), 1)

    def test_chat_de_cecil_no_tapa_un_portal(self):
        self.assertEqual(len(self.f([sol()], [lead(canal="whatsapp", datos={})])), 1)

    def test_misma_referencia_y_correo(self):
        self.assertEqual(self.f([sol()], [lead(telefono=None, referencia="eb-9-EB-AA1111")]), [])
        self.assertEqual(self.f([sol(phone=None, email="A@x.mx")], [lead(telefono=None, email="a@x.mx")]), [])

    def test_no_empalma_con_zapier_ni_trae_historial(self):
        self.assertEqual(self.f([sol(happened_at="2026-12-26T17:55:00Z"), sol(happened_at="2026-12-01T00:00:00Z")], []), [])

    def test_solicitud_doble_y_sin_datos(self):
        doble = sol(id=2, happened_at="2026-12-26T09:01:00-06:00")
        self.assertEqual(len(self.f([sol(), doble, sol(id=3, contact_id=8, phone="")], [])), 1)

    def test_canal(self):
        self.assertEqual([R.canal_de(x) for x in ("Propiedades.com", "Proppit by Lamudi", "google.com", "")],
                         ["portal", "portal", "easybroker", "easybroker"])


class RevisarOrgTests(unittest.TestCase):
    def correr(self, inicio=DESDE, llave="k", falla=False, registrar=True):
        registrados = []

        async def get_rows(t, params, timeout=None):
            return {"user_integrations": [{"api_key": llave}], "organizacion_miembros": [{"user_id": "u1"}],
                    "propiedades": [{"id": "p1"}], "buzon_leads": []}[t]

        async def solicitudes(k, desde):
            return [sol(), sol(id=2, contact_id=7, phone="4430000000")]

        async def alta(**k):
            if falla and not registrados:
                registrados.append(None)
                raise RuntimeError("x")
            registrados.append(k)
            return k

        with mock.patch.object(R, "get_rows", get_rows), mock.patch.object(R, "_solicitudes", solicitudes), \
                mock.patch.object(R.B, "registrar_lead", alta):
            return asyncio.run(R.revisar_org("o1", inicio, AHORA, registrar)), registrados

    def test_registra_con_inmueble_fuente_y_referencia(self):
        n, r = self.correr()
        self.assertEqual(n, 2)
        self.assertEqual((r[0]["canal"], r[0]["fuente"], r[0]["propiedad_id"], r[0]["referencia"]),
                         ("portal", "Pincali", "p1", "eb-9-EB-AA1111"))

    def test_solo_ver_no_registra(self):
        self.assertEqual(self.correr(registrar=False), (2, []))

    def test_uno_malo_no_detiene(self):
        self.assertEqual(self.correr(falla=True)[0], 1)

    def test_inicio_futuro_no_hace_nada(self):
        self.assertEqual(self.correr(inicio=AHORA)[0], 0)

    def test_sin_llave_avisa(self):
        with self.assertRaises(RuntimeError):
            self.correr(llave="")

    def test_whatsapp_directo_usa_la_clave_de_manychat(self):
        s = sol(source="WhatsApp directo", property_id=None,
                message="Mensaje: Hola | Chat: https://app.manychat.com/fb1/chat/77")
        self.assertEqual(R.referencia_de(s), "manychat-77")
        self.assertEqual(R.referencia_de(sol()), "eb-9-EB-AA1111")

    def test_arranca_una_sola_vez(self):
        from fastapi import FastAPI
        vueltas = []

        async def ciclo(orgs, inicio):
            vueltas.append(orgs)

        async def correr():
            app = FastAPI()
            app.include_router(R.router)
            async with app.router.lifespan_context(app):
                await asyncio.sleep(0)

        with mock.patch.object(R, "configuracion", lambda: (["o1"], DESDE)), mock.patch.object(R, "_ciclo", ciclo), \
                mock.patch.object(R, "_tarea", None), \
                mock.patch.object(R, "settings", mock.Mock(reminders_enabled=True)):
            asyncio.run(correr())
        self.assertEqual(vueltas, [["o1"]])

    def test_apagada_por_defecto(self):
        from core.config import Settings
        with mock.patch.dict("os.environ", {}, clear=True):
            vacia = Settings.from_env()
        with mock.patch.object(R, "settings", vacia):
            self.assertEqual(R.configuracion(), ([], None))
        self.assertFalse(vacia.eb_revision_registrar)


if __name__ == "__main__":
    unittest.main()
