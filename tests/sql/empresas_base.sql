-- ESTRUCTURA de producción (28-dic-2026) de las tablas que toca
-- 20261228-invitaciones-solo-cuentas-nuevas.sql. Sin datos de nadie.
do $$ begin create role anon nologin; exception when duplicate_object then null; end $$;
do $$ begin create role authenticated nologin; exception when duplicate_object then null; end $$;
do $$ begin create role service_role nologin bypassrls; exception when duplicate_object then null; end $$;
create schema auth; create schema extensions;
create table auth.users(id uuid primary key default gen_random_uuid(), email text, email_confirmed_at timestamptz, raw_user_meta_data jsonb default '{}');
create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
create function auth.role() returns text language sql stable as $$ select current_user::text $$;
create function auth.jwt() returns jsonb language sql stable as $$ select jsonb_build_object('sub',auth.uid(),'email',current_setting('request.jwt.claim.email',true)) $$;
grant usage on schema auth,public to anon,authenticated,service_role;
create table public.actividades(id uuid default gen_random_uuid(),user_id uuid,tipo text,categoria text,texto text,contacto_id text,propiedad_id uuid,meta jsonb,created_at timestamp with time zone,org_id uuid,adjuntos jsonb,editado_en timestamp with time zone,editado_por uuid,urgente boolean,para_usuario uuid,atendido_en timestamp with time zone,atendido_por uuid,eb_id text);
create table public.buzon_leads(id uuid default gen_random_uuid(),org_id uuid,user_id uuid,canal text,estado text,contacto_id text,propiedad_id uuid,fuente_id uuid,fuente text,nombre text,telefono text,email text,mensaje text,referencia text,asignado_a uuid,asignado_en timestamp with time zone,atendido_en timestamp with time zone,primera_respuesta_en timestamp with time zone,nota_interna text,datos jsonb,ultimo_mensaje_en timestamp with time zone,created_at timestamp with time zone,updated_at timestamp with time zone);
create table public.cierres(id uuid default gen_random_uuid(),org_id uuid,propiedad_id uuid,user_id uuid,tipo_operacion text,etapa text,fecha_reserva date,monto_reserva numeric,moneda_reserva text,fecha_cierre date,precio_cierre numeric,moneda_cierre text,comprador_contacto_id text,comision_tipo text,comision_valor numeric,comision_total numeric,moneda_comision text,comision_inmobiliaria numeric,opcionador_user_id uuid,opcionador_contacto_id text,opcionador_nombre text,opcionador_comision numeric,asesor_user_id uuid,asesor_contacto_id text,asesor_nombre text,asesor_comision numeric,precio_publicacion numeric,publicada_en timestamp with time zone,notas text,cobrado boolean,origen text,created_at timestamp with time zone,updated_at timestamp with time zone,eb_id text,eb_estatus text);
create table public.contactos(id text,user_id uuid,nombre text,telefono text,wa text,email text,tipo text,sexo text,empresa text,calle text,num_ext text,num_int text,colonia text,cp text,mpio text,notas text,operaciones jsonb,created_at timestamp with time zone,updated_at timestamp with time zone,apellido text,puesto text,fuente text,estatus text,probabilidad text,etiquetas text[],foto_url text,telefonos jsonb,emails jsonb,asesor_asignado_id uuid,fecha_cambio_estatus timestamp with time zone,es_potencial boolean,tel_norm text,wa_norm text,org_id uuid,etapa text,agente_asignado uuid,descripcion_privada text,asignado_a uuid,fuente_id uuid,correos jsonb,redes jsonb,etapa_cambiada_en timestamp with time zone,name_source text,eb_id text,eb_estatus text);
create table public.contactos_propiedades(id uuid default gen_random_uuid(),user_id uuid,contacto_id text,propiedad_id uuid,relacion text,created_at timestamp with time zone,org_id uuid,eb_id text,eb_estatus text,comentario text,updated_at timestamp with time zone);
create table public.fin_movimientos(id uuid default gen_random_uuid(),user_id uuid,team_id uuid,tipo text,monto numeric,fecha date,concepto text,notas text,categoria_id uuid,cuenta_id uuid,propiedad_id uuid,contacto_id uuid,origen text,comprobante text,comprobante_mime text,created_at timestamp with time zone,updated_at timestamp with time zone,estado text,cierre_id uuid,beneficiario text);
create table public.firma_documentos(id uuid default gen_random_uuid(),user_id uuid,propiedad_id uuid,titulo text,tipo text,nivel text,estado text,folio text,archivo_ruta text,archivo_nombre text,archivo_bytes bigint,paginas integer,hash_original text,firmado_ruta text,hash_firmado text,exige_ine boolean,mensaje text,vence_at timestamp with time zone,completado_at timestamp with time zone,cancelado_at timestamp with time zone,motivo_cancelacion text,nom151_ruta text,nom151_folio text,nom151_at timestamp with time zone,created_at timestamp with time zone,updated_at timestamp with time zone,campos_colocados boolean,rubrica_todas boolean);
create table public.fuentes_captacion(id uuid default gen_random_uuid(),user_id uuid,nombre text,created_at timestamp with time zone,org_id uuid,nombre_norm text);
create table public.listas_propiedades(id uuid default gen_random_uuid(),user_id uuid,nombre text,slug text,publica boolean,created_at timestamp with time zone,updated_at timestamp with time zone,org_id uuid,eb_id text,dueno_nombre text,share_url text,contactos jsonb);
create table public.machotes_contrato(id uuid default gen_random_uuid(),user_id uuid,titulo text,tipo text,storage_path text,campos jsonb,patron_usado text,texto_preview text,created_at timestamp with time zone,updated_at timestamp with time zone,storage_path_original text,motor text,descartados jsonb,org_id uuid);
create table public.organizacion_invitaciones(id uuid default gen_random_uuid(),org_id uuid,email text,rol_org text,permisos jsonb,token text,invitado_por uuid,aceptada_el timestamp with time zone,expira_el timestamp with time zone,created_at timestamp with time zone,traer_datos boolean);
create table public.organizacion_miembros(id uuid default gen_random_uuid(),org_id uuid,user_id uuid,rol_org text,permisos jsonb,activo boolean,invitado_por uuid,created_at timestamp with time zone,updated_at timestamp with time zone,correo_easybroker text);
create table public.organizaciones(id uuid default gen_random_uuid(),nombre text,owner_id uuid,tipo text,plan text,asientos_max integer,activo boolean,vence_el timestamp with time zone,created_at timestamp with time zone,updated_at timestamp with time zone);
create table public.pipeline_etapas(id uuid default gen_random_uuid(),user_id uuid,nombre text,orden integer,color text,created_at timestamp with time zone,org_id uuid,clave text,es_sistema boolean);
create table public.pld_expedientes(id uuid default gen_random_uuid(),user_id uuid,contacto_id text,tipo_persona text,rol text,nombre text,apellido_paterno text,apellido_materno text,fecha_nacimiento date,genero text,pais_nacimiento text,nacionalidad text,curp text,rfc text,ocupacion text,actividad_economica text,telefono text,email text,dom_calle text,dom_num_ext text,dom_num_int text,dom_colonia text,dom_municipio text,dom_estado text,dom_cp text,dom_pais text,id_tipo text,id_numero text,id_autoridad text,id_vigencia date,razon_social text,fecha_constitucion date,folio_mercantil text,giro_mercantil text,rfc_moral text,nacionalidad_moral text,rep_nombre text,rep_apellido_paterno text,rep_apellido_materno text,rep_curp text,rep_rfc text,rep_id_tipo text,rep_id_numero text,rep_poder_numero text,rep_poder_notario text,es_pep boolean,pep_cargo text,pep_dependencia text,pep_parentesco text,pep_revisado_at timestamp with time zone,pep_revisado_por text,bc_es_el_mismo boolean,bc_nombre text,bc_apellido_paterno text,bc_apellido_materno text,bc_fecha_nacimiento date,bc_curp text,bc_rfc text,bc_nacionalidad text,bc_porcentaje numeric(5,2),bc_declarado_at timestamp with time zone,origen_recursos text,proposito_operacion text,cuestionario jsonb,estatus text,completitud integer,observaciones text,token_publico text,token_expira_at timestamp with time zone,enviado_al_cliente_at timestamp with time zone,autollenado_at timestamp with time zone,firma_url text,firma_at timestamp with time zone,firma_ip text,notas text,created_at timestamp with time zone,updated_at timestamp with time zone);
create table public.propiedades(id uuid default gen_random_uuid(),created_at timestamp with time zone,updated_at timestamp with time zone,titulo text,descripcion text,tipo text,operacion text,precio numeric,moneda text,m2_construccion numeric,m2_terreno numeric,recamaras integer,banos numeric,estacionamientos integer,niveles integer,anio_construccion integer,estado_inmueble text,calle text,numero_exterior text,numero_interior text,colonia text,ciudad text,estado text,cp text,lat numeric,lng numeric,amenidades text[],fotos text[],estatus text,destacada boolean,notas text,agente_nombre text,agente_email text,agente_telefono text,user_id uuid,eb_public_id text,num_exterior text,num_interior text,medio_bano integer,nivel text,mantenimiento numeric,descripcion_privada text,etiquetas text[],asesor_asignado_id uuid,latitud double precision,longitud double precision,mostrar_precio boolean,mostrar_ubicacion_exacta boolean,precio_renta numeric,comision_venta_pct numeric,comision_renta_meses numeric,exclusiva text,comision_compartida boolean,condiciones_compartir text,m2_superficie_no_cubierta numeric,esquina_con text,pais text,clave_interna text,codigo_llave text,adjuntos jsonb,archivada boolean,org_id uuid,comision_real numeric,en_bolsa boolean,bolsa_comision numeric,bolsa_notas text,bolsa_fecha timestamp with time zone,asignado_a uuid,subtipo text,operaciones jsonb,precio_unidad text,mantenimiento_incluido text,antiguedad integer,condicion text,disposicion text,orientacion text,pisos_edificio integer,caracteristicas text[],otras_caracteristicas text,fecha_cierre timestamp with time zone,videos text[],tours text[],documentos jsonb,publicada_en timestamp with time zone,eb_estatus text,comision_venta_monto numeric,comision_venta_moneda text,comision_renta_monto numeric,comision_renta_moneda text,comision_compartida_pct numeric,fecha_alta timestamp with time zone);
create table public.respuestas_guardadas(id uuid default gen_random_uuid(),user_id uuid,titulo text,contenido text,created_at timestamp with time zone,updated_at timestamp with time zone,org_id uuid,texto text,canal text,creado_por uuid);
create table public.sitios(id uuid default gen_random_uuid(),org_id uuid,tipo text,user_id uuid,slug text,activo boolean,nombre text,eslogan text,plantilla text,logo_url text,favicon_url text,hero_url text,color_primario text,color_secundario text,whatsapp text,telefono text,email text,direccion text,redes jsonb,ga4_id text,meta_pixel_id text,codigo_head text,codigo_body text,mostrar_asesor boolean,incluir_bolsa boolean,traductor boolean,acerca_html text,seo_titulo text,seo_descripcion text,dominio text,dominio_estado text,dominio_detalle text,cf_hostname_id text,created_at timestamp with time zone,updated_at timestamp with time zone);
create table public.suscripciones(id uuid default gen_random_uuid(),user_id uuid,plan_id text,plan_nombre text,status text,stripe_subscription_id text,stripe_customer_id text,monto_centavos integer,updated_at timestamp with time zone,created_at timestamp with time zone,org_id uuid,periodo text,asientos integer,trial_hasta timestamp with time zone);
create table public.tareas(id uuid default gen_random_uuid(),user_id uuid,titulo text,descripcion text,categoria text,fecha_entrega timestamp with time zone,fecha_completada timestamp with time zone,completada boolean,propiedad_id uuid,contacto_id text,asesor_asignado_id uuid,adjuntos jsonb,created_at timestamp with time zone,updated_at timestamp with time zone,org_id uuid,notas text,recordatorio_enviado boolean,recordatorio_minutos_antes integer,asignado_a uuid,eb_id text,sin_hora boolean);
create table public.tareas_contactos(id uuid default gen_random_uuid(),user_id uuid,tarea_id uuid,contacto_id text,created_at timestamp with time zone);
create table public.tareas_propiedades(id uuid default gen_random_uuid(),user_id uuid,tarea_id uuid,propiedad_id uuid,created_at timestamp with time zone);
create table public.testimonios(id uuid default gen_random_uuid(),user_id uuid,nombre_cliente text,texto text,calificacion integer,created_at timestamp with time zone,org_id uuid);
create table public.user_integrations(id uuid default gen_random_uuid(),user_id uuid,provider text,api_key text,meta jsonb,updated_at timestamp with time zone,org_id uuid);
create table public.usuarios(id uuid default gen_random_uuid(),email text,nombre text,telefono text,plan text,modulos text[],exento boolean,activo boolean,notas text,created_at timestamp with time zone,updated_at timestamp with time zone,foto_url text,meta_access_token text,meta_ad_account_id text,meta_account_name text,meta_connected_at timestamp with time zone,rol text,stripe_customer_id text,apns_token text,slug text,sitio_activo boolean,sitio_template text,nombre_publico text,bio text,whatsapp_publico text,anos_experiencia integer,zona_cobertura text,redes jsonb,trial_max_usado boolean,modulos_desactivados text[],acceso_completo_hasta timestamp with time zone,pais text);
create table public.wa2_numeros(id uuid default gen_random_uuid(),user_id uuid,phone_number_id text,waba_id text,waba_name text,display_number text,alias text,access_token text,token_expires_at timestamp with time zone,ia_enabled boolean,created_at timestamp with time zone,updated_at timestamp with time zone,webhook_verificado boolean,token_valido boolean,token_error_at timestamp with time zone,numero_personal text,coexistencia boolean);
alter table usuarios add primary key(id); alter table organizaciones add primary key(id); alter table organizacion_miembros add unique(user_id);
alter table organizaciones alter activo set default true, alter tipo set default 'personal', alter created_at set default now();
alter table organizacion_miembros alter activo set default true, alter permisos set default '{}', alter created_at set default now();
alter table organizacion_invitaciones alter created_at set default now(), alter permisos set default '{}', alter traer_datos set default false;
alter table organizacion_miembros add foreign key(org_id) references organizaciones(id) on delete cascade;
create table requerimientos_busqueda(id uuid,user_id uuid,org_id uuid); create table acm_analisis(id uuid,user_id uuid,org_id uuid); create table correo_cuentas(id uuid,user_id uuid,org_id uuid);
set check_function_bodies=off;
CREATE OR REPLACE FUNCTION public.contacto_en_mis_tareas(p_contacto text, p_org text, p_duenio text)
 RETURNS boolean
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
  select exists (
    select 1
      from public.tareas t
     where t.asignado_a = auth.uid()
       and (
             t.contacto_id::text = p_contacto
          or exists (select 1 from public.tareas_contactos tc
                      where tc.tarea_id = t.id and tc.contacto_id::text = p_contacto)
       )
       and (
             t.org_id::text = p_org
          or exists (select 1 from public.organizacion_miembros om
                      where om.org_id = t.org_id and om.user_id::text = p_duenio)
       )
  );
$function$
;
CREATE OR REPLACE FUNCTION public.fila_de_mi_organizacion(p_user_id uuid, p_org_id uuid, p_asignado uuid)
 RETURNS boolean
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
  select
       p_user_id = auth.uid()
    or p_asignado = auth.uid()
    or (p_org_id is not null and p_org_id in (select public.mis_org_ids()))
    or (p_org_id is null and exists (
          select 1 from organizacion_miembros om
           where om.user_id = p_user_id and om.activo = true
             and om.org_id in (select public.mis_org_ids())
        ))
$function$
;
CREATE OR REPLACE FUNCTION public.mi_rol_org()
 RETURNS text
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
  select rol_org
    from organizacion_miembros
   where user_id = auth.uid()
     and activo = true
   limit 1;
$function$
;
CREATE OR REPLACE FUNCTION public.protect_usuarios_sensitive_fields()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'extensions', 'pg_temp'
AS $function$
BEGIN
  -- Si quien hace el UPDATE no es el service_role (backend),
  -- ignoramos los cambios en las columnas que solo administra Broquer.
  IF auth.role() <> 'service_role' THEN
    NEW.rol                   = OLD.rol;
    NEW.activo                = OLD.activo;
    NEW.stripe_customer_id    = OLD.stripe_customer_id;
    NEW.email                 = OLD.email;
    NEW.acceso_completo_hasta = OLD.acceso_completo_hasta;
    NEW.modulos_desactivados  = OLD.modulos_desactivados;
    NEW.plan                  = OLD.plan;
    NEW.modulos               = OLD.modulos;
    NEW.exento                = OLD.exento;
    NEW.notas                 = OLD.notas;
    -- El país se elige una sola vez: si ya tiene, no se cambia.
    IF OLD.pais IS NOT NULL THEN
      NEW.pais                = OLD.pais;
    END IF;
  END IF;
  NEW.updated_at = now();
  RETURN NEW;
END;
$function$
;
CREATE OR REPLACE FUNCTION public.usuarios_exigir_telefono()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'public'
AS $function$
declare
  sin_tel boolean := nullif(btrim(coalesce(new.telefono, '')), '') is null;
begin
  if sin_tel and nullif(btrim(coalesce(old.telefono, '')), '') is not null then
    raise exception 'El teléfono es obligatorio y no se puede borrar.'
      using errcode = 'check_violation';
  end if;
  if sin_tel and new.nombre is distinct from old.nombre
     and nullif(btrim(coalesce(new.nombre, '')), '') is not null then
    raise exception 'Ingresa tu teléfono para completar tu perfil.'
      using errcode = 'check_violation';
  end if;
  return new;
end;
$function$
;CREATE OR REPLACE FUNCTION public.asegurar_org_personal(p_user_id uuid)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
declare
  v_org uuid;
  v_nombre text;
begin
  select org_id into v_org
    from public.organizacion_miembros
   where user_id = p_user_id
   limit 1;
  if v_org is not null then
    return v_org;
  end if;

  select coalesce(nullif(trim(nombre), ''), 'Mi cuenta') into v_nombre
    from public.usuarios where id = p_user_id;

  insert into public.organizaciones (nombre, owner_id, tipo)
  values (coalesce(v_nombre, 'Mi cuenta'), p_user_id, 'personal')
  returning id into v_org;

  insert into public.organizacion_miembros (org_id, user_id, rol_org, activo)
  values (v_org, p_user_id, 'owner', true)
  on conflict (user_id) do nothing;

  return v_org;
end;
$function$
;

CREATE OR REPLACE FUNCTION public.companeros_activos_de_mi_org()
 RETURNS SETOF uuid
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public', 'pg_temp'
AS $function$
  select om.user_id from public.organizacion_miembros om
   where om.activo = true and om.org_id in (select public.mis_org_ids())
$function$
;

CREATE OR REPLACE FUNCTION public.contactos_de_mis_tareas()
 RETURNS SETOF text
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public', 'pg_temp'
AS $function$
  with mias as (
    select t.id, t.contacto_id::text as contacto_id, t.org_id
      from public.tareas t
     where t.asignado_a = auth.uid()
  ), pares as (
    select contacto_id, org_id from mias where contacto_id is not null
    union
    select tc.contacto_id::text, m.org_id
      from public.tareas_contactos tc join mias m on m.id = tc.tarea_id
  )
  select c.id::text
    from pares p
    join public.contactos c on c.id::text = p.contacto_id
   where p.org_id::text = c.org_id::text
      or exists (select 1 from public.organizacion_miembros om
                  where om.org_id = p.org_id and om.user_id::text = c.user_id::text)
$function$
;

CREATE OR REPLACE FUNCTION public.es_admin_org()
 RETURNS boolean
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
  select coalesce(mi_rol_org() in ('owner', 'admin'), false);
$function$
;

CREATE OR REPLACE FUNCTION public.estadisticas_resumen(p_zona text DEFAULT 'America/Mexico_City'::text)
 RETURNS jsonb
 LANGUAGE sql
 STABLE
 SET search_path TO 'public'
AS $function$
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
$function$
;

CREATE OR REPLACE FUNCTION public.handle_new_user()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
begin
  insert into public.usuarios (id, email, rol, activo)
  values (new.id, new.email, 'agente', true)
  on conflict (id) do update set
    email = excluded.email,
    updated_at = now();

  begin
    perform public.asegurar_org_personal(new.id);
  exception when others then
    -- Nunca bloquear el alta de la cuenta por esto.
    raise warning 'asegurar_org_personal(%) falló: %', new.id, sqlerrm;
  end;
  return new;
end;
$function$
;

CREATE OR REPLACE FUNCTION public.mi_org()
 RETURNS uuid
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
  select org_id
    from organizacion_miembros
   where user_id = auth.uid()
     and activo = true
   limit 1;
$function$
;

CREATE OR REPLACE FUNCTION public.mis_org_ids()
 RETURNS SETOF uuid
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
  select org_id from organizacion_miembros
   where user_id = auth.uid() and activo = true
$function$
;

CREATE OR REPLACE FUNCTION public.org_permiso(p_clave text)
 RETURNS boolean
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
declare
  m          record;
  v_override jsonb;
begin
  select rol_org, permisos into m
    from organizacion_miembros
   where user_id = auth.uid()
     and activo = true
   limit 1;

  if not found then
    return false;
  end if;

  if m.rol_org in ('owner', 'admin') then
    return true;
  end if;

  v_override := m.permisos -> p_clave;
  if v_override is not null and jsonb_typeof(v_override) = 'boolean' then
    return v_override::boolean;
  end if;

  return case p_clave
    when 'ver_telefonos'           then false
    when 'ver_comisiones'          then false
    when 'gestionar_integraciones' then false
    when 'ver_inventario_completo' then true
    when 'ver_contactos_equipo'    then true
    when 'exportar'                then true
    when 'ver_estadisticas_equipo' then false
    else false
  end;
end;
$function$
;

CREATE OR REPLACE FUNCTION public.set_org_id()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
begin
    -- Solo rellena si viene vacío. Si el backend ya lo puso explícitamente,
    -- se respeta tal cual.
    if new.org_id is null then
        new.org_id := public.mi_org();
    end if;
    return new;
end;
$function$
;

CREATE OR REPLACE FUNCTION public.soy_agente_de_empresa()
 RETURNS boolean
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public', 'pg_temp'
AS $function$
  select exists (
           select 1
             from public.organizacion_miembros om
             join public.organizaciones o on o.id = om.org_id
            where om.user_id = auth.uid()
              and om.activo = true
              and coalesce(o.tipo, 'personal') = 'empresa'
              and coalesce(om.rol_org, 'agente') not in ('owner', 'admin'))
     and not exists (
           select 1
             from public.organizacion_miembros om
            where om.user_id = auth.uid()
              and om.activo = true
              and om.rol_org = 'owner')
$function$;
set check_function_bodies=on;
create trigger trg_set_org_id before insert on actividades for each row execute function set_org_id();
create trigger trg_set_org_id before insert on contactos for each row execute function set_org_id();
create trigger trg_set_org_id before insert on contactos_propiedades for each row execute function set_org_id();
create trigger trg_set_org_id before insert on machotes_contrato for each row execute function set_org_id();
create trigger trg_set_org_id before insert on pipeline_etapas for each row execute function set_org_id();
create trigger trg_set_org_id before insert on propiedades for each row execute function set_org_id();
create trigger trg_set_org_id before insert on tareas for each row execute function set_org_id();
create trigger trg_set_org_id before insert on testimonios for each row execute function set_org_id();
create trigger trg_set_org_id before insert on user_integrations for each row execute function set_org_id();
create trigger on_auth_user_created after insert on auth.users for each row execute function handle_new_user();
grant all on all tables in schema public to anon,authenticated,service_role;
alter table public.actividades enable row level security;
create policy "bk_delete_own" on public.actividades as PERMISSIVE for DELETE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_select_own" on public.actividades as PERMISSIVE for SELECT to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_update_own" on public.actividades as PERMISSIVE for UPDATE to public using ((( SELECT auth.uid() AS uid) = user_id)) with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "equipo edita notas de su empresa" on public.actividades as PERMISSIVE for UPDATE to public using (((org_id IS NOT NULL) AND (org_id IN ( SELECT organizacion_miembros.org_id
   FROM organizacion_miembros
  WHERE ((organizacion_miembros.user_id = auth.uid()) AND (organizacion_miembros.activo = true))))));
create policy "equipo elimina notas de su empresa" on public.actividades as PERMISSIVE for DELETE to public using (((org_id IS NOT NULL) AND (org_id IN ( SELECT organizacion_miembros.org_id
   FROM organizacion_miembros
  WHERE ((organizacion_miembros.user_id = auth.uid()) AND (organizacion_miembros.activo = true))))));
create policy "equipo ve notas de su empresa" on public.actividades as PERMISSIVE for SELECT to public using (((org_id IS NOT NULL) AND (org_id IN ( SELECT organizacion_miembros.org_id
   FROM organizacion_miembros
  WHERE ((organizacion_miembros.user_id = auth.uid()) AND (organizacion_miembros.activo = true))))));
create policy "insertar_propio_en_mi_org" on public.actividades as PERMISSIVE for INSERT to authenticated with check (((user_id = auth.uid()) AND (NOT (org_id IS DISTINCT FROM mi_org()))));
create policy "org_acceso" on public.actividades as PERMISSIVE for ALL to public using (((org_id = ( SELECT mi_org() AS mi_org)) AND (( SELECT es_admin_org() AS es_admin_org) OR (user_id = ( SELECT auth.uid() AS uid))))) with check (((org_id = ( SELECT mi_org() AS mi_org)) AND (user_id = ( SELECT auth.uid() AS uid))));
create policy "solo dueno o admin borra" on public.actividades as RESTRICTIVE for DELETE to public using ((NOT ( SELECT soy_agente_de_empresa() AS soy_agente_de_empresa)));
alter table public.buzon_leads enable row level security;
create policy "equipo ve el buzon de su organizacion" on public.buzon_leads as PERMISSIVE for SELECT to public using (((org_id IN ( SELECT mis_org_ids() AS mis_org_ids)) AND ((asignado_a = auth.uid()) OR (asignado_a IS NULL) OR org_permiso('ver_contactos_equipo'::text))));
alter table public.cierres enable row level security;
create policy "comisiones visibles con permiso" on public.cierres as PERMISSIVE for SELECT to public using (((org_id IN ( SELECT mis_org_ids() AS mis_org_ids)) AND ( SELECT org_permiso('ver_comisiones'::text) AS org_permiso)));
alter table public.contactos enable row level security;
create policy "agente ve contactos de sus tareas asignadas" on public.contactos as PERMISSIVE for SELECT to public using ((id IN ( SELECT contactos_de_mis_tareas() AS contactos_de_mis_tareas)));
create policy "agente ve sus contactos asignados" on public.contactos as PERMISSIVE for SELECT to public using ((asignado_a = ( SELECT auth.uid() AS uid)));
create policy "candado organizacion" on public.contactos as RESTRICTIVE for ALL to authenticated using (((user_id = ( SELECT auth.uid() AS uid)) OR (asignado_a = ( SELECT auth.uid() AS uid)) OR ((org_id IS NOT NULL) AND (org_id IN ( SELECT mis_org_ids() AS mis_org_ids))) OR ((org_id IS NULL) AND (user_id IN ( SELECT companeros_activos_de_mi_org() AS companeros_activos_de_mi_org))))) with check (((user_id = ( SELECT auth.uid() AS uid)) OR (asignado_a = ( SELECT auth.uid() AS uid)) OR ((org_id IS NOT NULL) AND (org_id IN ( SELECT mis_org_ids() AS mis_org_ids))) OR ((org_id IS NULL) AND (user_id IN ( SELECT companeros_activos_de_mi_org() AS companeros_activos_de_mi_org)))));
create policy "contactos_own_delete" on public.contactos as PERMISSIVE for DELETE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "contactos_own_select" on public.contactos as PERMISSIVE for SELECT to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "contactos_own_update" on public.contactos as PERMISSIVE for UPDATE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "insertar_propio_en_mi_org" on public.contactos as PERMISSIVE for INSERT to authenticated with check (((user_id = ( SELECT auth.uid() AS uid)) AND (NOT (org_id IS DISTINCT FROM ( SELECT mi_org() AS mi_org)))));
create policy "org_borra_contactos" on public.contactos as PERMISSIVE for DELETE to public using (((org_id = ( SELECT mi_org() AS mi_org)) AND (( SELECT es_admin_org() AS es_admin_org) OR (user_id = ( SELECT auth.uid() AS uid)))));
create policy "org_edita_contactos" on public.contactos as PERMISSIVE for UPDATE to public using (((org_id = ( SELECT mi_org() AS mi_org)) AND (( SELECT es_admin_org() AS es_admin_org) OR (user_id = ( SELECT auth.uid() AS uid))))) with check ((org_id = ( SELECT mi_org() AS mi_org)));
create policy "org_ve_contactos" on public.contactos as PERMISSIVE for SELECT to public using (((org_id = ( SELECT mi_org() AS mi_org)) AND (( SELECT org_permiso('ver_contactos_equipo'::text) AS org_permiso) OR (user_id = ( SELECT auth.uid() AS uid)))));
create policy "solo dueno o admin borra" on public.contactos as RESTRICTIVE for DELETE to public using ((NOT ( SELECT soy_agente_de_empresa() AS soy_agente_de_empresa)));
alter table public.contactos_propiedades enable row level security;
create policy "bk_delete_own" on public.contactos_propiedades as PERMISSIVE for DELETE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_select_own" on public.contactos_propiedades as PERMISSIVE for SELECT to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_update_own" on public.contactos_propiedades as PERMISSIVE for UPDATE to public using ((( SELECT auth.uid() AS uid) = user_id)) with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "insertar_propio_en_mi_org" on public.contactos_propiedades as PERMISSIVE for INSERT to authenticated with check (((user_id = auth.uid()) AND (NOT (org_id IS DISTINCT FROM mi_org()))));
create policy "org_acceso" on public.contactos_propiedades as PERMISSIVE for ALL to public using ((org_id = ( SELECT mi_org() AS mi_org))) with check ((org_id = ( SELECT mi_org() AS mi_org)));
alter table public.fin_movimientos enable row level security;
create policy "fin_movimientos_owner" on public.fin_movimientos as PERMISSIVE for ALL to public using ((auth.uid() = user_id)) with check ((auth.uid() = user_id));
alter table public.firma_documentos enable row level security;
create policy "dueño gestiona sus documentos" on public.firma_documentos as PERMISSIVE for ALL to public using ((user_id = auth.uid())) with check ((user_id = auth.uid()));
alter table public.fuentes_captacion enable row level security;
create policy "bk_delete_own" on public.fuentes_captacion as PERMISSIVE for DELETE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_insert_own" on public.fuentes_captacion as PERMISSIVE for INSERT to public with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_select_own" on public.fuentes_captacion as PERMISSIVE for SELECT to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_update_own" on public.fuentes_captacion as PERMISSIVE for UPDATE to public using ((( SELECT auth.uid() AS uid) = user_id)) with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "equipo ve fuentes de su organizacion" on public.fuentes_captacion as PERMISSIVE for SELECT to public using ((org_id IN ( SELECT mis_org_ids() AS mis_org_ids)));
alter table public.listas_propiedades enable row level security;
create policy "bk_delete_own" on public.listas_propiedades as PERMISSIVE for DELETE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_insert_own" on public.listas_propiedades as PERMISSIVE for INSERT to public with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_select_own" on public.listas_propiedades as PERMISSIVE for SELECT to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_update_own" on public.listas_propiedades as PERMISSIVE for UPDATE to public using ((( SELECT auth.uid() AS uid) = user_id)) with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "equipo ve listas de su organizacion" on public.listas_propiedades as PERMISSIVE for SELECT to public using (((org_id IN ( SELECT mis_org_ids() AS mis_org_ids)) OR (user_id = auth.uid())));
alter table public.machotes_contrato enable row level security;
create policy "dueño administra sus machotes" on public.machotes_contrato as PERMISSIVE for ALL to public using ((user_id = auth.uid())) with check ((user_id = auth.uid()));
create policy "insertar_propio_en_mi_org" on public.machotes_contrato as PERMISSIVE for INSERT to authenticated with check (((user_id = auth.uid()) AND (NOT (org_id IS DISTINCT FROM mi_org()))));
create policy "machotes_delete_propios" on public.machotes_contrato as PERMISSIVE for DELETE to public using ((auth.uid() = user_id));
create policy "machotes_select_propios" on public.machotes_contrato as PERMISSIVE for SELECT to public using ((auth.uid() = user_id));
create policy "machotes_update_propios" on public.machotes_contrato as PERMISSIVE for UPDATE to public using ((auth.uid() = user_id)) with check ((auth.uid() = user_id));
create policy "org_acceso" on public.machotes_contrato as PERMISSIVE for ALL to public using ((org_id = mi_org())) with check ((org_id = mi_org()));
alter table public.organizacion_invitaciones enable row level security;
create policy "admin ve invitaciones" on public.organizacion_invitaciones as PERMISSIVE for SELECT to public using (((org_id = mi_org()) AND es_admin_org()));
alter table public.organizacion_miembros enable row level security;
create policy "ve a sus companeros" on public.organizacion_miembros as PERMISSIVE for SELECT to public using ((org_id = mi_org()));
alter table public.organizaciones enable row level security;
create policy "admin edita su organizacion" on public.organizaciones as PERMISSIVE for UPDATE to public using (((id = mi_org()) AND es_admin_org())) with check ((id = mi_org()));
create policy "ve su organizacion" on public.organizaciones as PERMISSIVE for SELECT to public using ((id = mi_org()));
alter table public.pipeline_etapas enable row level security;
create policy "bk_delete_own" on public.pipeline_etapas as PERMISSIVE for DELETE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_select_own" on public.pipeline_etapas as PERMISSIVE for SELECT to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_update_own" on public.pipeline_etapas as PERMISSIVE for UPDATE to public using ((( SELECT auth.uid() AS uid) = user_id)) with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "equipo ve etapas de su organizacion" on public.pipeline_etapas as PERMISSIVE for SELECT to public using (((org_id IN ( SELECT mis_org_ids() AS mis_org_ids)) OR (user_id = auth.uid())));
create policy "insertar_propio_en_mi_org" on public.pipeline_etapas as PERMISSIVE for INSERT to authenticated with check (((user_id = auth.uid()) AND (NOT (org_id IS DISTINCT FROM mi_org()))));
create policy "org_acceso" on public.pipeline_etapas as PERMISSIVE for ALL to public using ((org_id = mi_org())) with check ((org_id = mi_org()));
alter table public.pld_expedientes enable row level security;
create policy "dueño gestiona sus expedientes" on public.pld_expedientes as PERMISSIVE for ALL to public using ((user_id = auth.uid())) with check ((user_id = auth.uid()));
alter table public.propiedades enable row level security;
create policy "candado organizacion" on public.propiedades as RESTRICTIVE for ALL to authenticated using (((user_id = ( SELECT auth.uid() AS uid)) OR (asignado_a = ( SELECT auth.uid() AS uid)) OR ((org_id IS NOT NULL) AND (org_id IN ( SELECT mis_org_ids() AS mis_org_ids))) OR ((org_id IS NULL) AND (user_id IN ( SELECT companeros_activos_de_mi_org() AS companeros_activos_de_mi_org))))) with check (((user_id = ( SELECT auth.uid() AS uid)) OR (asignado_a = ( SELECT auth.uid() AS uid)) OR ((org_id IS NOT NULL) AND (org_id IN ( SELECT mis_org_ids() AS mis_org_ids))) OR ((org_id IS NULL) AND (user_id IN ( SELECT companeros_activos_de_mi_org() AS companeros_activos_de_mi_org)))));
create policy "insertar_propio_en_mi_org" on public.propiedades as PERMISSIVE for INSERT to authenticated with check (((user_id = ( SELECT auth.uid() AS uid)) AND (NOT (org_id IS DISTINCT FROM ( SELECT mi_org() AS mi_org)))));
create policy "org_borra_propiedades" on public.propiedades as PERMISSIVE for DELETE to public using (((org_id = ( SELECT mi_org() AS mi_org)) AND (( SELECT es_admin_org() AS es_admin_org) OR (user_id = ( SELECT auth.uid() AS uid)))));
create policy "org_edita_propiedades" on public.propiedades as PERMISSIVE for UPDATE to public using (((org_id = ( SELECT mi_org() AS mi_org)) AND (( SELECT es_admin_org() AS es_admin_org) OR (user_id = ( SELECT auth.uid() AS uid))))) with check ((org_id = ( SELECT mi_org() AS mi_org)));
create policy "org_ve_propiedades" on public.propiedades as PERMISSIVE for SELECT to public using (((org_id = ( SELECT mi_org() AS mi_org)) AND (( SELECT org_permiso('ver_inventario_completo'::text) AS org_permiso) OR (user_id = ( SELECT auth.uid() AS uid)))));
create policy "propiedades_delete_own" on public.propiedades as PERMISSIVE for DELETE to authenticated using ((( SELECT auth.uid() AS uid) = user_id));
create policy "propiedades_select_own" on public.propiedades as PERMISSIVE for SELECT to authenticated using ((( SELECT auth.uid() AS uid) = user_id));
create policy "propiedades_update_own" on public.propiedades as PERMISSIVE for UPDATE to authenticated using ((( SELECT auth.uid() AS uid) = user_id)) with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "solo dueno o admin borra" on public.propiedades as RESTRICTIVE for DELETE to public using ((NOT ( SELECT soy_agente_de_empresa() AS soy_agente_de_empresa)));
alter table public.respuestas_guardadas enable row level security;
create policy "bk_delete_own" on public.respuestas_guardadas as PERMISSIVE for DELETE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_insert_own" on public.respuestas_guardadas as PERMISSIVE for INSERT to public with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_select_own" on public.respuestas_guardadas as PERMISSIVE for SELECT to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_update_own" on public.respuestas_guardadas as PERMISSIVE for UPDATE to public using ((( SELECT auth.uid() AS uid) = user_id)) with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "equipo ve respuestas de su organizacion" on public.respuestas_guardadas as PERMISSIVE for SELECT to public using ((org_id IN ( SELECT mis_org_ids() AS mis_org_ids)));
alter table public.sitios enable row level security;
create policy "equipo ve los sitios de su organizacion" on public.sitios as PERMISSIVE for SELECT to public using (((org_id IN ( SELECT mis_org_ids() AS mis_org_ids)) AND ((user_id = auth.uid()) OR (EXISTS ( SELECT 1
   FROM organizacion_miembros om
  WHERE ((om.org_id = sitios.org_id) AND (om.user_id = auth.uid()) AND om.activo AND (om.rol_org = ANY (ARRAY['owner'::text, 'admin'::text]))))))));
alter table public.suscripciones enable row level security;
create policy "org_ve_suscripcion" on public.suscripciones as PERMISSIVE for SELECT to public using ((org_id = mi_org()));
create policy "service key escribe suscripciones" on public.suscripciones as PERMISSIVE for ALL to public using ((auth.role() = 'service_role'::text)) with check ((auth.role() = 'service_role'::text));
create policy "suscripciones_select_propio" on public.suscripciones as PERMISSIVE for SELECT to authenticated using ((user_id = auth.uid()));
create policy "usuario lee su suscripcion" on public.suscripciones as PERMISSIVE for SELECT to public using ((auth.uid() = user_id));
alter table public.tareas enable row level security;
create policy "bk_delete_own" on public.tareas as PERMISSIVE for DELETE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_select_own" on public.tareas as PERMISSIVE for SELECT to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_update_own" on public.tareas as PERMISSIVE for UPDATE to public using ((( SELECT auth.uid() AS uid) = user_id)) with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "candado organizacion" on public.tareas as RESTRICTIVE for ALL to authenticated using (((user_id = ( SELECT auth.uid() AS uid)) OR (asignado_a = ( SELECT auth.uid() AS uid)) OR ((org_id IS NOT NULL) AND (org_id IN ( SELECT mis_org_ids() AS mis_org_ids))) OR ((org_id IS NULL) AND (user_id IN ( SELECT companeros_activos_de_mi_org() AS companeros_activos_de_mi_org))))) with check (((user_id = ( SELECT auth.uid() AS uid)) OR (asignado_a = ( SELECT auth.uid() AS uid)) OR ((org_id IS NOT NULL) AND (org_id IN ( SELECT mis_org_ids() AS mis_org_ids))) OR ((org_id IS NULL) AND (user_id IN ( SELECT companeros_activos_de_mi_org() AS companeros_activos_de_mi_org)))));
create policy "equipo edita tareas de su empresa" on public.tareas as PERMISSIVE for UPDATE to public using (((org_id IS NOT NULL) AND (org_id IN ( SELECT om.org_id
   FROM organizacion_miembros om
  WHERE ((om.user_id = ( SELECT auth.uid() AS uid)) AND (om.activo = true))))));
create policy "equipo ve tareas de su empresa" on public.tareas as PERMISSIVE for SELECT to public using (((org_id IS NOT NULL) AND (org_id IN ( SELECT om.org_id
   FROM organizacion_miembros om
  WHERE ((om.user_id = ( SELECT auth.uid() AS uid)) AND (om.activo = true))))));
create policy "insertar_propio_en_mi_org" on public.tareas as PERMISSIVE for INSERT to authenticated with check (((user_id = ( SELECT auth.uid() AS uid)) AND (NOT (org_id IS DISTINCT FROM ( SELECT mi_org() AS mi_org)))));
create policy "org_acceso" on public.tareas as PERMISSIVE for ALL to public using (((org_id = ( SELECT mi_org() AS mi_org)) AND (( SELECT es_admin_org() AS es_admin_org) OR (user_id = ( SELECT auth.uid() AS uid))))) with check (((org_id = ( SELECT mi_org() AS mi_org)) AND (user_id = ( SELECT auth.uid() AS uid))));
alter table public.tareas_contactos enable row level security;
create policy "dueño ve sus vinculos de tarea-contacto" on public.tareas_contactos as PERMISSIVE for ALL to public using ((user_id = ( SELECT auth.uid() AS uid)));
create policy "equipo ve vinculos de tareas de su empresa" on public.tareas_contactos as PERMISSIVE for SELECT to public using ((tarea_id IN ( SELECT t.id
   FROM (tareas t
     JOIN organizacion_miembros om ON ((om.org_id = t.org_id)))
  WHERE ((om.user_id = ( SELECT auth.uid() AS uid)) AND (om.activo = true)))));
alter table public.tareas_propiedades enable row level security;
create policy "dueño ve sus vinculos de tarea-propiedad" on public.tareas_propiedades as PERMISSIVE for ALL to public using ((user_id = auth.uid()));
create policy "equipo ve vinculos de tareas de su empresa" on public.tareas_propiedades as PERMISSIVE for SELECT to public using ((EXISTS ( SELECT 1
   FROM (tareas t
     JOIN organizacion_miembros om ON ((om.org_id = t.org_id)))
  WHERE ((t.id = tareas_propiedades.tarea_id) AND (om.user_id = auth.uid()) AND (om.activo = true)))));
alter table public.testimonios enable row level security;
create policy "bk_delete_own" on public.testimonios as PERMISSIVE for DELETE to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_select_own" on public.testimonios as PERMISSIVE for SELECT to public using ((( SELECT auth.uid() AS uid) = user_id));
create policy "bk_update_own" on public.testimonios as PERMISSIVE for UPDATE to public using ((( SELECT auth.uid() AS uid) = user_id)) with check ((( SELECT auth.uid() AS uid) = user_id));
create policy "insertar_propio_en_mi_org" on public.testimonios as PERMISSIVE for INSERT to authenticated with check (((user_id = auth.uid()) AND (NOT (org_id IS DISTINCT FROM mi_org()))));
create policy "org_acceso" on public.testimonios as PERMISSIVE for ALL to public using ((org_id = mi_org())) with check ((org_id = mi_org()));
alter table public.user_integrations enable row level security;
create policy "org_ve_integraciones" on public.user_integrations as PERMISSIVE for SELECT to public using (((org_id = mi_org()) AND es_admin_org()));
create policy "user_integrations_delete_own" on public.user_integrations as PERMISSIVE for DELETE to authenticated using ((auth.uid() = user_id));
create policy "user_integrations_insert_own" on public.user_integrations as PERMISSIVE for INSERT to authenticated with check ((auth.uid() = user_id));
create policy "user_integrations_select_own" on public.user_integrations as PERMISSIVE for SELECT to authenticated using ((auth.uid() = user_id));
create policy "user_integrations_update_own" on public.user_integrations as PERMISSIVE for UPDATE to authenticated using ((auth.uid() = user_id)) with check ((auth.uid() = user_id));
alter table public.usuarios enable row level security;
create policy "admin_todo" on public.usuarios as PERMISSIVE for ALL to public using (((auth.jwt() ->> 'email'::text) = 'staff@prueba.mx'::text));
create policy "edita su perfil" on public.usuarios as PERMISSIVE for UPDATE to public using ((id = auth.uid())) with check ((id = auth.uid()));
create policy "org_ve_perfiles" on public.usuarios as PERMISSIVE for SELECT to public using (((id = auth.uid()) OR (EXISTS ( SELECT 1
   FROM organizacion_miembros om
  WHERE ((om.user_id = usuarios.id) AND (om.org_id = mi_org()))))));
create policy "usuario_actualiza_su_perfil" on public.usuarios as PERMISSIVE for UPDATE to public using ((auth.uid() = id)) with check ((auth.uid() = id));
create policy "usuario_crea_su_perfil" on public.usuarios as PERMISSIVE for INSERT to public with check ((auth.uid() = id));
create policy "usuario_lee_su_perfil" on public.usuarios as PERMISSIVE for SELECT to public using ((auth.uid() = id));
create policy "usuarios_insert_propio" on public.usuarios as PERMISSIVE for INSERT to authenticated with check ((id = auth.uid()));
create policy "usuarios_select_propio" on public.usuarios as PERMISSIVE for SELECT to authenticated using ((id = auth.uid()));
create policy "usuarios_update_propio" on public.usuarios as PERMISSIVE for UPDATE to authenticated using ((id = auth.uid())) with check ((id = auth.uid()));
alter table public.wa2_numeros enable row level security;
create policy "dueño ve sus numeros 2" on public.wa2_numeros as PERMISSIVE for ALL to public using ((user_id = auth.uid()));
