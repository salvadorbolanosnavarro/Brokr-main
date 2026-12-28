"""migracion-easybroker-completa.sql sobre una copia simulada de producción:
aplica, es idempotente, y los upsert por (org_id, eb_id) que usa la migración
persistente funcionan de verdad en Postgres.

Necesita un Postgres local; se salta si no hay:
    BROQUER_TEST_PG="-h /ruta/al/socket -U postgres" python -m unittest tests.test_migracion_easybroker_completa_sql
"""
from __future__ import annotations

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
ORG = "00000000-0000-0000-0000-0000000000a1"

# Lo que la copia simulada no trae y la migración toca (forma de producción).
EXTRA = """
create table public.cierres (id uuid primary key default gen_random_uuid(), org_id uuid not null,
  propiedad_id uuid not null, etapa text not null default 'cerrada', comision_total numeric,
  created_at timestamptz default now());
alter table public.actividades add column org_id uuid, add column categoria text;
alter table public.tareas add column org_id uuid, add column asignado_a uuid, add column completada_vieja boolean;
insert into public.listas_propiedades (user_id) values ('10000000-0000-0000-0000-000000000001');
insert into public.contactos (id, org_id, nombre) values ('c-viejo-1', '00000000-0000-0000-0000-0000000000a1', 'Sin eb_id');
insert into public.contactos (id, org_id, nombre) values ('c-viejo-2', '00000000-0000-0000-0000-0000000000a1', 'Otro sin eb_id');
"""


@unittest.skipUnless(PSQL and CONN, "sin Postgres local (BROQUER_TEST_PG)")
class MigracionEasyBrokerCompletaSQL(unittest.TestCase):
    def setUp(self):
        self.db = "t_ebmig_" + uuid.uuid4().hex[:8]
        self.psql(["-c", f"create database {self.db}"], db="postgres")
        self.psql(["-f", str(ROOT / "tests/sql/produccion_simulada.sql")])
        self.psql(["-c", EXTRA])

    def tearDown(self):
        self.psql(["-c", f"drop database if exists {self.db}"], db="postgres")

    def psql(self, args, db=None, ok=True):
        cmd = [PSQL, *shlex.split(CONN), "-v", "ON_ERROR_STOP=1", "-q", "-tA", "-d", db or self.db, *args]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if ok:
            self.assertEqual(p.returncode, 0, p.stderr)
        return p

    def q(self, sql):
        return self.psql(["-c", sql]).stdout.strip()

    def aplicar(self):
        self.psql(["-f", str(ROOT / "migracion-easybroker-completa.sql")])

    def test_aplica_dos_veces_y_no_toca_datos(self):
        antes = {t: self.q(f"select count(*) from {t}") for t in ("contactos", "tareas", "listas_propiedades")}
        self.aplicar()
        self.aplicar()
        for t, n in antes.items():
            self.assertEqual(self.q(f"select count(*) from {t}"), n, t)
        self.assertEqual(self.q("select count(*) from contactos where eb_id is not null"), "0")
        self.assertEqual(self.q("select is_nullable from information_schema.columns "
                                "where table_name='cierres' and column_name='propiedad_id'"), "YES")
        for t in ("eb_migracion", "eb_migracion_pasos", "eb_paquete", "eb_paquete_manifiesto", "contactos_fusionados"):
            self.assertEqual(self.q(f"select relrowsecurity from pg_class where relname='{t}'"), "t", t)

    def test_upserts_de_la_migracion(self):
        self.aplicar()
        # Lo que hace PostgREST con on_conflict=org_id,eb_id + merge-duplicates.
        for _ in range(2):
            self.q(f"""insert into contactos (id, org_id, eb_id, eb_estatus, nombre)
                       values ('c1', '{ORG}', '22601531', 'Contactado', 'Eunice')
                       on conflict (org_id, eb_id) do update set eb_estatus = excluded.eb_estatus""")
            self.q(f"""insert into tareas (org_id, eb_id, titulo) values ('{ORG}', '22684892', 'Llamar')
                       on conflict (org_id, eb_id) do update set titulo = excluded.titulo""")
            self.q(f"""insert into actividades (org_id, eb_id, tipo, texto) values ('{ORG}', 'ev:1', 'nota', 'x')
                       on conflict (org_id, eb_id) do update set texto = excluded.texto""")
            self.q(f"""insert into cierres (org_id, eb_id, eb_estatus, propiedad_id) values ('{ORG}', '999', 'closed', null)
                       on conflict (org_id, eb_id) do update set eb_estatus = excluded.eb_estatus""")
            self.q(f"""insert into contactos_propiedades (org_id, eb_id, contacto_id, relacion, eb_estatus, comentario)
                       values ('{ORG}', '22601531:EB-XF7802', 'c1', 'interes', 'offered', 'Busca $1''200')
                       on conflict (org_id, eb_id) do update set comentario = excluded.comentario""")
            self.q(f"""insert into eb_paquete (org_id, entidad, eb_id, payload) values ('{ORG}', 'tarea', '1', '{{"id": 1}}')
                       on conflict (org_id, entidad, eb_id) do update set payload = excluded.payload""")
            self.q(f"""insert into eb_migracion_pasos (org_id, paso) values ('{ORG}', 'tareas')
                       on conflict (org_id, paso) do nothing""")
        for t in ("contactos where eb_id is not null", "tareas where eb_id is not null",
                  "actividades where eb_id is not null", "cierres",
                  "contactos_propiedades", "eb_paquete", "eb_migracion_pasos"):
            self.assertEqual(self.q(f"select count(*) from {t}"), "1", t)
        self.assertEqual(self.q("select comentario from contactos_propiedades"), "Busca $1'200")
        # El mismo eb_id en otra organización no choca.
        self.q("insert into contactos (id, org_id, eb_id, nombre) values ('c2', gen_random_uuid(), '22601531', 'Otra org')")
        # Estados válidos, nada más.
        self.assertNotEqual(self.psql(["-c", f"insert into eb_migracion (org_id, user_id, estado) "
                                             f"values ('{ORG}', gen_random_uuid(), 'rara')"], ok=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
