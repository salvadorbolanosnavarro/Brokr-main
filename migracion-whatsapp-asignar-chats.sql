-- Asignar cada chat de WhatsApp a alguien del equipo.
-- Correr una vez en el SQL Editor de Supabase. No cambia ningún chat.
ALTER TABLE public.wa2_conversaciones ADD COLUMN IF NOT EXISTS asignado_a uuid;
ALTER TABLE public.wa2_conversaciones ADD COLUMN IF NOT EXISTS asignado_por uuid;
ALTER TABLE public.wa2_conversaciones ADD COLUMN IF NOT EXISTS asignado_at timestamptz;
CREATE INDEX IF NOT EXISTS wa2_conversaciones_asignado_a
  ON public.wa2_conversaciones (asignado_a, last_message_at DESC) WHERE asignado_a IS NOT NULL;
