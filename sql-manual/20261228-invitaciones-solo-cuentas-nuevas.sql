-- ══════════════════════════════════════════════════════════════════════════
-- Cecil para Empresas: solo entra una cuenta creada a partir de la invitación
-- + ventana única "conservar / ver lo mismo que mis compañeros"
-- ══════════════════════════════════════════════════════════════════════════
-- Correr ANTES de publicar el código. Reversa: el archivo -REVERSA.
--
-- A) INVITACIONES
--    · cuentas_de_invitacion: de qué empresa vino cada cuenta nueva. La llena
--      el alta de la cuenta (handle_new_user) cuando llega con el token.
--    · estado_cuenta_invitacion(): lo que el backend necesita para decidir.
--    · organizacion_invitaciones.traer_datos NO se borra: queda como historial.
-- B) VENTANA ÚNICA
--    · elecciones_datos_empresa: una sola fila. Sin fila no hay ventana ni
--      cambia ninguna regla.
--    · Con eleccion = 'equipo', un candado RESTRICTIVO deja ver, editar y
--      borrar solo filas de la empresa. No borra ni mueve datos.
-- ══════════════════════════════════════════════════════════════════════════
begin;

-- ── A) Invitaciones ───────────────────────────────────────────────────────
create table public.cuentas_de_invitacion (
  user_id       uuid primary key references auth.users(id) on delete cascade,
  org_id        uuid not null references public.organizaciones(id) on delete cascade,
  invitacion_id uuid,
  created_at    timestamptz not null default now()
);
comment on table public.cuentas_de_invitacion is
  'Cuentas creadas con el enlace de invitación de una empresa. Solo la usa el backend.';
alter table public.cuentas_de_invitacion enable row level security;
revoke all on public.cuentas_de_invitacion from anon, authenticated;
grant all on public.cuentas_de_invitacion to service_role;

-- Igual que antes + anota la invitación con la que se creó la cuenta. El
-- correo debe ser el invitado. Que el enlace haya vencido no importa aquí: eso
-- lo revisa el backend al aceptar.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path to 'public'
as $function$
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

  begin
    if coalesce(new.raw_user_meta_data ->> 'inv', '') <> '' then
      insert into public.cuentas_de_invitacion (user_id, org_id, invitacion_id)
      select new.id, i.org_id, i.id
        from public.organizacion_invitaciones i
       where i.token = new.raw_user_meta_data ->> 'inv'
         and i.aceptada_el is null
         and lower(btrim(i.email)) = lower(btrim(new.email))
       limit 1
      on conflict (user_id) do nothing;
    end if;
  exception when others then
    raise warning 'cuentas_de_invitacion(%) falló: %', new.id, sqlerrm;
  end;
  return new;
end;
$function$;

-- Todo lo que hay que saber de un correo antes de invitarlo o aceptarlo.
-- 'vacia' = solo tiene su cuenta individual recién creada, sin nada propio.
create function public.estado_cuenta_invitacion(p_email text)
returns jsonb
language plpgsql
stable
security definer
set search_path to 'public', 'pg_temp'
as $function$
declare
  v_email text := lower(regexp_replace(coalesce(p_email, ''), '\s', '', 'g'));
  v_user  uuid;
  v_conf  boolean;
  m       record;
  v_org   uuid;
  v_vacia boolean;
begin
  select u.id, u.email_confirmed_at is not null into v_user, v_conf
    from auth.users u where lower(btrim(u.email)) = v_email limit 1;
  if v_user is null then
    select u.id into v_user from public.usuarios u where lower(btrim(u.email)) = v_email limit 1;
  end if;
  if v_user is null then
    return jsonb_build_object('existe', false);
  end if;

  select om.org_id, om.activo, o.tipo, o.owner_id into m
    from public.organizacion_miembros om
    join public.organizaciones o on o.id = om.org_id
   where om.user_id = v_user limit 1;
  select ci.org_id into v_org from public.cuentas_de_invitacion ci where ci.user_id = v_user;

  v_vacia := (m.org_id is null or (m.tipo is distinct from 'empresa' and m.owner_id = v_user))
    and not exists (select 1 from organizaciones x where x.owner_id = v_user and x.tipo = 'empresa')
    and not exists (select 1 from propiedades x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from contactos x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from tareas x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from actividades x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from contactos_propiedades x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from listas_propiedades x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from requerimientos_busqueda x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from machotes_contrato x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from acm_analisis x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from cierres x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from buzon_leads x where x.org_id = m.org_id)
    and not exists (select 1 from sitios x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from correo_cuentas x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from user_integrations x where x.user_id = v_user or x.org_id = m.org_id)
    and not exists (select 1 from wa2_numeros x where x.user_id = v_user)
    and not exists (select 1 from firma_documentos x where x.user_id = v_user)
    and not exists (select 1 from pld_expedientes x where x.user_id = v_user)
    and not exists (select 1 from fin_movimientos x where x.user_id = v_user)
    and not exists (select 1 from suscripciones x where x.user_id = v_user and x.stripe_subscription_id is not null);

  return jsonb_build_object(
    'existe', true,
    'user_id', v_user,
    'confirmada', coalesce(v_conf, false),
    'org_id', m.org_id,
    'org_tipo', m.tipo,
    'activo', m.activo,
    'invitacion_org', v_org,
    'vacia', coalesce(v_vacia, false));
end;
$function$;
revoke all on function public.estado_cuenta_invitacion(text) from public, anon, authenticated;
grant execute on function public.estado_cuenta_invitacion(text) to service_role;

-- ── B) Ventana única ──────────────────────────────────────────────────────
create table public.elecciones_datos_empresa (
  user_id        uuid primary key references auth.users(id) on delete cascade,
  org_id         uuid not null references public.organizaciones(id) on delete cascade,
  nombre         text not null,
  eleccion       text check (eleccion in ('conservar', 'equipo')),
  elegida_el     timestamptz,
  aviso_visto_el timestamptz,
  created_at     timestamptz not null default now()
);
comment on table public.elecciones_datos_empresa is
  'Quién debe decidir si conserva los datos de su cuenta anterior. Sin fila no hay ventana.';
alter table public.elecciones_datos_empresa enable row level security;
revoke all on public.elecciones_datos_empresa from anon, authenticated;
grant all on public.elecciones_datos_empresa to service_role;

-- La elección es definitiva también para el backend.
create function public.eleccion_datos_definitiva()
returns trigger
language plpgsql
set search_path to 'public', 'pg_temp'
as $function$
begin
  if old.eleccion is not null and new.eleccion is distinct from old.eleccion then
    raise exception 'La elección ya se hizo y es definitiva.' using errcode = 'check_violation';
  end if;
  return new;
end;
$function$;
create trigger trg_eleccion_definitiva before update on public.elecciones_datos_empresa
  for each row execute function public.eleccion_datos_definitiva();

-- ¿La persona de la sesión eligió ver solo lo de su empresa?
create function public.solo_mi_empresa()
returns boolean
language sql
stable
security definer
set search_path to 'public', 'pg_temp'
as $function$
  select exists (select 1 from public.elecciones_datos_empresa e
                  where e.user_id = auth.uid() and e.eleccion = 'equipo')
$function$;
revoke all on function public.solo_mi_empresa() from public, anon;
grant execute on function public.solo_mi_empresa() to authenticated, service_role;

-- Estas tablas siempre llevan empresa.
do $$
declare t text;
begin
  foreach t in array array['propiedades', 'contactos', 'tareas', 'actividades', 'contactos_propiedades'] loop
    execute format(
      'create policy "solo datos de mi empresa si asi lo eligio" on public.%I as restrictive for all to authenticated '
      'using (not (select public.solo_mi_empresa()) or org_id = (select public.mi_org())) with check (true)', t);
  end loop;
  -- Aquí una fila sin empresa es de la persona, no de su cuenta anterior.
  foreach t in array array['listas_propiedades', 'machotes_contrato', 'pipeline_etapas', 'respuestas_guardadas',
                           'fuentes_captacion', 'testimonios', 'user_integrations'] loop
    execute format(
      'create policy "solo datos de mi empresa si asi lo eligio" on public.%I as restrictive for all to authenticated '
      'using (not (select public.solo_mi_empresa()) or org_id is null or org_id = (select public.mi_org())) with check (true)', t);
  end loop;
  -- Vínculos: solo si la tarea se ve.
  foreach t in array array['tareas_contactos', 'tareas_propiedades'] loop
    execute format(
      'create policy "solo datos de mi empresa si asi lo eligio" on public.%I as restrictive for all to authenticated '
      'using (not (select public.solo_mi_empresa()) or exists (select 1 from public.tareas t where t.id = tarea_id)) with check (true)', t);
  end loop;
end $$;

-- Lo que el backend guarde a su nombre sin decir de qué empresa es queda en su
-- empresa actual (si no, dejaría de verlo). Para los demás, igual que siempre.
create or replace function public.set_org_id()
returns trigger
language plpgsql
security definer
set search_path to 'public'
as $function$
begin
    -- Solo rellena si viene vacío. Si el backend ya lo puso explícitamente,
    -- se respeta tal cual.
    if new.org_id is null then
        new.org_id := public.mi_org();
    end if;
    if new.org_id is null then
        select om.org_id into new.org_id
          from public.elecciones_datos_empresa e
          join public.organizacion_miembros om on om.user_id = e.user_id and om.activo
         where e.user_id = new.user_id and e.eleccion = 'equipo';
    end if;
    return new;
end;
$function$;

-- La única cuenta a la que se le pregunta. Si no la encuentra, no aplica nada.
do $$
declare n int;
begin
  insert into public.elecciones_datos_empresa (user_id, org_id, nombre)
  select u.id, m.org_id, 'Rodrigo'
    from public.usuarios u
    join public.organizacion_miembros m on m.user_id = u.id and m.activo
    join public.organizaciones o on o.id = m.org_id and o.tipo = 'empresa'
   where lower(btrim(u.email)) = 'rodrigo@bolanosnavarro.com'
     and o.id = '41bc8e00-0a77-438b-9fc9-36089d7d8490'; -- Grupo Navarro
  get diagnostics n = row_count;
  if n <> 1 then
    raise exception 'Esperaba exactamente 1 cuenta para la ventana y encontré %', n;
  end if;
end $$;

commit;
notify pgrst, 'reload schema';
