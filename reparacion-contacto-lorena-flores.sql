-- Reparación del caso Lorena Flores (5214432275275), Grupo Navarro.
-- Cecil la renombró "Agustin Arriaga" (la calle que ella mencionó) y creó un
-- segundo contacto en el CRM. Ya existía "LORE FLOWERS" con el mismo teléfono.
-- Se unen los dos en el contacto original, se llama Lorena Flores y queda
-- como colega (la IA no le contesta sola). Correr DESPUÉS de
-- migracion-whatsapp-identidad-contactos.sql. Se puede correr dos veces.
BEGIN;

-- 1) Lo que apuntaba al duplicado pasa al contacto original.
UPDATE public.buzon_leads   SET contacto_id = 'c_1796222861680' WHERE contacto_id = 'c_1796326218712';
UPDATE public.tareas        SET contacto_id = 'c_1796222861680' WHERE contacto_id = 'c_1796326218712';
UPDATE public.actividades   SET contacto_id = 'c_1796222861680' WHERE contacto_id = 'c_1796326218712';
UPDATE public.leads         SET contacto_id = 'c_1796222861680' WHERE contacto_id = 'c_1796326218712';
UPDATE public.wa2_contactos SET contacto_crm_id = 'c_1796222861680' WHERE contacto_crm_id = 'c_1796326218712';

-- 2) Se conservan las notas del duplicado (sin la temperatura inventada).
UPDATE public.contactos o
   SET notas = concat_ws(E'\n', nullif(o.notas, ''),
                 nullif(regexp_replace(coalesce(d.notas, ''), 'Temperatura:[^\n]*', '', 'g'), '')),
       nombre = 'LORENA FLORES',
       apellido = NULL,
       tipo = 'colega',
       name_source = 'manual',
       updated_at = now()
  FROM public.contactos d
 WHERE o.id = 'c_1796222861680' AND d.id = 'c_1796326218712';

UPDATE public.contactos
   SET nombre = 'LORENA FLORES', tipo = 'colega', name_source = 'manual', updated_at = now()
 WHERE id = 'c_1796222861680';

-- 3) Se borra solo el duplicado que creó la IA hoy.
DELETE FROM public.contactos WHERE id = 'c_1796326218712';

-- 4) WhatsApp: nombre correcto, colega, sin temperatura y sin IA.
UPDATE public.wa2_contactos
   SET nombre = 'Lorena Flores', nombre_chat = NULL, name_source = 'crm',
       clase = 'colega', temperatura = NULL, updated_at = now()
 WHERE id = '1630135d-9b57-4da5-aad6-04436740ed3e';

UPDATE public.wa2_conversaciones
   SET ai_enabled = false
 WHERE contacto_id = '1630135d-9b57-4da5-aad6-04436740ed3e';

COMMIT;

SELECT id, nombre, tipo, telefono FROM public.contactos WHERE tel_norm = '4432275275'
   AND org_id = '41bc8e00-0a77-438b-9fc9-36089d7d8490';
