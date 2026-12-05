"""Recepción con herramientas: consulta inventario y agenda antes de contestar."""
from __future__ import annotations

import asyncio
import json
import unittest
from datetime import datetime, timezone

from routers.whatsapp_herramientas import agenda, buscar, detalle, ejecutor
from routers.whatsapp_ia_propia import conversar
from tests.test_whatsapp_ia_propia import _Httpx, _Resp, RESPUESTA

CASA = {"id": "p1", "titulo": "Casa en Altozano", "tipo": "casa", "operacion": "venta", "precio": 4500000,
        "moneda": "MXN", "colonia": "El Olivar", "ciudad": "Morelia", "recamaras": 3, "banos": 2.5,
        "m2_construccion": 220, "amenidades": ["Alberca", "Jardín"], "descripcion": "Casa amplia con vista.",
        "descripcion_privada": "El dueño acepta 4.1", "comision_venta_pct": 5, "codigo_llave": "K-22",
        "notas": "Llaves con el vigilante", "calle": "Av. Altozano", "num_exterior": "120",
        "mostrar_ubicacion_exacta": False, "mantenimiento": 2500, "fotos": ["a", "b"]}
DEPA = {"id": "p2", "titulo": "Depa Juriquilla", "tipo": "departamento", "operacion": "renta", "precio": 18000,
        "colonia": "Juriquilla", "ciudad": "Querétaro", "recamaras": 2, "amenidades": ["Gimnasio"],
        "mostrar_precio": False}


class _Db:
    def __init__(self, props=(), tareas=()):
        self.props, self.tareas, self.consultas = list(props), list(tareas), []

    async def sb_get(self, tabla, params):
        self.consultas.append((tabla, params))
        if tabla == "propiedades":
            filas = self.props
            if "id" in params:
                ids = params["id"][4:-1].split(",")
                filas = [p for p in filas if p["id"] in ids]
            if params.get("operacion"):
                filas = [p for p in filas if p.get("operacion") == params["operacion"][3:]]
            return filas
        if tabla == "tareas":
            return self.tareas
        return []


class _Log:
    def warning(self, *a): pass
    def error(self, *a): pass


class Inventario(unittest.TestCase):
    def test_busca_por_caracteristica_sin_acentos_y_dentro_de_amenidades(self):
        db = _Db([CASA, DEPA])
        r = asyncio.run(buscar("u1", {"caracteristica": "jardin"}, sb_get=db.sb_get))
        self.assertEqual([x["id"] for x in r], ["p1"])
        r = asyncio.run(buscar("u1", {"zona": "juriquilla"}, sb_get=db.sb_get))
        self.assertEqual([x["id"] for x in r], ["p2"])

    def test_los_rangos_van_a_la_base_y_solo_del_asesor(self):
        db = _Db([CASA])
        asyncio.run(buscar("u1", {"precio_max": 5000000, "recamaras_min": 3, "operacion": "venta"}, sb_get=db.sb_get))
        _, params = db.consultas[0]
        self.assertEqual(params["user_id"], "eq.u1")
        self.assertEqual(params["and"], "(precio.lte.5000000,recamaras.gte.3)")
        self.assertIn("estatus.not.in.(vendida,rentada,suspendida,no_activa,ajena)", params["or"])

    def test_detalle_nunca_expone_datos_internos(self):
        d = detalle(CASA)
        texto = json.dumps(d, ensure_ascii=False)
        for privado in ("4.1", "K-22", "vigilante", "comision", "Av. Altozano"):
            self.assertNotIn(privado, texto)
        self.assertEqual(d["precio"], "$4,500,000 MXN")
        self.assertEqual(d["mantenimiento"], "$2,500 al mes")
        self.assertIn("Alberca", d["amenidades"])
        self.assertIn("no público", detalle(DEPA)["precio"])

    def test_agenda_solo_horas_ocupadas(self):
        db = _Db(tareas=[{"fecha_entrega": "2026-12-05T17:00:00+00:00", "titulo": "Visita con Lorena"}])
        r = asyncio.run(agenda("u1", {"desde": "2026-12-05", "dias": 2}, {"zona_horaria": "America/Mexico_City"},
                               sb_get=db.sb_get, ahora=datetime(2026, 12, 4, 18, tzinfo=timezone.utc)))
        self.assertEqual(r["ocupados_cada_uno_aprox_1_hora"], ["2026-12-05 11:00"])
        self.assertNotIn("Lorena", json.dumps(r, ensure_ascii=False))

    def test_sin_dueno_no_hay_herramientas(self):
        correr = ejecutor(None, {}, sb_get=_Db().sb_get, log=_Log())
        self.assertIn("error", asyncio.run(correr("buscar_inmuebles", {})))


def _tool_use_anthropic(nombre, args):
    return _Resp(200, {"stop_reason": "tool_use", "content": [
        {"type": "text", "text": "Déjame revisar."},
        {"type": "tool_use", "id": "tu1", "name": nombre, "input": args}]})


class Conversacion(unittest.TestCase):
    def test_claude_consulta_y_luego_contesta(self):
        h = _Httpx([_tool_use_anthropic("ver_inmueble", {"id": "p1"}),
                    _Resp(200, {"content": [{"type": "text", "text": json.dumps(RESPUESTA)}]})])
        vistos = []

        async def ejecutar(nombre, args):
            vistos.append((nombre, args))
            return json.dumps(detalle(CASA))
        status, texto, _ = asyncio.run(conversar(
            {"proveedor": "anthropic", "llave": "k", "modelo": "m"}, "sys", [{"role": "user", "content": "¿alberca?"}],
            500, httpx=h, herramientas=[{"name": "ver_inmueble", "description": "d", "input_schema": {}}],
            ejecutar=ejecutar))
        self.assertEqual(json.loads(texto)["reply"], RESPUESTA["reply"])
        self.assertEqual(vistos, [("ver_inmueble", {"id": "p1"})])
        segunda = h.llamadas[1][2]["messages"]
        self.assertEqual(segunda[-1]["content"][0]["type"], "tool_result")
        self.assertIn("Alberca", segunda[-1]["content"][0]["content"])

    def test_chatgpt_consulta_y_luego_contesta(self):
        llamada = {"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "buscar_inmuebles",
                                                          "arguments": json.dumps({"zona": "Altozano"})}}]}}]}
        h = _Httpx([_Resp(200, llamada), _Resp(200, {"choices": [{"message": {"content": json.dumps(RESPUESTA)}}]})])

        async def ejecutar(nombre, args):
            return json.dumps({"resultados": [{"id": "p1"}]})
        status, texto, _ = asyncio.run(conversar(
            {"proveedor": "openai", "llave": "k", "modelo": "gpt-5-mini"}, "sys", [{"role": "user", "content": "hola"}],
            500, httpx=h, herramientas=[{"name": "buscar_inmuebles", "description": "d", "input_schema": {}}],
            ejecutar=ejecutar))
        self.assertEqual(json.loads(texto)["reply"], RESPUESTA["reply"])
        mensajes = h.llamadas[1][2]["messages"]
        self.assertEqual(mensajes[-1], {"role": "tool", "tool_call_id": "c1", "content": '{"resultados": [{"id": "p1"}]}'})
        self.assertEqual(h.llamadas[0][2]["tools"][0]["function"]["name"], "buscar_inmuebles")

    def test_en_la_ultima_ronda_ya_no_puede_consultar(self):
        h = _Httpx([_tool_use_anthropic("ver_agenda", {})] * 2 +
                   [_Resp(200, {"content": [{"type": "text", "text": json.dumps(RESPUESTA)}]})])

        async def ejecutar(nombre, args):
            return "{}"
        asyncio.run(conversar({"proveedor": "anthropic", "llave": "k", "modelo": "m"}, "s",
                              [{"role": "user", "content": "x"}], 100, httpx=h,
                              herramientas=[{"name": "ver_agenda", "description": "d", "input_schema": {}}],
                              ejecutar=ejecutar, max_rondas=2))
        self.assertEqual([c[2]["tool_choice"]["type"] for c in h.llamadas], ["auto", "auto", "none"])

    def test_el_cerebro_usa_las_herramientas_cuando_hay_dueno(self):
        h = _Httpx([_tool_use_anthropic("buscar_inmuebles", {"caracteristica": "alberca"}),
                    _Resp(200, {"content": [{"type": "text", "text": json.dumps(RESPUESTA)}]})])
        db = _Db([CASA])
        import routers.whatsapp_brain as brain
        r = asyncio.run(brain._recepcion2_responde_core(
            [{"role": "user", "content": "¿Tienes casas con alberca?"}], "ctx", {"nombre": "Chava"}, {},
            **_deps(h),
            ejecutar_herramienta=ejecutor("u1", {}, sb_get=db.sb_get, log=_Log())))
        self.assertEqual(r["reply"], RESPUESTA["reply"])
        self.assertIn("HERRAMIENTAS", h.llamadas[0][2]["system"])
        self.assertEqual(db.consultas[0][1]["user_id"], "eq.u1")


    def test_si_contesta_en_prosa_pide_el_formato_y_no_se_apaga(self):
        prosa = "¡Hola! Qué bonita casa, ¿me compartes la ubicación?"
        h = _Httpx([_Resp(200, {"content": [{"type": "text", "text": prosa}]}),
                    _Resp(200, {"content": [{"type": "text", "text": json.dumps(RESPUESTA)}]})])
        import routers.whatsapp_brain as brain
        r = asyncio.run(brain._recepcion2_responde_core(
            [{"role": "user", "content": "Tiene 100 metros y cuesta $400,000"}], "ctx", {"nombre": "Chava"}, {},
            **_deps(h)))
        self.assertEqual(r["reply"], RESPUESTA["reply"])
        self.assertIn("formato", h.llamadas[1][2]["messages"][-1]["content"])

    def test_si_ni_reparando_trae_json_usa_la_prosa(self):
        prosa = "Claro, déjame revisarlo y te aviso."
        h = _Httpx([_Resp(200, {"content": [{"type": "text", "text": prosa}]})] * 2)
        import routers.whatsapp_brain as brain
        r = asyncio.run(brain._recepcion2_responde_core(
            [{"role": "user", "content": "hola"}], "ctx", {"nombre": "Chava"}, {}, **_deps(h)))
        self.assertEqual(r["reply"], prosa)


def _deps(h):
    from routers.whatsapp_training import (
        TRAINING_DEFAULTS, _calificacion_para_prompt, _conocimiento_para_prompt, _reglas_para_prompt,
    )

    async def nada(*a, **k):
        return None
    return dict(TRAINING_DEFAULTS=TRAINING_DEFAULTS, _fmt_fecha_larga=lambda d: "hoy", _hora_local=lambda z: None,
                _calificacion_para_prompt=_calificacion_para_prompt, _reglas_para_prompt=_reglas_para_prompt,
                _conocimiento_para_prompt=_conocimiento_para_prompt, httpx=h,
                asyncio=type("A", (), {"sleep": staticmethod(nada)}), json=json,
                ANTHROPIC_BASE="https://api.anthropic.com/v1", ANTHROPIC_API_KEY="sk-broquer", WA2_MODEL="claude-x",
                log=_Log())


if __name__ == "__main__":
    unittest.main()


class EasyBrokerEnVivo(unittest.TestCase):
    LISTA = [
        {"public_id": "EB-AA1", "title": "Casa con alberca en Tres Marías", "property_type": "Casa",
         "location": "Tres Marías, Morelia, Michoacán", "bedrooms": 4, "bathrooms": 3, "construction_size": 300,
         "operations": [{"type": "sale", "amount": 6500000, "currency": "mxn"}]},
        {"public_id": "EB-BB2", "title": "Depa en renta", "property_type": "Departamento",
         "location": "Juriquilla, Querétaro", "bedrooms": 2,
         "operations": [{"type": "rental", "amount": 18000, "currency": "MXN"}]},
        {"public_id": "EB-CC3", "title": "Casa barata", "property_type": "Casa", "location": "Centro, Morelia",
         "bedrooms": 2, "show_prices": False, "operations": [{"type": "sale", "amount": 1500000}]},
    ]
    DETALLE = {"public_id": "EB-AA1", "title": "Casa con alberca", "status": "published",
               "property_type": "Casa", "location": {"name": "Tres Marías, Morelia", "street": "Calle Secreta 5"},
               "operations": [{"type": "sale", "amount": 6500000, "currency": "MXN"}], "description": "Vista al lago.",
               "features": [{"name": "Alberca"}, "Jardín"], "key_code": "LLAVE-9", "internal_id": "INT-77",
               "agent": {"full_name": "Pepe", "email": "pepe@x.com"}, "expenses": 3000,
               "public_url": "https://www.easybroker.com/mx/inmueble/EB-AA1"}

    def _ejecutor(self, propias=()):
        from routers.whatsapp_herramientas_eb import ejecutor_con_eb
        llamadas = []

        async def eb_get(ruta, params):
            llamadas.append((ruta, params))
            if ruta == "/properties":
                return {"content": self.LISTA, "pagination": {"next_page": None}}
            return self.DETALLE if ruta == "/properties/EB-AA1" else None

        class Db(_Db):
            async def sb_get(s, tabla, params):
                s.consultas.append((tabla, params))
                if tabla == "propiedades" and "eb_public_id" in params:
                    return [{"id": b, "eb_public_id": e} for e, b in propias if e in params["eb_public_id"]]
                return await super().sb_get(tabla, params)
        db = Db([dict(CASA, eb_public_id="EB-BB2")] if propias else [])
        return ejecutor_con_eb("u1", {}, sb_get=db.sb_get, log=_Log(), eb_get=eb_get), llamadas

    def test_busca_solo_publicadas_y_filtra(self):
        correr, llamadas = self._ejecutor()
        r = json.loads(asyncio.run(correr("buscar_en_easybroker", {"operacion": "venta", "zona": "tres marias",
                                                                    "recamaras_min": 3})))
        self.assertEqual([x["id"] for x in r["resultados"]], ["EB-AA1"])
        self.assertEqual(r["resultados"][0]["precio"], "$6,500,000 MXN")
        self.assertIn(("search[statuses][]", "published"), llamadas[0][1])
        r = json.loads(asyncio.run(correr("buscar_en_easybroker", {"operacion": "venta", "precio_max": 2000000})))
        self.assertEqual(r["resultados"][0]["precio"], "precio no público (el asesor lo da directamente)")

    def test_si_ya_esta_en_broquer_da_su_id(self):
        correr, _ = self._ejecutor(propias=[("EB-BB2", "p1")])
        r = json.loads(asyncio.run(correr("buscar_en_easybroker", {"operacion": "renta"})))
        self.assertEqual(r["resultados"][0]["id_broquer"], "p1")

    def test_detalle_en_vivo_sin_datos_privados(self):
        correr, _ = self._ejecutor()
        texto = asyncio.run(correr("ver_inmueble", {"id": "EB-AA1"}))
        for privado in ("LLAVE-9", "INT-77", "Pepe", "pepe@", "Calle Secreta"):
            self.assertNotIn(privado, texto)
        d = json.loads(texto)
        self.assertEqual(d["amenidades"], ["Alberca", "Jardín"])
        self.assertEqual(d["liga"], "https://www.easybroker.com/mx/inmueble/EB-AA1")
        self.assertEqual(d["mantenimiento"], "$3,000 al mes")

    def test_las_demas_herramientas_siguen_igual(self):
        correr, llamadas = self._ejecutor()
        self.assertIn("error", json.loads(asyncio.run(correr("ver_inmueble", {"id": "p9"}))))
        self.assertEqual(llamadas, [])
        nombres = [d["name"] for d in correr.definiciones]
        self.assertEqual(nombres[-1], "buscar_en_easybroker")
        self.assertIn("liga", correr.reglas)

    def test_sin_llave_de_easybroker_no_aparece(self):
        from unittest import mock

        from routers.whatsapp_herramientas_eb import herramientas_de

        async def sin_llave(_):
            return None
        with mock.patch("routers.easybroker_config.get_eb_key_for_user", sin_llave):
            correr = asyncio.run(herramientas_de("u1", {}, sb_get=_Db().sb_get, log=_Log()))
        self.assertFalse(hasattr(correr, "definiciones"))
        self.assertIsNone(asyncio.run(herramientas_de(None, {}, sb_get=_Db().sb_get, log=_Log())))
