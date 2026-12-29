-- Búsqueda total de Cecil (2026-12-28). Idempotente.
--
-- buscar_todo: una sola consulta para la barra de búsqueda. Corre con los
-- permisos de quien busca (security invoker): RLS decide qué ve cada agente.
--   * Entiende acentos, plurales, claves, teléfonos escritos como sea, precios
--     ("menos de 3 millones", "entre 2 y 4 mdp") y recámaras o baños.
--   * Un inmueble también aparece por el nombre de su propietario.
-- buscar_sugerencias: lo pendiente de quien abre la barra, antes de escribir.
--
-- Copia local de Contactos e Inmuebles: cambiado_en deja que el navegador pida
-- sólo lo que cambió en vez de bajar todo cada vez. No es updated_at porque
-- ese ordena la lista y varios procesos no lo tocan.

alter table public.contactos   add column if not exists cambiado_en timestamptz default now();
alter table public.propiedades add column if not exists cambiado_en timestamptz default now();
create or replace function public.bk_marca_cambio() returns trigger language plpgsql set search_path = '' as
$$ begin new.cambiado_en := now(); return new; end $$;
drop trigger if exists trg_cambiado_en on public.contactos;
create trigger trg_cambiado_en before insert or update on public.contactos for each row execute function public.bk_marca_cambio();
drop trigger if exists trg_cambiado_en on public.propiedades;
create trigger trg_cambiado_en before insert or update on public.propiedades for each row execute function public.bk_marca_cambio();
create index if not exists idx_contactos_org_cambiado on public.contactos (org_id, cambiado_en);
create index if not exists idx_propiedades_org_cambiado on public.propiedades (org_id, cambiado_en);

create or replace function public.buscar_todo(p_q text, p_limite int default 5, p_seccion text default null)
returns jsonb language sql stable security invoker set search_path = public, pg_temp set statement_timeout = '6s' as $fn$
with cruda as (
  select btrim(regexp_replace(translate(lower(left(coalesce(p_q, ''), 120)), 'áàäâãéèëêíìïîóòöôõúùüûñç', 'aaaaaeeeeiiiiooooouuuunc'), '\s+', ' ', 'g')) as q,
         least(greatest(coalesce(p_limite, 5), 1), 40) as lim
), piezas as (
  select q, lim,
    regexp_match(q, '(?:entre|de) \$?([0-9][0-9.,]*) ?(millones|millon|mdp|mil|m|k)? (?:y|a) \$?([0-9][0-9.,]*) ?(millones|millon|mdp|mil|m|k)?\M') as rango,
    regexp_match(q, '(?:menos de|hasta|maximo|max|por debajo de) \$?([0-9][0-9.,]*) ?(millones|millon|mdp|mil|m|k)?\M') as tope,
    regexp_match(q, '(?:mas de|desde|minimo|arriba de) \$?([0-9][0-9.,]*) ?(millones|millon|mdp|mil|m|k)?\M') as piso,
    (regexp_match(q, '([0-9]{1,2}) ?(?:recamaras?|recs?|cuartos?|habitaciones|habitacion)\M'))[1]::int as rec,
    (regexp_match(q, '([0-9]{1,2}) ?(?:banos?)\M'))[1]::int as ban,
    case when q ~ '^[0-9 +().-]+$' then nullif(regexp_replace(q, '\D', '', 'g'), '') end as digitos
  from cruda
), montos as (
  select q, lim, rec, ban, case when length(digitos) >= 4 then right(digitos, 10) end as tel,
    (select replace(x.n, ',', '')::numeric * case when x.u in ('mil', 'k') then 1e3 when x.u is not null then 1e6 when replace(x.n, ',', '')::numeric < 1000 then 1e6 else 1 end
       from (select rtrim(coalesce(rango[1], piso[1]), '.,') n, coalesce(rango[2], rango[4], piso[2]) u) x where x.n ~ '^[0-9][0-9,]*(\.[0-9]+)?$') as pmin,
    (select replace(x.n, ',', '')::numeric * case when x.u in ('mil', 'k') then 1e3 when x.u is not null then 1e6 when replace(x.n, ',', '')::numeric < 1000 then 1e6 else 1 end
       from (select rtrim(coalesce(rango[3], tope[1]), '.,') n, coalesce(rango[4], tope[2]) u) x where x.n ~ '^[0-9][0-9,]*(\.[0-9]+)?$') as pmax,
    regexp_replace(regexp_replace(regexp_replace(q,
      '(entre|de) \$?[0-9][0-9.,]* ?(millones|millon|mdp|mil|m|k)? (y|a) \$?[0-9][0-9.,]* ?(millones|millon|mdp|mil|m|k)?\M', ' ', 'g'),
      '(menos de|hasta|maximo|max|por debajo de|mas de|desde|minimo|arriba de) \$?[0-9][0-9.,]* ?(millones|millon|mdp|mil|m|k)?\M( de pesos| pesos)?', ' ', 'g'),
      '[0-9]{1,2} ?(recamaras?|recs?|cuartos?|habitaciones|habitacion|banos?)\M', ' ', 'g') as resto
  from piezas
), partes as (
  select m.*, (m.pmin is not null or m.pmax is not null or m.rec is not null or m.ban is not null) as filtros,
    coalesce((select array_agg(case when length(t) <= 2 then '\m' else '' end ||
        replace(replace(replace(replace(replace(replace(
          case when t ~ '^dep(a|as|to|tos)$' then 'depa' when length(t) >= 5 and t ~ '[aeiou]s$' then left(t, -1) else t end,
          'a', '[aáàäâã]'), 'e', '[eéèëê]'), 'i', '[iíìïî]'), 'o', '[oóòöôõ]'), 'u', '[uúùüû]'), 'n', '[nñ]') order by n)
      from regexp_split_to_table(regexp_replace(m.resto, '[^a-z0-9@_-]+', ' ', 'g'), ' ') with ordinality as x(t, n)
      where t ~ '[a-z0-9]' and t not in ('de','la','el','los','las','en','con','y','a','del','para','por','un','una','que','al') and n <= 12), '{}') as pal
    , (regexp_match(m.resto, '\m(casa|depa|terreno|local|oficina|bodega|edificio)'))[1] as tipo
  from montos m
), k as (
  select *, case when tel is not null then '{}'::text[] else pal end as p,
         (tel is not null or cardinality(pal) > 0) as hay from partes
),
-- ── Contactos ──
ct as materialized (
  select c.id, c.nombre, c.telefono, c.tipo, c.estatus, c.empresa, c.es_potencial, c.updated_at,
    case when k.tel is not null then 80
         when c.nombre ~* ('^' || k.p[1]) and c.nombre ~* all (k.p) then 100
         when c.nombre ~* all (k.p) then 80 when c.nombre ~* any (k.p) then 45 else 10 end
      + case when c.es_potencial then 6 else 0 end + case when c.tipo = 'arrendador' then 4 else 0 end
      - case when c.estatus in ('descartado', 'spam') then 8 else 0 end as pts
  from k, contactos c
  where k.hay and not k.filtros and coalesce(p_seccion, 'contactos') in ('contactos', 'inmuebles')
    and case when k.tel is not null
      then regexp_replace(concat_ws('|', c.telefono, c.wa, c.telefonos::text), '[^0-9|,]', '', 'g') like '%' || k.tel || '%'
      else concat_ws(' ', c.nombre, c.apellido, c.empresa, c.puesto, c.email, c.telefono, c.notas, c.descripcion_privada, c.fuente, c.colonia,
             array_to_string(c.etiquetas, ' '), case c.tipo when 'arrendador' then 'propietario dueño' when 'colega' then 'colega agente' else c.tipo end) ~* all (k.p) end
),
-- ── Inmuebles (también por propietario) ──
deduenos as materialized (
  select v.propiedad_id, min(ct.nombre) as dueno from ct join contactos_propiedades v on v.contacto_id = ct.id and v.relacion = 'propietario'
  where ct.pts >= 70 group by 1
),
pr as (
  select p.id, p.titulo, coalesce(nullif(p.clave_interna, ''), p.eb_public_id) as clave, p.colonia, p.ciudad, p.precio, p.moneda, p.estatus, p.operacion,
    p.fotos[1] as foto, p.updated_at, d.dueno,
    case when k.p[1] is not null and concat_ws(' ', p.eb_public_id, p.clave_interna) ~* k.p[1] then 60 else 0 end
      + case when cardinality(k.p) > 0 and p.colonia ~* any (k.p) then 25 else 0 end
      + case when cardinality(k.p) > 0 and p.titulo ~* all (k.p) then 30 else 0 end
      + case when d.dueno is not null then 40 else 0 end
      + case p.estatus when 'activa' then 20 when 'reservada' then 16 when 'en_proceso' then 16 when 'ajena' then 4 else 0 end as pts
  from k cross join propiedades p left join deduenos d on d.propiedad_id = p.id
  where (k.hay or k.filtros) and coalesce(p_seccion, 'inmuebles') = 'inmuebles'
    and (k.pmin is null or p.precio >= k.pmin) and (k.pmax is null or (p.precio <= k.pmax and p.precio > 0))
    and (k.pmin is not null or k.pmax is null or k.pmax < 300000 or k.q ~ 'renta' or p.operacion is distinct from 'renta')  -- "menos de 3 millones" es una venta
    and (k.rec is null or p.recamaras >= k.rec) and (k.ban is null or p.banos >= k.ban)
    and (k.tipo is null or d.dueno is not null or p.tipo ilike '%' || k.tipo || '%')  -- "casa" no trae terrenos que mencionan una casa
    and (not k.filtros or p.estatus in ('activa', 'reservada', 'en_proceso', 'ajena'))
    and (d.dueno is not null or (k.tel is null and concat_ws(' ', p.titulo, p.tipo, p.subtipo, p.operacion, p.colonia, p.ciudad, p.calle, p.clave_interna, p.eb_public_id, p.estatus,
          case p.estatus when 'ajena' then 'colega' end, array_to_string(p.etiquetas, ' '), p.notas, p.descripcion_privada, p.descripcion) ~* all (k.p))
         or (k.tel is not null and regexp_replace(concat_ws(' ', p.agente_telefono, p.notas), '[ ()-]', '', 'g') like '%' || k.tel || '%'))
),
ta as (
  select t.id, t.titulo, t.fecha_entrega, t.completada, t.sin_hora, c.nombre as contacto, pp.titulo as inmueble
  from k cross join tareas t left join contactos c on c.id = t.contacto_id left join propiedades pp on pp.id = t.propiedad_id
  where k.hay and k.tel is null and not k.filtros and coalesce(p_seccion, 'tareas') = 'tareas'
    and concat_ws(' ', t.titulo, t.descripcion, t.notas, c.nombre) ~* all (k.p)
),
ch as (
  select v.id, coalesce(nullif(w.nombre, ''), w.wa_id) as nombre, w.wa_id, v.last_message_at, v.unread_count, m.body, m.created_at as cuando
  from k cross join wa2_conversaciones v join wa2_contactos w on w.id = v.contacto_id
  left join lateral (select x.body, x.created_at from wa2_mensajes x where k.tel is null and x.conversacion_id = v.id and x.body ~* all (k.p) order by x.created_at desc limit 1) m on true
  where k.hay and not k.filtros and coalesce(p_seccion, 'chats') = 'chats'
    and case when k.tel is not null then w.wa_id like '%' || k.tel || '%'
             else m.body is not null or concat_ws(' ', w.nombre, w.nombre_chat, w.nombre_agenda, w.nombre_wa, w.busca, w.resumen) ~* all (k.p) end
),
nt as (
  select a.id, a.texto, a.created_at, a.contacto_id, a.propiedad_id, c.nombre as contacto, pp.titulo as inmueble
  from k cross join actividades a left join contactos c on c.id = a.contacto_id left join propiedades pp on pp.id = a.propiedad_id
  where k.hay and not k.filtros and coalesce(p_seccion, 'notas') = 'notas' and a.tipo in ('nota', 'solicitud', 'mensaje', 'llamada', 'archivo')
    and case when k.tel is not null then regexp_replace(a.texto, '[ ()+-]', '', 'g') like '%' || k.tel || '%' else a.texto ~* all (k.p) end
),
ci as (
  select x.id, x.etapa, x.tipo_operacion, x.precio_cierre, x.moneda_cierre, x.fecha_cierre, x.propiedad_id, pp.titulo as inmueble, c.nombre as contacto
  from k cross join cierres x left join propiedades pp on pp.id = x.propiedad_id left join contactos c on c.id = x.comprador_contacto_id
  where k.hay and k.tel is null and not k.filtros and coalesce(p_seccion, 'cierres') = 'cierres'
    and concat_ws(' ', pp.titulo, pp.eb_public_id, pp.colonia, c.nombre, x.notas, x.asesor_nombre, x.opcionador_nombre) ~* all (k.p)
),
bz as (
  select b.id, b.nombre, b.telefono, b.canal, b.estado, b.mensaje, b.created_at
  from k cross join buzon_leads b
  where k.hay and not k.filtros and coalesce(p_seccion, 'buzon') = 'buzon'
    and case when k.tel is not null then regexp_replace(coalesce(b.telefono, ''), '\D', '', 'g') like '%' || k.tel || '%'
             else concat_ws(' ', b.nombre, b.email, b.mensaje, b.fuente, b.nota_interna) ~* all (k.p) end
),
ot as (
  select 'firma' as clase, f.id::text as id, f.titulo, f.estado as detalle, f.created_at as fecha from k cross join firma_documentos f
   where k.hay and k.tel is null and not k.filtros and coalesce(p_seccion, 'documentos') = 'documentos' and concat_ws(' ', f.titulo, f.folio, f.archivo_nombre) ~* all (k.p)
  union all
  select 'expediente', e.id::text, concat_ws(' ', coalesce(nullif(e.razon_social, ''), e.nombre), e.apellido_paterno, e.apellido_materno), e.estatus, null from k cross join pld_expedientes e
   where k.hay and k.tel is null and not k.filtros and coalesce(p_seccion, 'documentos') = 'documentos' and concat_ws(' ', e.nombre, e.apellido_paterno, e.apellido_materno, e.razon_social, e.rfc, e.curp, e.rfc_moral) ~* all (k.p)
  union all
  select 'movimiento', m.id::text, m.concepto, concat_ws(' ', m.tipo, to_char(m.monto, 'FM$999,999,999')), m.fecha::timestamptz from k cross join fin_movimientos m
   where k.hay and k.tel is null and not k.filtros and coalesce(p_seccion, 'documentos') = 'documentos' and concat_ws(' ', m.concepto, m.notas, m.beneficiario) ~* all (k.p)
)
select jsonb_build_object(
  'entendido', (select jsonb_strip_nulls(jsonb_build_object('precio_min', pmin, 'precio_max', pmax, 'recamaras', rec, 'banos', ban, 'telefono', tel)) from k),
  'inmuebles', (select jsonb_build_object('n', (select count(*) from pr), 'filas', coalesce(jsonb_agg(to_jsonb(x) - 'pts' - 'updated_at'), '[]')) from (select * from pr order by pts desc, updated_at desc limit (select lim from k)) x),
  'contactos', (select jsonb_build_object('n', case when p_seccion = 'inmuebles' then 0 else (select count(*) from ct) end, 'filas', coalesce(jsonb_agg(to_jsonb(x) - 'pts' - 'updated_at'), '[]')) from (select ct.*, (select count(*) from contactos_propiedades v where v.contacto_id = ct.id and v.relacion = 'propietario') as es_dueno_de from ct where p_seccion is distinct from 'inmuebles' order by pts desc, updated_at desc limit (select lim from k)) x),
  'tareas', (select jsonb_build_object('n', (select count(*) from ta), 'filas', coalesce(jsonb_agg(to_jsonb(x)), '[]')) from (select * from ta order by coalesce(completada, false), abs(extract(epoch from coalesce(fecha_entrega, 'epoch') - now())) limit (select lim from k)) x),
  'chats', (select jsonb_build_object('n', (select count(*) from ch), 'filas', coalesce(jsonb_agg(to_jsonb(x) || jsonb_build_object('body', left(x.body, 600))), '[]')) from (select * from ch order by last_message_at desc nulls last limit (select lim from k)) x),
  'notas', (select jsonb_build_object('n', (select count(*) from nt), 'filas', coalesce(jsonb_agg(to_jsonb(x) || jsonb_build_object('texto', left(x.texto, 1500))), '[]')) from (select * from nt order by created_at desc limit (select lim from k)) x),
  'cierres', (select jsonb_build_object('n', (select count(*) from ci), 'filas', coalesce(jsonb_agg(to_jsonb(x)), '[]')) from (select * from ci order by fecha_cierre desc nulls last limit (select lim from k)) x),
  'buzon', (select jsonb_build_object('n', (select count(*) from bz), 'filas', coalesce(jsonb_agg(to_jsonb(x) || jsonb_build_object('mensaje', left(x.mensaje, 600))), '[]')) from (select * from bz order by created_at desc limit (select lim from k)) x),
  'documentos', (select jsonb_build_object('n', (select count(*) from ot), 'filas', coalesce(jsonb_agg(to_jsonb(x)), '[]')) from (select * from ot order by fecha desc nulls last limit (select lim from k)) x)
)
$fn$;

create or replace function public.buscar_sugerencias()
returns jsonb language sql stable security invoker set search_path = public, pg_temp set statement_timeout = '4s' as $fn$
select jsonb_build_object(
  'tareas', (select coalesce(jsonb_agg(to_jsonb(x)), '[]') from (
     select t.id, t.titulo, t.fecha_entrega, t.sin_hora, c.nombre as contacto from tareas t left join contactos c on c.id = t.contacto_id
      where t.completada is not true and coalesce(t.asignado_a, t.user_id) = (select auth.uid())
        and t.fecha_entrega >= now() - interval '7 days' and t.fecha_entrega < now() + interval '36 hours'
      order by abs(extract(epoch from t.fecha_entrega - now())) limit 3) x),
  'chats', (select coalesce(jsonb_agg(to_jsonb(x)), '[]') from (
     select v.id, coalesce(nullif(w.nombre, ''), w.wa_id) as nombre, w.wa_id, v.unread_count, v.last_message_at from wa2_conversaciones v join wa2_contactos w on w.id = v.contacto_id
      where v.unread_count > 0 and v.last_message_at > now() - interval '3 days' order by v.last_message_at desc limit 3) x))
$fn$;

revoke all on function public.buscar_todo(text, int, text) from public, anon;
revoke all on function public.buscar_sugerencias() from public, anon;
grant execute on function public.buscar_todo(text, int, text) to authenticated;
grant execute on function public.buscar_sugerencias() to authenticated;
