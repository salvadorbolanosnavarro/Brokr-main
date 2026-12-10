-- =============================================================================
-- Broquer — Toda cuenta nueva nace con su organización personal
--
-- QUÉ ARREGLA
--   handle_new_user() solo creaba la fila en public.usuarios, nunca la
--   organización personal ni la membresía de dueño. Sin membresía, el backend
--   responde "No perteneces a ninguna cuenta." y el borrado responde "No tienes
--   permiso para eliminar", y todo lo que la usuaria crea nace con org_id NULL.
--
--   1. Crea organización personal + membresía owner a cada usuario que no
--      tenga ninguna membresía.
--   2. Rellena org_id en sus filas huérfanas (toda tabla public con user_id y
--      org_id).
--   3. Parcha handle_new_user() para que las cuentas nuevas ya nazcan con ella.
--
-- Seguro de correr más de una vez.
-- =============================================================================

begin;

create or replace function public.asegurar_org_personal(p_user_id uuid)
returns uuid
language plpgsql
security definer
set search_path to 'public'
as $$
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
$$;

-- ── 1 y 2. Reparar usuarios sin membresía y sus filas huérfanas ──
do $$
declare
  r record;
  t record;
  v_org uuid;
begin
  for r in
    select u.id from auth.users u
     where not exists (select 1 from public.organizacion_miembros m where m.user_id = u.id)
  loop
    insert into public.usuarios (id, email, rol, activo)
    select r.id, u.email, 'agente', true from auth.users u where u.id = r.id
    on conflict (id) do nothing;

    v_org := public.asegurar_org_personal(r.id);

    for t in
      select c1.table_name
        from information_schema.columns c1
        join information_schema.columns c2
          on c2.table_schema = c1.table_schema and c2.table_name = c1.table_name
         and c2.column_name = 'org_id'
        join information_schema.tables tb
          on tb.table_schema = c1.table_schema and tb.table_name = c1.table_name
         and tb.table_type = 'BASE TABLE'
       where c1.table_schema = 'public' and c1.column_name = 'user_id'
    loop
      execute format('update public.%I set org_id = $1 where user_id = $2 and org_id is null', t.table_name)
        using v_org, r.id;
    end loop;
  end loop;
end;
$$;

-- ── 3. Cuentas nuevas: nacen con su organización personal ──
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path to 'public'
as $$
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
$$;

commit;
