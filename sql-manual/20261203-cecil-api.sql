-- API, MCP y Zapier de Cecil (paquete cecil_api/). Crea DOS tablas nuevas y no
-- toca ninguna existente. Ninguna tiene políticas RLS: solo el servidor (service
-- role) las lee y escribe; el navegador no puede verlas.
--
-- cecil_api_llaves:    llaves de la API. Solo se guarda la huella SHA-256; la
--                      llave completa se muestra una sola vez al crearla.
-- cecil_api_bitacora:  quién usó qué operación, cuándo y con qué resultado.
--                      Nunca guarda datos de clientes.
--
-- Al borrar una cuenta (auth.users) se borran sus llaves y su bitácora.
-- Reversa: drop table public.cecil_api_bitacora; drop table public.cecil_api_llaves;

create table if not exists public.cecil_api_llaves (
  id            uuid primary key default gen_random_uuid(),
  user_id       uuid not null references auth.users(id) on delete cascade,
  nombre        text not null check (char_length(nombre) between 1 and 80),
  prefijo       text not null,
  hash          text not null unique check (char_length(hash) = 64),
  permisos      text[] not null default array['leer:*'],
  origen        text not null default 'manual' check (origen in ('manual', 'oauth', 'zapier')),
  creada_en     timestamptz not null default now(),
  ultimo_uso_en timestamptz,
  expira_en     timestamptz,
  revocada_en   timestamptz
);
create index if not exists cecil_api_llaves_user_idx on public.cecil_api_llaves (user_id);
alter table public.cecil_api_llaves enable row level security;
revoke all on public.cecil_api_llaves from anon, authenticated;

create table if not exists public.cecil_api_bitacora (
  id         bigint generated always as identity primary key,
  llave_id   uuid references public.cecil_api_llaves(id) on delete set null,
  user_id    uuid not null references auth.users(id) on delete cascade,
  operacion  text not null,
  accion     text not null,
  canal      text not null,
  status     integer not null,
  ms         integer not null,
  creada_en  timestamptz not null default now()
);
create index if not exists cecil_api_bitacora_user_idx on public.cecil_api_bitacora (user_id, creada_en desc);
alter table public.cecil_api_bitacora enable row level security;
revoke all on public.cecil_api_bitacora from anon, authenticated;
