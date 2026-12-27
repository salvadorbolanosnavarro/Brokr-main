-- Extracción de EasyBroker desde el servidor (sin computadora de por medio).
-- Idempotente. Sólo el servidor (service role) lee y escribe estas tablas:
-- RLS encendido y sin políticas.
create table if not exists public.eb_extraccion (
  org_id uuid primary key,
  user_id uuid not null,                    -- a nombre de quién se importa
  estado text not null default 'por_conectar'
    check (estado in ('por_conectar', 'conectada', 'en_curso', 'pausada', 'terminada', 'error')),
  sesion text,                              -- sesión de EasyBroker, cifrada
  cuenta jsonb,                             -- qué cuenta se conectó, para comprobarla antes de iniciar
  enlace_hash text unique,                  -- liga de un solo uso para conectar
  enlace_vence timestamptz,
  estado_oauth_hash text unique,
  hasta date,                               -- último día que se extrae
  tope_diario integer not null default 900,
  dia date,
  llamadas_dia integer not null default 0,
  llamadas_total integer not null default 0,
  espera_hasta timestamptz,
  fallos integer not null default 0,
  error text,
  lease_dueno text,
  lease_hasta timestamptz,
  creado_en timestamptz default now(),
  actualizado_en timestamptz default now()
);
create table if not exists public.eb_extraccion_ventanas (
  org_id uuid not null,
  clave text not null,
  total integer not null,
  obtenido integer,                         -- sólo si faltó algo
  motivo text,
  en timestamptz default now(),
  primary key (org_id, clave)
);
alter table public.eb_extraccion enable row level security;
alter table public.eb_extraccion_ventanas enable row level security;
revoke all on public.eb_extraccion, public.eb_extraccion_ventanas from anon, authenticated;
