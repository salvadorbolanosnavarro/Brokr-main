-- Alta automática desde WhatsApp (colegas que comparten inventario).
-- 1) Flag por cuenta: solo las cuentas con auto_alta_colegas = true crean
--    propiedades desde WhatsApp. Sin fila = apagado.
-- 2) Tandas: los mensajes de un número se juntan hasta 15 min de silencio.
-- 3) Borradores: propiedades de colegas que todavía no están completas.
-- Las tres tablas solo las usa el backend (service role): RLS encendido y sin
-- políticas, así nadie puede prenderse el flag ni leer borradores ajenos
-- desde el navegador. Correr una vez. Repetirlo es seguro.

CREATE TABLE IF NOT EXISTS public.wa2_cuenta_flags (
  user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
  auto_alta_colegas boolean NOT NULL DEFAULT false,
  updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.wa2_cuenta_flags ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS public.wa2_alta_tandas (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL,
  numero_id uuid,
  conversacion_id uuid NOT NULL,
  contacto_id uuid,
  wa_id text NOT NULL,
  mensaje_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
  tentativa boolean NOT NULL DEFAULT false,
  estado text NOT NULL DEFAULT 'abierta'
    CHECK (estado IN ('abierta', 'procesando', 'procesada', 'descartada')),
  ultimo_mensaje_at timestamptz NOT NULL DEFAULT now(),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.wa2_alta_tandas ENABLE ROW LEVEL SECURITY;
CREATE UNIQUE INDEX IF NOT EXISTS wa2_alta_tandas_una_abierta
  ON public.wa2_alta_tandas (conversacion_id) WHERE estado = 'abierta';
CREATE INDEX IF NOT EXISTS wa2_alta_tandas_listas
  ON public.wa2_alta_tandas (estado, ultimo_mensaje_at);

CREATE TABLE IF NOT EXISTS public.wa2_borradores_propiedad (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL,
  org_id uuid,
  numero_id uuid,
  conversacion_id uuid,
  contacto_id uuid,
  wa_id text NOT NULL,
  colega_nombre text,
  colega_telefono text,
  datos jsonb NOT NULL DEFAULT '{}'::jsonb,
  fotos jsonb NOT NULL DEFAULT '[]'::jsonb,          -- rutas en el bucket de WhatsApp
  mensaje_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
  historial text,
  faltantes jsonb NOT NULL DEFAULT '[]'::jsonb,
  solicitud_enviada_at timestamptz,
  solicitud_texto text,
  estado text NOT NULL DEFAULT 'pendiente'
    CHECK (estado IN ('pendiente', 'por_completar', 'creada', 'duplicada', 'descartado')),
  propiedad_id uuid,
  propiedad_original jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.wa2_borradores_propiedad ENABLE ROW LEVEL SECURITY;
CREATE INDEX IF NOT EXISTS wa2_borradores_por_colega
  ON public.wa2_borradores_propiedad (user_id, wa_id, estado);

-- Encendido SOLO para navarrodireccionmx@gmail.com
-- (org 41bc8e00-0a77-438b-9fc9-36089d7d8490). Todas las demás: apagado.
INSERT INTO public.wa2_cuenta_flags (user_id, auto_alta_colegas)
SELECT id, true FROM auth.users WHERE email = 'navarrodireccionmx@gmail.com'
ON CONFLICT (user_id) DO UPDATE SET auto_alta_colegas = true, updated_at = now();
UPDATE public.wa2_cuenta_flags f SET auto_alta_colegas = false, updated_at = now()
FROM auth.users u WHERE u.id = f.user_id AND u.email <> 'navarrodireccionmx@gmail.com'
  AND f.auto_alta_colegas;
