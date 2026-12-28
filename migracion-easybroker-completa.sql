-- ═══════════════════════════════════════════════════════════════════════════
-- Cecil — Migración completa desde EasyBroker (persistente, reanudable, 1 a 1)
--
-- QUÉ AGREGA (sólo columnas/tablas nuevas; no borra ni cambia datos)
--   eb_id (+ eb_estatus) en contactos, tareas, actividades, cierres,
--     contactos_propiedades: el id de EasyBroker de cada registro. Es lo que
--     hace idempotente la migración (re-correrla no duplica) y lo que permite
--     cuadrar 1 a 1. Índice único (org_id, eb_id); los NULL no chocan.
--   propiedades.eb_estatus: el estatus original de EasyBroker (published,
--     not_published, reserved, sold, rented, suspended).
--   contactos_propiedades.comentario: el comentario del interés.
--   cierres.propiedad_id deja de ser obligatorio: EasyBroker tiene
--     operaciones de inmuebles que no están en su inventario.
--   eb_migracion / eb_migracion_pasos: el avance por paso y página, para que
--     la migración sobreviva a un redeploy y se reanude donde iba.
--   eb_paquete / eb_paquete_manifiesto: datos de EasyBroker que la API
--     pública no expone (tareas, historial, operaciones, intereses,
--     conversaciones, listas), cargados desde el conector, y cuántos dice
--     EasyBroker que hay de cada cosa (para el reporte final).
--   contactos_fusionados: los eb_id de contactos que la limpieza de
--     duplicados juntó en otro, para que el reporte siga cuadrando.
--   listas_propiedades / listas_items: las listas de EasyBroker.
--
-- Sólo el backend (service role) escribe estas tablas. Idempotente.
-- Correr en Supabase → SQL Editor → Run, ANTES de iniciar la migración.
-- ═══════════════════════════════════════════════════════════════════════════

begin;

-- ── eb_id en las tablas destino ─────────────────────────────────────────────
alter table public.contactos
  add column if not exists eb_id text,
  add column if not exists eb_estatus text;
create unique index if not exists contactos_org_eb_id on public.contactos (org_id, eb_id);

alter table public.propiedades
  add column if not exists eb_estatus text;
create index if not exists idx_propiedades_org_eb_estatus on public.propiedades (org_id, eb_estatus)
  where eb_public_id is not null;

alter table public.tareas
  add column if not exists eb_id text;
create unique index if not exists tareas_org_eb_id on public.tareas (org_id, eb_id);

alter table public.actividades
  add column if not exists eb_id text;
create unique index if not exists actividades_org_eb_id on public.actividades (org_id, eb_id);

alter table public.cierres
  add column if not exists eb_id text,
  add column if not exists eb_estatus text;
alter table public.cierres alter column propiedad_id drop not null;
create unique index if not exists cierres_org_eb_id on public.cierres (org_id, eb_id);

alter table public.contactos_propiedades
  add column if not exists org_id uuid,
  add column if not exists eb_id text,
  add column if not exists eb_estatus text,
  add column if not exists comentario text,
  add column if not exists updated_at timestamptz;
create unique index if not exists contactos_propiedades_org_eb_id on public.contactos_propiedades (org_id, eb_id);

-- ── Listas ──────────────────────────────────────────────────────────────────
create table if not exists public.listas_propiedades (
  id uuid primary key default gen_random_uuid(),
  user_id uuid
);
alter table public.listas_propiedades
  add column if not exists org_id uuid,
  add column if not exists eb_id text,
  add column if not exists nombre text,
  add column if not exists dueno_nombre text,
  add column if not exists share_url text,
  add column if not exists contactos jsonb not null default '[]'::jsonb,
  add column if not exists created_at timestamptz default now(),
  add column if not exists updated_at timestamptz default now();
create unique index if not exists listas_propiedades_org_eb_id on public.listas_propiedades (org_id, eb_id);

create table if not exists public.listas_items (
  id uuid primary key default gen_random_uuid(),
  lista_id uuid
);
alter table public.listas_items
  add column if not exists propiedad_id uuid,
  add column if not exists eb_public_id text,
  add column if not exists user_id uuid,
  add column if not exists created_at timestamptz default now();
create unique index if not exists listas_items_lista_eb on public.listas_items (lista_id, eb_public_id);

alter table public.listas_propiedades enable row level security;
alter table public.listas_items enable row level security;
do $$
begin
  if exists (select 1 from pg_proc where proname = 'mis_org_ids') then
    execute 'drop policy if exists "equipo ve listas de su organizacion" on public.listas_propiedades';
    execute 'create policy "equipo ve listas de su organizacion" on public.listas_propiedades for select
               using (org_id in (select public.mis_org_ids()) or user_id = auth.uid())';
    execute 'drop policy if exists "equipo ve items de sus listas" on public.listas_items';
    execute 'create policy "equipo ve items de sus listas" on public.listas_items for select
               using (lista_id in (select id from public.listas_propiedades
                                    where org_id in (select public.mis_org_ids()) or user_id = auth.uid()))';
  end if;
end $$;

-- ── Avance persistente ──────────────────────────────────────────────────────
create table if not exists public.eb_migracion (
  org_id uuid primary key,
  user_id uuid not null,
  estado text not null default 'pendiente',        -- pendiente | en_curso | pausada | terminada | error
  error text,
  lease_dueno text,
  lease_hasta timestamptz,
  reporte jsonb,
  iniciada_en timestamptz default now(),
  terminada_en timestamptz,
  actualizado_en timestamptz default now(),
  constraint eb_migracion_estado_check
    check (estado in ('pendiente', 'en_curso', 'pausada', 'terminada', 'error'))
);

create table if not exists public.eb_migracion_pasos (
  org_id uuid not null,
  paso text not null,
  orden integer not null default 0,
  estado text not null default 'pendiente',        -- pendiente | en_curso | terminado | error
  cursor jsonb not null default '{}'::jsonb,
  paginas integer not null default 0,
  conteos jsonb not null default '{}'::jsonb,
  error text,
  intentos integer not null default 0,
  actualizado_en timestamptz default now(),
  primary key (org_id, paso),
  constraint eb_migracion_pasos_estado_check
    check (estado in ('pendiente', 'en_curso', 'terminado', 'error'))
);

-- ── Paquete del conector ────────────────────────────────────────────────────
create table if not exists public.eb_paquete (
  org_id uuid not null,
  entidad text not null,       -- contacto | tarea | evento | operacion | interes | conversacion | lista
  eb_id text not null,
  payload jsonb not null,
  recibido_en timestamptz default now(),
  primary key (org_id, entidad, eb_id)
);
create table if not exists public.eb_paquete_manifiesto (
  org_id uuid not null,
  entidad text not null,
  clave text not null default 'total',   -- total | pending | completed | closed | …
  total integer not null,
  registrado_en timestamptz default now(),
  primary key (org_id, entidad, clave)
);

-- ── Limpieza de duplicados ──────────────────────────────────────────────────
create table if not exists public.contactos_fusionados (
  org_id uuid,
  contacto_id text not null,          -- el que se quedó
  contacto_borrado_id text not null,  -- el que se fusionó
  eb_id text,
  eb_estatus text,
  datos jsonb,
  fusionado_en timestamptz default now(),
  primary key (contacto_borrado_id)
);
create index if not exists idx_contactos_fusionados_org on public.contactos_fusionados (org_id, eb_estatus);

-- Nadie fuera del backend lee ni escribe las tablas de trabajo.
alter table public.eb_migracion enable row level security;
alter table public.eb_migracion_pasos enable row level security;
alter table public.eb_paquete enable row level security;
alter table public.eb_paquete_manifiesto enable row level security;
alter table public.contactos_fusionados enable row level security;

commit;
