-- Alta de colegas por WhatsApp, segunda parte.
-- 1) Ciudad por cuenta: si la cuenta trabaja en una sola ciudad, CeciliA la
--    usa cuando el colega no la dice y nunca la pregunta.
-- 2) conciliado_at: hasta cuándo se revisó si el asesor ya subió el borrador
--    por su cuenta (para no comparar dos veces las mismas propiedades).
-- Repetirlo es seguro.

ALTER TABLE public.wa2_cuenta_flags ADD COLUMN IF NOT EXISTS ciudad_default text;
ALTER TABLE public.wa2_borradores_propiedad ADD COLUMN IF NOT EXISTS conciliado_at timestamptz;

-- navarrodireccionmx@gmail.com: siempre Morelia.
UPDATE public.wa2_cuenta_flags f SET ciudad_default = 'Morelia', updated_at = now()
FROM auth.users u WHERE u.id = f.user_id AND u.email = 'navarrodireccionmx@gmail.com';
