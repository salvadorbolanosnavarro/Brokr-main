"""Lo que CeciliA les DICE a los colegas que comparten propiedades (2026-12-08).

Solo en la cuenta con el alta automática (navarrodireccionmx@gmail.com): la
propiedad es para ofrecérsela a un cliente directo, nunca se anuncia ni se
publica, y hay palabras que no se le dicen a un colega. Lo interno no cambia.
"""
from __future__ import annotations

import asyncio
import unittest
from datetime import datetime, timezone

from routers import whatsapp_alta_colegas as ac
from routers import whatsapp_colegas_lenguaje as lg
from routers.whatsapp_prospect_brain import _responder_conversacion_core
from tests.test_whatsapp_alta_colegas import TEXTO_MIL_CUMBRES, YO, OTRO, T0, _casa_mil_cumbres, _Mundo


def _sin_prohibidas(test: unittest.TestCase, texto: str) -> None:
    test.assertEqual(lg.palabras_prohibidas(texto), [], texto)


class Palabras(unittest.TestCase):
    def test_detecta_todas_y_sus_variantes(self):
        casos = {
            "Para darla de alta me faltan datos": ["dar de alta", "alta"],
            "Ya la subí": ["subir"], "Súbela": ["subir"], "La registramos": ["registrar"],
            "Ya está capturada": ["capturar"], "La publico mañana": ["publicar"],
            "Te la anuncio": ["anunciar"], "La promocionamos": ["promocionar"], "La difundimos": ["difundir"],
            "Te paso la ficha": ["ficha"], "En nuestro listado": ["listado"], "En el sistema": ["sistema"],
            "En la plataforma": ["plataforma"], "En nuestra base de datos": ["base de datos"],
            "En el catálogo": ["catálogo"], "Al inventario": ["inventario"], "A la cartera": ["cartera"],
            "En los portales": ["portal"], "En el CRM": ["CRM"],
        }
        for texto, esperado in casos.items():
            self.assertEqual(lg.palabras_prohibidas(texto), esperado, texto)

    def test_frases_del_dueno_pasan(self):
        for t in ("¡Gracias por compartirla! Para poder ofrecérsela a mi cliente me faltan la colonia y los m² "
                  "de construcción. ¿Me los pasas?",
                  "Para enviársela a mi cliente me ayudarías con unas fotos más del interior.",
                  lg.MENSAJE_CONFIRMACION, lg.RESPUESTA_NO_PUBLICAMOS):
            _sin_prohibidas(self, t)

    def test_instruccion_para_la_ia(self):
        self.assertIn("Los colegas te comparten propiedades para que el agente se las ofrezca a sus clientes "
                      "directos. Nosotros NO anunciamos ni publicamos propiedades de colegas en ningún lado, y "
                      "el colega no debe pensar que lo haremos. Cuando pidas datos, siempre di que los "
                      "necesitas para compartírsela o enviársela a tu cliente.", lg.INSTRUCCION_COLEGAS)
        for p in lg.PALABRAS_PROHIBIDAS:
            self.assertIn(p, lg.INSTRUCCION_COLEGAS)
        self.assertIn(lg.RESPUESTA_NO_PUBLICAMOS, lg.INSTRUCCION_COLEGAS)

    def test_pregunta_si_publicamos(self):
        for t in ("¿la van a subir a sus portales?", "¿La van a publicar?", "¿la anuncian en redes?",
                  "¿la vas a poner en tu página?"):
            self.assertTrue(lg.pregunta_si_publicamos(t), t)
        for t in ("¿En qué colonia está?", "¿Cuánto es de comisión?", "Ok, gracias", TEXTO_MIL_CUMBRES):
            self.assertFalse(lg.pregunta_si_publicamos(t), t)


class FiltroAntesDeEnviar(unittest.TestCase):
    def test_d_dar_de_alta_se_bloquea_y_regenera(self):
        pedidas = []

        async def _regenerar(instruccion):
            pedidas.append(instruccion)
            return "Para ofrecérsela a mi cliente me faltan los m² de construcción. ¿Me los pasas?"

        texto, malas = asyncio.run(lg.mensaje_seguro("Para darla de alta me faltan los m².", _regenerar))
        self.assertEqual(texto, "Para ofrecérsela a mi cliente me faltan los m² de construcción. ¿Me los pasas?")
        self.assertEqual(malas, [])
        self.assertEqual(len(pedidas), 1)
        self.assertIn("dar de alta", pedidas[0])

    def test_si_vuelve_a_fallar_no_se_manda(self):
        async def _regenerar(_):
            return "Ya la subí al sistema"

        texto, malas = asyncio.run(lg.mensaje_seguro("La damos de alta hoy", _regenerar))
        self.assertIsNone(texto)
        self.assertEqual(malas, ["dar de alta", "alta", "subir", "sistema"])


class AltaColegasLenguaje(unittest.TestCase):
    def test_a_faltan_datos_pide_para_ofrecersela_a_mi_cliente(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        m.respuestas_vision.append([_casa_mil_cumbres([], colonia=None, m2_construccion=None, m2_terreno=None)])
        m.pasan(16)
        ((_, texto),) = m.enviados
        self.assertIn("para poder ofrecérsela a mi cliente", texto.lower())
        self.assertIn("la colonia", texto)
        _sin_prohibidas(self, texto)
        # Lo interno sigue igual: el borrador se guarda y guarda lo que se le pidió.
        (b,) = m.borradores()
        self.assertEqual(b["estado"], "pendiente")
        self.assertEqual(b["solicitud_texto"], texto)

    def test_varias_propiedades_tampoco_usa_prohibidas(self):
        texto = ac.mensaje_faltantes([({"tipo": "casa", "colonia": "Chapultepec"}, ["la ciudad"]),
                                      ({"tipo": "terreno", "colonia": "Tres Marías"}, ["los m² de terreno"])])
        self.assertTrue(texto.startswith("¡Gracias por compartirlas! Para poder ofrecérselas a mi cliente"))
        _sin_prohibidas(self, texto)

    def test_b_datos_completos_confirmacion_sin_prohibidas(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        for i in range(5):
            m.llega("5214431023624", "[foto]", foto=True, semilla=i)
        m.respuestas_vision.append([_casa_mil_cumbres([1, 2, 3, 4, 5])])
        m.pasan(16)
        self.assertEqual(len(m.propiedades()), 1)            # se guarda igual que antes
        self.assertEqual(m.enviados, [("5214431023624", lg.MENSAJE_CONFIRMACION)])
        _sin_prohibidas(self, m.enviados[0][1])
        # Para el asesor sigue diciendo "dio de alta".
        self.assertTrue(m.pushes[-1][0].startswith("CeciliA dio de alta:"))

    def test_c_pregunta_si_la_van_a_subir_a_portales(self):
        m = _Mundo()
        m.colega("5214431023624", "YP", crm={"id": "c_1", "nombre": "YP", "tipo": "colega", "etiquetas": []})
        self.assertTrue(m.llega("5214431023624", "¿la van a subir a sus portales?"))
        self.assertEqual(m.enviados, [("5214431023624", lg.RESPUESTA_NO_PUBLICAMOS)])
        self.assertIn("solo para ofrecérsela directamente a mi cliente", m.enviados[0][1])
        self.assertTrue(m.enviados[0][1].startswith("No, para nada."))
        # No abre una tanda ni crea nada por una pregunta.
        self.assertEqual(m.db.t.get("wa2_alta_tandas", []), [])

    def test_c_pregunta_a_mitad_de_la_tanda(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        self.assertTrue(m.llega("5214431023624", "Oye, ¿la van a publicar?"))
        self.assertEqual(m.enviados, [("5214431023624", lg.RESPUESTA_NO_PUBLICAMOS)])
        self.assertEqual(len(m.db.t["wa2_alta_tandas"][0]["mensaje_ids"]), 2)

    def test_otra_cuenta_no_cambia(self):
        m = _Mundo(flag=False)
        m.colega("5214431023624", "YP", crm={"id": "c_1", "nombre": "YP", "tipo": "colega", "etiquetas": []})
        self.assertFalse(m.llega("5214431023624", "¿la van a subir a sus portales?"))
        self.assertEqual(m.enviados, [])

    def test_dato_del_colega_con_palabra_prohibida_usa_respaldo(self):
        # La colonia "Portales" existe: el aviso se regenera sin la ubicación.
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        m.respuestas_vision.append([_casa_mil_cumbres([], colonia="Portales"),
                                    _casa_mil_cumbres([], colonia="Chapultepec", precio=5000000)])
        m.pasan(16)
        ((_, texto),) = m.enviados
        self.assertIn("de la propiedad 1", texto)
        _sin_prohibidas(self, texto)

    def test_d_si_el_mensaje_no_pasa_no_se_manda_y_queda_manual(self):
        m = _Mundo()
        m.colega("5214431023624", "YP")
        m.db.t["wa2_conversaciones"][0].update(ai_enabled=True, ia_modo="auto")
        m.llega("5214431023624", TEXTO_MIL_CUMBRES)
        tanda = {"user_id": YO, "numero_id": "num1", "wa_id": "5214431023624",
                 "conversacion_id": "conv-5214431023624", "contacto_id": "wc-5214431023624"}
        enviado = asyncio.run(ac._escribir_al_colega(tanda, {"nombre": "YP"}, "Ya la dimos de alta", m.deps,
                                                     respaldo="La subí al sistema"))
        self.assertIsNone(enviado)
        self.assertEqual(m.enviados, [])
        conv = m.db.t["wa2_conversaciones"][0]
        self.assertEqual((conv["ai_enabled"], conv["ia_modo"]), (False, "off"))
        self.assertIn("CeciliA no le contestó a YP", m.pushes[-1][0])
        self.assertIn("contéstale tú", m.notas[-1])


class IAConColegas(unittest.TestCase):
    """La IA de prospectos (cuando le habla a un colega) pasa por el mismo filtro."""

    def _correr(self, respuestas, flag=True, accion=None, user=YO):
        enviados, pushes, patches, contextos = [], [], [], []

        async def _get(tabla, params):
            if tabla == "wa2_conversaciones":
                return [{"id": "conv1", "ai_enabled": True, "ia_modo": "auto"}]
            if tabla == "wa2_contactos":
                return [{"id": "wc1", "nombre": "YP", "name_source": "whatsapp_profile"}]
            if tabla == "wa2_cuenta_flags":
                return [{"auto_alta_colegas": flag}] if params.get("user_id") == f"eq.{YO}" else []
            return []

        async def _post(tabla, fila):
            return [fila]

        async def _patch(tabla, params, cambios):
            patches.append((tabla, cambios))
            return [cambios]

        async def _send(numero, wa_id, texto):
            enviados.append(texto)
            return "wamid"

        async def _push(uid, titulo, cuerpo, datos=None):
            pushes.append(titulo)

        async def _nada(*a, **k):
            return None

        cola = list(respuestas)

        async def _responde(history, contexto, *a, **k):
            contextos.append(contexto)
            return {"reply": cola.pop(0), "accion": accion}

        async def _entren(*a):
            return {"activo": True}

        async def _perfil(*a):
            return {"nombre": "Chava", "zona": ""}

        item = {"conversacion_id": "conv1", "contacto_id": "wc1", "wa_id": "5214431023624",
                "texto": TEXTO_MIL_CUMBRES, "wa_message_id": "w1"}
        asyncio.run(_responder_conversacion_core(
            item, {"id": "num1"}, user, sb_get=_get, _entrenamiento_de=_entren, _parse_ts=lambda v: None,
            datetime=datetime, timezone=timezone, sb_patch=_patch, _ia_decide=lambda *a: True,
            _en_horario=lambda *a: True, _wa_marcar_leido=_nada, _wa_send_text=_send, _guardar_mensaje=_nada,
            enviar_push=_push, WA2_TOPE_IA=40, HISTORY_LIMIT=20, _perfil_agente=_perfil,
            recepcion2_responde=_responde, _now=lambda: T0.isoformat(), _sincronizar_contacto_crm=_nada,
            _parsear_presupuesto=lambda t: None, _buscar_inmuebles=_nada, asyncio=asyncio,
            _generar_ficha_pdf=_nada, _propiedad_para_ficha=lambda p: p, _texto_inmueble=str,
            _wa_send_document_link=_nada, _resolver_inmueble_id=lambda *a: None, sb_post=_post,
            _fecha_hora_utc_iso=_nada, _construir_ics=_nada, _wa_send_document=_nada, _alta_inmueble=_nada,
            log=None, _money=str, _abrir_tanda_alta=_nada, _guardar_nota_sistema=_nada))
        return enviados, pushes, patches, contextos

    REGISTRAR = {"tipo": "registrar_inmueble", "datos": {"tipo": "casa"}}

    def test_instruccion_va_en_el_contexto_solo_de_mi_cuenta(self):
        _, _, _, ctx = self._correr(["Hola"])
        self.assertIn("COLEGAS QUE COMPARTEN PROPIEDADES", ctx[0])
        _, _, _, ctx = self._correr(["Hola"], flag=False, user=OTRO)
        self.assertNotIn("COLEGAS QUE COMPARTEN PROPIEDADES", ctx[0])

    def test_d_regenera_una_vez_y_manda_la_limpia(self):
        enviados, _, _, ctx = self._correr(
            ["¡Gracias! Para darla de alta me falta la colonia.",
             "¡Gracias! Para ofrecérsela a mi cliente me falta la colonia. ¿Me la pasas?"], accion=self.REGISTRAR)
        self.assertEqual(enviados[0], "¡Gracias! Para ofrecérsela a mi cliente me falta la colonia. ¿Me la pasas?")
        self.assertEqual(len(ctx), 2)
        self.assertIn("dar de alta", ctx[1])

    def test_d_si_vuelve_a_fallar_no_manda_y_queda_manual(self):
        enviados, pushes, patches, _ = self._correr(
            ["La doy de alta ahorita", "Ya la subí al sistema"], accion=self.REGISTRAR)
        self.assertEqual(enviados, [])          # ni la respuesta ni el "¡Muchas gracias!"
        self.assertIn(("wa2_conversaciones", {"ai_enabled": False, "ia_modo": "off"}), patches)
        self.assertTrue(any(p.startswith("CeciliA no le contestó") for p in pushes))

    def test_prospecto_normal_no_pasa_por_el_filtro(self):
        # Un comprador (no colega) puede oír "planta alta" sin problema.
        enviados, _, _, ctx = self._correr(["La casa tiene 3 recámaras en planta alta."])
        self.assertEqual(enviados, ["La casa tiene 3 recámaras en planta alta."])
        self.assertEqual(len(ctx), 1)


if __name__ == "__main__":
    unittest.main()
