"""Tareas sin hora, cierres sin inmueble, Buzón completo y chats de WhatsApp por calificar."""
import asyncio
import unittest
from unittest import mock

from core import buzon as nucleo
from core.eb_migracion_mapeo import mapear_tarea
from core.whatsapp_calificacion import POR_CALIFICAR, calificado, calificar_en_crm, cambios_por_calificar
from routers import buzon, cierres


class Calificacion(unittest.TestCase):
    def test_solo_califica_tibio_caliente_o_etapa_avanzada(self):
        for c, esperado in (({}, False), ({"temperatura": "Nuevo", "etapa": "Nuevo"}, False), ({"temperatura": "Frío"}, False),
                            ({"etapa": "Descartado"}, False), ({"temperatura": "Tibio"}, True), ({"temperatura": "Caliente"}, True),
                            ({"temperatura": "Frío", "etapa": "Cita"}, True)):
            self.assertEqual(calificado(c), esperado, c)

    def test_entra_una_sola_vez(self):
        fila = {"etiquetas": ["WhatsApp 2.0", POR_CALIFICAR]}
        self.assertEqual(cambios_por_calificar({"temperatura": "Tibio"}, fila), {"es_potencial": True, "etiquetas": ["WhatsApp 2.0"]})
        self.assertEqual(cambios_por_calificar({"temperatura": "Nuevo"}, fila), {})
        # Quien ya estaba en el CRM, o alguien lo sacó del pipeline, no vuelve solo.
        self.assertEqual(cambios_por_calificar({"temperatura": "Tibio"}, {"etiquetas": ["WhatsApp 2.0"]}), {})

    def test_cita_agendada_pasa_al_pipeline(self):
        filas = {"wa2_contactos": [{"temperatura": "Nuevo", "etapa": "Cita", "contacto_crm_id": "c1"}],
                 "contactos": [{"etiquetas": [POR_CALIFICAR]}]}
        parches = []

        async def leer(tabla, params):
            return filas[tabla]

        async def guardar(tabla, params, cambios):
            parches.append((tabla, params["id"], cambios))
        asyncio.run(calificar_en_crm("w1", sb_get=leer, sb_patch=guardar))
        self.assertEqual(parches, [("contactos", "eq.c1", {"es_potencial": True, "etiquetas": []})])

    def _contacto(self, canal):
        creados = []

        async def nada(*a, **k):
            return []

        async def crear(tabla, fila, **k):
            creados.append(fila)
            return [fila]

        async def rpc(*a, **k):
            return None

        async def pais(*a, **k):
            return "MX"
        with mock.patch.multiple(nucleo, get_rows=nada, post_rows=crear, call_service_rpc=rpc, pais_de_usuario=pais):
            asyncio.run(nucleo.registrar_lead(org_id="o1", user_id="u1", canal=canal, nombre="Ana", telefono="4431234567", referencia="r1"))
        return next(f for f in creados if "es_potencial" in f), [f for f in creados if "canal" in f]

    def test_chat_nuevo_fuera_del_pipeline_pero_en_buzon(self):
        contacto, leads = self._contacto("whatsapp")
        self.assertFalse(contacto["es_potencial"])
        self.assertIn(POR_CALIFICAR, contacto["etiquetas"])
        self.assertEqual(len(leads), 1)

    def test_los_demas_canales_siguen_igual(self):
        contacto, _ = self._contacto("sitio")
        self.assertTrue(contacto["es_potencial"])
        self.assertEqual(contacto["etiquetas"], [])


class TareaSinHora(unittest.TestCase):
    def test_importador(self):
        resolver = mock.Mock(**{"agente.return_value": "u1", "contacto.return_value": None, "propiedad.return_value": None})
        for due, esperado in (("2026-12-20", True), ("2026-12-20T17:30:00-06:00", False), (None, False)):
            self.assertIs(mapear_tarea({"id": 1, "title": "Llamar", "due": due}, resolver)["sin_hora"], esperado, due)


class PrimeraRespuesta(unittest.TestCase):
    def test_pocas_consultas_y_el_primer_mensaje_despues_del_lead(self):
        conv = ["%08d-0000-4000-8000-000000000000" % i for i in range(120)]
        leads = [{"id": str(i), "canal": "whatsapp", "referencia": c, "created_at": "2026-12-20T10:00:00+00:00"} for i, c in enumerate(conv)]
        leads.append({"id": "x", "canal": "whatsapp", "referencia": "no-es-uuid", "created_at": "2026-12-20T10:00:00+00:00"})
        consultas, guardados = [], []

        async def leer(tabla, params, timeout=None):
            consultas.append(params)
            return [{"conversacion_id": conv[0], "created_at": "2026-12-20T09:00:00Z"},
                    {"conversacion_id": conv[0], "created_at": "2026-12-20T10:05:00Z"}] if conv[0] in params["conversacion_id"] else []

        async def guardar(tabla, params, cambios):
            guardados.append(params["id"])
        with mock.patch.multiple(buzon, get_rows=leer, patch_rows=guardar):
            asyncio.run(buzon._completar_primera_respuesta(leads))
        self.assertEqual(len(consultas), 2)
        self.assertEqual(leads[0]["primera_respuesta_en"], "2026-12-20T10:05:00Z")
        self.assertEqual(guardados, ["eq.0"])


class CierreSinInmueble(unittest.TestCase):
    def test_el_reporte_no_se_cae(self):
        fila = {"id": "k1", "propiedad_id": None, "etapa": "cerrada", "fecha_cierre": "2026-12-01", "comision_total": 1000,
                "notas": "Casa Altozano\notro renglón", "asesor_nombre": "Ana"}

        async def leer(tabla, params, **k):
            return [dict(fila)] if tabla == "cierres" and str(params.get("offset", "0")) == "0" else []
        with mock.patch.object(cierres, "get_rows", leer):
            filas = asyncio.run(cierres._filas_reporte({"org": {"id": "o1"}, "org_id": "o1", "user_id": "u1", "es_admin": True}, "", "", ""))
        self.assertEqual(len(filas), 1)
        self.assertIsNone(filas[0]["propiedad_id"])
        self.assertEqual(filas[0]["inmueble"], "Casa Altozano")
        self.assertEqual(filas[0]["comision_total"], 1000)


if __name__ == "__main__":
    unittest.main()
