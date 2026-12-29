-- Deshace 20261228-busqueda-total.sql. El buscador sigue con la copia local del
-- navegador y las listas vuelven a bajarse completas.
drop function if exists public.buscar_todo(text, int, text);
drop function if exists public.buscar_sugerencias();
drop trigger if exists trg_cambiado_en on public.contactos;
drop trigger if exists trg_cambiado_en on public.propiedades;
drop function if exists public.bk_marca_cambio();
drop index if exists public.idx_contactos_org_cambiado;
drop index if exists public.idx_propiedades_org_cambiado;
alter table public.contactos drop column if exists cambiado_en;
alter table public.propiedades drop column if exists cambiado_en;
