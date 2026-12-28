"""Invitaciones a empresas: solo entran cuentas nuevas. Y la ventana única.

`Mundo` responde lo que respondería la base. Las reglas que viven en SQL
(estado_cuenta_invitacion, RLS, elección definitiva) se prueban contra Postgres
en test_invitaciones_y_eleccion_sql.py. También lo usa scripts/e2e/e2e_invitaciones.py.
"""
from __future__ import annotations

import unittest
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import organizaciones as org

EMPRESA, OTRA = "emp-1", "emp-2"
EXISTE = "Este usuario ya tiene cuenta de Cecil. Por favor elige otro correo."


def en(dias):
    return (datetime.now(timezone.utc) + timedelta(days=dias)).isoformat()


class Mundo:
    def __init__(self):
        self.t = {n: [] for n in ("organizaciones", "organizacion_miembros", "organizacion_invitaciones", "usuarios",
                                  "elecciones_datos_empresa", "propiedades")}
        self.origen = {}      # user_id -> org de la invitación con la que se registró
        self.sin_base = False
        self.empresa(EMPRESA, "Inmobiliaria Prueba", "dueno", "dueno@prueba.mx")
        self.empresa(OTRA, "Otra Inmobiliaria", "dueno2", "dueno2@prueba.mx")

    def empresa(self, oid, nombre, uid, correo):
        self.t["organizaciones"].append({"id": oid, "nombre": nombre, "tipo": "empresa", "plan": "max", "asientos_max": 5, "owner_id": uid})
        self.t["usuarios"].append({"id": uid, "email": correo, "nombre": uid})
        self.miembro(uid, oid, "owner")

    def miembro(self, uid, oid, rol="agente", activo=True):
        self.t["organizacion_miembros"].append({"id": "m-" + uid, "user_id": uid, "org_id": oid, "rol_org": rol, "permisos": {}, "activo": activo})

    def registrar(self, uid, correo, token=None):
        """Lo que hace handle_new_user(): cuenta individual vacía y, si aplica, su origen."""
        self.t["usuarios"].append({"id": uid, "email": correo, "nombre": uid})
        self.t["organizaciones"].append({"id": "ind-" + uid, "nombre": uid, "tipo": "individual", "asientos_max": 1, "owner_id": uid})
        self.miembro(uid, "ind-" + uid, "owner")
        for i in self.t["organizacion_invitaciones"]:
            if token and i["token"] == token and i["email"] == correo and not i.get("aceptada_el"):
                self.origen[uid] = i["org_id"]

    def de(self, uid):
        return next((m for m in self.t["organizacion_miembros"] if m["user_id"] == uid), None)

    def _filas(self, tabla, params):
        def pasa(f):
            for k, v in params.items():
                if k in ("select", "order", "limit"):
                    continue
                op, _, val = v.partition(".")
                cur = f.get(k)
                texto = str(cur).lower() if isinstance(cur, bool) else str(cur)
                if (op == "eq" and texto != val) or (op == "neq" and texto == val) or (op == "is" and cur is not None) \
                        or (op == "in" and texto not in val.strip("()").split(",")):
                    return False
            return True
        return [f for f in self.t[tabla] if pasa(f)]

    async def get(self, tabla, params, **_k):
        filas = self._filas(tabla, params)
        if tabla == "organizacion_miembros" and "organizaciones" in params.get("select", ""):
            filas = [{**f, "organizaciones": next(o for o in self.t["organizaciones"] if o["id"] == f["org_id"])} for f in filas]
        return [dict(f) for f in filas][: int(params.get("limit", 1000))]

    async def post(self, tabla, payload, **_k):
        fila = {"id": str(uuid.uuid4()), "aceptada_el": None, "created_at": en(0), **payload}
        self.t[tabla].append(fila)
        return [fila]

    async def patch(self, tabla, params, payload, **_k):
        filas = self._filas(tabla, params)
        for f in filas:
            f.update(payload)
        return [dict(f) for f in filas]

    async def delete(self, tabla, params, **_k):
        fuera = self._filas(tabla, params)
        self.t[tabla] = [f for f in self.t[tabla] if f not in fuera]
        return fuera

    async def rpc(self, nombre, args, **_k):
        assert nombre == "estado_cuenta_invitacion"
        if self.sin_base:
            raise httpx.ConnectError("sin base")
        u = next((u for u in self.t["usuarios"] if u["email"] == args["p_email"]), None)
        if not u:
            return {"existe": False}
        m = self.de(u["id"])
        o = next(o for o in self.t["organizaciones"] if o["id"] == m["org_id"])
        return {"existe": True, "user_id": u["id"], "org_id": m["org_id"], "org_tipo": o["tipo"], "activo": m["activo"],
                "invitacion_org": self.origen.get(u["id"]),
                "vacia": o["tipo"] != "empresa" and not any(p["user_id"] == u["id"] for p in self.t["propiedades"])}

    @contextmanager
    def activo(self):
        async def quien(request):
            return request.headers.get("authorization", "").replace("Bearer ", "") or None

        async def nada(*_a, **_k):
            return None
        with patch.multiple(org, get_user_id_from_token=quien, get_rows=self.get, post_rows=self.post, patch_rows=self.patch,
                            delete_rows=self.delete, call_service_rpc=self.rpc, heredar_pais=nada,
                            SUPABASE_URL="http://x", SUPABASE_SERVICE_KEY="x"):
            app = FastAPI()
            app.include_router(org.router)
            yield TestClient(app)


class Base(unittest.TestCase):
    def setUp(self):
        self.m = Mundo()
        ctx = self.m.activo()
        self.c = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def pide(self, metodo, ruta, quien="dueno", **body):
        r = self.c.request(metodo, ruta, json=body or None, headers={"Authorization": "Bearer " + quien} if quien else {})
        return r.status_code, r.json()

    def invita(self, correo, quien="dueno"):
        return self.pide("POST", "/org/invitar", quien, email=correo)

    def token(self, correo):
        estado, d = self.invita(correo)
        self.assertEqual(estado, 200, d)
        return d["link"].split("inv=")[1]

    def ver(self, token):
        return self.pide("GET", "/org/invitacion/" + token, None)[1]

    def acepta(self, token, quien):
        return self.pide("POST", "/org/aceptar-invitacion", quien, token=token)


class Invitar(Base):
    def rechaza(self, correo, mensaje):
        estado, d = self.invita(correo)
        self.assertEqual((estado, d["detail"]), (400, mensaje))
        self.assertEqual(self.m.t["organizacion_invitaciones"], [])

    def test_correo_nuevo(self):
        t = self.token(" Nueva@Prueba.mx ")
        self.assertEqual(self.ver(t)["cuenta"], "nueva")
        self.assertEqual(self.ver(t)["email"], "nueva@prueba.mx")

    def test_cuenta_individual_sin_importar_mayusculas_ni_espacios(self):
        self.m.registrar("ana", "ana@prueba.mx")
        for correo in ("ana@prueba.mx", " ANA@Prueba.MX ", "ana @prueba.mx"):
            self.rechaza(correo, EXISTE)

    def test_miembro_de_otra_empresa(self):
        self.rechaza("dueno2@prueba.mx", EXISTE)

    def test_miembro_activo_y_dado_de_baja(self):
        self.m.t["usuarios"].append({"id": "beto", "email": "beto@prueba.mx"})
        self.m.miembro("beto", EMPRESA)
        self.rechaza("beto@prueba.mx", "Esa persona ya está en tu equipo.")
        self.m.de("beto")["activo"] = False
        self.rechaza("beto@prueba.mx", "Esa persona está dada de baja en tu equipo. Reactívala desde Equipo.")

    def test_si_la_base_no_contesta_no_se_invita(self):
        self.m.sin_base = True
        self.assertEqual(self.invita("nueva@prueba.mx")[0], 503)
        self.assertEqual(self.m.t["organizacion_invitaciones"], [])

    def test_repetir_la_invitacion_no_ocupa_otro_lugar(self):
        self.m.t["organizaciones"][0]["asientos_max"] = 2
        primero = self.token("nueva@prueba.mx")
        self.token("nueva@prueba.mx")
        self.assertFalse(self.ver(primero)["valida"])
        self.assertEqual(self.invita("otra@prueba.mx")[0], 400)


class Aceptar(Base):
    def test_registro_con_el_enlace_entra_con_la_cuenta_vacia(self):
        t = self.token("nueva@prueba.mx")
        self.m.registrar("nueva", "nueva@prueba.mx", t)
        self.assertEqual(self.ver(t)["cuenta"], "pendiente")
        self.assertEqual(self.acepta(t, "nueva")[0], 200)
        self.assertEqual(self.m.de("nueva")["org_id"], EMPRESA)
        self.assertNotIn("ind-nueva", [o["id"] for o in self.m.t["organizaciones"]])
        self.assertEqual(self.acepta(t, "nueva")[0], 400)
        self.assertEqual(self.invita("nueva@prueba.mx")[1]["detail"], "Esa persona ya está en tu equipo.")

    def test_enlace_vencido_sin_terminar_se_puede_generar_otro(self):
        t = self.token("nueva@prueba.mx")
        self.m.registrar("nueva", "nueva@prueba.mx", t)
        self.m.t["organizacion_invitaciones"][0]["expira_el"] = en(-1)
        self.assertEqual(self.ver(t), {"valida": False, "razon": "vencida"})
        self.assertEqual(self.acepta(t, "nueva")[0], 400)
        self.assertEqual(self.acepta(self.token("nueva@prueba.mx"), "nueva")[0], 200)

    def test_otra_empresa_no_puede_invitar_a_quien_no_termino(self):
        self.m.registrar("nueva", "nueva@prueba.mx", self.token("nueva@prueba.mx"))
        self.assertEqual(self.invita("nueva@prueba.mx", "dueno2")[1]["detail"], EXISTE)

    def test_no_entra_una_cuenta_que_no_nacio_de_la_invitacion(self):
        t = self.token("nueva@prueba.mx")
        self.m.registrar("nueva", "nueva@prueba.mx")
        self.assertEqual(self.ver(t)["cuenta"], "existente")
        self.assertEqual(self.acepta(t, "nueva")[0], 400)
        self.assertEqual(self.m.de("nueva")["org_id"], "ind-nueva")

    def test_no_entra_si_ya_tiene_datos_propios(self):
        t = self.token("nueva@prueba.mx")
        self.m.registrar("nueva", "nueva@prueba.mx", t)
        self.m.t["propiedades"].append({"id": "p1", "user_id": "nueva", "org_id": "ind-nueva"})
        self.assertEqual(self.acepta(t, "nueva")[0], 400)
        self.assertEqual(self.m.t["propiedades"][0]["org_id"], "ind-nueva")

    def test_no_entra_otro_correo_ni_un_dado_de_baja(self):
        t = self.token("nueva@prueba.mx")
        self.m.registrar("ana", "ana@prueba.mx")
        self.assertEqual(self.acepta(t, "ana")[0], 403)
        self.m.t["usuarios"].append({"id": "nueva", "email": "nueva@prueba.mx"})
        self.m.miembro("nueva", EMPRESA, activo=False)
        self.assertEqual(self.acepta(t, "nueva")[0], 400)
        self.assertFalse(self.m.de("nueva")["activo"])


class Ventana(Base):
    AVISO = "Rodrigo decidió conservar los contactos e inmuebles de su cuenta anterior."

    def setUp(self):
        super().setUp()
        for uid in ("prueba", "colega"):
            self.m.t["usuarios"].append({"id": uid, "email": uid + "@prueba.mx"})
            self.m.miembro(uid, EMPRESA)
        self.fila = {"user_id": "prueba", "org_id": EMPRESA, "nombre": "Rodrigo", "eleccion": None, "aviso_visto_el": None}
        self.m.t["elecciones_datos_empresa"].append(self.fila)

    def estado(self, quien):
        return self.pide("GET", "/org/datos-anteriores", quien)[1]

    def test_solo_le_sale_a_quien_le_toca(self):
        self.assertEqual(self.estado("prueba"), {"ventana": True, "aviso": None})
        for otro in ("dueno", "colega", "dueno2"):
            self.assertEqual(self.estado(otro), {"ventana": False, "aviso": None})
        self.assertEqual(self.pide("POST", "/org/datos-anteriores", "colega", eleccion="equipo")[0], 403)

    def test_conservar_avisa_una_vez_solo_al_dueno(self):
        self.assertEqual(self.pide("POST", "/org/datos-anteriores", "prueba", eleccion="conservar")[0], 200)
        self.assertFalse(self.estado("prueba")["ventana"])
        self.assertEqual(self.estado("dueno")["aviso"], self.AVISO)
        self.assertIsNone(self.estado("colega")["aviso"])
        self.assertIsNone(self.estado("dueno2")["aviso"])
        self.assertEqual(self.pide("POST", "/org/datos-anteriores/aviso-visto", "colega")[0], 403)
        self.assertEqual(self.pide("POST", "/org/datos-anteriores/aviso-visto", "dueno")[0], 200)
        self.assertIsNone(self.estado("dueno")["aviso"])

    def test_equipo_es_definitivo_y_no_avisa(self):
        self.assertEqual(self.pide("POST", "/org/datos-anteriores", "prueba", eleccion="equipo")[0], 200)
        self.assertEqual(self.pide("POST", "/org/datos-anteriores", "prueba", eleccion="conservar")[0], 409)
        self.assertEqual(self.fila["eleccion"], "equipo")
        self.assertIsNone(self.estado("dueno")["aviso"])

    def test_eleccion_invalida(self):
        self.assertEqual(self.pide("POST", "/org/datos-anteriores", "prueba", eleccion="luego")[0], 400)


if __name__ == "__main__":
    unittest.main()
