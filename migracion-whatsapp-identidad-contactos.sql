-- Migración: identidad de contactos de WhatsApp (teléfonos, nombre, auditoría).
-- Correr una vez en el SQL Editor de Supabase. No borra ningún contacto.
--
-- 1) Una sola regla de teléfono: 52 + 10 dígitos (igual que core/telefonos.py).
-- 2) Todo contacto que se guarde en el CRM (web, WhatsApp, importaciones)
--    pasa por esa regla automáticamente.
-- 3) Se normalizan los teléfonos que ya están guardados.
-- 4) name_source: de dónde salió el nombre (crm | whatsapp_profile |
--    self_reported | manual).
-- 5) Registro de cada cambio de nombre o temperatura que hace la IA.
-- 6) Reporte de contactos duplicados por teléfono (solo lectura).

-- ── 1) Regla única de teléfono ──────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.normalize_phone_mx(valor text)
RETURNS text LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE d text;
BEGIN
  IF valor IS NULL OR btrim(valor) = '' THEN RETURN valor; END IF;
  -- Con letras ("ext. 12", "ver notas"): se deja como está.
  IF btrim(valor) !~ '^[0-9\s+().-]*$' THEN RETURN valor; END IF;
  d := regexp_replace(valor, '\D', '', 'g');
  IF left(d, 2) = '00' THEN d := substr(d, 3); END IF;
  IF length(d) = 13 AND left(d, 3) = '521' THEN RETURN '52' || substr(d, 4); END IF;
  IF length(d) = 13 AND left(d, 3) IN ('044', '045') THEN RETURN '52' || substr(d, 4); END IF;
  IF length(d) = 12 AND left(d, 2) = '52' THEN RETURN d; END IF;
  IF length(d) = 10 THEN RETURN '52' || d; END IF;
  RETURN d;
END $$;

-- ── 2) Todo contacto nuevo o editado queda normalizado ──────────────────
CREATE OR REPLACE FUNCTION public.bk_contacto_normaliza_telefonos()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.telefono := public.normalize_phone_mx(NEW.telefono);
  NEW.wa := public.normalize_phone_mx(NEW.wa);
  RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS trg_contacto_normaliza_telefonos ON public.contactos;
CREATE TRIGGER trg_contacto_normaliza_telefonos
  BEFORE INSERT OR UPDATE OF telefono, wa ON public.contactos
  FOR EACH ROW EXECUTE FUNCTION public.bk_contacto_normaliza_telefonos();

-- ── 3) Teléfonos que ya están guardados ─────────────────────────────────
UPDATE public.contactos
   SET telefono = public.normalize_phone_mx(telefono),
       wa = public.normalize_phone_mx(wa)
 WHERE telefono IS DISTINCT FROM public.normalize_phone_mx(telefono)
    OR wa IS DISTINCT FROM public.normalize_phone_mx(wa);

-- ── 4) De dónde salió el nombre ─────────────────────────────────────────
ALTER TABLE public.wa2_contactos ADD COLUMN IF NOT EXISTS name_source text;
ALTER TABLE public.wa2_contactos ADD COLUMN IF NOT EXISTS clase text;   -- prospecto | cliente | colega | propietario
ALTER TABLE public.contactos ADD COLUMN IF NOT EXISTS name_source text;

ALTER TABLE public.wa2_contactos DROP CONSTRAINT IF EXISTS wa2_contactos_name_source_chk;
ALTER TABLE public.wa2_contactos ADD CONSTRAINT wa2_contactos_name_source_chk
  CHECK (name_source IS NULL OR name_source IN ('crm', 'whatsapp_profile', 'self_reported', 'manual'));
ALTER TABLE public.contactos DROP CONSTRAINT IF EXISTS contactos_name_source_chk;
ALTER TABLE public.contactos ADD CONSTRAINT contactos_name_source_chk
  CHECK (name_source IS NULL OR name_source IN ('crm', 'whatsapp_profile', 'self_reported', 'manual'));

-- Relleno de los contactos de WhatsApp que ya existen.
UPDATE public.wa2_contactos SET name_source = CASE
    WHEN nombre IS NULL OR btrim(nombre) = '' THEN NULL
    WHEN nombre_agenda IS NOT NULL AND nombre = nombre_agenda THEN 'manual'
    WHEN nombre_wa IS NOT NULL AND nombre = nombre_wa THEN 'whatsapp_profile'
    -- Nombres que la IA sacó del texto antes de este arreglo: no son confiables.
    WHEN nombre_chat IS NOT NULL AND nombre = nombre_chat THEN NULL
    ELSE 'crm' END
 WHERE name_source IS NULL;

UPDATE public.wa2_contactos w
   SET clase = CASE
     WHEN lower(c.tipo) IN ('colega', 'asesor', 'broker', 'agente') THEN 'colega'
     WHEN lower(c.tipo) IN ('arrendador', 'vendedor', 'propietario') THEN 'propietario'
     WHEN lower(c.tipo) IN ('comprador', 'arrendatario', 'prospecto') THEN 'prospecto'
     ELSE 'cliente' END
  FROM public.contactos c
 WHERE c.id = w.contacto_crm_id AND w.clase IS NULL;

-- ── 5) Registro de cambios que hace la IA ───────────────────────────────
CREATE TABLE IF NOT EXISTS public.wa2_cambios_ia (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL,
  wa2_contacto_id uuid,
  contacto_crm_id text,
  conversacion_id uuid,
  campo text NOT NULL CHECK (campo IN ('nombre', 'temperatura')),
  valor_anterior text,
  valor_nuevo text,
  mensaje_wamid text,
  mensaje_texto text,
  created_at timestamptz NOT NULL DEFAULT now(),
  revertido_at timestamptz,
  revertido_por uuid
);
CREATE INDEX IF NOT EXISTS wa2_cambios_ia_crm ON public.wa2_cambios_ia (contacto_crm_id, created_at DESC);
CREATE INDEX IF NOT EXISTS wa2_cambios_ia_wa2 ON public.wa2_cambios_ia (wa2_contacto_id, created_at DESC);
ALTER TABLE public.wa2_cambios_ia ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS wa2_cambios_ia_owner ON public.wa2_cambios_ia;
CREATE POLICY wa2_cambios_ia_owner ON public.wa2_cambios_ia
  FOR SELECT USING (auth.uid() = user_id);

-- ── 6) Reporte: contactos duplicados por teléfono (no se borra nada) ────
-- 6a) En el CRM, dentro de cada empresa (o cuenta sin empresa).
SELECT 'crm' AS donde,
       coalesce(org_id::text, user_id::text) AS empresa_o_cuenta,
       coalesce(tel_norm, wa_norm) AS telefono_10,
       count(*) AS contactos,
       string_agg(coalesce(nombre, '(sin nombre)') || ' [' || id || ']', ' | ' ORDER BY created_at) AS cuales
  FROM public.contactos
 WHERE coalesce(tel_norm, wa_norm) IS NOT NULL
 GROUP BY 2, 3
HAVING count(*) > 1
UNION ALL
-- 6b) En WhatsApp, dentro de cada número conectado (521… y 52… juntos).
SELECT 'whatsapp', numero_id::text, right(regexp_replace(wa_id, '\D', '', 'g'), 10), count(*),
       string_agg(coalesce(nombre, '(sin nombre)') || ' [' || wa_id || ']', ' | ' ORDER BY created_at)
  FROM public.wa2_contactos
 GROUP BY 2, 3
HAVING count(*) > 1
 ORDER BY 1, 4 DESC;
