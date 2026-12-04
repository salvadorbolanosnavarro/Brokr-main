-- Reparación de las dos propiedades que el alta automática vieja subió mal
-- (cuenta navarrodireccionmx@gmail.com). Correr una vez, después de
-- migracion-whatsapp-alta-colegas.sql.
BEGIN;

-- Los dos remitentes son colegas: WhatsApp los había creado como "comprador".
UPDATE public.contactos SET tipo = 'colega', es_potencial = false, updated_at = now()
WHERE id IN ('c_1796083172268', 'c_1786304141152') AND tipo = 'comprador';
UPDATE public.contactos_propiedades SET relacion = 'relacionado'
WHERE propiedad_id IN ('537402ef-622c-441a-a22f-f25e42b19793', 'e222e525-e9fc-4167-82fe-c1d5472ad1a7');

-- 1) Mil Cumbres (YP, 443 102 3624): sin fotos, colonia ni m². Sale de
--    propiedades y queda como borrador pendiente con todo el chat. Después
--    del alta el colega dio la colonia (Lomas del Punhuato) y mandó 18 fotos;
--    solo faltan los m². Ya se los pidió el asesor a mano (15:39), así que no
--    se le vuelve a escribir: cuando conteste, se completa sola.
INSERT INTO public.wa2_borradores_propiedad
  (user_id, org_id, numero_id, conversacion_id, contacto_id, wa_id, colega_nombre, colega_telefono,
   datos, fotos, mensaje_ids, historial, faltantes, solicitud_enviada_at, solicitud_texto, estado,
   propiedad_original, created_at, updated_at)
SELECT p.user_id, p.org_id, '06e8d7a1-b1a9-4e6d-97f9-a63ace3ee9db', '140dfc03-fe55-4c5a-8092-d6d7a420c7e0',
  'c6634b33-1b5c-4f46-9a64-e3eaa1b3b4bb', '5214431023624', 'YP', '443 102 3624',
  jsonb_build_object('operacion', 'venta', 'tipo', 'casa', 'precio', 2600000, 'moneda', 'MXN',
    'colonia', 'Lomas del Punhuato', 'ciudad', 'Morelia', 'recamaras', 5, 'banos', 3,
    'estacionamientos', 1, 'descripcion', p.descripcion),
  (SELECT coalesce(jsonb_agg(m.media_path ORDER BY m.created_at), '[]'::jsonb) FROM public.wa2_mensajes m
    WHERE m.conversacion_id = '140dfc03-fe55-4c5a-8092-d6d7a420c7e0' AND m.direction = 'in'
      AND m.media_path IS NOT NULL AND m.body ILIKE '[foto%'),
  (SELECT coalesce(jsonb_agg(m.id ORDER BY m.created_at), '[]'::jsonb) FROM public.wa2_mensajes m
    WHERE m.conversacion_id = '140dfc03-fe55-4c5a-8092-d6d7a420c7e0' AND m.direction = 'in'),
  (SELECT string_agg('[' || to_char(m.created_at AT TIME ZONE 'America/Mexico_City', 'YYYY-MM-DD HH24:MI')
      || '] ' || m.sender || ': ' || coalesce(m.body, ''), E'\n' ORDER BY m.created_at)
    FROM public.wa2_mensajes m WHERE m.conversacion_id = '140dfc03-fe55-4c5a-8092-d6d7a420c7e0'),
  '["los m² de construcción"]'::jsonb,
  '2026-12-04 15:39:53+00', 'Pedido por el asesor: "Gracias, quedo al pendiente por favor de los m2 de terreno y contrucción"',
  'pendiente', to_jsonb(p), p.created_at, now()
FROM public.propiedades p WHERE p.id = '537402ef-622c-441a-a22f-f25e42b19793'
  AND NOT EXISTS (SELECT 1 FROM public.wa2_borradores_propiedad b
                  WHERE b.propiedad_original->>'id' = '537402ef-622c-441a-a22f-f25e42b19793');
DELETE FROM public.contactos_propiedades WHERE propiedad_id = '537402ef-622c-441a-a22f-f25e42b19793';
DELETE FROM public.propiedades WHERE id = '537402ef-622c-441a-a22f-f25e42b19793'
  AND EXISTS (SELECT 1 FROM public.wa2_borradores_propiedad b
              WHERE b.propiedad_original->>'id' = '537402ef-622c-441a-a22f-f25e42b19793');

-- 2) Tres Marías (PRISCILA FUENTES, 686 292 2973): el flyer del chat trae
--    Morelia, 600 m² de construcción, 5 recámaras y 6 baños (m² de terreno no
--    vienen; con construcción basta). Con 20 fotos queda completa: se queda.
UPDATE public.propiedades SET
  ciudad = 'Morelia', recamaras = 5, banos = 6, m2_construccion = 600,
  estatus = 'ajena',
  notas = E'3dic26: CeciliA \n*Corredor: PRISCILA FUENTES - 686 292 2973',
  descripcion = replace(descripcion, ' Ofrecida por colega inmobiliario.', ''),
  descripcion_privada = 'Alta automática desde WhatsApp. Datos de tercero sin verificar.',
  updated_at = now()
WHERE id = 'e222e525-e9fc-4167-82fe-c1d5472ad1a7';
INSERT INTO public.wa2_borradores_propiedad
  (user_id, org_id, numero_id, conversacion_id, contacto_id, wa_id, colega_nombre, colega_telefono,
   datos, estado, propiedad_id, created_at, updated_at)
SELECT p.user_id, p.org_id, '06e8d7a1-b1a9-4e6d-97f9-a63ace3ee9db', 'ef04d1d5-ebc6-49c5-ae15-4ec6299d2105',
  'b866c139-001a-4566-b791-3a8222374d1f', '5216862922973', 'PRISCILA FUENTES', '686 292 2973',
  jsonb_build_object('operacion', 'venta', 'tipo', 'casa', 'precio', 14500000, 'colonia', 'Tres Marías',
    'ciudad', 'Morelia', 'recamaras', 5, 'banos', 6, 'm2_construccion', 600),
  'creada', p.id, p.created_at, now()
FROM public.propiedades p WHERE p.id = 'e222e525-e9fc-4167-82fe-c1d5472ad1a7'
  AND NOT EXISTS (SELECT 1 FROM public.wa2_borradores_propiedad b
                  WHERE b.propiedad_id = 'e222e525-e9fc-4167-82fe-c1d5472ad1a7');

COMMIT;
