-- ─────────────────────────────────────────────────────────────────────────
-- migracion-agenda-estadisticas.sql
--   1. tareas.sin_hora: la tarea vence un día, sin hora. No cambia ninguna
--      tarea creada en Cecil; marca las importadas de EasyBroker cuyo dato
--      original (eb_paquete, entidad "tarea", campo "due") trae sólo el día.
--   2. Políticas: mi_org(), es_admin_org() y org_permiso() se calculan una vez
--      por consulta y no una vez por renglón. Los permisos son los mismos.
--   3. estadisticas_resumen(): los totales de Estadísticas, en una respuesta.
-- Correr ANTES de publicar el código. Se puede correr más de una vez.
-- ─────────────────────────────────────────────────────────────────────────
begin;

-- ── 1. Tareas sin hora ───────────────────────────────────────────────────
alter table public.tareas add column if not exists sin_hora boolean not null default false;
comment on column public.tareas.sin_hora is
  'Vence ese día, sin hora. fecha_entrega guarda el mediodía de México sólo para conservar el día.';

-- Sólo si la fecha sigue siendo la importada (mediodía de México, o la
-- medianoche UTC de las primeras importaciones): lo movido a mano no se toca.
update public.tareas t
   set sin_hora = true,
       fecha_entrega = ((p.payload->>'due') || 'T12:00:00-06:00')::timestamptz
  from public.eb_paquete p
 where p.org_id = t.org_id and p.entidad = 'tarea' and p.eb_id = t.eb_id
   and p.payload->>'due' ~ '^\d{4}-\d{2}-\d{2}$'
   and not t.sin_hora
   and t.fecha_entrega in (((p.payload->>'due') || 'T12:00:00-06:00')::timestamptz,
                           ((p.payload->>'due') || 'T00:00:00Z')::timestamptz);

-- ── 2. Políticas calculadas una vez por consulta ─────────────────────────
alter policy org_acceso on public.actividades
  using (org_id = (select mi_org()) and ((select es_admin_org()) or user_id = (select auth.uid())))
  with check (org_id = (select mi_org()) and user_id = (select auth.uid()));
alter policy org_acceso on public.contactos_propiedades
  using (org_id = (select mi_org())) with check (org_id = (select mi_org()));
alter policy "comisiones visibles con permiso" on public.cierres
  using (org_id in (select mis_org_ids()) and (select org_permiso('ver_comisiones')));

-- ── 3. Totales de Estadísticas ───────────────────────────────────────────
-- SECURITY INVOKER: cada quien cuenta sólo lo que ya puede ver.
-- «tramo» = periodo más corto en el que cae la fecha: 0 semana (7 días),
-- 1 mes (30), 2 trimestre (90), 3 anterior. Un periodo suma sus tramos.
create or replace function public.estadisticas_resumen(p_zona text default 'America/Mexico_City')
returns jsonb
language sql
stable
security invoker
set search_path to 'public'
as $$
with r as materialized (
  select h.hoy,
         (h.hoy - 7)::timestamp at time zone p_zona as d7,
         (h.hoy - 30)::timestamp at time zone p_zona as d30,
         (h.hoy - 90)::timestamp at time zone p_zona as d90,
         (h.hoy - 400)::timestamp at time zone p_zona as d400
    from (select (now() at time zone p_zona)::date as hoy) h
),
c as materialized (
  select c.nombre, c.created_at, lower(coalesce(nullif(c.estatus, ''), 'nuevo')) as estatus,
         coalesce(nullif(c.fuente, ''), 'Sin especificar') as fuente, coalesce(nullif(c.tipo, ''), 'otro') as tipo,
         c.es_potencial as pot, (c.created_at at time zone p_zona)::date as dia,
         case when c.created_at >= r.d7 then 0 when c.created_at >= r.d30 then 1 when c.created_at >= r.d90 then 2 else 3 end as tramo,
         case when c.fecha_cambio_estatus <> c.created_at
              then extract(epoch from c.fecha_cambio_estatus - c.created_at) / 86400 end as dias
    from contactos c, r
),
a as materialized (
  select coalesce(a.tipo, 'otro') as tipo, a.propiedad_id, (a.created_at at time zone p_zona)::date as dia, a.created_at >= r.d400 as reciente,
         case when a.created_at >= r.d7 then 0 when a.created_at >= r.d30 then 1 when a.created_at >= r.d90 then 2 else 3 end as tramo
    from actividades a, r
),
t as materialized (
  select t.propiedad_id, coalesce(t.completada, false) as hecha, (t.created_at at time zone p_zona)::date as dia, t.created_at >= r.d400 as reciente,
         case when t.created_at >= r.d7 then 0 when t.created_at >= r.d30 then 1 when t.created_at >= r.d90 then 2 else 3 end as tramo,
         coalesce(t.titulo, '') ~* 'visita|cita|recorrido|mostrar|muestra|ense[nñ]ar|showing|tour' as visita,
         case when t.sin_hora then (t.fecha_entrega at time zone p_zona)::date < r.hoy else t.fecha_entrega < now() end as vencida
    from tareas t, r
)
select jsonb_build_object(
  'contactos', jsonb_build_object(
    'grupos', (select coalesce(jsonb_agg(to_jsonb(g)), '[]') from (
        select tramo, estatus, fuente, tipo, pot, count(*) as n from c group by 1, 2, 3, 4, 5) g),
    'serie', (select coalesce(jsonb_agg(to_jsonb(g)), '[]') from (
        select dia as fecha, count(*) as todos, count(*) filter (where pot) as leads
          from c, r where c.created_at >= r.d400 group by 1 order by 1) g),
    'recientes', (select coalesce(jsonb_agg(to_jsonb(g) - 'k'), '[]') from (
        select estatus, nombre, fuente, created_at, row_number() over (partition by estatus order by created_at desc nulls last) as k from c) g
        where k <= 2),
    'dias', (select jsonb_build_object(
        'semana', percentile_cont(0.5) within group (order by dias) filter (where tramo = 0),
        'mes', percentile_cont(0.5) within group (order by dias) filter (where tramo <= 1),
        'trimestre', percentile_cont(0.5) within group (order by dias) filter (where tramo <= 2),
        'todo', percentile_cont(0.5) within group (order by dias)) from c where dias between 0 and 1825)),
  'actividades', jsonb_build_object(
    'grupos', (select coalesce(jsonb_agg(to_jsonb(g)), '[]') from (select tramo, tipo, count(*) as n from a group by 1, 2) g),
    'serie', (select coalesce(jsonb_agg(to_jsonb(g)), '[]') from (select dia as fecha, count(*) as valor from a where reciente group by 1 order by 1) g),
    'inmuebles', (select coalesce(jsonb_object_agg(g.propiedad_id, g.v), '{}') from (
        select propiedad_id, jsonb_build_array(count(*) filter (where tramo = 0), count(*) filter (where tramo = 1),
               count(*) filter (where tramo = 2), count(*) filter (where tramo = 3)) as v
          from a where propiedad_id is not null group by 1) g),
    'inmuebles_dia', (select coalesce(jsonb_object_agg(g.propiedad_id, g.v), '{}') from (
        select propiedad_id, jsonb_object_agg(dia, n) as v
          from (select propiedad_id, dia, count(*) as n from a where propiedad_id is not null and reciente group by 1, 2) d group by 1) g)),
  'tareas', jsonb_build_object(
    'pendientes', (select count(*) from t where not hecha),
    'vencidas', (select count(*) from t where not hecha and vencida),
    'grupos', (select coalesce(jsonb_agg(to_jsonb(g)), '[]') from (select tramo, count(*) as n, count(*) filter (where hecha) as hechas from t group by 1) g),
    'serie', (select coalesce(jsonb_agg(to_jsonb(g)), '[]') from (select dia as fecha, count(*) as valor from t where reciente group by 1 order by 1) g),
    'inmuebles', (select coalesce(jsonb_object_agg(g.propiedad_id, to_jsonb(g) - 'propiedad_id'), '{}') from (
        select propiedad_id, count(*) as n, count(*) filter (where hecha) as hechas, count(*) filter (where visita) as visitas,
               count(*) filter (where visita and hecha) as realizadas from t where propiedad_id is not null group by 1) g)),
  'interes', (select coalesce(jsonb_object_agg(g.propiedad_id, g.v), '{}') from (
      select propiedad_id, jsonb_build_array(count(*) filter (where coalesce(relacion, 'interes') = 'interes'), count(*)) as v
        from contactos_propiedades where propiedad_id is not null group by 1) g),
  -- Comisión ganada: operaciones cerradas por su fecha de cierre. null = sin permiso para verla.
  'comision', (select case when (select org_permiso('ver_comisiones')) then (
      select coalesce(jsonb_object_agg(g.moneda, to_jsonb(g) - 'moneda'), '{}') from (
        select coalesce(x.moneda_comision, x.moneda_cierre, 'MXN') as moneda,
               coalesce(sum(x.comision_total) filter (where x.fecha_cierre between r.hoy - 7 and r.hoy), 0) as semana,
               coalesce(sum(x.comision_total) filter (where x.fecha_cierre between r.hoy - 30 and r.hoy), 0) as mes,
               coalesce(sum(x.comision_total) filter (where x.fecha_cierre between r.hoy - 90 and r.hoy), 0) as trimestre,
               coalesce(sum(x.comision_total), 0) as todo
          from cierres x, r where x.etapa = 'cerrada' group by 1) g) end),
  'propiedades', (select coalesce(jsonb_agg(jsonb_strip_nulls(to_jsonb(g)) order by g.created_at desc nulls last, g.id), '[]') from (
      select id, titulo, clave_interna, tipo, operacion, estatus, precio, moneda, archivada, coalesce(fecha_alta, created_at) as created_at, updated_at,
             colonia, ciudad, estado, m2_construccion, m2_terreno, recamaras, banos, estacionamientos, anio_construccion,
             comision_venta_pct, comision_renta_meses, comision_venta_monto, comision_renta_monto
        from propiedades) g)
);
$$;
revoke all on function public.estadisticas_resumen(text) from public, anon;
grant execute on function public.estadisticas_resumen(text) to authenticated;

commit;
notify pgrst, 'reload schema';
