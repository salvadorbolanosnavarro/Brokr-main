-- Seguimiento automático de WhatsApp: la IA le vuelve a escribir al cliente
-- que dejó de contestar. Se enciende por número en "Recepción IA" (viene apagado).
-- Correr una vez en el SQL Editor de Supabase. No cambia ningún chat.
ALTER TABLE public.wa2_entrenamiento ADD COLUMN IF NOT EXISTS seguimiento_activo boolean NOT NULL DEFAULT false;
ALTER TABLE public.wa2_entrenamiento ADD COLUMN IF NOT EXISTS seguimiento_horas integer NOT NULL DEFAULT 4;
ALTER TABLE public.wa2_entrenamiento ADD COLUMN IF NOT EXISTS seguimiento_max integer NOT NULL DEFAULT 1;
ALTER TABLE public.wa2_conversaciones ADD COLUMN IF NOT EXISTS seguimientos_enviados integer NOT NULL DEFAULT 0;
ALTER TABLE public.wa2_conversaciones ADD COLUMN IF NOT EXISTS seguimiento_ultimo_at timestamptz;
CREATE INDEX IF NOT EXISTS wa2_conversaciones_numero_inbound
  ON public.wa2_conversaciones (numero_id, last_inbound_at DESC);
