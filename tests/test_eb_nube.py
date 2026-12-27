"""Extracción de EasyBroker desde el servidor: cupo diario, reanudación tras un
corte, organización fija, sesión cifrada e importación por etapas."""
from __future__ import annotations

import asyncio
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from cryptography.fernet import Fernet

from core import eb_nube as N
from core import whatsapp_secrets
from core.eb_extractor import _partir
from core.eb_mcp_cliente import ErrorConector, SesionPerdida
from tests.test_eb_extractor import EasyBrokerFalso, _datos
from tests.test_eb_migracion_job import BaseFalsa

ORG, OTRA, YO = "org-gn", "org-otra", "u-1"
T0 = datetime(2026, 12, 28, 18, 0, tzinfo=timezone.utc)


class Cliente:
    def __init__(self, eb, cortar_en=None, error=None):
        self.eb, self.n, self.cortar_en, self.error = eb, 0, cortar_en, error

    async def llamar(self, h, args):
        self.n += 1
        if self.cortar_en and self.n > self.cortar_en:
            raise self.error
        return await self.eb(h, args)


class Nube(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(whatsapp_secrets, "_FERNET", Fernet(Fernet.generate_key()))
        p.start()
        self.addCleanup(p.stop)
        self.db = BaseFalsa()
        self.datos = _datos()
        self.importadas = []
        self.ahora = T0
        self.db.tabla("eb_extraccion").append({"org_id": ORG, "user_id": YO, "estado": "en_curso", "tope_diario": 10000})

    @property
    def fila(self):
        return self.db.tabla("eb_extraccion")[0]

    def correr(self, dueno="p1", cliente=None):
        cliente = cliente or Cliente(EasyBrokerFalso(self.datos))

        def importar(org, user):
            self.importadas.append((org, user))
            self.db.tabla("eb_migracion")[0]["estado"] = "terminada"
        t = N.Trabajo(self.db, dict(self.fila), cliente=cliente, dueno=dueno, ahora=lambda: self.ahora, importar=importar)
        return asyncio.run(t.correr()), cliente

    def n(self, entidad):
        return sum(1 for f in self.db.tabla("eb_paquete") if f["entidad"] == entidad)

    def comprobar_completo(self):
        d = self.datos
        self.assertEqual(self.n("tarea"), sum(1 for t in d["tareas"] if not t["completed"]))
        for ent, k in (("evento", "eventos"), ("operacion", "operaciones"), ("interes", "intereses"), ("lista", "listas")):
            self.assertEqual(self.n(ent), len(d[k]), ent)
        self.assertEqual({f["org_id"] for f in self.db.tabla("eb_paquete")}, {ORG})
        man = {(m["entidad"], m["clave"]): m["total"] for m in self.db.tabla("eb_paquete_manifiesto")}
        self.assertEqual(man[("evento", "total")], len(d["eventos"]))
        self.assertNotIn(("tarea", "total"), man)   # las completadas no se trajeron

    def test_completa_e_importa_por_etapas(self):
        r, _ = self.correr()
        self.assertEqual(r, "terminada")
        self.comprobar_completo()
        self.assertEqual(self.importadas, [(ORG, YO)] * 2)
        self.assertEqual((self.fila["estado"], self.fila["hasta"], self.fila["lease_dueno"]), ("terminada", "2026-12-27", None))

    def test_respeta_el_tope_y_sigue_al_dia_siguiente(self):
        self.fila["tope_diario"] = 60
        dias, usadas = 0, 0
        while self.fila["estado"] == "en_curso":
            r, c = self.correr(dueno=f"p{dias}")
            self.assertLessEqual(c.n, 60)
            usadas += c.n
            dias += 1
            self.assertLess(dias, 60)
            if r == "cupo":
                espera = datetime.fromisoformat(self.fila["espera_hasta"])
                self.assertGreater(espera.astimezone(N.MEXICO).date(), self.ahora.astimezone(N.MEXICO).date())
                self.ahora = espera
        self.assertGreater(dias, 1)
        self.comprobar_completo()
        directo = BaseFalsa()
        directo.tabla("eb_extraccion").append({"org_id": ORG, "user_id": YO, "estado": "en_curso", "tope_diario": 10000})
        self.db = directo
        _r, c = self.correr()
        self.assertLess(usadas, c.n * 1.6)   # retomar no vuelve a pedir lo ya bajado

    def test_cupo_de_easybroker_espera_sin_contar_como_falla(self):
        r, _ = self.correr(cliente=Cliente(EasyBrokerFalso(self.datos), 30, ErrorConector("You reached your daily limit")))
        self.assertEqual((r, self.fila["estado"], self.fila["fallos"]), ("cupo", "en_curso", 0))
        self.assertGreater(len(self.db.tabla("eb_paquete")), 0)
        self.assertEqual(self.correr()[0], "terminada")
        self.comprobar_completo()

    def test_sesion_perdida_se_detiene(self):
        r, _ = self.correr(cliente=Cliente(EasyBrokerFalso(self.datos), 5, SesionPerdida("vuelve a conectar")))
        self.assertEqual((r, self.fila["estado"]), ("error", "error"))

    def test_fallas_seguidas_se_detienen_y_no_borran_avance(self):
        for _ in range(N.MAX_FALLOS):
            self.assertEqual(self.fila["estado"], "en_curso")
            self.correr(cliente=Cliente(None, 0.5, RuntimeError("x")))
        self.assertEqual(self.fila["estado"], "error")

    def test_pausada_o_con_otro_dueno_no_llama(self):
        self.fila.update(lease_dueno="otro", lease_hasta=(T0 + timedelta(minutes=5)).isoformat())
        r, c = self.correr()
        self.assertEqual((r, c.n, self.fila["lease_dueno"]), ("perdida", 0, "otro"))
        self.fila.update(estado="pausada", lease_dueno=None, lease_hasta=None)
        self.assertEqual(self.correr()[1].n, 0)

    def test_espera_a_que_la_migracion_se_desocupe(self):
        self.db.tabla("eb_migracion").append({"org_id": ORG, "estado": "en_curso"})
        self.assertEqual(self.correr()[0], "ocupada")
        self.assertEqual(self.importadas, [])
        self.db.tabla("eb_migracion")[0]["estado"] = "terminada"
        self.assertEqual(self.correr()[0], "terminada")

    def test_la_sesion_se_guarda_cifrada(self):
        async def go():
            al = N.AlmacenNube(self.db, ORG)
            al.valor("oauth", {"refresh_token": "SECRETO"})
            await al.vaciar()
            otro = N.AlmacenNube(self.db, ORG)
            await otro.cargar(self.fila)
            return otro.valor("oauth")
        self.assertEqual(asyncio.run(go()), {"refresh_token": "SECRETO"})
        self.assertNotIn("SECRETO", self.fila["sesion"])
        with mock.patch.object(whatsapp_secrets, "_FERNET", None), self.assertRaises(RuntimeError):
            asyncio.run(go())

    def test_partir_cubre_todos_los_dias_una_vez(self):
        for dias in (2, 3, 30, 365):
            a = date(2025, 1, 1)
            partes = _partir(a, a + timedelta(days=dias - 1), 5000, 250)
            vistos = [x + timedelta(days=i) for x, y in partes for i in range((y - x).days + 1)]
            self.assertEqual(vistos, [a + timedelta(days=i) for i in range(dias)])

    def test_liga_de_un_solo_uso_y_conectar_no_inicia(self):
        from routers import eb_extraccion as R
        vence = datetime.now(timezone.utc) + timedelta(hours=1)
        self.fila.update(estado="por_conectar", enlace_hash=N.huella("liga"), enlace_vence=vence.isoformat())

        async def registrar(http, cred, redirect):
            self.assertEqual(redirect, R.VUELTA)
            return cred.set(client_id="cid")["client_id"]

        async def canjear(http, cred, codigo, redirect):
            self.assertEqual((codigo, redirect), ("C", R.VUELTA))
            return cred.set(access_token="TOKEN", refresh_token="R", vence=9e12, verificador=None, estado=None)

        class Cli:
            def __init__(self, cred):
                pass

            async def llamar(self, h, a):
                return {"agency": {"name": "GN"}}

            async def cerrar(self):
                pass

        async def go():
            with mock.patch.object(R, "Db", lambda: self.db), mock.patch.object(R, "canjear", canjear), \
                    mock.patch.object(R, "ClienteMCP", Cli), mock.patch("core.eb_mcp_cliente.registrar", registrar):
                self.assertEqual((await R.extraccion_conectar("otra")).status_code, 404)
                ida = await R.extraccion_conectar("liga")
                state = ida.headers["location"].split("state=")[1].split("&")[0]
                self.assertEqual(ida.status_code, 302)
                self.assertEqual((await R.extraccion_vuelta("C", "falso")).status_code, 404)
                self.assertEqual((await R.extraccion_vuelta("C", state)).status_code, 200)
                self.assertEqual((await R.extraccion_conectar("liga")).status_code, 404)
                self.assertEqual((await R.extraccion_vuelta("C", state)).status_code, 404)
                self.fila.update(enlace_hash=N.huella("vieja"), enlace_vence="2026-01-01T00:00:00+00:00")
                self.assertEqual((await R.extraccion_conectar("vieja")).status_code, 404)
        asyncio.run(go())
        self.assertEqual((self.fila["estado"], self.fila["cuenta"]["agency"]["name"]), ("conectada", "GN"))
        self.assertNotIn("TOKEN", str(self.fila))
        self.assertEqual(self.db.tabla("eb_paquete"), [])


if __name__ == "__main__":
    unittest.main()
