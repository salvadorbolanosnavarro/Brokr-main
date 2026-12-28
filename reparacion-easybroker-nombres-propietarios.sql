-- Reparación de la migración de EasyBroker (2026-12-28). Idempotente.
-- 1) Contactos que ya existían por WhatsApp: recuperan el nombre que el equipo
--    escribió en EasyBroker (misma regla que core/eb_contactos.conviene_nombre_eb).
-- 2) Inmuebles: se liga a su propietario, tomado de las operaciones de EasyBroker.
-- Los nombres anteriores quedan en respaldo_nombres_contactos_20261228.
begin;

create table if not exists public.respaldo_nombres_contactos_20261228 (
  contacto_id text primary key, org_id uuid, nombre_anterior text, nombre_nuevo text, cambiado_en timestamptz default now());
alter table public.respaldo_nombres_contactos_20261228 enable row level security;
revoke all on public.respaldo_nombres_contactos_20261228 from anon, authenticated;

create or replace function pg_temp.clave(t text) returns text language sql immutable as
$$ select btrim(regexp_replace(translate(lower(coalesce(t, '')), 'áàäâãéèëêíìïîóòöôõúùüûñç', 'aaaaaeeeeiiiiooooouuuunc'), '\s+', ' ', 'g')) $$;
create or replace function pg_temp.real(t text) returns boolean language sql immutable as
$$ select length(regexp_replace(pg_temp.clave(t), '[^[:alpha:]]', '', 'g')) >= 2 and pg_temp.clave(t) !~ '@'
      and pg_temp.clave(t) not in ('sin nombre', 'contacto', 'lead whatsapp', 'no tenemos su nombre') $$;

create temp table nuevos on commit drop as
with n as (
  select org_id, payload->'contact'->>'id' as id, payload->'contact'->>'full_name' as nm, recibido_en from eb_paquete where entidad = 'interes'
  union all select org_id, c->>'id', c->>'full_name', recibido_en from eb_paquete, jsonb_array_elements(payload->'contacts') c where entidad in ('evento', 'tarea')
  union all select org_id, payload->>'id', payload->>'full_name', recibido_en from eb_paquete where entidad = 'contacto'
  union all select org_id, payload->'owner'->>'contact_id', payload->'owner'->>'name', recibido_en from eb_paquete where entidad = 'operacion'
  union all select org_id, payload->'client'->>'contact_id', payload->'client'->>'name', recibido_en from eb_paquete where entidad = 'operacion'
), u as (select distinct on (org_id, id) org_id, id, btrim(nm) as nm from n where pg_temp.real(nm) order by org_id, id, recibido_en desc, length(nm) desc)
select c.id, c.org_id, c.nombre as antes, left(u.nm, 120) as ahora
  from contactos c join u on u.org_id = c.org_id and u.id = c.eb_id
 where c.nombre is distinct from u.nm and c.name_source is distinct from 'manual'
   and not exists (select 1 from respaldo_nombres_contactos_20261228 b where b.contacto_id = c.id)
   and (not pg_temp.real(c.nombre)
        or ('WhatsApp 2.0' = any(c.etiquetas)
            and not string_to_array(pg_temp.clave(u.nm), ' ') <@ string_to_array(pg_temp.clave(c.nombre), ' ')));

insert into respaldo_nombres_contactos_20261228 (contacto_id, org_id, nombre_anterior, nombre_nuevo)
select id, org_id, antes, ahora from nuevos;
update contactos c set nombre = n.ahora, updated_at = now() from nuevos n where c.id = n.id;

insert into contactos_propiedades (org_id, user_id, contacto_id, propiedad_id, relacion, eb_id)
select distinct on (p.id, c.id) p.org_id, m.user_id, c.id, p.id, 'propietario',
       'propietario:' || (e.payload->'owner'->>'contact_id') || ':' || p.eb_public_id
  from eb_paquete e
  join eb_migracion m on m.org_id = e.org_id
  join propiedades p on p.org_id = e.org_id and p.eb_public_id = e.payload->'property'->>'public_id'
  join contactos c on c.org_id = e.org_id and c.eb_id = e.payload->'owner'->>'contact_id'
 where e.entidad = 'operacion'
on conflict do nothing;

commit;
