-- IA propia: cada usuario puede conectar su cuenta de Claude o ChatGPT para
-- que la IA de su WhatsApp se cobre a esa cuenta. Correr una vez en el SQL
-- Editor de Supabase. La tabla NO se puede leer desde el navegador (sin
-- políticas): solo el servidor la usa, y la llave se guarda cifrada.
CREATE TABLE IF NOT EXISTS public.ia_llaves (
  user_id uuid PRIMARY KEY,
  proveedor text NOT NULL CHECK (proveedor IN ('anthropic', 'openai')),
  llave text NOT NULL,
  modelo text NOT NULL,
  valida boolean NOT NULL DEFAULT true,
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.ia_llaves ENABLE ROW LEVEL SECURITY;
