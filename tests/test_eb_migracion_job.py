"""Migración persistente de punta a punta contra una base en memoria:
reanudable tras un corte (redeploy), idempotente, un solo trabajador a la vez,
y reporte que cuadra 1 a 1."""
from __future__ import annotations

import asyncio
import copy
import itertools
import json
import re
import unittest
import uuid
from unittest import mock

import httpx

from core import eb_migracion_job as J
from core.eb_migracion_reporte import a_texto


# ── Supabase de juguete ─────────────────────────────────────────────────────

def _valor(v):
    v = v.strip()
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] == '"' else v


def _campo(fila, col):
    if "->" in col:   # payload->property->>mls
        partes = re.split(r"->>?", col)
        x = fila.get(partes[0])
        for p in partes[1:]:
            x = (x or {}).get(p) if isinstance(x, dict) else None
        return "true" if x is True else "false" if x is False else x
    return fila.get(col)


def _cumple(fila, col, expr):
    x = _campo(fila, col)
    if expr == "not.is.null":
        return x is not None
    if expr == "is.null":
        return x is None
    if expr == "is.true":
        return x is True
    if expr == "not.is.true":
        return x is not True
    op, _, v = expr.partition(".")
    if op == "eq":
        return str(x) == _valor(v) if x is not None else False
    if op == "in":
        return str(x) in {_valor(p) for p in v.strip("()").split(",")}
    if op == "gt":
        return x is not None and str(x) > _valor(v)
    if op == "lt":
        return x is not None and str(x) < _valor(v)
    raise AssertionError(f"filtro no soportado: {col}={expr}")


def _filtrar(filas, params):
    out = []
    for f in filas:
        ok = True
        for col, expr in params.items():
            if col in ("select", "order", "limit", "offset", "on_conflict"):
                continue
            if col == "or":
                partes = re.findall(r'([a-z_]+)\.((?:not\.)?is\.null|[a-z]+\.(?:"[^"]*"|[^,)]*))', expr)
                ok = ok and any(_cumple(f, c, e) for c, e in partes)
            else:
                ok = ok and _cumple(f, col, expr)
        if ok:
            out.append(f)
    return out


class BaseFalsa(J.Db):
    PK = {"eb_migracion": ("org_id",), "eb_migracion_pasos": ("org_id", "paso"),
          "eb_paquete": ("org_id", "entidad", "eb_id"), "eb_paquete_manifiesto": ("org_id", "entidad", "clave")}

    def __init__(self):
        self.t: dict[str, list[dict]] = {}
        self.escrituras = 0

    def tabla(self, n):
        return self.t.setdefault(n, [])

    async def get(self, tabla, params, **kw):
        filas = _filtrar(self.tabla(tabla), params)
        if params.get("order"):
            col, _, dir_ = params["order"].partition(".")
            filas = sorted(filas, key=lambda f: str(f.get(col) or ""), reverse=dir_.startswith("desc"))
        off = int(params.get("offset", 0))
        lim = int(params["limit"]) if "limit" in params else None
        return copy.deepcopy(filas[off: off + lim if lim else None])

    async def post(self, tabla, filas, **kw):
        filas = filas if isinstance(filas, list) else [filas]
        for f in filas:
            self.tabla(tabla).append({"id": str(uuid.uuid4()), **copy.deepcopy(f)})
        self.escrituras += 1
        return []

    async def upsert(self, tabla, filas, *, conflict, prefer="", **kw):
        llaves = [list(f) for f in filas]
        assert all(k == llaves[0] for k in llaves), f"PostgREST: llaves distintas en el lote de {tabla}"
        if tabla == "propiedades":   # NOT NULL de la base real, sin valor por omisión
            for f in filas:
                nulas = [c for c in ("titulo", "tipo", "operacion", "precio", "user_id") if f.get(c) is None]
                if nulas:
                    raise httpx.HTTPStatusError("400 Bad Request: null " + ",".join(nulas),
                                                request=httpx.Request("POST", "https://x/propiedades"),
                                                response=httpx.Response(400))
        if tabla == "listas_items" and any(f.get("propiedad_id") is None for f in filas):
            raise httpx.HTTPStatusError("400 Bad Request: null propiedad_id", request=httpx.Request("POST", "https://x/listas_items"),
                                        response=httpx.Response(400))
        cols = conflict.split(",")
        out = []
        for f in filas:
            previa = next((x for x in self.tabla(tabla)
                           if all(x.get(c) is not None and x.get(c) == f.get(c) for c in cols)), None)
            if previa:
                if "ignore-duplicates" not in prefer:
                    previa.update(copy.deepcopy(f))
                out.append(copy.deepcopy(previa))
            else:
                nueva = {"id": str(uuid.uuid4()), **copy.deepcopy(f)}
                for k, v in {"estado": "pendiente", "cursor": {}, "paginas": 0, "conteos": {}}.items():
                    if tabla == "eb_migracion_pasos":
                        nueva.setdefault(k, v)
                self.tabla(tabla).append(nueva)
                out.append(copy.deepcopy(nueva))
        self.escrituras += 1
        return out

    async def patch(self, tabla, params, datos, **kw):
        filas = _filtrar(self.tabla(tabla), params)
        for f in filas:
            f.update(copy.deepcopy(datos))
        self.escrituras += 1
        return copy.deepcopy(filas)

    async def count(self, tabla, params, **kw):
        return len(_filtrar(self.tabla(tabla), params))


# ── EasyBroker de juguete ───────────────────────────────────────────────────

_PREF = {"published": "PU", "not_published": "NP", "reserved": "RS", "sold": "SO", "rented": "RN", "suspended": "SU"}
PROPS = {s: [{"public_id": f"EB-{_PREF[s]}{i}", "title": f"{s} {i}", "status": s,
              "agent": {"email": "marketing@gruponavarro.mx"}} for i in range(n)]
         for s, n in {"published": 60, "not_published": 3, "reserved": 1, "sold": 2, "rented": 1, "suspended": 4}.items()}
CONTACTOS = [{"id": 1000 + i, "full_name": f"Lead {i}", "status": ["Nuevo", "Contactado", "Propietario", "Sin estatus"][i % 4],
              "phones": [{"type": "Mobile", "phone": f"443{i:07d}"}], "created_at": "2026-01-01T00:00:00-06:00",
              "agent": {"email": "marketing@gruponavarro.mx"}} for i in range(70)]
# Dos contactos de EasyBroker con el mismo teléfono: en Cecil son dos (1 a 1).
CONTACTOS.append({"id": 9999, "full_name": "Gemelo", "status": "Nuevo", "phones": [{"phone": "4430000001"}]})


def respuesta(json_, status=200):
    return httpx.Response(status, json=json_, request=httpx.Request("GET", "https://api.easybroker.com/v1/x"))


class EasyBrokerFalso:
    def __init__(self):
        self.llamadas = 0
        self.fallar_en: set = set()

    async def __call__(self, ruta, params=None):
        self.llamadas += 1
        p = dict(params or {}) if not isinstance(params, list) else {}
        if isinstance(params, list):
            for k, v in params:
                p[k] = v
        if ruta in self.fallar_en:
            return respuesta({"error": "rate"}, 429)
        if ruta == "/properties":
            s = p.get("search[statuses][]")
            todos = PROPS.get(s, [])
            lim, pag = int(p.get("limit", 50)), int(p.get("page", 1))
            trozo = todos[(pag - 1) * lim: pag * lim]
            return respuesta({"content": trozo, "pagination": {"total": len(todos),
                                                               "next_page": pag + 1 if pag * lim < len(todos) else None}})
        if ruta.startswith("/properties/"):
            pid = ruta.rsplit("/", 1)[-1]
            return respuesta(next(x for v in PROPS.values() for x in v if x["public_id"] == pid))
        if ruta == "/contacts":
            s = p.get("search[statuses][]")
            todos = [c for c in CONTACTOS if not s or c["status"] == s]
            lim, pag = int(p.get("limit", 50)), int(p.get("page", 1))
            trozo = todos[(pag - 1) * lim: pag * lim]
            return respuesta({"content": [{"id": c["id"]} for c in trozo],
                              "pagination": {"total": len(todos), "next_page": pag + 1 if pag * lim < len(todos) else None}})
        if ruta.startswith("/contacts/"):
            cid = int(ruta.rsplit("/", 1)[-1])
            return respuesta(next(c for c in CONTACTOS if c["id"] == cid))
        raise AssertionError(ruta)


def paquete(db: BaseFalsa, org: str):
    def pon(entidad, regs, man):
        for r in regs:
            eb = J.eb_id_interes(r) if entidad == "interes" else str(r["id"])
            db.tabla("eb_paquete").append({"org_id": org, "entidad": entidad, "eb_id": eb, "payload": r})
        for k, v in man.items():
            db.tabla("eb_paquete_manifiesto").append({"org_id": org, "entidad": entidad, "clave": k, "total": v})

    tareas = [{"id": 500 + i, "name": f"Tarea {i}", "completed": i % 3 == 0, "completed_at": "2026-02-01T00:00:00-06:00" if i % 3 == 0 else None,
               "created_at": "2026-01-02T00:00:00-06:00", "assigned_to": "Nora Navarro", "created_by": "Nora Navarro",
               "contacts": [{"id": 1000 + i}], "properties": [{"public_id": "EB-PU1"}] if i % 2 else []} for i in range(450)]
    pon("tarea", tareas, {"total": 450, "pending": 300, "completed": 150})
    eventos = [{"id": 70000 + i, "event": "activity_created", "happened_at": "2026-03-01T00:00:00-06:00", "by": "Nora Navarro",
                "activity": {"type": "note", "body": f"nota {i}", "author": {"name": "Nora Navarro", "team_member": True}},
                "contacts": [{"id": 1000 + (i % 70)}], "properties": []} for i in range(30)]
    eventos.append({"id": 79999, "event": "contact_created", "contacts": [{"id": 1000}]})
    pon("evento", eventos, {"total": 31})
    ops = [{"id": 900 + i, "operation_type": "sale", "status": ["closed", "pending", "cancelled"][i % 3],
            "property": {"public_id": "EB-SO0"}, "total_commission": 1000.0 * i,
            "listing_agent": {"email": "marketing@gruponavarro.mx", "name": "Salva"}} for i in range(6)]
    ops.append({"id": 999, "operation_type": "rental", "status": "closed", "property": None,
                "external_property": {"id": "EXT-1", "title": "Fuera"}})
    pon("operacion", ops, {"total": 7, "closed": 3, "pending": 2, "cancelled": 2})
    intereses = [{"status": "offered", "comments": f"c{i}", "contact": {"id": 1000 + i},
                  "property": {"public_id": "EB-PU2", "mls": False}} for i in range(5)]
    intereses.append({"status": "interested", "contact": {"id": 1001}, "property": {"public_id": "MLS-1", "mls": True}})
    pon("interes", intereses, {"total": 6})
    pon("conversacion", [{"id": 1, "contact_id": 1003, "messages": [{"id": 1, "body": "hola"}, {"id": 2, "body": "adiós"}]}], {"total": 1})
    pon("lista", [{"id": 405086, "name": "Sra. Cristina", "properties": [{"public_id": "EB-PU3"}, {"public_id": "EB-OTRA"}]}], {"total": 1})
    for s in ("Nuevo", "Contactado", "Propietario", "Sin estatus"):
        db.tabla("eb_paquete_manifiesto").append({"org_id": org, "entidad": "contacto", "clave": s,
                                                   "total": sum(1 for c in CONTACTOS if c["status"] == s)})
    db.tabla("eb_paquete_manifiesto").append({"org_id": org, "entidad": "contacto", "clave": "total", "total": len(CONTACTOS)})


ORG, YO = "org-navarro", "u-cecil"
MAPA = {"por_email": {"marketing@gruponavarro.mx": "u-salva"}, "por_nombre": {"nora navarro": "u-nora"}}


class Contexto(J.Contexto):
    pass


def nuevo_ctx(db, eb):
    return J.Contexto(org_id=ORG, user_id=YO, eb_key="k", db=db, eb_get=eb, mapa_agentes=dict(MAPA))


class Corte(Exception):
    """Simula que el proceso muere (redeploy) a media página."""


def parches_db(db):
    """Las rutas viejas (guardar_contactos, ligar_propietarios…) usan
    core.database directo: se apuntan a la base falsa."""
    async def get_rows(t, p, **k):
        return await db.get(t, p)

    async def post_rows(t, f, **k):
        return await db.post(t, f)

    async def patch_rows(t, p, d, **k):
        return await db.patch(t, p, d)
    import routers.easybroker_contact_import as CI
    return [mock.patch.object(CI, "get_rows", get_rows), mock.patch.object(CI, "post_rows", post_rows),
            mock.patch.object(CI, "patch_rows", patch_rows),
            mock.patch("core.database.post_rows", post_rows),
            mock.patch("core.easybroker._EB_PAUSA_LOTE", 0)]


class MigracionPersistente(unittest.TestCase):
    def setUp(self):
        self.db = BaseFalsa()
        paquete(self.db, ORG)
        self.eb = EasyBrokerFalso()
        self.parches = parches_db(self.db)
        for p in self.parches:
            p.start()
        asyncio.run(J.Estado(self.db, ORG, "proc-1").crear_o_reanudar(YO))

    def tearDown(self):
        for p in reversed(self.parches):
            p.stop()

    def correr(self, dueno="proc-1", eb=None):
        async def no_dormir(_):
            return None
        return asyncio.run(J.correr(nuevo_ctx(self.db, eb or self.eb), J.Estado(self.db, ORG, dueno), dormir=no_dormir))

    def huella(self):
        tablas = ("propiedades", "contactos", "tareas", "tareas_contactos", "tareas_propiedades", "actividades",
                  "cierres", "contactos_propiedades", "listas_propiedades", "listas_items")
        return {t: len(self.db.tabla(t)) for t in tablas}

    def test_completa_y_cuadra_1_a_1(self):
        self.assertEqual(self.correr(), "terminada")
        db = self.db
        props = db.tabla("propiedades")
        self.assertEqual(len(props), 71)
        self.assertEqual(sum(1 for p in props if p["archivada"]), 4)
        self.assertTrue(all(p["estatus"] == "suspendida" for p in props if p["eb_estatus"] in ("suspended", "not_published")))
        cont = db.tabla("contactos")
        self.assertEqual(len(cont), 71)   # el gemelo de teléfono es su propio contacto
        lead = next(c for c in cont if c["eb_id"] == "1002")
        self.assertEqual((lead["tipo"], lead.get("estatus"), lead["asignado_a"]), ("arrendador", None, "u-salva"))
        self.assertEqual(next(c for c in cont if c["eb_id"] == "1003")["estatus"], "nuevo")   # Sin estatus
        tareas = db.tabla("tareas")
        self.assertEqual((len(tareas), sum(1 for t in tareas if t["completada"])), (450, 150))
        # Sólo existen 70 contactos: el resto de las ligas queda escrito en la tarea.
        self.assertEqual(len(db.tabla("tareas_contactos")), 70)
        self.assertIn("1100", next(t for t in tareas if t["eb_id"] == "600")["notas"])
        self.assertEqual(len(db.tabla("actividades")), 30 + 2)   # 30 notas + 2 mensajes del buzón
        cierres = db.tabla("cierres")
        self.assertEqual(len(cierres), 7)
        self.assertEqual(next(c for c in cierres if c["eb_id"] == "999")["propiedad_id"], None)
        self.assertEqual(len(db.tabla("contactos_propiedades")) - sum(
            1 for x in db.tabla("contactos_propiedades") if x.get("relacion") == "propietario"), 5)
        self.assertEqual(len(db.tabla("listas_items")), 1)   # EB-OTRA no está en Cecil
        rep = db.tabla("eb_migracion")[0]["reporte"]
        self.assertTrue(rep["cuadra"], a_texto(rep))
        intereses = next(r for r in rep["renglones"] if r["entidad"] == "intereses")
        self.assertEqual((intereses["easybroker"], intereses["excluidos"], intereses["cecil"]), (6, 1, 5))
        self.assertEqual(db.tabla("eb_migracion")[0]["estado"], "terminada")

    def test_las_tareas_se_asignan_por_el_correo_aunque_el_nombre_sea_otro(self):
        self.db.tabla("eb_paquete").append({"org_id": ORG, "entidad": "operacion", "eb_id": "x9", "payload": {
            "id": "x9", "operation_type": "sale", "status": "closed", "buyer_agent": {"name": "Yesica C", "email": "marketing@gruponavarro.mx"}}})
        self.db.tabla("eb_paquete").append({"org_id": ORG, "entidad": "tarea", "eb_id": "t9", "payload": {
            "id": "t9", "name": "z", "completed": False, "due": "2026-12-02", "assigned_to": "Yesica C", "created_by": "Nora Navarro"}})
        self.correr()
        t = next(t for t in self.db.tabla("tareas") if t["eb_id"] == "t9")
        self.assertEqual((t["asignado_a"], t["user_id"], t["fecha_entrega"]), ("u-salva", "u-nora", "2026-12-02T12:00:00-06:00"))

    def test_ficha_incompleta_no_tira_su_pagina(self):
        """El caso real: EB-IN5533, un borrador sin operación ni precio."""
        self.assertEqual(self.correr(), "terminada")
        paso = next(p for p in self.db.tabla("eb_migracion_pasos") if p["paso"] == "propiedades")
        self.assertIn({"id": "EB-NP0", "faltaba": ["tipo", "operacion", "precio"]}, paso["conteos"]["incompletas"])
        p = next(p for p in self.db.tabla("propiedades") if p["eb_public_id"] == "EB-NP0")
        self.assertEqual((p["tipo"], p["operacion"], p["precio"], p["operaciones"]), ("otro", "venta", 0, []))
        # Lo que se complete en Cecil no se pierde al repetir la migración.
        ops = [{"tipo": "renta", "precio": 9000, "moneda": "MXN", "unidad": "total"}]
        p.update({"tipo": "casa", "operacion": "renta", "precio": 9000, "operaciones": ops})
        asyncio.run(J.Estado(self.db, ORG, "proc-1").crear_o_reanudar(YO, reiniciar_pasos=("propiedades",)))
        self.assertEqual(self.correr(), "terminada")
        p = next(p for p in self.db.tabla("propiedades") if p["eb_public_id"] == "EB-NP0")
        self.assertEqual((p["tipo"], p["operacion"], p["precio"], p["operaciones"]), ("casa", "renta", 9000, ops))

    def test_solo_nombres_no_toca_nada_mas(self):
        self.assertEqual(self.correr(), "terminada")
        conts = [c for c in self.db.tabla("contactos") if c.get("eb_id")][:3]
        reales = [c["nombre"] for c in conts]
        conts[0].update(nombre="524430000000", etiquetas=["WhatsApp 2.0"], name_source=None)
        conts[1].update(nombre="APODO", etiquetas=["WhatsApp 2.0"], name_source="manual")
        conts[2].update(nombre="Corregido", etiquetas=["WhatsApp 2.0"], name_source=None)
        total = len(self.db.tabla("contactos"))
        next(p for p in self.db.tabla("eb_migracion_pasos") if p["paso"] == "contactos").update(
            estado="pendiente", cursor={"solo_nombres": ""})
        self.db.tabla("eb_migracion")[0].update(estado="en_curso", lease_hasta=None)
        antes = self.eb.llamadas
        self.assertEqual(self.correr(eb=self.eb), "terminada")
        self.assertEqual([c["nombre"] for c in conts], [reales[0], "APODO", "Corregido"])
        self.assertEqual((len(self.db.tabla("contactos")), self.eb.llamadas - antes), (total, 1))

    def test_corte_a_media_migracion_se_reanuda_sin_duplicar(self):
        # El proceso muere después de varias páginas de tareas (redeploy).
        original = J.paso_tareas
        llamadas = itertools.count()

        async def tareas_que_mueren(ctx, cursor):
            if next(llamadas) == 1:
                raise Corte()
            return await original(ctx, cursor)

        pasos = [(n, tareas_que_mueren if n == "tareas" else f) for n, f in J.PASOS]
        with mock.patch.object(J, "PASOS", pasos), self.assertRaises(Corte):
            self.correr()
        pasos_db = {p["paso"]: p for p in self.db.tabla("eb_migracion_pasos")}
        self.assertEqual(pasos_db["propiedades"]["estado"], "terminado")
        self.assertEqual(pasos_db["tareas"]["cursor"], {"despues": "699"})   # 1a página (200) guardada
        self.assertEqual(len(self.db.tabla("tareas")), 200)
        # Tras el redeploy: un proceso nuevo, sin nada en memoria, lo retoma.
        self.db.tabla("eb_migracion")[0].update({"estado": "en_curso", "lease_hasta": None})
        llamadas_eb = self.eb.llamadas
        self.assertEqual(self.correr(dueno="proc-2", eb=self.eb), "terminada")
        self.assertEqual(len(self.db.tabla("tareas")), 450)
        # No relee propiedades ni contactos ya hechos (serían >140 llamadas):
        # sólo los conteos del reporte.
        self.assertLess(self.eb.llamadas - llamadas_eb, 40)
        self.assertTrue(self.db.tabla("eb_migracion")[0]["reporte"]["cuadra"])

    def test_repetir_todo_es_idempotente(self):
        self.correr()
        antes = self.huella()
        asyncio.run(J.Estado(self.db, ORG, "proc-1").crear_o_reanudar(YO, reiniciar_pasos=tuple(J.NOMBRES_PASOS)))
        self.assertEqual(self.correr(), "terminada")
        self.assertEqual(self.huella(), antes)
        self.assertTrue(self.db.tabla("eb_migracion")[0]["reporte"]["cuadra"])

    def test_un_solo_trabajador_a_la_vez(self):
        e1, e2 = J.Estado(self.db, ORG, "proc-1"), J.Estado(self.db, ORG, "proc-2")
        self.assertTrue(asyncio.run(e1.tomar_lease()))
        self.assertFalse(asyncio.run(e2.tomar_lease()))
        self.assertEqual(self.correr(dueno="proc-2"), "perdida")
        # Lease vencido (el proceso 1 murió): el 2 lo toma.
        self.db.tabla("eb_migracion")[0]["lease_hasta"] = "2000-01-01T00:00:00+00:00"
        self.assertTrue(asyncio.run(e2.tomar_lease()))

    def esperar_turno(self, al_tercer_intento):
        """proc-2 arranca con el lease de proc-1 vigente, como en un redeploy."""
        self.assertTrue(asyncio.run(J.Estado(self.db, ORG, "proc-1").tomar_lease()))
        esperas = []

        async def dormir(s):
            esperas.append(s)
            self.assertLess(len(esperas), 10, "no deja de esperar")
            if len(esperas) == 3:
                self.db.tabla("eb_migracion")[0].update(al_tercer_intento)
        r = asyncio.run(J.correr_hasta_terminar(nuevo_ctx(self.db, self.eb), J.Estado(self.db, ORG, "proc-2"),
                                                dormir=dormir))
        return r, esperas

    def test_tras_un_redeploy_espera_a_que_venza_el_turno(self):
        r, esperas = self.esperar_turno({"lease_hasta": "2000-01-01T00:00:00+00:00"})
        self.assertEqual((r, esperas), ("terminada", [J.ESPERA_TURNO] * 3))
        self.assertEqual(len(self.db.tabla("propiedades")), 71)

    def test_si_la_pausan_deja_de_esperar(self):
        r, esperas = self.esperar_turno({"estado": "pausada"})
        self.assertEqual((r, len(esperas)), ("perdida", 3))
        self.assertEqual(self.db.tabla("propiedades"), [])

    def test_429_sostenido_guarda_avance_y_se_retoma(self):
        self.eb.fallar_en = {"/contacts"}
        self.assertEqual(self.correr(), "error")
        m = self.db.tabla("eb_migracion")[0]
        self.assertEqual(m["estado"], "error")
        self.assertIn("retomar", m["error"])
        pasos_db = {p["paso"]: p for p in self.db.tabla("eb_migracion_pasos")}
        self.assertEqual((pasos_db["propiedades"]["estado"], pasos_db["contactos"]["estado"]), ("terminado", "error"))
        self.eb.fallar_en = set()
        asyncio.run(J.Estado(self.db, ORG, "proc-1").crear_o_reanudar(YO))
        self.assertEqual(self.correr(), "terminada")
        self.assertEqual(len(self.db.tabla("propiedades")), 71)

    def test_reporte_detecta_lo_que_falta(self):
        # Se perdieron tareas en el paquete: el manifiesto dice 450 y sólo hay 449.
        self.db.t["eb_paquete"] = [p for p in self.db.tabla("eb_paquete") if p["eb_id"] != "777" and
                                    not (p["entidad"] == "tarea" and p["eb_id"] == "500")]
        self.correr()
        rep = self.db.tabla("eb_migracion")[0]["reporte"]
        self.assertFalse(rep["cuadra"])
        dif = {(r["entidad"], r["clave"]) for r in rep["diferencias"]}
        self.assertIn(("tareas", "total"), dif)
        self.assertIn("NO CUADRA", a_texto(rep))
        json.dumps(rep)   # se guarda como jsonb


if __name__ == "__main__":
    unittest.main()
