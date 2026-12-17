"""Cecilia arma contratos dictados por WhatsApp (modo asesor) — 2026-12-16.

El asesor le dicta (texto o nota de voz, p. ej. manejando) un arrendamiento o
una promesa; ella guarda lo dicho en un borrador que no se pierde entre
mensajes, pregunta lo que falta y, completo, le manda el PDF por WhatsApp.
Si le habló con nota de voz, también le contesta con nota de voz.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import types
import unittest
from datetime import date, datetime
from unittest import mock

from routers import whatsapp_advisor_contrato as wc
from routers import whatsapp_voz_respuesta as voz
from routers.whatsapp_advisor_brain import _broq_asesor_core

HOY = date(2026, 12, 16)

ARRENDAMIENTO_COMPLETO = {
    "nombre_arrendador": "María López Pérez", "sexo_arrendador": "F", "arrendador_mismo_domicilio": True,
    "nombre_arrendatario": "Juan Ramírez Soto", "renta_mensual": "15 mil",
    "calle_inmueble": "Av. Hidalgo", "num_ext_inmueble": "1234", "colonia_inmueble": "Centro",
    "cp_inmueble": "44100", "municipio_inmueble": "Guadalajara", "estado_inmueble": "Jalisco",
    "destino_uso": "casa habitación", "nombre_obligado_solidario": "Pedro Gómez Ruiz",
    "calle_os": "Juárez 45", "municipio_os": "Zapopan", "estado_os": "Jalisco",
    "fecha_inicio": "2027-01-01", "plazo_meses": 12, "deposito_garantia": 15000, "dia_pago": "5",
    "forma_pago": "transferencia bancaria",
}


class Puras(unittest.TestCase):
    def test_montos_dictados(self):
        self.assertEqual(wc.monto("15 mil"), 15000)
        self.assertEqual(wc.monto("$15,000.50"), 15000.5)
        self.assertEqual(wc.monto("2.5 millones"), 2_500_000)
        self.assertEqual(wc.monto(250000), 250000)
        self.assertIsNone(wc.monto("no sé"))
        self.assertIsNone(wc.monto(0))

    def test_plazo_por_meses_termina_un_dia_antes(self):
        d = wc.datos_para_generador("arrendamiento", ARRENDAMIENTO_COMPLETO, HOY)
        self.assertEqual(d["fecha_fin"], "2027-12-31")
        self.assertEqual(d["plazo_contrato"], "UN AÑO")
        self.assertEqual(wc.plazo_escrito("2027-01-15", "2027-07-14"), "SEIS MESES")

    def test_faltantes_en_orden_y_domicilio_del_dueno(self):
        falta = wc.faltantes("arrendamiento", {"nombre_arrendador": "X"})
        self.assertEqual(falta[0], "calle del inmueble")
        self.assertIn("calle del domicilio del arrendador (o dime si vive en el mismo inmueble)", falta)
        falta = wc.faltantes("arrendamiento", {"nombre_arrendador": "X", "arrendador_mismo_domicilio": True})
        self.assertFalse(any("domicilio del arrendador" in f for f in falta))
        self.assertEqual(wc.faltantes("arrendamiento", ARRENDAMIENTO_COMPLETO), [])

    def test_problemas(self):
        malos = wc.problemas("promesa", {"precio_total": 100, "monto_arras": 100})
        self.assertTrue(malos)
        malos = wc.problemas("arrendamiento", {"fecha_inicio": "2027-02-01", "fecha_fin": "2027-01-01"})
        self.assertTrue(malos)

    def test_datos_para_generador_llaves_del_formulario(self):
        d = wc.datos_para_generador("arrendamiento", ARRENDAMIENTO_COMPLETO, HOY)
        self.assertEqual(d["renta_mensual"], 15000)
        self.assertEqual(d["calle_arrendador"], "Av. Hidalgo")  # mismo domicilio que el inmueble
        self.assertEqual(d["municipio_estado_inmueble"], "Guadalajara, Jalisco")
        self.assertEqual(d["fecha_contrato"], "2027-01-01")
        self.assertEqual(d["sexo_arrendador"], "F")
        self.assertEqual(d["sexo_arrendatario"], "M")
        p = wc.datos_para_generador("promesa", {"precio_total": "2.5 millones", "monto_arras": 250000}, HOY)
        self.assertEqual(p["monto_saldo"], 2_250_000)
        self.assertEqual(p["pena_convencional"], 250000)
        self.assertEqual(p["fecha_contrato"], "2026-12-16")
        self.assertEqual(p["forma_pago_saldo"], "efectivo")

    def test_nombre_archivo_sin_acentos(self):
        self.assertEqual(wc.nombre_archivo("arrendamiento", {"nombre_arrendatario": "Juan Ramírez"}),
                         "Contrato_Arrendamiento_Juan_Ramirez.pdf")

    def test_texto_para_hablar(self):
        t = voz.texto_para_hablar("Listo.\n• Falta *calle*\nVe https://x.com id=abc-123")
        self.assertNotIn("http", t)
        self.assertNotIn("id=", t)
        self.assertNotIn("•", t)
        self.assertNotIn("*", t)
        self.assertTrue(voz.es_nota_de_voz("[nota de voz] hazme un contrato"))
        self.assertFalse(voz.es_nota_de_voz("hazme un contrato"))


class _Base:
    def __init__(self):
        self.conv = {"asesor_ctx": {}}
        self.enviados = []
        self.guardados = []

    async def sb_get(self, tabla, params):
        return [self.conv]

    async def sb_patch(self, tabla, filtro, cuerpo):
        self.conv.update(cuerpo)
        return True

    async def enviar_pdf(self, numero, wa_id, pdf, archivo, pie):
        self.enviados.append((wa_id, pdf, archivo, pie))
        return "wamid.PDF", None

    async def guardar_mensaje(self, *a):
        self.guardados.append(a)

    async def guardar_archivo(self, *a):
        return "url", "ruta"


def _correr(base, name, args, **extra):
    kw = dict(user_id="u1", conversacion_id="c1", numero={"id": "n"}, wa_id="5213300000000",
              contacto_id="k1", hoy=HOY, sb_get=base.sb_get, sb_patch=base.sb_patch,
              enviar_pdf=base.enviar_pdf, guardar_mensaje=base.guardar_mensaje,
              guardar_archivo=base.guardar_archivo)
    kw.update(extra)
    return asyncio.run(wc.ejecutar_tool_contrato(name, args, **kw))


class Herramientas(unittest.TestCase):
    def test_dictado_en_partes_y_entrega(self):
        b = _Base()
        mitad = {k: v for k, v in list(ARRENDAMIENTO_COMPLETO.items())[:6]}
        resto = {k: v for k, v in list(ARRENDAMIENTO_COMPLETO.items())[6:]}
        r = _correr(b, "contrato_guardar_datos", {"tipo": "arrendamiento", "datos": mitad})
        self.assertIn("Faltan", r)
        r = _correr(b, "contrato_generar", {})
        self.assertIn("Todavía no se puede generar", r)
        self.assertEqual(b.enviados, [])
        # Lo de la primera nota de voz sigue en el borrador.
        r = _correr(b, "contrato_guardar_datos", {"tipo": "arrendamiento", "datos": resto})
        self.assertIn("Ya están TODOS", r)
        with mock.patch.object(wc, "generar_pdf", new=_futuro(b"%PDF-1.7 fake")):
            r = _correr(b, "contrato_generar", {})
        self.assertIn("ya le llegó", r)
        wa_id, pdf, archivo, pie = b.enviados[0]
        self.assertEqual(wa_id, "5213300000000")
        self.assertEqual(archivo, "Contrato_Arrendamiento_Juan_Ramirez_Soto.pdf")
        self.assertIn("listo para imprimir", pie)
        self.assertTrue(b.conv["asesor_ctx"]["contrato"]["generado"])
        self.assertIn("[documento]", b.guardados[0][6])

    def test_no_mezcla_contratos_sin_permiso(self):
        b = _Base()
        _correr(b, "contrato_guardar_datos", {"tipo": "promesa", "datos": {"nombre_vendedor": "Ana"}})
        r = _correr(b, "contrato_guardar_datos", {"tipo": "arrendamiento", "datos": {"nombre_arrendador": "X"}})
        self.assertIn("a medias", r)
        self.assertEqual(b.conv["asesor_ctx"]["contrato"]["tipo"], "promesa")
        _correr(b, "contrato_guardar_datos", {"tipo": "arrendamiento", "nuevo": True,
                                              "datos": {"nombre_arrendador": "X"}})
        self.assertEqual(b.conv["asesor_ctx"]["contrato"]["datos"], {"nombre_arrendador": "X"})

    def test_sin_plan_no_genera(self):
        b = _Base()
        _correr(b, "contrato_guardar_datos", {"tipo": "arrendamiento", "datos": ARRENDAMIENTO_COMPLETO})

        async def sin_acceso(_u):
            return False
        r = _correr(b, "contrato_generar", {}, tiene_acceso=sin_acceso)
        self.assertIn("plan de pago", r)
        self.assertEqual(b.enviados, [])

    def test_error_al_mandar_no_dice_que_llego(self):
        b = _Base()
        _correr(b, "contrato_guardar_datos", {"tipo": "arrendamiento", "datos": ARRENDAMIENTO_COMPLETO})

        async def falla(*a):
            return None, {"code": 131047, "message": "ventana cerrada"}
        with mock.patch.object(wc, "generar_pdf", new=_futuro(b"%PDF")):
            r = _correr(b, "contrato_generar", {}, enviar_pdf=falla)
        self.assertIn("no se pudo mandar", r)

    def test_cancelar(self):
        b = _Base()
        _correr(b, "contrato_guardar_datos", {"tipo": "promesa", "datos": {"nombre_vendedor": "Ana"}})
        _correr(b, "contrato_cancelar", {})
        self.assertNotIn("contrato", b.conv["asesor_ctx"])


def _futuro(valor):
    async def _f(*a, **k):
        return valor
    return _f


class _RespTTS:
    def __init__(self, status, data=None):
        self.status_code = status
        self._data = data or {}
        self.text = "x"

    def json(self):
        return self._data


def _httpx_falso(respuestas, urls):
    class _Cliente:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            urls.append(url)
            return respuestas.pop(0)

    class _H:
        AsyncClient = _Cliente
    return _H


class Voz(unittest.TestCase):
    def test_sin_llave_no_hay_voz(self):
        with mock.patch.object(voz, "settings", types.SimpleNamespace(gemini_api_key="")):
            self.assertIsNone(asyncio.run(voz.sintetizar("hola")))

    def test_si_un_modelo_no_existe_prueba_el_siguiente(self):
        import base64
        pcm = b"\x01\x00" * 100
        ok = _RespTTS(200, {"candidates": [{"content": {"parts": [
            {"inlineData": {"mimeType": "audio/L16;rate=24000", "data": base64.b64encode(pcm).decode()}}]}}]})
        urls = []
        with mock.patch.object(voz, "settings", types.SimpleNamespace(gemini_api_key="k")), \
                mock.patch.object(voz, "httpx", _httpx_falso([_RespTTS(404), ok], urls)):
            self.assertEqual(asyncio.run(voz.sintetizar("hola")), pcm)
        self.assertIn(voz.TTS_MODELOS[0], urls[0])
        self.assertIn(voz.TTS_MODELOS[1], urls[1])

    @unittest.skipUnless(shutil.which("ffmpeg"), "sin ffmpeg")
    def test_pcm_a_ogg(self):
        pcm = b"\x00\x00" * 24000  # un segundo de silencio
        ogg = asyncio.run(voz.pcm_a_ogg(pcm))
        self.assertTrue(ogg and ogg[:4] == b"OggS")

    @unittest.skipUnless(shutil.which("ffmpeg"), "sin ffmpeg")
    def test_responder_con_voz_manda_ogg(self):
        enviados = []

        async def sintetizar(_t):
            return b"\x00\x00" * 12000

        async def enviar(numero, wa_id, ogg):
            enviados.append((wa_id, ogg[:4]))
            return "wamid.V"
        with mock.patch.object(voz, "sintetizar", sintetizar):
            wamid, ogg = asyncio.run(voz.responder_con_voz({}, "521", "Me falta la calle.", enviar_audio=enviar))
        self.assertEqual(wamid, "wamid.V")
        self.assertEqual(enviados, [("521", b"OggS")])


class _Resp:
    def __init__(self, data):
        self.status_code = 200
        self._data = data
        self.text = ""

    def json(self):
        return self._data


class Cerebro(unittest.TestCase):
    """El modo asesor manda las herramientas de contrato al ejecutor de contratos
    y, si le hablaron con nota de voz, contesta también con nota de voz."""

    def test_nota_de_voz_genera_y_contesta_hablando(self):
        respuestas = [
            {"stop_reason": "tool_use", "content": [
                {"type": "tool_use", "id": "t1", "name": "contrato_guardar_datos",
                 "input": {"tipo": "arrendamiento", "datos": ARRENDAMIENTO_COMPLETO}}]},
            {"stop_reason": "tool_use", "content": [
                {"type": "tool_use", "id": "t2", "name": "contrato_generar", "input": {}}]},
            {"stop_reason": "end_turn", "content": [
                {"type": "text", "text": "Listo, ya te llegó el contrato de Juan para imprimir."}]},
        ]
        pedidos = []

        class _Cliente:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, headers=None, json=None):
                pedidos.append(json)
                return _Resp(respuestas[len(pedidos) - 1])

        class _Httpx:
            AsyncClient = _Cliente

        llamadas_contrato, voces, textos = [], [], []

        async def contrato_tool(name, args, **kw):
            llamadas_contrato.append(name)
            return "ok"

        async def asesor_tool(*a):
            raise AssertionError("no debía ir al ejecutor normal")

        async def responder_voz(numero, item, user_id, texto):
            voces.append(texto)

        async def send_text(numero, wa_id, texto):
            textos.append(texto)
            return "wamid.T"

        async def sb_get(tabla, params):
            if tabla == "wa2_conversaciones":
                return [{"asesor_ctx": {}}]
            return [{"direction": "in", "body": "[nota de voz] hazme el contrato de renta de Juan"}]

        async def entrenamiento(*a):
            return {}

        async def nada(*a, **k):
            return None

        item = {"conversacion_id": "c1", "contacto_id": "k1", "wa_id": "521",
                "texto": "[nota de voz] hazme el contrato de renta de Juan"}
        asyncio.run(_broq_asesor_core(
            item, {"id": "n"}, "u1", _entrenamiento_de=entrenamiento, sb_get=sb_get, HISTORY_LIMIT=20,
            _fmt_fecha_larga=lambda d: "miércoles 16 de diciembre de 2026",
            _hora_local=lambda z=None: datetime(2026, 12, 16, 10, 0), httpx=_Httpx,
            ANTHROPIC_BASE="x", ANTHROPIC_API_KEY="k", WA2_MODEL="m", ASESOR_TOOLS=[],
            log=logging.getLogger("t"), _asesor_ejecutar_tool=asesor_tool,
            _wa_send_text=send_text, _guardar_mensaje=nada,
            _contrato_tool=contrato_tool, CONTRATO_TOOLS=wc.CONTRATO_TOOLS,
            _responder_voz=responder_voz))
        self.assertEqual(llamadas_contrato, ["contrato_guardar_datos", "contrato_generar"])
        self.assertEqual(textos, ["Listo, ya te llegó el contrato de Juan para imprimir."])
        self.assertEqual(voces, textos)
        sistema = pedidos[0]["system"]
        self.assertIn("CONTRATOS", sistema)
        self.assertIn("NOTA DE VOZ", sistema)
        self.assertIn("2026-12-16", sistema)
        self.assertIn("contrato_generar", {t["name"] for t in pedidos[0]["tools"]})

    def test_texto_sin_contratos_sigue_igual(self):
        """Sin el ejecutor de contratos (llamada vieja), no aparecen herramientas nuevas ni voz."""
        pedidos = []

        class _Cliente:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, headers=None, json=None):
                pedidos.append(json)
                return _Resp({"stop_reason": "end_turn", "content": [{"type": "text", "text": "Hola"}]})

        class _Httpx:
            AsyncClient = _Cliente

        async def sb_get(tabla, params):
            return [{"asesor_ctx": {}}] if tabla == "wa2_conversaciones" else []

        async def entrenamiento(*a):
            return {}

        async def nada(*a, **k):
            return "w"

        item = {"conversacion_id": "c1", "contacto_id": "k1", "wa_id": "521", "texto": "hola"}
        asyncio.run(_broq_asesor_core(
            item, {"id": "n"}, "u1", _entrenamiento_de=entrenamiento, sb_get=sb_get, HISTORY_LIMIT=20,
            _fmt_fecha_larga=lambda d: "hoy", _hora_local=lambda z=None: datetime(2026, 12, 16),
            httpx=_Httpx, ANTHROPIC_BASE="x", ANTHROPIC_API_KEY="k", WA2_MODEL="m",
            ASESOR_TOOLS=[{"name": "buscar_contactos"}], log=logging.getLogger("t"),
            _asesor_ejecutar_tool=nada, _wa_send_text=nada, _guardar_mensaje=nada))
        self.assertEqual([t["name"] for t in pedidos[0]["tools"]], ["buscar_contactos"])
        self.assertNotIn("CONTRATOS", pedidos[0]["system"])


if __name__ == "__main__":
    unittest.main()
