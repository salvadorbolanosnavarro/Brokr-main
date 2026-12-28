"""Extractor del conector de EasyBroker: corte adaptativo, cuadre, faltantes
anotados, reanudación sin duplicados, buzón y cliente MCP/OAuth."""
from __future__ import annotations

import asyncio
import hashlib
import base64
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import httpx

from core.eb_extractor import Almacen, Extractor, SPECS, id_interes
from core import eb_mcp_cliente as mcp

AGENTES = ["ana@x.mx", "beto@x.mx", "caro@x.mx"]
POR_PAGINA = {"search_tasks": 20, "search_history": 50, "search_contacts": 20, "search_transactions": 20,
              "search_property_interests": 20, "search_conversations": 20, "search_lists": 10,
              "get_conversation": 50, "search_team_members": 50}
LISTA = {"search_tasks": "tasks", "search_history": "events", "search_contacts": "contacts",
         "search_transactions": "transactions", "search_property_interests": "interests",
         "search_conversations": "conversations", "search_lists": "lists", "get_conversation": "activities",
         "search_team_members": "team_members"}


class Corte(Exception):
    pass


def _datos():
    d0 = date(2019, 3, 1)
    tareas = []
    for i in range(1500):  # repartidas en ~2 años
        dia = d0 + timedelta(days=i // 2)
        tareas.append({"id": 1000 + i, "name": f"t{i}", "created_at": f"{dia}T10:00:00-06:00",
                       "completed": i % 3 == 0, "assigned_to": AGENTES[i % 3], "category": None})
    # Un día saturado: 330 tareas el mismo día (se parte por estatus y agente).
    for i in range(330):
        tareas.append({"id": 9000 + i, "name": f"masiva{i}", "created_at": "2020-06-15T09:00:00-06:00",
                       "completed": i % 2 == 0, "assigned_to": AGENTES[i % 3], "category": None})
    eventos = [{"id": 50000 + i, "event": "activity_created", "happened_at": f"{d0 + timedelta(days=i // 5)}T08:00:00-06:00",
                "by": AGENTES[i % 3], "user": AGENTES[i % 3], "contacts": [{"id": 1 + i % 40}], "properties": []}
               for i in range(2000)]
    eventos.append({"id": 99999, "event": "conversation_summary", "happened_at": "2021-01-05T08:00:00-06:00",
                    "by": AGENTES[0], "user": AGENTES[0], "conversation_id": 777, "contacts": [{"id": 3}], "properties": []})
    contactos = [{"id": 1 + i, "full_name": f"c{i}", "generated_at": f"{d0 + timedelta(days=i)}T00:00:00-06:00",
                  "status": ["Nuevo", "Activo", "Basura"][i % 3], "assigned_to": {"email": AGENTES[i % 3]}}
                 for i in range(400)]
    operaciones = [{"id": 70 + i, "status": ["closed", "pending", "cancelled"][i % 3], "operation_type": "sale",
                    "created_at": f"{d0 + timedelta(days=i * 3)}T00:00:00-06:00"} for i in range(150)]
    intereses = [{"status": "interested", "comments": f"x{i}", "created_at": f"{d0 + timedelta(days=i)}T00:00:00-06:00",
                  "contact": {"id": 1 + i % 400}, "property": {"public_id": f"EB-A{i}"}} for i in range(300)]
    convs = [{"id": 500 + i, "contact_id": 1 + i, "view": "agency" if i % 4 else "archived",
              "assigned_to": AGENTES[i % 3], "kind": "lead"} for i in range(260)]
    listas = [{"id": 1, "name": "Polanco"}, {"id": 2, "name": "Roma"}]
    return {"tareas": tareas, "eventos": eventos, "contactos": contactos, "operaciones": operaciones,
            "intereses": intereses, "convs": convs, "listas": listas}


def _f(r: dict, campo: str) -> date:
    return date.fromisoformat(r[campo][:10])


class EasyBrokerFalso:
    def __init__(self, datos=None, cortar_en: int | None = None):
        self.d = datos or _datos()
        self.llamadas: list[tuple[str, dict]] = []
        self.cortar_en = cortar_en

    def _rango(self, filas, campo, args, desde="from", hasta="to", hasta_exclusivo=False):
        if args.get(desde):
            filas = [r for r in filas if _f(r, campo) >= date.fromisoformat(args[desde])]
        if args.get(hasta):
            h = date.fromisoformat(args[hasta])
            filas = [r for r in filas if (_f(r, campo) < h if hasta_exclusivo else _f(r, campo) <= h)]
        return filas

    async def __call__(self, herramienta: str, args: dict) -> dict:
        assert not any(k.startswith("_") for k in args), args
        self.llamadas.append((herramienta, args))
        if self.cortar_en is not None and len(self.llamadas) > self.cortar_en:
            raise Corte()
        d = self.d
        if herramienta == "search_team_members":
            filas = [{"email": e, "name": e} for e in AGENTES]
        elif herramienta == "search_tasks":
            filas = d["tareas"]
            st = args.get("status", "pending")
            if st == "pending":
                filas = [r for r in filas if not r["completed"]]
            elif st == "completed":
                filas = [r for r in filas if r["completed"]]
            if args.get("date_type") == "created":
                filas = self._rango(filas, "created_at", args)
            if args.get("assigned_to"):
                filas = [r for r in filas if r["assigned_to"] == args["assigned_to"]]
            if args.get("category"):
                filas = [r for r in filas if r["category"] == args["category"]]
        elif herramienta == "search_history":
            filas = self._rango(d["eventos"], "happened_at", args)
            if args.get("user"):
                filas = [r for r in filas if r["user"] == args["user"]]
            if args.get("category"):
                filas = []
        elif herramienta == "search_contacts":
            filas = self._rango(d["contactos"], "generated_at", args, "created_after", "created_before", True)
            if args.get("status"):
                filas = [r for r in filas if r["status"] in args["status"]]
            if args.get("assigned_to"):
                filas = [r for r in filas if (r["assigned_to"] or {}).get("email") == args["assigned_to"]]
        elif herramienta == "search_transactions":
            filas = self._rango(d["operaciones"], "created_at", args)
            if args.get("status"):
                filas = [r for r in filas if r["status"] == args["status"]]
        elif herramienta == "search_property_interests":
            filas = self._rango(d["intereses"], "created_at", args)
        elif herramienta == "search_lists":
            filas = d["listas"]
        elif herramienta == "search_conversations":
            vista = args.get("view", "agency")
            filas = [c for c in d["convs"] if c["view"] == vista]
            if args.get("assigned_to"):
                filas = [c for c in filas if c["assigned_to"] == args["assigned_to"]]
            if args.get("source") == "agents":
                filas = []
            filas = sorted(filas, key=lambda c: c["id"], reverse=args.get("order") != "asc")
        elif herramienta == "get_conversation":
            cid = args["conversation_id"]
            filas = [{"id": f"{cid}-{k}", "body": f"hola {k}"} for k in range(3)]
            return {"total_count": 3, "page": 1, "total_pages": 1, "activities": filas,
                    **({"contact_id": 3} if cid == 777 else {})}
        else:
            raise AssertionError(herramienta)
        pp = POR_PAGINA[herramienta]
        page = int(args.get("page") or 1)
        assert page <= 5, "el conector no da más de 5 páginas"
        total = len(filas)
        return {"total_count": total, "page": page, "total_pages": max(1, -(-total // pp)),
                LISTA[herramienta]: filas[(page - 1) * pp: page * pp]}


def correr(coro):
    return asyncio.run(coro)


class Extraccion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ruta = Path(self.tmp.name) / "x.sqlite"

    def tearDown(self):
        self.tmp.cleanup()

    def todo(self, eb, al):
        async def go():
            x = Extractor(eb, al)
            await x.cargar_agentes()
            await x.controles()
            for ent in ("contacto", "tarea", "evento", "operacion", "interes"):
                await x.entidad(ent, date(2018, 1, 1), date(2022, 12, 31))
            await x.listas()
            await x.conversaciones()
            return x
        return correr(go())

    def test_trae_todo_y_cuadra_con_los_totales(self):
        eb, al = EasyBrokerFalso(), Almacen(self.ruta)
        x = self.todo(eb, al)
        d = eb.d
        self.assertEqual(al.contar("tarea"), len(d["tareas"]))          # incluido el día de 330
        self.assertEqual(al.contar("evento"), len(d["eventos"]))
        self.assertEqual(al.contar("contacto"), len(d["contactos"]))
        self.assertEqual(al.contar("operacion"), len(d["operaciones"]))
        self.assertEqual(al.contar("interes"), len(d["intereses"]))
        self.assertEqual(al.contar("lista"), 2)
        self.assertEqual(al.contar("conversacion"), len(d["convs"]) + 1)  # +1 que solo está en el historial
        self.assertEqual(al.faltantes(), [])
        r = x.resumen()
        for ent in ("tarea", "evento", "contacto", "operacion", "interes"):
            self.assertEqual(r[ent]["faltan"], 0, ent)
        man = al.manifiestos()
        self.assertEqual(man[("tarea", "pending")] + man[("tarea", "completed")], man[("tarea", "total")])
        self.assertEqual(man[("contacto", "Basura")], sum(1 for c in d["contactos"] if c["status"] == "Basura"))
        # Mensajes leídos y contacto recuperado de la conversación del historial.
        conv = al.payload("conversacion", "777")
        self.assertEqual(len(conv["activities"]), 3)
        self.assertEqual(conv["contact_id"], 3)
        # El día saturado se partió por estatus y por agente, sin pasar de 5 páginas.
        partidas = [a for h, a in eb.llamadas if h == "search_tasks" and a.get("from") == "2020-06-15"
                    and a.get("assigned_to")]
        self.assertTrue(partidas)
        al.cerrar()

    def test_lo_que_no_se_puede_partir_queda_anotado(self):
        datos = _datos()
        for t in datos["tareas"]:
            if t["id"] >= 9000:
                t["assigned_to"], t["completed"] = AGENTES[0], True   # 330 iguales en un día
        eb, al = EasyBrokerFalso(datos), Almacen(self.ruta)

        async def go():
            x = Extractor(eb, al, agentes=AGENTES)
            await x.controles()
            await x.entidad("tarea", date(2018, 1, 1), date(2022, 12, 31))
            return x
        x = correr(go())
        falt = al.faltantes("tarea")
        self.assertEqual(len(falt), 1)
        esperado = sum(1 for t in datos["tareas"] if t["created_at"].startswith("2020-06-15")
                       and t["completed"] and t["assigned_to"] == AGENTES[0])
        self.assertGreaterEqual(esperado, 330)
        self.assertEqual((falt[0]["esperado"], falt[0]["obtenido"]), (esperado, 100))
        self.assertEqual(x.resumen()["tarea"]["faltan"], esperado - 100)   # visible, no en silencio
        al.cerrar()

    def test_si_se_corta_retoma_sin_duplicar(self):
        datos = _datos()
        eb1 = EasyBrokerFalso(datos, cortar_en=180)
        al = Almacen(self.ruta)
        with self.assertRaises(Corte):
            self.todo(eb1, al)
        parcial = al.contar("tarea") + al.contar("contacto")
        self.assertGreater(parcial, 0)
        al.cerrar()
        eb2, al2 = EasyBrokerFalso(datos), Almacen(self.ruta)      # otro proceso, mismo archivo
        self.todo(eb2, al2)
        self.assertEqual(al2.contar("tarea"), len(datos["tareas"]))
        self.assertEqual(al2.contar("contacto"), len(datos["contactos"]))
        self.assertEqual(al2.faltantes(), [])
        completo, otro = EasyBrokerFalso(datos), Almacen(Path(self.tmp.name) / "otro.sqlite")
        self.todo(completo, otro)
        otro.cerrar()
        self.assertLess(len(eb2.llamadas), len(completo.llamadas))  # no rehízo lo ya hecho
        al2.cerrar()

    def test_ids(self):
        self.assertEqual(id_interes({"contact": {"id": 5}, "property": {"public_id": "EB-1"}}), "5:EB-1")
        self.assertIsNone(id_interes({"contact": {}, "property": {"public_id": "EB-1"}}))
        self.assertEqual(SPECS["contacto"].fechas(date(2020, 1, 1), date(2020, 1, 31)),
                         {"created_after": "2020-01-01", "created_before": "2020-02-01"})


class ClienteMCPPruebas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.al = Almacen(Path(self.tmp.name) / "x.sqlite")

    def tearDown(self):
        self.al.cerrar()
        self.tmp.cleanup()

    def test_pkce_y_codigo(self):
        v, reto = mcp.pkce()
        esperado = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        self.assertEqual(reto, esperado)
        self.assertEqual(mcp.codigo_de("http://127.0.0.1:8765/callback?code=abc&state=s1", "s1"), "abc")
        with self.assertRaises(mcp.ErrorConector):
            mcp.codigo_de("http://127.0.0.1:8765/callback?code=abc&state=otro", "s1")

    def test_solo_lectura(self):
        cli = mcp.ClienteMCP(mcp.Credenciales(self.al))
        with self.assertRaises(mcp.ErrorConector):
            correr(cli.llamar("update_contact", {"id": 1}))
        correr(cli.cerrar())

    def test_flujo_completo_contra_servidor_simulado(self):
        vistos = {"rpc": [], "tokens": []}
        estado = {"llamadas": 0}

        def manejar(req: httpx.Request) -> httpx.Response:
            if req.url.path == "/oauth/clients":
                return httpx.Response(201, json={"client_id": "cid"})
            if req.url.path == "/oauth/token":
                form = dict(x.split("=", 1) for x in req.content.decode().split("&"))
                vistos["tokens"].append(form["grant_type"])
                n = len(vistos["tokens"])
                return httpx.Response(200, json={"access_token": f"tok{n}", "refresh_token": f"ref{n}", "expires_in": 3600})
            cuerpo = json.loads(req.content)
            vistos["rpc"].append((cuerpo["method"], req.headers.get("authorization"), req.headers.get("mcp-session-id")))
            if cuerpo["method"] == "initialize":
                return httpx.Response(200, json={"jsonrpc": "2.0", "id": cuerpo["id"], "result": {}},
                                      headers={"Mcp-Session-Id": "S1"})
            if cuerpo["method"] == "notifications/initialized":
                return httpx.Response(202)
            estado["llamadas"] += 1
            if estado["llamadas"] == 1:
                return httpx.Response(401)               # token vencido: renueva y reintenta
            if estado["llamadas"] == 2:
                return httpx.Response(429, headers={"retry-after": "1"})
            sse = "event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": cuerpo["id"], "result": {
                "content": [{"type": "text", "text": json.dumps({"total_count": 1, "tasks": [{"id": 1}]})}]}}) + "\n\n"
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

        async def go():
            http = httpx.AsyncClient(transport=httpx.MockTransport(manejar))
            cred = mcp.Credenciales(self.al)
            url = await mcp.url_autorizacion(http, cred)
            self.assertIn("code_challenge_method=S256", url)
            self.assertIn("client_id=cid", url)
            estado_oauth = cred.get()["estado"]
            await mcp.canjear(http, cred, mcp.codigo_de(f"{mcp.REDIRECT}?code=C&state={estado_oauth}", estado_oauth))
            self.assertIsNone(cred.get()["verificador"])          # el PKCE no se queda guardado
            esperas = []

            async def dormir(s):
                esperas.append(s)
            cli = mcp.ClienteMCP(cred, http=http, pausa=0, dormir=dormir)
            r = await cli.llamar("search_tasks", {"status": "all"})
            await cli.cerrar()
            return r, esperas
        r, esperas = correr(go())
        self.assertEqual(r["tasks"], [{"id": 1}])
        self.assertEqual(vistos["tokens"], ["authorization_code", "refresh_token"])
        self.assertTrue(any(e >= 1 for e in esperas))
        llamadas = [x for x in vistos["rpc"] if x[0] == "tools/call"]
        self.assertEqual(llamadas[-1][1], "Bearer tok2")
        self.assertEqual(llamadas[-1][2], "S1")

    def test_error_de_herramienta(self):
        with self.assertRaises(mcp.ErrorConector):
            mcp.contenido({"isError": True, "content": [{"type": "text", "text": "no"}]})
        self.assertEqual(mcp.contenido({"structuredContent": {"a": 1}}), {"a": 1})


if __name__ == "__main__":
    unittest.main()
