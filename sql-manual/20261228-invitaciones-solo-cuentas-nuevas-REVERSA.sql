-- REVERSA de 20261228-invitaciones-solo-cuentas-nuevas.sql
-- Regresar ANTES el código anterior: el nuevo necesita estas tablas para
-- invitar. Ojo: borra la elección guardada en la ventana única.
begin;

do $$
declare t text;
begin
  foreach t in array array['propiedades', 'contactos', 'tareas', 'actividades', 'contactos_propiedades',
                           'listas_propiedades', 'machotes_contrato', 'pipeline_etapas', 'respuestas_guardadas',
                           'fuentes_captacion', 'testimonios', 'user_integrations',
                           'tareas_contactos', 'tareas_propiedades'] loop
    execute format('drop policy if exists "solo datos de mi empresa si asi lo eligio" on public.%I', t);
  end loop;
end $$;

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
    return new;
end;
$function$;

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
  return new;
end;
$function$;

drop function if exists public.solo_mi_empresa();
drop table if exists public.elecciones_datos_empresa;
drop function if exists public.eleccion_datos_definitiva();
drop function if exists public.estado_cuenta_invitacion(text);
drop table if exists public.cuentas_de_invitacion;

commit;
notify pgrst, 'reload schema';
