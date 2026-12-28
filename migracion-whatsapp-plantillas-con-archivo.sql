-- Plantillas de WhatsApp con foto, video o PDF en el encabezado.
-- Guarda qué archivo lleva cada plantilla para que los envíos desde el chat
-- y las campañas lo manden solos. Correr una vez en el SQL Editor de Supabase.
CREATE TABLE IF NOT EXISTS public.wa2_plantilla_medios (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL,
  numero_id uuid NOT NULL,
  nombre text NOT NULL,
  idioma text NOT NULL DEFAULT 'es_MX',
  tipo text NOT NULL CHECK (tipo IN ('imagen', 'video', 'documento')),
  ruta text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (numero_id, nombre, idioma)
);
ALTER TABLE public.wa2_plantilla_medios ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS wa2_plantilla_medios_owner ON public.wa2_plantilla_medios;
CREATE POLICY wa2_plantilla_medios_owner ON public.wa2_plantilla_medios
  FOR SELECT USING (auth.uid() = user_id);
