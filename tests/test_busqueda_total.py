"""sql-manual/20261228-busqueda-total.sql: qué encuentra la barra y para quién.

Necesita un Postgres local; se salta si no hay. Para correrla:
    BROQUER_TEST_PG="-h /ruta/al/socket -p 5432 -U postgres" python -m unittest tests.test_busqueda_total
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
PSQL = shutil.which("psql")
CONN = os.environ.get("BROQUER_TEST_PG", "")
ANA, BETO = ("00000000-0000-0000-0000-%012d" % n for n in (1, 2))
C1, C2, C3 = "contacto-ana", "contacto-colega", "contacto-beto"
P = ["00000000-0000-0000-0001-%012d" % n for n in range(6)]

ESQUEMA = """
do $$ begin create role anon; exception when duplicate_object then null; end $$;
do $$ begin create role authenticated; exception when duplicate_object then null; end $$;
create schema auth; grant usage on schema auth to authenticated;
create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('app.uid', true), '')::uuid $$;
create table contactos (id text primary key, user_id uuid, org_id uuid, nombre text, apellido text, empresa text, puesto text, email text, telefono text, wa text,
  telefonos jsonb, notas text, descripcion_privada text, fuente text, colonia text, etiquetas text[], tipo text, estatus text, es_potencial boolean, updated_at timestamptz default now());
create table propiedades (id uuid primary key, user_id uuid, org_id uuid, titulo text, tipo text, subtipo text, operacion text, clave_interna text, eb_public_id text,
  colonia text, ciudad text, calle text, precio numeric, moneda text default 'MXN', estatus text default 'activa', fotos text[], recamaras int, banos numeric, etiquetas text[],
  notas text, descripcion text, descripcion_privada text, agente_telefono text, updated_at timestamptz default now());
create table contactos_propiedades (contacto_id text, propiedad_id uuid, relacion text, user_id uuid);
create table tareas (id uuid default gen_random_uuid(), user_id uuid, asignado_a uuid, titulo text, descripcion text, notas text, fecha_entrega timestamptz, sin_hora boolean, completada boolean, contacto_id text, propiedad_id uuid);
create table actividades (id uuid default gen_random_uuid(), user_id uuid, tipo text, texto text, contacto_id text, propiedad_id uuid, created_at timestamptz default now());
create table cierres (id uuid default gen_random_uuid(), user_id uuid, etapa text, tipo_operacion text, precio_cierre numeric, moneda_cierre text, fecha_cierre date, propiedad_id uuid, comprador_contacto_id text, notas text, asesor_nombre text, opcionador_nombre text);
create table buzon_leads (id uuid default gen_random_uuid(), user_id uuid, nombre text, telefono text, email text, canal text, estado text, mensaje text, fuente text, nota_interna text, created_at timestamptz default now());
create table wa2_contactos (id uuid primary key, user_id uuid, nombre text, wa_id text, nombre_chat text, nombre_agenda text, nombre_wa text, busca text, resumen text);
create table wa2_conversaciones (id uuid primary key, user_id uuid, contacto_id uuid, last_message_at timestamptz, unread_count int);
create table wa2_mensajes (conversacion_id uuid, user_id uuid, body text, created_at timestamptz default now());
create table firma_documentos (id uuid default gen_random_uuid(), user_id uuid, titulo text, folio text, archivo_nombre text, estado text, created_at timestamptz default now());
create table pld_expedientes (id uuid default gen_random_uuid(), user_id uuid, nombre text, apellido_paterno text, apellido_materno text, razon_social text, rfc text, curp text, rfc_moral text, estatus text);
create table fin_movimientos (id uuid default gen_random_uuid(), user_id uuid, concepto text, notas text, beneficiario text, tipo text, monto numeric, fecha date);
do $$ declare t text; begin
  for t in select tablename from pg_tables where schemaname = 'public' loop
    execute format('alter table %I enable row level security; create policy propio on %I for all using (user_id = (select auth.uid())); grant all on %I to authenticated', t, t, t);
  end loop; end $$;
"""


@unittest.skipUnless(PSQL and CONN, "sin Postgres local (BROQUER_TEST_PG)")
class BusquedaTotalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = "t_busca_" + uuid.uuid4().hex[:8]
        cls.psql(f"create database {cls.db}", db="postgres")
        cls.psql(ESQUEMA)
        for _ in range(2):  # idempotente
            cls.psql((ROOT / "sql-manual/20261228-busqueda-total.sql").read_text(encoding="utf-8"))
        prop = lambda i, titulo, tipo, op, col, precio, rec, extra="activa", quien=ANA, clave=None: (
            f"insert into propiedades(id,user_id,titulo,tipo,operacion,colonia,precio,recamaras,estatus,eb_public_id,descripcion) values "
            f"('{P[i]}','{quien}','{titulo}','{tipo}','{op}','{col}',{precio},{rec},'{extra}',{repr(clave) if clave else 'null'},'cerca de una casa');")
        cls.psql(f"""
insert into contactos(id,user_id,nombre,telefono,tipo) values ('{C1}','{ANA}','José Peñaloza Núñez','+52 555 010 1004','arrendador'),
  ('{C2}','{ANA}','Laura Ríos','5215550102222','colega'), ('{C3}','{BETO}','Peñaloza Ajeno','5550101004','comprador');
""" + prop(0, "Casa en Altozano", "casa", "venta", "Altozano", 2800000, 3, clave="EB-AB1234") + prop(1, "Casa en renta Altozano", "casa", "renta", "Altozano", 15000, 2)
            + prop(2, "Terreno en Altozano", "terreno", "venta", "Altozano", 900000, 0) + prop(3, "Casa grande", "casa", "venta", "Altozano", 9000000, 5)
            + prop(4, "Casa vendida", "casa", "venta", "Altozano", 2000000, 3, "vendida") + prop(5, "Casa ajena", "casa", "venta", "Altozano", 2500000, 3, quien=BETO) + f"""
insert into contactos_propiedades values ('{C1}','{P[2]}','propietario','{ANA}');
insert into tareas(user_id,titulo,contacto_id,fecha_entrega) values ('{ANA}','Llamar por el avalúo','{C1}',now());
insert into actividades(user_id,tipo,texto,contacto_id) values ('{ANA}','nota','Quiere jardín y alberca','{C1}');
insert into wa2_contactos(id,user_id,nombre,wa_id) values ('{P[0]}','{ANA}','Marta','5215550108888');
insert into wa2_conversaciones values ('{P[1]}','{ANA}','{P[0]}',now(),2);
insert into wa2_mensajes values ('{P[1]}','{ANA}','¿Acepta crédito Infonavit?',now());
insert into pld_expedientes(user_id,razon_social,rfc) values ('{BETO}','Secretos SA','SEC010101AAA');""")

    @classmethod
    def tearDownClass(cls):
        cls.psql(f"drop database if exists {cls.db}", db="postgres")

    @classmethod
    def psql(cls, sql, db=None):
        r = subprocess.run([PSQL, *shlex.split(CONN), "-d", db or cls.db, "-v", "ON_ERROR_STOP=1", "-qAt"], input=sql, capture_output=True, text=True)
        if r.returncode:
            raise AssertionError(r.stderr)
        return r.stdout.strip()

    def busca(self, q, quien=ANA, seccion="null"):
        return json.loads(self.psql(f"set role authenticated; set app.uid = '{quien}'; select buscar_todo($q${q}$q$, 5, {seccion});"))

    def titulos(self, q, **k):
        return {f["titulo"] for f in self.busca(q, **k)["inmuebles"]["filas"]}

    def test_nombre_sin_acentos_trae_a_la_persona_y_lo_suyo(self):
        for q in ("penaloza", "PEÑALOZA nuñez", "jose nunez"):
            r = self.busca(q)
            self.assertEqual([c["nombre"] for c in r["contactos"]["filas"]], ["José Peñaloza Núñez"], q)
            self.assertEqual(r["inmuebles"]["filas"][0]["dueno"], "José Peñaloza Núñez", q)

    def test_telefono_escrito_como_sea(self):
        for q in ("5550101004", "555 010 1004", "+52 (555) 010-1004", "1004"):
            self.assertEqual(self.busca(q)["contactos"]["n"], 1, q)

    def test_precio_tipo_y_recamaras(self):
        self.assertEqual(self.titulos("casa altozano menos de 3 millones"), {"Casa en Altozano"})
        self.assertEqual(self.titulos("casa en renta hasta 20 mil"), {"Casa en renta Altozano"})
        self.assertEqual(self.titulos("casas entre 5 y 10 mdp"), {"Casa grande"})
        self.assertEqual(self.titulos("casa 5 recámaras"), {"Casa grande"})
        self.assertEqual(self.titulos("terrenos altozano"), {"Terreno en Altozano"})
        self.assertEqual(self.titulos("EB-AB1234"), {"Casa en Altozano"})

    def test_notas_chats_y_tareas(self):
        self.assertEqual(self.busca("alberca")["notas"]["n"], 1)
        self.assertEqual(self.busca("infonavit")["chats"]["filas"][0]["nombre"], "Marta")
        self.assertEqual(self.busca("avaluo")["tareas"]["n"], 1)
        self.assertEqual(self.busca("alberca", seccion="'chats'")["notas"]["n"], 0)

    def test_cada_quien_ve_solo_lo_suyo(self):
        self.assertEqual(self.busca("secretos")["documentos"]["n"], 0)
        self.assertEqual(self.busca("secretos", BETO)["documentos"]["n"], 1)
        self.assertEqual(self.titulos("casa altozano", quien=BETO), {"Casa ajena"})
        with self.assertRaises(AssertionError):
            self.psql("set role anon; select buscar_todo('casa');")

    def test_texto_raro_no_truena(self):
        for q in ("", "   ", "((", "a|b", "50%", "'; drop table contactos; --", "\\m[", "de la", "menos de .", "entre 1 y", "9" * 60, "casa " * 60):
            self.busca(q)

    def test_marca_de_cambio(self):
        antes = self.psql(f"select cambiado_en from contactos where id='{C2}'")
        self.psql(f"update contactos set notas='x', cambiado_en='2000-01-01' where id='{C2}'")
        self.assertGreater(self.psql(f"select cambiado_en from contactos where id='{C2}'"), antes)

    def test_sugerencias(self):
        r = json.loads(self.psql(f"set role authenticated; set app.uid = '{ANA}'; select buscar_sugerencias();"))
        self.assertEqual([len(r["tareas"]), len(r["chats"])], [1, 1])


if __name__ == "__main__":
    unittest.main()
