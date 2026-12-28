-- ═══════════════════════════════════════════════════════════════════════════
-- Cecil — Comisión en monto fijo, % que se comparte y fecha original de alta
--
-- Sólo agrega columnas vacías a propiedades: no cambia ni borra datos.
--   comision_venta_monto / comision_venta_moneda   monto fijo en venta
--   comision_renta_monto / comision_renta_moneda   monto fijo en renta
--   comision_compartida_pct   % de la comisión que se comparte
--   fecha_alta                alta original en EasyBroker (created_at sigue
--                             siendo el día en que entró a Cecil)
-- comision_venta_pct, comision_renta_meses, comision_compartida y exclusiva ya
-- existían. Idempotente. Correr en Supabase ANTES de publicar el código.
-- ═══════════════════════════════════════════════════════════════════════════
alter table public.propiedades
  add column if not exists comision_venta_monto numeric,
  add column if not exists comision_venta_moneda text,
  add column if not exists comision_renta_monto numeric,
  add column if not exists comision_renta_moneda text,
  add column if not exists comision_compartida_pct numeric,
  add column if not exists fecha_alta timestamptz;

notify pgrst, 'reload schema';
