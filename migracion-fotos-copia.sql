-- Copia a Cecil de las fotos de inmuebles que siguen en servidores ajenos
-- (EasyBroker). Idempotente. Sólo el servidor (service role) usa esto: RLS
-- encendido y sin políticas. Trabajo: core/fotos_nube.py.
create table if not exists public.fotos_copia (
  org_id uuid primary key,
  estado text not null default 'lista'
    check (estado in ('lista', 'en_curso', 'pausada', 'terminada', 'error')),
  espera_hasta timestamptz,
  fallos integer not null default 0,
  error text,
  lease_dueno text,
  lease_hasta timestamptz,
  creado_en timestamptz default now(),
  actualizado_en timestamptz default now()
);
-- Una fila por foto: la liga original se conserva para poder regresarla.
create table if not exists public.fotos_copia_detalle (
  org_id uuid not null,
  propiedad_id uuid not null,
  huella text not null,                     -- md5 de la liga original
  original text not null,
  nueva text,
  intentos integer not null default 0,
  en timestamptz default now(),
  primary key (propiedad_id, huella)
);
create index if not exists fotos_copia_detalle_org on public.fotos_copia_detalle (org_id);
alter table public.fotos_copia enable row level security;
alter table public.fotos_copia_detalle enable row level security;
revoke all on public.fotos_copia, public.fotos_copia_detalle from anon, authenticated;

-- Las que faltan: ni son de Cecil, ni ya se copiaron, ni fallaron tres veces.
create or replace function public.fotos_copia_pendientes(p_org uuid, p_base text, p_limite integer)
returns table (propiedad_id uuid, huella text, original text, intentos integer)
language sql stable set search_path = public as $$
  select distinct on (coalesce(d.intentos, 0), p.id, md5(u.f)) p.id, md5(u.f), u.f, coalesce(d.intentos, 0)
    from propiedades p
    cross join lateral unnest(p.fotos) u(f)
    left join fotos_copia_detalle d on d.propiedad_id = p.id and d.huella = md5(u.f)
   where p.org_id = p_org
     and (u.f like 'http%' or u.f like 'data:image/%')
     and position(p_base in u.f) = 0
     and d.nueva is null and coalesce(d.intentos, 0) < 3
   order by coalesce(d.intentos, 0), p.id, md5(u.f)
   limit p_limite
$$;

-- Cambia sólo las ligas ya copiadas, en su lugar y de un golpe: si alguien
-- agrega, quita u ordena fotos mientras se copia, su cambio se respeta.
create or replace function public.fotos_copia_aplicar(p_org uuid, p_ids uuid[])
returns integer language plpgsql set search_path = public as $$
declare n integer;
begin
  update propiedades p
     set fotos = (select array_agg(coalesce(d.nueva, u.f) order by u.n)
                    from unnest(p.fotos) with ordinality u(f, n)
                    left join fotos_copia_detalle d on d.propiedad_id = p.id and d.huella = md5(u.f))
   where p.org_id = p_org and p.id = any (p_ids)
     and exists (select 1 from unnest(p.fotos) f
                   join fotos_copia_detalle d on d.propiedad_id = p.id and d.huella = md5(f) and d.nueva is not null);
  get diagnostics n = row_count;
  return n;
end $$;

-- Marcha atrás: regresa las ligas originales. No borra las copias.
create or replace function public.fotos_copia_regresar(p_org uuid)
returns integer language plpgsql set search_path = public as $$
declare n integer;
begin
  update propiedades p
     set fotos = (select array_agg(coalesce((select d.original from fotos_copia_detalle d
                                              where d.propiedad_id = p.id and d.nueva = u.f limit 1), u.f) order by u.n)
                    from unnest(p.fotos) with ordinality u(f, n))
   where p.org_id = p_org
     and exists (select 1 from fotos_copia_detalle d where d.propiedad_id = p.id and d.nueva = any (p.fotos));
  get diagnostics n = row_count;
  return n;
end $$;
revoke all on function public.fotos_copia_pendientes(uuid, text, integer), public.fotos_copia_aplicar(uuid, uuid[]),
  public.fotos_copia_regresar(uuid) from public, anon, authenticated;
grant execute on function public.fotos_copia_pendientes(uuid, text, integer), public.fotos_copia_aplicar(uuid, uuid[]),
  public.fotos_copia_regresar(uuid) to service_role;
