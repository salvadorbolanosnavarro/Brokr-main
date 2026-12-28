"""Importador de EasyBroker: comisión, colaboración, dirección, fecha de alta,
reimportación sin pisar Cecil y relleno de lo ya importado. Los datos tienen la
forma exacta de respuestas reales de GET /v1/properties/{id}."""
from __future__ import annotations

import asyncio
import copy
import re
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import eb_relleno
from core.catalogo_inmuebles import COLUMNAS_COMERCIALES
from core.eb_comercial import COLUMNAS_PROTEGIDAS, comision_sin_columna, leer_previos
from core.easybroker_mapping import _EB_LIMITE_PROPIEDADES, _EB_STATUS_DEFAULT, _EB_STATUS_MAP, _eb_to_brokr
from routers import easybroker_migration as M

ROOT = Path(__file__).resolve().parents[1]
ORG = "00000000-0000-0000-0000-0000000000a1"

# $50,000 fijos, exclusiva, comparte 50%.
FIJO = {"public_id": "EB-FIJO01", "title": "Terreno", "property_type": "Terreno", "created_at": "2026-11-10T22:00:00-06:00",
          "location": {"name": "Las Palmas, Morelia, Michoacán", "street": "Calle Ejemplo", "postal_code": "58000",
                       "exterior_number": None, "interior_number": None},
          "operations": [{"type": "sale", "amount": 600000, "currency": "MXN", "unit": "total",
                          "commission": {"type": "amount", "value": 50000, "currency": "MXN"}}],
          "exclusive": True, "share_commission": True, "shared_commission_percentage": 50}
# 3%, exclusiva sin indicar, número exterior aparte del módulo.
MODULO = {"public_id": "EB-MODULO", "title": "Casa", "property_type": "Casa en condominio", "created_at": "2026-01-30T14:00:00-06:00",
          "location": {"name": "Centro, Morelia, Michoacán", "street": "Fraccionamiento Los Ejemplos, módulo 70",
                       "postal_code": None, "exterior_number": "61", "interior_number": None},
          "operations": [{"type": "sale", "amount": 4000000, "currency": "MXN", "unit": "total",
                          "commission": {"type": "percentage", "value": "3.0"}}],
          "exclusive": None, "share_commission": True, "shared_commission_percentage": 50}
RENTA = {"public_id": "EB-RENTA1", "title": "Depa", "property_type": "Departamento", "created_at": "2026-07-27T14:00:00-06:00",
         "location": {"name": "Centro, Morelia, Michoacán"},
         "operations": [{"type": "rental", "amount": 7000, "currency": "MXN", "unit": "total", "commission": {"type": "months", "value": 1}}],
         "exclusive": None, "share_commission": False, "shared_commission_percentage": None}


def mapear(eb, **cambios):
    return _eb_to_brokr({**copy.deepcopy(eb), **cambios}, "u1")


def con_calle(calle, ext=None, inte=None):
    return mapear(MODULO, location={"name": "A, B, C", "street": calle, "exterior_number": ext, "interior_number": inte})


def direccion(f):
    return f["calle"], f["num_exterior"], f["num_interior"]


class NoComparte(unittest.TestCase):
    def test_false_sin_comision_capturada_es_no_indicado(self):
        op = {"type": "sale", "amount": 1, "currency": "MXN", "commission": {"type": "unspecified"}}
        self.assertIsNone(mapear(MODULO, operations=[op], share_commission=False)["comision_compartida"])
        self.assertIs(mapear(MODULO, share_commission=False)["comision_compartida"], False)


class NumeroDeRelleno(unittest.TestCase):
    def test_un_punto_no_es_numero(self):
        self.assertEqual(direccion(con_calle("Calle Ejemplo", ext=".", inte="-")), ("Calle Ejemplo", None, None))
        self.assertEqual(direccion(con_calle("Calle Ejemplo", ext="S/N")), ("Calle Ejemplo", "S/N", None))


class Comision(unittest.TestCase):
    def test_porcentaje(self):
        f = mapear(MODULO)
        self.assertEqual((f["comision_venta_pct"], f["comision_venta_monto"], f["comision_renta_meses"]), (3.0, None, None))

    def test_meses(self):
        f = mapear(RENTA)
        self.assertEqual((f["comision_renta_meses"], f["comision_renta_monto"], f["comision_venta_pct"]), (1.0, None, None))

    def test_monto_fijo(self):
        f = mapear(FIJO)
        self.assertEqual((f["comision_venta_monto"], f["comision_venta_moneda"], f["comision_venta_pct"]), (50000.0, "MXN", None))

    def test_venta_y_renta_guardan_cada_una_la_suya(self):
        f = mapear(MODULO, operations=[*RENTA["operations"], {"type": "sale", "amount": 1, "currency": "USD",
                                                             "commission": {"type": "amount", "value": 900}}])
        self.assertEqual((f["comision_renta_meses"], f["comision_venta_monto"], f["comision_venta_moneda"]), (1.0, 900.0, "USD"))

    def test_sin_indicar_no_inventa(self):
        for com in ({"type": "unspecified"}, None, {"type": "percentage", "value": None}, {"type": "amount", "value": "x"}):
            f = mapear(MODULO, operations=[{"type": "sale", "amount": 1, "currency": "MXN", "commission": com}])
            self.assertTrue(all(f[c] is None for c in COLUMNAS_PROTEGIDAS[:6]), com)

    def test_renta_en_porcentaje_se_avisa_y_no_se_convierte(self):
        ops = [{"type": "rental", "amount": 10000, "currency": "MXN", "commission": {"type": "percentage", "value": "50.0"}}]
        self.assertTrue(comision_sin_columna({"operations": ops}))
        f = mapear(RENTA, operations=ops)
        self.assertEqual((f["comision_renta_meses"], f["comision_venta_pct"]), (None, None))
        self.assertFalse(any(comision_sin_columna(p) for p in (FIJO, MODULO, RENTA, {})))


class Colaboracion(unittest.TestCase):
    def test_indicado(self):
        f = mapear(FIJO)
        self.assertEqual((f["comision_compartida"], f["comision_compartida_pct"], f["exclusiva"]), (True, 50.0, "si"))

    def test_no_comparte(self):
        f = mapear(RENTA, exclusive=False)
        self.assertEqual((f["comision_compartida"], f["comision_compartida_pct"], f["exclusiva"]), (False, None, "no"))

    def test_no_indicado(self):
        f = mapear(MODULO, share_commission=None)
        self.assertEqual((f["comision_compartida"], f["comision_compartida_pct"], f["exclusiva"]), (None, None, "no_indicado"))
        f = _eb_to_brokr({"public_id": "EB-0"}, "u1")
        self.assertEqual((f["comision_compartida"], f["exclusiva"]), (None, "no_indicado"))


class Direccion(unittest.TestCase):
    def test_eb_ve9197(self):
        self.assertEqual(direccion(mapear(MODULO)), ("Fraccionamiento Los Ejemplos, módulo 70", "61", None))

    def test_con_numeros_de_easybroker_la_calle_queda_completa(self):
        self.assertEqual(direccion(con_calle("Av. Patria 1234 int 5", "1234", "5")), ("Av. Patria 1234 int 5", "1234", "5"))
        self.assertEqual(direccion(con_calle("Torre Sol 3", None, "8B")), ("Torre Sol 3", None, "8B"))

    def test_sin_numeros_se_separan_del_texto(self):
        self.assertEqual(direccion(con_calle("Av. Madero 123")), ("Av. Madero", "123", None))
        self.assertEqual(direccion(con_calle("Av. Madero 123 int 4B")), ("Av. Madero", "123", "4B"))
        self.assertEqual(direccion(con_calle("Calle Ejemplo")), ("Calle Ejemplo", None, None))
        self.assertEqual(direccion(con_calle(None)), (None, None, None))

    def test_modulo_lote_o_nombre_de_calle_no_son_numero_exterior(self):
        for c in ("Fracc. Los Ejemplos, módulo 70", "Lote 4", "Calle 5", "Carretera a Pátzcuaro km 12", "Los Pinos-Lote 17",
                  "Los Pinos-Manzana 3-coto 22", "Los Pinos #60-interior 101"):
            self.assertEqual(direccion(con_calle(c)), (c, None, None))
        self.assertEqual(direccion(con_calle("Calzada Blokm 12")), ("Calzada Blokm", "12", None))
        self.assertEqual(direccion(con_calle("Torre 7 departamento 5B")), ("Torre 7", None, "5B"))


class Detalles(unittest.TestCase):
    CAMPOS = ("condiciones_compartir", "mantenimiento", "mantenimiento_incluido", "pisos_edificio", "m2_superficie_no_cubierta", "condicion")

    def ver(self, **eb):
        f = mapear(MODULO, **eb)
        return {c: f[c] for c in self.CAMPOS if f[c] not in (None, "no_indicado")}

    def test_se_guardan(self):
        self.assertEqual(self.ver(collaboration_notes=" Sujeto a verificación \n", maintenance_amount=750, maintenance_currency="MXN",
                                  rental_maintenance_included=False, floors=2, uncovered_space=22.87, conservation_state="excellent"),
                         {"condiciones_compartir": "Sujeto a verificación", "mantenimiento": 750, "mantenimiento_incluido": "no",
                          "pisos_edificio": 2, "m2_superficie_no_cubierta": 22.87, "condicion": "excelente"})
        self.assertEqual(self.ver(rental_maintenance_included=True), {"mantenimiento_incluido": "si"})

    def test_sin_indicar_no_inventa(self):
        self.assertEqual(self.ver(collaboration_notes=" ", maintenance_amount=None, expenses=None, floors=None,
                                  rental_maintenance_included=None, conservation_state=None, age="2015"), {})

    def test_mantenimiento(self):
        self.assertEqual(self.ver(expenses="4230.93"), {"mantenimiento": 4230.93})
        self.assertEqual(self.ver(expenses="7%", maintenance_amount=600), {"mantenimiento": 600})
        for texto in ("7%", "Por definir", "$36m2"):
            self.assertEqual(self.ver(expenses=texto), {})
        self.assertEqual(self.ver(maintenance_amount=100, maintenance_currency="USD"), {})

    def test_condicion(self):
        for edad, estado, espera in (("new_construction", None, "nuevo"), ("under_construction", "new", "en_construccion"),
                                     ("new_construction", "good", "bueno"), (None, "new", "nuevo"), (None, "otro", None)):
            self.assertEqual(mapear(MODULO, age=edad, conservation_state=estado)["condicion"], espera)

    def test_las_claves_existen_en_el_catalogo(self):
        from core.catalogo_inmuebles import CONDICIONES
        from core.eb_comercial import _CONSERVACION, _EDAD
        self.assertLessEqual({*_CONSERVACION.values(), *_EDAD.values()}, {c["key"] for c in CONDICIONES})

    def test_reimportar_no_pisa_y_llena_lo_vacio(self):
        eb = {**MODULO, "collaboration_notes": "Nueva", "maintenance_amount": 900, "floors": 3, "conservation_state": "new",
              "rental_maintenance_included": True, "uncovered_space": 5}
        prev = {"condiciones_compartir": "50%", "mantenimiento": 500, "pisos_edificio": 2, "condicion": "remodelar",
                "mantenimiento_incluido": "no", "m2_superficie_no_cubierta": 9}
        f = mapear(eb)
        M.fusionar_fase9(f, prev, {}, None)
        self.assertEqual({k: f[k] for k in prev}, prev)
        f = mapear(eb)
        M.fusionar_fase9(f, {"mantenimiento_incluido": "no_indicado"}, {}, None)
        self.assertEqual((f["mantenimiento_incluido"], f["mantenimiento"]), ("si", 900))


class FechaAlta(unittest.TestCase):
    def test_se_guarda_y_no_mueve_la_de_cecil(self):
        f = mapear(MODULO)
        self.assertEqual(f["fecha_alta"], "2026-01-30T14:00:00-06:00")
        self.assertNotIn("created_at", f)


class Reimportar(unittest.TestCase):
    def fusionar(self, eb, prev):
        f = mapear(eb)
        M.fusionar_fase9(f, prev, {}, None)
        return f

    def test_respeta_todo_lo_que_tiene_valor(self):
        prev = {"comision_venta_pct": 5, "comision_compartida": False, "exclusiva": "no", "calle": "Otra calle", "num_exterior": "9",
                "colonia": "Centro", "ciudad": "Pátzcuaro", "estado": "Mich.", "cp": "61600", "fecha_alta": "2020-01-01"}
        f = self.fusionar(FIJO, prev)
        self.assertEqual({k: f[k] for k in prev}, prev)
        # No queda un 5% junto con los $50,000, ni un % compartido en algo que no comparte.
        self.assertEqual((f["comision_venta_monto"], f["comision_venta_moneda"], f["comision_compartida_pct"]), (None, None, None))

    def test_un_monto_de_cecil_no_convive_con_el_porcentaje(self):
        f = self.fusionar(MODULO, {"comision_venta_monto": 80000, "comision_venta_moneda": "MXN"})
        self.assertEqual((f["comision_venta_monto"], f["comision_venta_pct"]), (80000, None))

    def test_cero_es_un_valor(self):
        self.assertEqual(self.fusionar(MODULO, {"comision_venta_pct": 0})["comision_venta_pct"], 0)

    def test_llena_lo_vacio(self):
        f = self.fusionar(FIJO, {"eb_public_id": "EB-FIJO01", "calle": "calle ejemplo", "exclusiva": "no_indicado", "comision_compartida": True})
        self.assertEqual((f["comision_venta_monto"], f["exclusiva"], f["comision_compartida_pct"], f["calle"]), (50000.0, "si", 50.0, "calle ejemplo"))

    def test_no_mezcla_dos_direcciones(self):
        f = self.fusionar(MODULO, {"calle": "Av. Camelinas", "colonia": "Chapultepec"})
        self.assertEqual(direccion(f), ("Av. Camelinas", None, None))
        f = self.fusionar(FIJO, {"colonia": "Chapultepec"})
        self.assertEqual((f["colonia"], f["cp"]), ("Chapultepec", None))
        f = self.fusionar(MODULO, {"calle": "Fraccionamiento Los Ejemplos, módulo 70"})
        self.assertEqual(f["num_exterior"], "61")


def error_http(status, texto=""):
    req = httpx.Request("GET", "https://x")
    return httpx.HTTPStatusError(str(status), request=req, response=httpx.Response(status, text=texto, request=req))


class ImportAll(unittest.TestCase):
    """La ruta completa, con EasyBroker y la base simulados."""

    def correr(self, previos, sin_columnas=False, falla=None):
        guardadas, lecturas = [], []

        async def get_rows(tabla, params, **kw):
            if tabla != "propiedades":
                return []
            lecturas.append(params)
            if falla:
                raise falla
            if sin_columnas and "fecha_alta" in params["select"]:
                raise error_http(400, "column propiedades.fecha_alta does not exist")
            return copy.deepcopy(previos) if params.get("org_id") == f"eq.{ORG}" else []

        async def upsert(tabla, filas, **kw):
            guardadas.extend(copy.deepcopy(filas))

        async def eb(client, url, headers, params=None, timeout=0):
            if url.endswith("/properties"):
                pub = ("search[statuses][]", "published") in params
                return httpx.Response(200, json={"content": [{"public_id": p["public_id"]} for p in (FIJO, MODULO)] if pub else []})
            return httpx.Response(200, json={p["public_id"]: p for p in (FIJO, MODULO)}[url.rsplit("/", 1)[1]])

        async def valor(v):
            return v
        deps = {"get_user_id_from_token": lambda r: valor("u1"), "get_eb_key_for_user": lambda u: valor("k"), "SUPABASE_URL": "x",
                "SUPABASE_SERVICE_KEY": "x", "_EB_STATUS_MAP": _EB_STATUS_MAP, "_EB_STATUS_DEFAULT": _EB_STATUS_DEFAULT,
                "_EB_LIMITE_PROPIEDADES": _EB_LIMITE_PROPIEDADES, "get_rows": get_rows, "_eb_get_reintentos": eb, "EB_BASE": "https://eb",
                "eb_headers": lambda k: {}, "get_org_id_for_user": lambda u: valor(ORG), "_eb_to_brokr": _eb_to_brokr, "_EB_LOTE": 8,
                "_EB_PAUSA_LOTE": 0, "_prog": lambda *a: None, "upsert_rows": upsert, "_migrar_fotos_org": None, "httpx": httpx,
                "asyncio": asyncio, "time": time}
        app = FastAPI()
        app.include_router(M.create_import_all_router(lambda: deps))
        with mock.patch.object(M, "map_org_agents", side_effect=RuntimeError("sin equipo")):
            r = TestClient(app).post("/easybroker/import-all", json={"fotos_diferidas": True})
        return r, {f["eb_public_id"]: f for f in guardadas}, lecturas

    def test_respeta_lo_que_importo_un_companero(self):
        r, g, lecturas = self.correr([{"eb_public_id": "EB-FIJO01", "comision_venta_pct": 6, "calle": "Mi calle"}])
        self.assertEqual((r.status_code, r.json()["errores"]), (200, []))
        self.assertNotIn("user_id", lecturas[0])
        self.assertEqual((g["EB-FIJO01"]["comision_venta_pct"], g["EB-FIJO01"]["comision_venta_monto"], g["EB-FIJO01"]["calle"]), (6, None, "Mi calle"))
        self.assertEqual(direccion(g["EB-MODULO"]), ("Fraccionamiento Los Ejemplos, módulo 70", "61", None))

    def test_si_no_puede_leer_cecil_no_escribe(self):
        r, g, _ = self.correr([], falla=error_http(500))
        self.assertEqual((r.status_code, g), (503, {}))

    def test_base_sin_migrar_sigue_importando(self):
        r, g, _ = self.correr([], sin_columnas=True)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(COLUMNAS_COMERCIALES & set(g["EB-MODULO"]))
        self.assertEqual(g["EB-MODULO"]["comision_venta_pct"], 3.0)


class BaseRelleno:
    def __init__(self, filas, editada=()):
        self.filas, self.editada, self.parches = {f["id"]: f for f in filas}, editada, []

    async def get(self, tabla, params, **kw):
        return copy.deepcopy(list(self.filas.values()))

    async def patch(self, tabla, params, datos, **kw):
        i = params["id"][3:]
        assert params["org_id"] == f"eq.{ORG}" and params["updated_at"] == f"eq.{self.filas[i]['updated_at']}"
        if i in self.editada:
            return []
        self.parches.append((i, datos))
        self.filas[i].update(datos)
        return [self.filas[i]]


class Relleno(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(eb_relleno, "_EB_PAUSA_LOTE", 0)
        p.start()
        self.addCleanup(p.stop)

    def filas(self):
        return [{"id": "1", "eb_public_id": "EB-FIJO01", "updated_at": "t1", "calle": "Calle Ejemplo", "colonia": "Centro", "ciudad": "Morelia",
                 "estado": "Michoacán", "exclusiva": "no_indicado", "comision_venta_pct": None},
                {"id": "2", "eb_public_id": "EB-MODULO", "updated_at": "t2", "calle": "Fraccionamiento Los Ejemplos, módulo",
                 "num_exterior": "70", "comision_venta_pct": 4, "comision_compartida": False, "exclusiva": "si"},
                {"id": "3", "eb_public_id": "EB-BORRADA", "updated_at": "t3"}]

    def correr(self, db, **kw):
        async def eb(ruta):
            p = {"EB-FIJO01": FIJO, "EB-MODULO": MODULO}.get(ruta.rsplit("/", 1)[1])
            return httpx.Response(200, json=p) if p else httpx.Response(404)
        return asyncio.run(eb_relleno.rellenar_org(ORG, eb, db, **kw))

    def test_por_omision_no_escribe(self):
        db = BaseRelleno(self.filas())
        rep = self.correr(db)
        self.assertEqual((db.parches, rep["ejecutado"], rep["aplicados"], len(rep["cambios"])), ([], False, 0, 2))
        self.assertEqual(rep["no_estan_en_easybroker"], ["EB-BORRADA"])

    def test_solo_llena_vacios(self):
        antes = {f["id"]: f for f in self.filas()}
        db = BaseRelleno(self.filas())
        self.correr(db, ejecutar=True)
        self.assertEqual(len(db.parches), 2)
        for i, datos in db.parches:
            self.assertLessEqual(set(datos), set(COLUMNAS_PROTEGIDAS))
            for c in datos:
                self.assertIn(antes[i].get(c), (None, "no_indicado"))
        uno, dos = db.filas["1"], db.filas["2"]
        self.assertEqual((uno["comision_venta_monto"], uno["exclusiva"], uno["colonia"], uno["updated_at"]), (50000.0, "si", "Centro", "t1"))
        self.assertNotIn("cp", uno)   # la colonia de Cecil es otra: su C.P. no aplica
        self.assertEqual((dos["comision_venta_pct"], dos["comision_compartida"], dos["num_exterior"]), (4, False, "70"))
        self.assertNotIn("comision_compartida_pct", dos)

    def test_repetirlo_no_cambia_nada(self):
        db = BaseRelleno(self.filas())
        self.correr(db, ejecutar=True)
        self.assertEqual(self.correr(db, ejecutar=True)["cambios"], [])

    def test_reporta_direccion_mal_separada_sin_tocarla(self):
        rep = self.correr(BaseRelleno(self.filas()))
        self.assertEqual(rep["direccion_mal_separada"], [{
            "id": "EB-MODULO", "cecil": ["Fraccionamiento Los Ejemplos, módulo", "70", None],
            "easybroker": ["Fraccionamiento Los Ejemplos, módulo 70", "61", None]}])

    def test_no_pisa_una_edicion_simultanea(self):
        rep = self.correr(BaseRelleno(self.filas(), editada=("1",)), ejecutar=True)
        self.assertEqual((rep["aplicados"], rep["cambiaron_mientras"]), (1, ["EB-FIJO01"]))


class Esquema(unittest.TestCase):
    def test_la_migracion_agrega_exactamente_las_columnas_nuevas(self):
        sql = (ROOT / "migracion-easybroker-comisiones.sql").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"add column if not exists (\w+)", sql)), set(COLUMNAS_COMERCIALES))
        self.assertNotRegex(sql.lower(), r"\n\s*(update|delete|drop)\b")

    def test_nada_de_comision_sale_en_sitios_publicos(self):
        from routers.sitios import COLUMNAS_PRIVADAS
        self.assertLessEqual({c for c in COLUMNAS_PROTEGIDAS if c.startswith("comision_") and c != "comision_compartida"}, set(COLUMNAS_PRIVADAS))
        self.assertIn("condiciones_compartir", COLUMNAS_PRIVADAS)

    def test_error_de_lectura_no_se_confunde_con_columna_faltante(self):
        async def get(*a, **k):
            raise error_http(503)
        with self.assertRaises(httpx.HTTPStatusError):
            asyncio.run(leer_previos(get, {}, ("eb_public_id",)))


if __name__ == "__main__":
    unittest.main()
