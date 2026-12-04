-- Historial previo de WhatsApp: los chats que el número ya tenía antes de
-- conectarlo a Broquer (Meta los manda al conectar, hasta 6 meses). Se guardan
-- aparte para que la IA los lea antes de contestar, sin llenar la bandeja.
-- Correr una vez en el SQL Editor de Supabase. Solo el servidor la usa.
CREATE TABLE IF NOT EXISTS public.wa2_historial (
  user_id uuid NOT NULL,
  numero_id uuid NOT NULL,
  wa_id text NOT NULL,
  wa_message_id text NOT NULL,
  direction text NOT NULL CHECK (direction IN ('in', 'out')),
  body text NOT NULL,
  created_at timestamptz NOT NULL,
  PRIMARY KEY (numero_id, wa_message_id)
);
CREATE INDEX IF NOT EXISTS wa2_historial_chat ON public.wa2_historial (numero_id, wa_id, created_at DESC);
ALTER TABLE public.wa2_historial ENABLE ROW LEVEL SECURITY;
