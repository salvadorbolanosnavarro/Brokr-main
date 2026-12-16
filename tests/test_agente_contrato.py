"""CeciliA (Cecil IA / Broq) arma contratos dictados dentro de la app — 2026-12-16.

El asesor le pide un contrato (por voz, p. ej. manejando). El servidor revisa
lo dictado: si falta algo NO genera y le dice al modelo qué preguntar; si está
completo, arma el PDF listo para imprimir y la app lo abre con 'abrir_pdf'
(acción que ya conocen Broquer y la pantalla de Cecil).
"""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from routers import agente
from routers import whatsapp_advisor_contrato as wc
from tests.test_whatsapp_advisor_contrato import ARRENDAMIENTO_COMPLETO


class _Resp:
    def __init__(self, data):
        self.status_code = 200
        self._data = data
        self.text = ""

    def json(self):
        return self._data


def _httpx_con(respuestas, pedidos):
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

    class _H:
        AsyncClient = _Cliente
    return _H


async def _uid(_request):
    return "u1"


async def _mx(_u):
    return "MX"


async def _si(_u):
    return True


async def _pdf(tipo, datos):
    return b"%PDF-1.7 " + tipo.encode()


def _correr(respuestas, pedidos):
    req = agente.AgentRequest(messages=[{"role": "user", "content": "hazme el contrato de renta de Juan"}])
    with mock.patch.object(agente, "httpx", _httpx_con(respuestas, pedidos)), \
            mock.patch.object(agente, "get_user_id_from_token", _uid), \
            mock.patch.object(agente, "exigir_cupo", lambda *a: None), \
            mock.patch.object(agente, "exigir_sesion", lambda *a: None), \
            mock.patch.object(agente, "pais_de_usuario", _mx), \
            mock.patch.object(agente, "ANTHROPIC_API_KEY", "k"), \
            mock.patch("core.subscriptions.has_paid_feature_access", _si), \
            mock.patch.object(wc, "generar_pdf", _pdf):
        return asyncio.run(agente.agent(req, request=None))


def _tool(id_, datos):
    return {"stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": id_, "name": "generar_contrato",
         "input": {"subtipo": "arrendamiento", "datos": datos}}]}


class AgenteContrato(unittest.TestCase):
    def test_faltan_datos_no_genera_y_dice_que_preguntar(self):
        pedidos = []
        out = _correr([_tool("t1", {"nombre_arrendatario": "Juan"}),
                       {"stop_reason": "end_turn", "content": [
                           {"type": "text", "text": "¿Cuál es la calle y el número del inmueble?"}]}], pedidos)
        self.assertEqual(out["client_actions"], [])
        resultado = pedidos[1]["messages"][-1]["content"][0]["content"]
        self.assertIn("NO se generó", resultado)
        self.assertIn("calle del inmueble", resultado)
        self.assertIn("Fecha de hoy:", pedidos[0]["system"])

    def test_completo_abre_pdf_listo_para_imprimir(self):
        from core.pdf_store import _pdf_store
        pedidos = []
        out = _correr([_tool("t1", ARRENDAMIENTO_COMPLETO),
                       {"stop_reason": "end_turn", "content": [
                           {"type": "text", "text": "Listo, ya tienes el contrato en pantalla."}]}], pedidos)
        self.assertEqual(len(out["client_actions"]), 1)
        ac = out["client_actions"][0]
        self.assertEqual(ac["tipo"], "abrir_pdf")
        self.assertEqual(ac["filename"], "Contrato_Arrendamiento_Juan_Ramirez_Soto.pdf")
        token = ac["url"].rsplit("/", 1)[-1]
        self.assertEqual(_pdf_store[token][0], b"%PDF-1.7 arrendamiento")
        self.assertIn("listo para imprimir", pedidos[1]["messages"][-1]["content"][0]["content"])

    def test_esquema_describe_las_llaves(self):
        tool = next(t for t in agente.TOOLS_SCHEMA if t.get("name") == "generar_contrato")
        self.assertIn("nombre_arrendatario", tool["input_schema"]["properties"]["datos"]["description"])


if __name__ == "__main__":
    unittest.main()
