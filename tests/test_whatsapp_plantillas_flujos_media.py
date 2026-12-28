"""Templates and flows with photo/video/document and real WhatsApp buttons."""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException

from routers import whatsapp_flow_engine as motor
from routers.whatsapp_automation_policy import _limpiar_automatizacion_core
from routers.whatsapp_automation_schema import _AUTO_TIPOS, _FLUJO_CAMPOS
from routers.whatsapp_inbox_adjuntos import EnvioRechazado, menu_interactivo
from routers.whatsapp_plantillas_media import (
    botones_para_meta, componentes_creacion, encabezado_para_envio, resumen_plantilla, ruta_es_de,
)


class BotonesDePlantilla(unittest.TestCase):
    def test_tipos_y_orden(self):
        b = botones_para_meta([
            {"tipo": "liga", "texto": "Ver ficha", "url": "https://broquer.app/p/1"},
            {"tipo": "respuesta", "texto": "Me interesa"},
            {"tipo": "llamar", "texto": "Llamar", "telefono": "443 123 4567"},
            {"tipo": "respuesta", "texto": "No, gracias"},
        ])
        self.assertEqual([x["type"] for x in b], ["QUICK_REPLY", "QUICK_REPLY", "URL", "PHONE_NUMBER"])
        self.assertEqual(b[3]["phone_number"], "+524431234567")

    def test_reglas_de_meta(self):
        for botones in ([{"tipo": "liga", "texto": "x", "url": "http://inseguro"}],
                        [{"tipo": "liga", "texto": str(i), "url": "https://a.mx"} for i in range(3)],
                        [{"tipo": "llamar", "texto": "a", "telefono": "4431234567"}] * 2,
                        [{"tipo": "respuesta", "texto": "x" * 26}]):
            with self.assertRaises(EnvioRechazado):
                botones_para_meta(botones)

    def test_componentes_con_foto(self):
        c = componentes_creacion("Hola {{1}}", ["Ana"], "Broquer", "imagen", None, "HANDLE",
                                 [{"tipo": "respuesta", "texto": "Sí"}])
        self.assertEqual(c[0], {"type": "HEADER", "format": "IMAGE", "example": {"header_handle": ["HANDLE"]}})
        self.assertEqual([x["type"] for x in c], ["HEADER", "BODY", "FOOTER", "BUTTONS"])

    def test_foto_sin_archivo_no_se_puede(self):
        with self.assertRaises(EnvioRechazado):
            componentes_creacion("Hola", [], None, "imagen", None, None, [])

    def test_resumen_para_la_pantalla(self):
        r = resumen_plantilla([{"type": "HEADER", "format": "VIDEO"}, {"type": "BODY", "text": "x"},
                               {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": "Sí"}]}])
        self.assertEqual(r, {"encabezado": "video", "botones": ["Sí"]})


class _Httpx:
    """Fake httpx that answers Meta's template lookup."""

    def __init__(self, plantillas):
        self.plantillas = plantillas

    def AsyncClient(self, timeout=None):
        datos = self.plantillas

        class _C:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, params=None):
                return SimpleNamespace(status_code=200, json=lambda: {"data": datos})
        return _C()


class EncabezadoAlEnviar(unittest.TestCase):
    NUMERO = {"id": "num1", "waba_id": "W", "access_token": "t"}

    def _correr(self, plantillas, filas):
        from routers import whatsapp_plantillas_media as m
        m._CACHE_META.clear()

        async def sb_get(tabla, params):
            return filas

        async def firmar(ruta):
            return f"https://firmada/{ruta}"
        return asyncio.run(encabezado_para_envio(self.NUMERO, "promo", "es_MX", sb_get=sb_get,
                                                 httpx=_Httpx(plantillas), GRAPH_API="G", firmar=firmar))

    def test_usa_el_archivo_guardado_por_broquer(self):
        plantilla = [{"name": "promo", "language": "es_MX",
                      "components": [{"type": "HEADER", "format": "IMAGE"}]}]
        cab = self._correr(plantilla, [{"tipo": "imagen", "ruta": "u1/biblioteca/a.jpg", "idioma": "es_MX"}])
        self.assertEqual(cab, {"type": "header", "parameters": [
            {"type": "image", "image": {"link": "https://firmada/u1/biblioteca/a.jpg"}}]})

    def test_plantilla_hecha_en_meta_usa_su_ejemplo(self):
        plantilla = [{"name": "promo", "language": "es_MX", "components": [
            {"type": "HEADER", "format": "VIDEO", "example": {"header_handle": ["https://meta/v.mp4"]}}]}]
        cab = self._correr(plantilla, [])
        self.assertEqual(cab["parameters"][0], {"type": "video", "video": {"link": "https://meta/v.mp4"}})

    def test_plantilla_de_solo_texto_no_lleva_encabezado(self):
        plantilla = [{"name": "promo", "language": "es_MX", "components": [{"type": "BODY", "text": "x"}]}]
        self.assertIsNone(self._correr(plantilla, []))


class MenuDeFlujo(unittest.TestCase):
    def test_tres_opciones_cortas_son_botones(self):
        m = menu_interactivo("¿Qué buscas?", ["Comprar", "Rentar", "Vender"])
        self.assertEqual(m["type"], "button")
        self.assertEqual([b["reply"]["title"] for b in m["action"]["buttons"]], ["Comprar", "Rentar", "Vender"])

    def test_muchas_o_largas_son_lista(self):
        m = menu_interactivo("¿Qué buscas?", ["Comprar casa", "Rentar departamento amueblado", "Vender"])
        self.assertEqual(m["type"], "list")
        self.assertEqual(m["action"]["sections"][0]["rows"][1]["title"], "Rentar departamento")


class PasoArchivo(unittest.TestCase):
    def _limpiar(self, acciones):
        req = SimpleNamespace(nombre="Bienvenida", disparador="nuevo", palabras=[], numero_id=None,
                              acciones=acciones, activa=True)
        return _limpiar_automatizacion_core(req, _AUTO_TIPOS=_AUTO_TIPOS, _FLUJO_CAMPOS=_FLUJO_CAMPOS,
                                            HTTPException=HTTPException)["acciones"]

    def test_se_guarda_con_su_archivo(self):
        a = self._limpiar([{"tipo": "archivo", "valor": "Te comparto la ficha", "ruta": "u1/biblioteca/f.pdf",
                            "nombre": "Ficha.pdf"}])
        self.assertEqual(a, [{"tipo": "archivo", "valor": "Te comparto la ficha",
                              "ruta": "u1/biblioteca/f.pdf", "nombre": "Ficha.pdf"}])

    def test_sin_archivo_o_con_ruta_rara_se_descarta(self):
        with self.assertRaises(HTTPException):
            self._limpiar([{"tipo": "archivo", "ruta": ""}, {"tipo": "archivo", "ruta": "../otro/x.pdf"}])

    def test_solo_archivos_propios(self):
        self.assertTrue(ruta_es_de("u1/biblioteca/f.pdf", ["u1"]))
        self.assertFalse(ruta_es_de("u2/biblioteca/f.pdf", ["u1"]))
        self.assertFalse(ruta_es_de("u1/conv/f.pdf", ["u1"]))


class MotorDeFlujos(unittest.TestCase):
    def _ejecutar(self, acciones, enviar):
        guardados, textos = [], []

        async def nada(*a, **k):
            return None

        async def guardar(*a):
            guardados.append(a)

        async def send_text(numero, wa_id, texto):
            textos.append(texto)
            return "wamid.txt"

        async def firmar(ruta):
            return "https://firmada/" + ruta

        auto = {"id": "a1", "user_id": "u1", "nombre": "Bienvenida", "acciones": acciones}
        item = {"wa_id": "5214431234567", "contacto_id": "c1", "conversacion_id": "conv1", "wa_message_id": "w"}
        with mock.patch.object(motor, "mandar_a_meta", enviar), \
                mock.patch("routers.whatsapp_template_api._firmar", firmar):
            asyncio.run(motor._flujo_ejecutar_core(
                auto, item, {"id": "n1"}, "u1", WA_MAX_TEXTO=4000, _wa_marcar_leido=nada,
                _wa_send_text=send_text, _guardar_mensaje=guardar, _FLUJO_MAX_PASOS_POR_TURNO=10,
                sb_get=nada, sb_patch=nada, _now=lambda: "now", log=mock.Mock(), enviar_push=nada,
                _flujo_estado_borrar=nada, _flujo_nota_final=nada, _flujo_estado_guardar=nada,
                _flujo_menu_texto=lambda p: "MENU-TEXTO"))
        return guardados, textos

    def test_archivo_y_menu_con_botones(self):
        llamadas = []

        async def enviar(numero, wa_id, **kw):
            llamadas.append(kw)
            return "wamid.ok", None
        guardados, textos = self._ejecutar([
            {"tipo": "archivo", "valor": "La casa", "ruta": "u1/biblioteca/casa.jpg", "nombre": "casa.jpg"},
            {"tipo": "opciones", "valor": "¿Te interesa?", "opciones": [{"texto": "Sí"}, {"texto": "No"}]},
        ], enviar)
        self.assertEqual(llamadas[0]["link"], "https://firmada/u1/biblioteca/casa.jpg")
        self.assertEqual(llamadas[0]["link_tipo"], "image")
        self.assertEqual(llamadas[1]["interactivo"]["type"], "button")
        self.assertEqual(guardados[0][6], "[foto] La casa")
        self.assertEqual(textos, [])

    def test_si_los_botones_fallan_el_menu_sale_como_texto(self):
        async def enviar(numero, wa_id, **kw):
            return None, {"code": 131009, "message": "x"}
        _, textos = self._ejecutar([{"tipo": "opciones", "valor": "¿?", "opciones": [{"texto": "A"}, {"texto": "B"}]}],
                                   enviar)
        self.assertEqual(textos, ["MENU-TEXTO"])

    def test_archivo_ajeno_no_se_manda(self):
        llamadas = []

        async def enviar(numero, wa_id, **kw):
            llamadas.append(kw)
            return "w", None
        self._ejecutar([{"tipo": "archivo", "ruta": "otro/biblioteca/x.jpg"}], enviar)
        self.assertEqual(llamadas, [])


if __name__ == "__main__":
    unittest.main()
