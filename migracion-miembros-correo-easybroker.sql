-- Correo del agente en EasyBroker cuando no es el de su cuenta de Broquer/Cecil.
-- Idempotente. Lo usa core/contact_import.py para asignar lo que llega de EasyBroker.
alter table public.organizacion_miembros add column if not exists correo_easybroker text;
comment on column public.organizacion_miembros.correo_easybroker is 'Correo del agente en EasyBroker cuando no es el de su cuenta.';
