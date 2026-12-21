# Decisiones de la v1 (navarro-morelia.pages.dev)

## Arquitectura
- **Astro 5 estático + Cloudflare Pages Functions.** 1,471 páginas pre-generadas (ES y /en); la API vive en `functions/`.
- **Proyecto Pages nuevo `navarro-morelia`**, conectado a Git (`salvadorbolanosnavarro/Brokr-main`, rama `claude/determined-gauss-crzi1b`, carpeta `navarro-web`). La subida directa con Wrangler no funciona desde el entorno de Claude porque el proxy reemplaza el token temporal de subida. Cuando exista el repo `gruponavarro-mx/navarro-web`, hay que reconectar el proyecto a ese repo.
- **KV propio**: `navarro-web-leads` (producción) y `navarro-web-leads-preview` (vista previa). No se tocan `navarro-memoria`, `navarro-mensajes` ni los Workers de Cecil.
- **Sin escritura en Supabase/Cecil.** Las solicitudes quedan en KV con estado `pendiente-cecil`, retención de 180 días y folio `NV-XXXXXX`.
- `build.format: 'file'`: las URLs sin diagonal final responden 200 directo, sin redirección 308.

## Inventario
- Fuente v1: páginas públicas de gruponavarro.mx (solo lectura), 274 fichas propias publicadas. Coincide con EasyBroker.
- ID interno estable: `nv` + sha1("navarro:" + clave EB), 10 caracteres hexadecimales.
- Se eliminan teléfonos y correos de las descripciones. Hay 30 casos en `src/data/review-queue.json`: 24 sin celda pública y 6 con posible domicilio en la descripción.
- No se publican vendidas, exclusivas ni inversión hasta tener autorización explícita.

## Privacidad de ubicación
- El sitio actual expone coordenadas exactas. Aquí solo se guarda el centro de una celda de 0.02° (unos 2.2 km) y se dibuja un círculo de 1,300 m. El círculo nunca se centra en el punto real, el zoom máximo es 15 y no se agrega ruido por petición.
- Las imágenes se re-codifican a WebP sin EXIF. En una muestra de 80 originales no hubo GPS.

## Diseño
- **Manrope sustituye a Marianne**: la licencia de Marianne restringe su uso a la marca del Gobierno de Francia. Anton y Manrope son OFL 1.1 y se alojan localmente.
- **Contraste**: #009E7B sobre blanco da 3.4:1 y solo se usa como acento. Los botones usan #007F64 (4.98:1), con hover #006B54.
- **Mapas**: Leaflet + teselas de OpenStreetMap en gris. CARTO ahora exige llave de API. Para tráfico real conviene un proveedor con contrato (MapTiler, Stadia o Mapbox), porque la política de uso de OSM no admite tráfico intenso.

## Asistente
- Determinista, sin modelo de lenguaje: responde con la ficha pública validada en el servidor y con el catálogo público.
- Rechaza preguntas por dirección exacta, propietario, comisiones, llaves, notas o credenciales.
- Créditos: "Todavía no tenemos confirmado qué créditos acepta esta propiedad. ¿Quieres que lo consultemos por WhatsApp?"
- Nunca crea citas: solo enlaza al formulario, que queda pendiente de confirmación.
- La capa de IA queda pendiente de llave y solo recibiría las dos capas públicas.

## Indexación
- `X-Robots-Tag: noindex, nofollow` en todo (`_headers` y en cada respuesta de la API), además de `<meta name="robots">`.
- `robots.txt` sin sitemap. No se envía nada a buscadores.
- `/admin` responde 403 hasta configurar Cloudflare Access con MFA.
