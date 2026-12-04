"""The sender's name never comes from the text of a message.

Real case (2026-12-03): Lorena Flores wrote "Hola hola Agustin Arriaga" (a
street) and Cecil renamed her "Agustin Arriaga", marked her a cold prospect
and answered "Hola Agustín".
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import unittest

from routers.whatsapp_brain import REGLAS_NOMBRES
from routers.whatsapp_conversation_state import _get_o_crea_contacto_core
from routers.whatsapp_identidad import (
    contexto_para_ia, nombre_autopresentado, quitar_nombre_no_confirmado, sin_ia,
)
from routers.whatsapp_prospect_brain import _responder_conversacion_core


class _Mundo:
    """Fake database and WhatsApp for one incoming message."""

    def __init__(self, contacto: dict, fila_crm: dict | None, respuesta_ia: dict):
        self.contacto = contacto
        self.fila_crm = fila_crm
        self.respuesta_ia = respuesta_ia
        self.conv = {"id": "conv1", "ai_enabled": True, "ia_modo": "auto"}
        self.patches: list[tuple[str, dict]] = []
        self.posts: list[tuple[str, dict]] = []
        self.enviados: list[str] = []
        self.pushes: list[str] = []
        self.contexto_ia = ""
        self.sync_crm: list[dict] = []

    async def sb_get(self, tabla, params):
        if tabla == "wa2_conversaciones":
            return [self.conv]
        if tabla == "wa2_contactos":
            return [self.contacto]
        if tabla == "contactos":
            return [self.fila_crm] if self.fila_crm else []
        return []

    async def sb_patch(self, tabla, filtro, datos):
        self.patches.append((tabla, datos))
        return [datos]

    async def sb_post(self, tabla, datos):
        self.posts.append((tabla, datos))
        return [datos]

    async def entrenamiento(self, *a):
        return {"activo": True}

    async def perfil(self, *a):
        return {"nombre": "Chava", "zona": ""}

    async def responde(self, history, contexto, agente, entren, user_id=None):
        self.contexto_ia = contexto
        return dict(self.respuesta_ia)

    async def send_text(self, numero, wa_id, texto):
        self.enviados.append(texto)
        return "wamid.out"

    async def push(self, user_id, titulo, cuerpo, datos=None):
        self.pushes.append(titulo)

    async def sincroniza(self, user_id, contacto, resultado):
        self.sync_crm.append(dict(resultado))

    async def nada(self, *a, **k):
        return None

    def correr(self, texto: str, **extra):
        item = {"conversacion_id": "conv1", "contacto_id": self.contacto["id"],
                "wa_id": "5214432275275", "texto": texto, "wa_message_id": "wamid.in", **extra}
        asyncio.run(_responder_conversacion_core(
            item, {"id": "num1"}, "u1",
            sb_get=self.sb_get, _entrenamiento_de=self.entrenamiento, _parse_ts=lambda v: None,
            datetime=datetime, timezone=timezone, sb_patch=self.sb_patch,
            _ia_decide=lambda *a: True, _en_horario=lambda *a: True,
            _wa_marcar_leido=self.nada, _wa_send_text=self.send_text, _guardar_mensaje=self.nada,
            enviar_push=self.push, WA2_TOPE_IA=50, HISTORY_LIMIT=20, _perfil_agente=self.perfil,
            recepcion2_responde=self.responde, _now=lambda: "2026-12-03T00:00:00Z",
            _sincronizar_contacto_crm=self.sincroniza, _parsear_presupuesto=lambda v: None,
            _buscar_inmuebles=self.nada, asyncio=asyncio, _generar_ficha_pdf=self.nada,
            _propiedad_para_ficha=lambda p: p, _texto_inmueble=lambda p: "",
            _wa_send_document_link=self.nada, _resolver_inmueble_id=self.nada, sb_post=self.sb_post,
            _fecha_hora_utc_iso=lambda *a: "", _construir_ics=lambda *a: "",
            _wa_send_document=self.nada, _alta_inmueble=self.nada, log=_Log(), _money=str,
            _guardar_nota_sistema=self.nota))

    async def nota(self, *a):
        self.posts.append(("nota", a[-1]))

    def patch_contacto(self) -> dict:
        return next(d for t, d in self.patches if t == "wa2_contactos")


class _Log:
    def warning(self, *a, **k):
        pass

    info = error = exception = warning


# What a careless model would answer to "Hola hola Agustin Arriaga".
IA_EQUIVOCADA = {"reply": "Hola Agustín, ¿en qué te puedo ayudar?", "nombre": "Agustin Arriaga",
                 "temperatura": "Frío"}


class NombreNuncaDelTexto(unittest.TestCase):
    def test_numero_conocido_no_cambia_ni_usa_el_nombre_del_saludo(self):
        contacto = {"id": "w1", "nombre": "Lorena Flores", "name_source": "crm",
                    "contacto_crm_id": "c_1", "temperatura": None, "clase": "cliente"}
        crm = {"id": "c_1", "nombre": "LORENA FLORES", "tipo": "otro", "etiquetas": [],
               "notas": "Me rentó en Altozano", "descripcion_privada": ""}
        mundo = _Mundo(contacto, crm, IA_EQUIVOCADA)
        mundo.correr("Hola hola Agustin Arriaga")

        cambios = mundo.patch_contacto()
        self.assertNotIn("nombre", cambios)                  # el nombre no se toca
        self.assertIsNone(cambios["temperatura"])            # no es prospecto: sin temperatura
        self.assertNotIn("Agust", mundo.enviados[0])         # ni se usa al contestar
        self.assertIn("Lorena Flores", mundo.contexto_ia)    # la IA sabe quién es
        self.assertIn("NO lo trates como prospecto", mundo.contexto_ia)
        self.assertNotIn("nombre", mundo.sync_crm[0])        # el CRM tampoco cambia
        self.assertFalse([p for t, p in mundo.posts if t == "wa2_cambios_ia"])

    def test_numero_desconocido_sin_perfil_saluda_sin_nombre(self):
        contacto = {"id": "w2", "nombre": None, "name_source": None, "contacto_crm_id": None,
                    "temperatura": None}
        mundo = _Mundo(contacto, None, IA_EQUIVOCADA)
        mundo.correr("Hola hola Agustin Arriaga")

        cambios = mundo.patch_contacto()
        self.assertNotIn("nombre", cambios)
        self.assertTrue(mundo.enviados[0].startswith("¡Hola!"))
        self.assertNotIn("Agust", mundo.enviados[0])
        self.assertIn("no uses ningún nombre", mundo.contexto_ia)

    def test_autopresentacion_de_desconocido_se_guarda_como_self_reported(self):
        contacto = {"id": "w3", "nombre": None, "name_source": None, "contacto_crm_id": None,
                    "temperatura": None}
        mundo = _Mundo(contacto, None, {"reply": "¡Hola Carlos! Con gusto te ayudo.",
                                        "temperatura": "Tibio"})
        mundo.correr("Soy Carlos Pérez, vi su anuncio")

        cambios = mundo.patch_contacto()
        self.assertEqual(cambios["nombre"], "Carlos Pérez")
        self.assertEqual(cambios["name_source"], "self_reported")
        self.assertEqual(cambios["temperatura"], "Tibio")    # desconocido = prospecto
        self.assertEqual(mundo.sync_crm[0]["nombre"], "Carlos Pérez")
        log = [d for t, d in mundo.posts if t == "wa2_cambios_ia"]
        self.assertEqual({d["campo"] for d in log}, {"nombre", "temperatura"})
        self.assertEqual(log[0]["mensaje_texto"], "Soy Carlos Pérez, vi su anuncio")

    def test_autopresentacion_no_pisa_un_nombre_existente(self):
        contacto = {"id": "w4", "nombre": "Lorena Flores", "name_source": "crm",
                    "contacto_crm_id": None, "temperatura": None}
        mundo = _Mundo(contacto, None, {"reply": "Hola"})
        mundo.correr("Soy Carlos Pérez")
        self.assertNotIn("nombre", mundo.patch_contacto())

    def test_colega_no_lo_atiende_la_ia_y_se_avisa(self):
        contacto = {"id": "w5", "nombre": "Lorena Flores", "name_source": "crm",
                    "contacto_crm_id": "c_1"}
        crm = {"id": "c_1", "nombre": "LORENA FLORES", "tipo": "colega", "etiquetas": []}
        mundo = _Mundo(contacto, crm, IA_EQUIVOCADA)
        mundo.correr("Hola hola Agustin Arriaga")
        self.assertEqual(mundo.enviados, [])
        self.assertEqual(mundo.pushes, ["Te escribió Lorena Flores"])
        self.assertIn(("wa2_conversaciones", {"ai_enabled": False, "ia_modo": "off"}), mundo.patches)

    def test_etiqueta_no_ia(self):
        self.assertTrue(sin_ia({"tipo": "comprador", "etiquetas": ["VIP", "No IA"]}))
        self.assertFalse(sin_ia({"tipo": "comprador", "etiquetas": ["VIP"]}))


class ContactoNuevo(unittest.TestCase):
    def _crear(self, perfil, fila_crm=None):
        guardado = {}

        async def sb_get(tabla, params):
            return []

        async def sb_post(tabla, fila):
            guardado.update(fila)
            return [fila]

        async def crear_crm(user_id, wa_id, nombre):
            guardado["crm_creado_con"] = nombre
            return "c_nuevo"

        async def buscar(user_id, wa_id):
            return fila_crm

        asyncio.run(_get_o_crea_contacto_core(
            "u1", "num1", "5214432275275", perfil, sb_get=sb_get,
            _solo_digitos=lambda v: "".join(c for c in v if c.isdigit()),
            _crear_contacto_crm=crear_crm, sb_post=sb_post, _now=lambda: "now",
            buscar_contacto_crm=buscar))
        return guardado

    def test_nombre_del_crm_manda_sobre_el_perfil(self):
        g = self._crear("Lore Flowers", {"id": "c_1", "nombre": "LORENA FLORES", "tipo": "colega"})
        self.assertEqual((g["nombre"], g["name_source"], g["clase"]), ("LORENA FLORES", "crm", "colega"))
        self.assertEqual(g["contacto_crm_id"], "c_1")         # no se crea un duplicado
        self.assertNotIn("crm_creado_con", g)

    def test_sin_crm_usa_el_perfil_de_whatsapp(self):
        g = self._crear("Lore Flowers")
        self.assertEqual((g["nombre"], g["name_source"]), ("Lore Flowers", "whatsapp_profile"))

    def test_sin_crm_ni_perfil_queda_sin_nombre(self):
        g = self._crear(None)
        self.assertIsNone(g["nombre"])
        self.assertIsNone(g["name_source"])


class Reglas(unittest.TestCase):
    def test_autopresentacion(self):
        self.assertEqual(nombre_autopresentado("Soy Carlos Pérez, vi su anuncio"), "Carlos Pérez")
        self.assertEqual(nombre_autopresentado("Buenas, me llamo ana"), "Ana")
        self.assertEqual(nombre_autopresentado("Hola, habla Juan Gómez de la inmobiliaria"), "Juan Gómez")
        self.assertIsNone(nombre_autopresentado("Hola hola Agustin Arriaga"))
        self.assertIsNone(nombre_autopresentado("Soy el propietario de la casa en Tres Marías"))
        self.assertIsNone(nombre_autopresentado("Busco casa en Félix Ireta"))

    def test_candado_del_saludo(self):
        self.assertEqual(quitar_nombre_no_confirmado("Hola Agustín, ¿en qué te ayudo?", None),
                         "¡Hola! ¿en qué te ayudo?")
        self.assertEqual(quitar_nombre_no_confirmado("Hola Lorena, claro", "Lorena Flores"),
                         "Hola Lorena, claro")
        self.assertEqual(quitar_nombre_no_confirmado("Claro, Altozano está cerca", None),
                         "Claro, Altozano está cerca")

    def test_prompt_trae_las_reglas_textuales(self):
        for regla in (
            "Nunca asumas el nombre de quien escribe a partir de un saludo. En 'Hola X', X es a quien le hablan, no quien escribe.",
            "Si no conoces el nombre del contacto con certeza (CRM o perfil de WhatsApp), no uses ningún nombre.",
            "Si el mensaje es ambiguo o parece de un colega, responde neutral y pásale el chat a un humano.",
        ):
            self.assertIn(regla, REGLAS_NOMBRES)
        self.assertIn("Agustín Arriaga Rivera, Chapultepec, Tres Marías, Altozano, Félix Ireta", REGLAS_NOMBRES)

    def test_contexto_de_desconocido(self):
        self.assertIn("no uses ningún nombre", contexto_para_ia({"nombre": None}, None))


if __name__ == "__main__":
    unittest.main()
