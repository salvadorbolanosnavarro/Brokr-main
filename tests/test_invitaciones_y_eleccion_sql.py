"""20261228-invitaciones-solo-cuentas-nuevas.sql: invitaciones, ventana única y reversa.

Necesita un Postgres local; se salta si no hay. Para correrla:
    BROQUER_TEST_PG="-h /ruta/al/socket -p 5432 -U postgres" python -m unittest tests.test_invitaciones_y_eleccion_sql
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "sql-manual"
NOMBRE = "20261228-invitaciones-solo-cuentas-nuevas"
PSQL = shutil.which("psql")
CONN = os.environ.get("BROQUER_TEST_PG", "")


def _u(n: int) -> str:
    return f"00000000-0000-0000-0000-{n:012d}"


DUENO, RODRIGO, COMPA, SOLO, TOCAYO = (_u(n) for n in (1, 2, 3, 4, 5))
GRUPO = "41bc8e00-0a77-438b-9fc9-36089d7d8490"
VIEJA, DEL_SOLO = _u(102), _u(104)
CON_ORG = ("propiedades", "contactos", "tareas", "actividades", "contactos_propiedades", "listas_propiedades",
           "machotes_contrato", "pipeline_etapas", "respuestas_guardadas", "fuentes_captacion", "testimonios",
           "user_integrations")
TABLAS = CON_ORG + ("tareas_contactos", "tareas_propiedades")


@unittest.skipUnless(PSQL and CONN, "sin Postgres local (BROQUER_TEST_PG)")
class InvitacionesYEleccionSQLTests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.db = "t_empresas_" + uuid.uuid4().hex[:8]
        self._psql(["-c", f"create database {self.db}"], db="postgres")
        self._psql(["-f", str(ROOT / "tests/sql/empresas_base.sql")])
        self._sembrar()

    def tearDown(self):
        self._psql(["-c", f"drop database if exists {self.db}"], db="postgres")

    def _psql(self, args, db=None, ok=True, sql_input=None):
        cmd = [PSQL, *shlex.split(CONN), "-v", "ON_ERROR_STOP=1", "-q", "-tA", "-d", db or self.db, *args]
        p = subprocess.run(cmd, capture_output=True, text=True, input=sql_input, timeout=60)
        if ok:
            self.assertEqual(p.returncode, 0, p.stderr)
        return p

    def _q(self, sql):
        return self._psql([], sql_input=sql).stdout.strip()

    def _migrar(self, ok=True):
        return self._psql(["-f", str(SQL / f"{NOMBRE}.sql")], ok=ok)

    def _como(self, user, sql, ok=True):
        return self._psql([], ok=ok, sql_input=(
            f"set role authenticated; set request.jwt.claim.sub='{user}';\n{sql}"))

    def _sembrar(self):
        s = []
        for uid, correo in ((DUENO, "dueno@prueba.mx"), (RODRIGO, "rodrigo@bolanosnavarro.com"), (COMPA, "compa@prueba.mx"),
                            (SOLO, "solo@prueba.mx"), (TOCAYO, "otro.rodrigo@prueba.mx")):
            s.append(f"insert into auth.users(id,email,email_confirmed_at) values ('{uid}','{correo}',now());")
        s.append(f"delete from organizacion_miembros; delete from organizaciones;"
                 f"insert into organizaciones(id,nombre,owner_id,tipo) values ('{GRUPO}','Grupo','{DUENO}','empresa'),"
                 f"('{VIEJA}','Rodrigo','{RODRIGO}','personal'),('{DEL_SOLO}','Solo','{SOLO}','personal');"
                 f"insert into organizacion_miembros(org_id,user_id,rol_org) values ('{GRUPO}','{DUENO}','owner'),"
                 f"('{GRUPO}','{RODRIGO}','agente'),('{GRUPO}','{COMPA}','agente'),('{GRUPO}','{TOCAYO}','agente'),"
                 f"('{DEL_SOLO}','{SOLO}','owner');")
        n = 1000
        for uid, org in ((RODRIGO, VIEJA), (RODRIGO, GRUPO), (COMPA, GRUPO), (TOCAYO, GRUPO), (DUENO, GRUPO), (SOLO, DEL_SOLO)):
            for t in CON_ORG:
                n += 1
                s.append(f"insert into {t}(id,user_id,org_id) values ('{_u(n)}','{uid}','{org}');")
                if t == "tareas":
                    s.append(f"insert into tareas_contactos(user_id,tarea_id,contacto_id) values ('{uid}','{_u(n)}','x');"
                             f"insert into tareas_propiedades(user_id,tarea_id) values ('{uid}','{_u(n)}');")
        self._q("\n".join(s))

    def _ve(self, user):
        partes = " union all ".join(f"select '{t}' t, id::text id from {t}" for t in TABLAS)
        filas = self._como(user, f"select t||' '||id from ({partes}) q order by 1;").stdout.split("\n")
        stats = json.loads(self._como(user, "select estadisticas_resumen();").stdout)
        return filas, sorted(p["id"] for p in stats["propiedades"]), stats["tareas"]["pendientes"]

    def _orgs(self, user, tabla):
        return self._como(user, f"select distinct org_id from {tabla} order by 1;").stdout.split()

    def _elige(self, valor):
        self._q(f"update elecciones_datos_empresa set eleccion='{valor}', elegida_el=now();")

    # ── Ventana única ──
    def test_solo_una_cuenta_y_sin_elegir_nada_cambia(self):
        antes = {u: self._ve(u) for u in (DUENO, RODRIGO, COMPA, SOLO, TOCAYO)}
        self._migrar()
        self.assertEqual(self._q("select user_id||' '||org_id||' '||coalesce(eleccion,'-') from elecciones_datos_empresa"),
                         f"{RODRIGO} {GRUPO} -")
        for u, a in antes.items():
            self.assertEqual(self._ve(u), a)

    def test_conservar_no_cambia_a_nadie(self):
        antes = {u: self._ve(u) for u in (DUENO, RODRIGO, COMPA, SOLO, TOCAYO)}
        self._migrar()
        self._elige("conservar")
        for u, a in antes.items():
            self.assertEqual(self._ve(u), a)

    def test_equipo_ve_lo_mismo_que_su_companero_y_no_borra_nada(self):
        antes = {u: self._ve(u) for u in (DUENO, COMPA, SOLO, TOCAYO)}
        total = {t: self._q(f"select count(*) from {t}") for t in TABLAS}
        self.assertIn(VIEJA, self._orgs(RODRIGO, "contactos"))
        self._migrar()
        self._elige("equipo")
        for t in CON_ORG:
            self.assertEqual(self._orgs(RODRIGO, t), [GRUPO], t)
        for t in ("propiedades", "contactos", "tareas", "actividades", "contactos_propiedades", "tareas_contactos"):
            sql = f"select id from {t} order by id;"
            self.assertEqual(self._como(RODRIGO, sql).stdout, self._como(COMPA, sql).stdout, t)
        self.assertEqual(self._ve(RODRIGO)[1:], self._ve(COMPA)[1:])
        # Tampoco puede cambiar ni borrar lo anterior, aunque sepa el id.
        for t in CON_ORG:
            self._como(RODRIGO, f"update {t} set user_id=user_id where org_id='{VIEJA}'; delete from {t} where org_id='{VIEJA}';")
        self.assertEqual({t: self._q(f"select count(*) from {t}") for t in TABLAS}, total)
        for u, a in antes.items():
            self.assertEqual(self._ve(u), a)

    def test_equipo_puede_seguir_trabajando(self):
        self._migrar()
        self._elige("equipo")
        nuevo = self._como(RODRIGO, f"insert into contactos(id,user_id,nombre) values ('n1','{RODRIGO}','Nuevo') returning org_id;")
        self.assertEqual(nuevo.stdout.strip(), GRUPO)
        # Lo que guarda el backend (sin sesión) queda en su empresa; para los demás, igual que siempre.
        self.assertEqual(self._q(f"insert into tareas(user_id,titulo) values ('{RODRIGO}','x') returning org_id"), GRUPO)
        self.assertEqual(self._q(f"insert into tareas(user_id,titulo) values ('{COMPA}','x') returning org_id is null"), "t")

    def test_respeta_permisos_y_baja(self):
        self._migrar()
        self._elige("equipo")
        self._q(f"update organizacion_miembros set permisos='{{\"ver_contactos_equipo\":false}}' where user_id='{RODRIGO}'")
        self.assertEqual(self._como(RODRIGO, "select user_id from contactos;").stdout.split(), [RODRIGO])
        self._q(f"update organizacion_miembros set activo=false where user_id='{RODRIGO}'")
        self.assertEqual(self._como(RODRIGO, "select count(*) from contactos;").stdout.strip(), "0")

    def test_eleccion_es_definitiva_y_secreta(self):
        self._migrar()
        self._elige("conservar")
        p = self._psql(["-c", "update elecciones_datos_empresa set eleccion='equipo'"], ok=False)
        self.assertIn("definitiva", p.stderr)
        self._q("update elecciones_datos_empresa set aviso_visto_el=now()")
        for t in ("elecciones_datos_empresa", "cuentas_de_invitacion"):
            self.assertIn("permission denied", self._como(RODRIGO, f"select * from {t};", ok=False).stderr)
        self.assertIn("permission denied", self._como(RODRIGO, "select estado_cuenta_invitacion('a@b.mx');", ok=False).stderr)

    def test_se_niega_si_no_encuentra_la_cuenta(self):
        self._q(f"update organizacion_miembros set activo=false where user_id='{RODRIGO}'")
        self.assertNotEqual(self._migrar(ok=False).returncode, 0)
        self.assertEqual(self._q("select to_regclass('public.elecciones_datos_empresa') is null"), "t")

    # ── Invitaciones ──
    def _estado(self, correo):
        return json.loads(self._q(f"select estado_cuenta_invitacion('{correo}')"))

    def _alta(self, uid, correo, inv):
        self._q(f"insert into auth.users(id,email,raw_user_meta_data) values ('{uid}','{correo}',jsonb_build_object('inv','{inv}'))")

    def test_origen_de_la_cuenta(self):
        self._migrar()
        self._q(f"insert into organizacion_invitaciones(org_id,email,token,expira_el) values "
                f"('{GRUPO}','nueva@prueba.mx','tok-1',now()+interval '1 day'),('{GRUPO}','vencida@prueba.mx','tok-2',now()-interval '1 day')")
        self.assertEqual(self._estado("nueva@prueba.mx"), {"existe": False})
        self._alta(_u(20), "nueva@prueba.mx", "tok-1")
        e = self._estado("  NUEVA@prueba.mx ")
        self.assertEqual((e["existe"], e["vacia"], e["invitacion_org"], e["org_tipo"], e["confirmada"]),
                         (True, True, GRUPO, "personal", False))
        # Enlace vencido: el origen se conserva, aunque el dueño reemplace la invitación.
        self._alta(_u(21), "vencida@prueba.mx", "tok-2")
        self._q("delete from organizacion_invitaciones where token='tok-2'")
        self.assertEqual(self._estado("vencida@prueba.mx")["invitacion_org"], GRUPO)
        # Con el token de otra persona o inventado, la cuenta nace sin origen.
        self._alta(_u(22), "intruso@prueba.mx", "tok-1")
        self._alta(_u(23), "nadie@prueba.mx", "no-existe")
        self.assertIsNone(self._estado("intruso@prueba.mx")["invitacion_org"])
        self.assertIsNone(self._estado("nadie@prueba.mx")["invitacion_org"])
        # En cuanto guarda algo, deja de estar vacía.
        self._q(f"insert into contactos(id,user_id,org_id) select 'z','{_u(20)}',org_id from organizacion_miembros where user_id='{_u(20)}'")
        self.assertFalse(self._estado("nueva@prueba.mx")["vacia"])
        self.assertFalse(self._estado("compa@prueba.mx")["vacia"])
        self.assertFalse(self._estado("solo@prueba.mx")["vacia"])

    def test_reversa_deja_todo_como_estaba(self):
        foto = ("select string_agg(tablename||policyname||coalesce(qual,''),'|' order by tablename,policyname) from pg_policies;"
                "select md5(string_agg(pg_get_functiondef(p.oid),'' order by p.proname)) from pg_proc p "
                "where p.pronamespace='public'::regnamespace;"
                "select string_agg(relname,' ' order by relname) from pg_class where relnamespace='public'::regnamespace and relkind='r';")
        antes = self._q(foto)
        self._migrar()
        self.assertNotEqual(self._q(foto), antes)
        self._psql(["-f", str(SQL / f"{NOMBRE}-REVERSA.sql")])
        self.assertEqual(self._q(foto), antes)


if __name__ == "__main__":
    unittest.main()
