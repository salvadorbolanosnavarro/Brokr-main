"""Recepción entiende de qué le hablan: citas, anuncios, historial previo y ecos."""
from __future__ import annotations

import asyncio
import unittest

from routers.whatsapp_brain import REGLAS_NOMBRES  # noqa: F401  (el módulo carga con las reglas nuevas)
from routers.whatsapp_contexto import (
    CITA_DESCONOCIDA, REGLAS_CONTEXTO, anuncio, cita, filas_de_historial, historial_previo, reaccion,
    texto_de_eco,
)

NUMERO = {"id": "n1", "user_id": "u1", "display_number": "5214432274594"}


class _Db:
    def __init__(self, mensajes=None, historial=None):
        self.mensajes, self.historial = mensajes or {}, historial or []

    async def sb_get(self, tabla, params):
        if tabla == "wa2_mensajes":
            wamid = params["wa_message_id"].split(".", 1)[1]
            return [{"body": self.mensajes[wamid]}] if wamid in self.mensajes else []
        if tabla == "wa2_historial":
            if "wa_message_id" in params:
                wamid = params["wa_message_id"].split(".", 1)[1]
                return [{"body": h["body"]} for h in self.historial if h["wa_message_id"] == wamid]
            return sorted(self.historial, key=lambda h: h["created_at"], reverse=True)
        return []


class Citas(unittest.TestCase):
    def test_caso_machiko_respuesta_privada_a_un_grupo(self):
        """'Hola me podrás mandar inf' contestando a una publicación de un grupo."""
        msg = {"type": "text", "text": {"body": "Hola me podrás mandar inf"},
               "context": {"from": "5214432274594", "id": "wamid.DEL_GRUPO"}}
        linea, invisible = asyncio.run(cita(msg, NUMERO, sb_get=_Db().sb_get))
        self.assertEqual(linea, CITA_DESCONOCIDA)
        self.assertTrue(invisible)

    def test_cita_a_un_mensaje_que_si_tenemos(self):
        db = _Db(mensajes={"wamid.A": "Te comparto la casa en Altozano de 4.5 millones"})
        msg = {"type": "text", "text": {"body": "¿Sigue disponible?"}, "context": {"id": "wamid.A"}}
        linea, invisible = asyncio.run(cita(msg, NUMERO, sb_get=db.sb_get))
        self.assertEqual(linea, "↪ Respondiendo a «Te comparto la casa en Altozano de 4.5 millones»")
        self.assertFalse(invisible)

    def test_cita_a_un_mensaje_del_historial_previo(self):
        db = _Db(historial=[{"wa_message_id": "wamid.H", "body": "Depa en Juriquilla", "created_at": "1"}])
        linea, invisible = asyncio.run(cita({"context": {"id": "wamid.H"}}, NUMERO, sb_get=db.sb_get))
        self.assertIn("Depa en Juriquilla", linea)
        self.assertFalse(invisible)

    def test_mensaje_reenviado_no_es_cita(self):
        msg = {"context": {"forwarded": True, "id": "wamid.X"}}
        self.assertEqual(asyncio.run(cita(msg, NUMERO, sb_get=_Db().sb_get)), (None, False))

    def test_las_reglas_le_dicen_a_la_ia_que_no_califique(self):
        self.assertIn("no le hagas preguntas de calificación", REGLAS_CONTEXTO)
        self.assertIn("ni le preguntes de qué propiedad", REGLAS_CONTEXTO)
        self.assertIn(CITA_DESCONOCIDA[:40], REGLAS_CONTEXTO)


class Anuncios(unittest.TestCase):
    def test_llego_desde_anuncio(self):
        nota, ctx = anuncio({"referral": {"source_type": "ad", "headline": "Casa en Altozano",
                                          "body": "4 recámaras, alberca", "source_url": "https://fb.me/x"}})
        self.assertEqual(nota, "📣 Llegó desde tu anuncio: Casa en Altozano — 4 recámaras, alberca (https://fb.me/x)")
        self.assertIn("ESA propiedad", ctx)
        self.assertIsNone(anuncio({"type": "text"}))


class Ecos(unittest.TestCase):
    def test_documento_del_asesor_con_su_nombre(self):
        eco = {"type": "document", "document": {"filename": "Ficha Casa Altozano.pdf"}}
        self.assertEqual(texto_de_eco(eco), "[documento] Ficha Casa Altozano.pdf (enviado por el asesor desde su celular)")

    def test_borrados_y_reacciones_no_se_guardan(self):
        self.assertIsNone(texto_de_eco({"type": "revoke"}))
        self.assertIsNone(texto_de_eco({"type": "reaction"}))
        self.assertEqual(texto_de_eco({"type": "text", "text": {"body": "Hola"}}), "Hola")

    def test_reaccion_del_cliente(self):
        self.assertEqual(reaccion({"type": "reaction", "reaction": {"emoji": "👍"}}), "[reaccionó con 👍]")
        self.assertIsNone(reaccion({"type": "text"}))


class HistorialPrevio(unittest.TestCase):
    BLOQUE = {"threads": [{"id": "5214434109310", "messages": [
        {"from": "5214434109310", "id": "w1", "timestamp": "1764000000", "type": "text",
         "text": {"body": "Hola, ¿sigue la casa de Tres Marías?"}},
        {"from": "5214432274594", "id": "w2", "timestamp": "1764000100", "type": "text",
         "text": {"body": "Sí, sigue. ¿Quieres verla el sábado?"}},
        {"from": "5214432274594", "id": "w3", "timestamp": "1764000200", "type": "revoke"},
    ]}]}

    def test_se_guardan_con_su_direccion(self):
        filas = filas_de_historial(NUMERO, self.BLOQUE)
        self.assertEqual([(f["wa_message_id"], f["direction"]) for f in filas], [("w1", "in"), ("w2", "out")])
        self.assertEqual(filas[0]["wa_id"], "5214434109310")

    def test_la_ia_lee_la_conversacion_previa(self):
        db = _Db(historial=filas_de_historial(NUMERO, self.BLOQUE))
        txt = asyncio.run(historial_previo("n1", "5214434109310", sb_get=db.sb_get))
        self.assertIn("CONVERSACIÓN PREVIA", txt)
        self.assertLess(txt.index("Cliente: Hola"), txt.index("Asesor: Sí, sigue"))
        self.assertEqual(asyncio.run(historial_previo("n1", "5210000000000", sb_get=_Db().sb_get)), "")


if __name__ == "__main__":
    unittest.main()


class EntradaCompleta(unittest.TestCase):
    """El webhook real de Meta, de punta a punta (con la base simulada)."""

    def _correr(self, mensajes):
        import re
        from datetime import datetime, timezone

        from routers.whatsapp_webhook_ingest import _persistir_entrantes_core
        guardados, patches = [], []

        async def get_numero(_):
            return dict(NUMERO, created_at="2026-01-01T00:00:00+00:00", coexistencia=True)

        async def contacto(*a, **k):
            return {"id": "c1", "conocido": False}

        async def conversacion(*a, **k):
            return {"id": "conv1", "unread_count": 0}

        async def guardar(*a):
            guardados.append(a)

        async def patch(t, f, d):
            patches.append((t, d))
            return [d]

        async def nada(*a, **k):
            return None

        class _Log:
            def warning(self, *a): pass
            def info(self, *a): pass
            def error(self, *a): pass

        payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "p1"},
                                                     "contacts": [], "messages": mensajes}}]}]}
        ok, trabajo = asyncio.run(_persistir_entrantes_core(
            payload, _get_numero=get_numero, log=_Log(), _solo_digitos=lambda v: "".join(c for c in str(v) if c.isdigit()),
            sb_get=_Db().sb_get, _es_asesor=lambda n, w: False, _get_o_crea_contacto=contacto,
            _get_o_crea_conversacion=conversacion, _guardar_mensaje=guardar, _entrenamiento_de=nada,
            _pausar_por_respuesta_manual=nada, sb_patch=patch, _now=lambda: "2026-12-04T00:00:00Z",
            _agenda_upsert=nada, datetime=datetime, timezone=timezone, _descargar_media=nada,
            _transcribir_audio=nada, _describir_imagen=nada, re=re, _guardar_archivo=nada,
            _OPT_OUT_PALABRAS=set(), _revisar_token=nada, enviar_push=nada))
        return guardados, patches, trabajo

    def test_machiko_queda_marcada_y_la_ia_lo_sabe(self):
        guardados, _, trabajo = self._correr([{
            "from": "5214434109310", "id": "wamid.M1", "timestamp": "1796342400", "type": "text",
            "text": {"body": "Hola me podrás mandar inf"}, "context": {"from": "5214432274594", "id": "wamid.G"}}])
        self.assertEqual(guardados[0][6], CITA_DESCONOCIDA + "\nHola me podrás mandar inf")
        self.assertTrue(trabajo[0]["cita_invisible"])
        self.assertEqual(trabajo[0]["texto"], "Hola me podrás mandar inf")

    def test_reaccion_se_guarda_pero_la_ia_no_contesta(self):
        guardados, _, trabajo = self._correr([{
            "from": "5214434109310", "id": "wamid.R", "timestamp": "1796342400", "type": "reaction",
            "reaction": {"message_id": "wamid.A", "emoji": "👍"}}])
        self.assertEqual(guardados[0][6], "[reaccionó con 👍]")
        self.assertEqual(trabajo, [])

    def test_anuncio_se_vuelve_el_contexto_del_chat(self):
        _, patches, trabajo = self._correr([{
            "from": "5214434109310", "id": "wamid.AD", "timestamp": "1796342400", "type": "text",
            "text": {"body": "Me interesa"}, "referral": {"source_type": "ad", "headline": "Casa en Altozano"}}])
        self.assertTrue(any("property_ctx" in d and "Casa en Altozano" in d["property_ctx"] for t, d in patches))
        self.assertEqual(len(trabajo), 1)


class RespuestaAGrupo(unittest.TestCase):
    def test_la_ia_no_contesta_y_pasa_el_chat_al_asesor(self):
        from tests.test_whatsapp_nombre_contacto import _Mundo
        mundo = _Mundo({"id": "w1", "nombre": "Machiko Terada", "name_source": "whatsapp_profile"}, None,
                       {"reply": "¿De qué propiedad se trata?"})
        mundo.correr("Hola me podrás mandar inf", cita_invisible=True)
        self.assertEqual(mundo.enviados, [])                       # al cliente no le llega nada de la IA
        self.assertIn(("wa2_conversaciones", {"ai_enabled": False, "ia_modo": "off"}), mundo.patches)
        self.assertEqual(mundo.pushes, ["Machiko Terada respondió a un mensaje de un grupo"])
        self.assertTrue(any(t == "nota" and "de un grupo" in n for t, n in mundo.posts))

    def test_sin_cita_la_ia_sigue_normal(self):
        from tests.test_whatsapp_nombre_contacto import _Mundo
        mundo = _Mundo({"id": "w1", "nombre": "Ana", "name_source": "whatsapp_profile"}, None,
                       {"reply": "¡Hola! ¿En qué te ayudo?"})
        mundo.correr("Hola")
        self.assertEqual(mundo.enviados, ["¡Hola! ¿En qué te ayudo?"])
