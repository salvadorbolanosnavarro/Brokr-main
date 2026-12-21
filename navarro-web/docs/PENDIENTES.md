# Pendientes y lo que necesito de ti

| Función | Estado | Qué falta |
|---|---|---|
| Portada, búsqueda, mapa, fichas, zonas, desarrollos, favoritos, comparar, calculadora de hipoteca, páginas legales, ES/EN | Lista | Revisión de contenido por el equipo |
| Formularios (consulta, visita, vender, rentar, opinión, contacto) | Parcial | Se guardan en KV y **nadie recibe aviso todavía**. Falta el contrato de la API de Cecil para crear el lead, o un correo de aviso |
| Agenda de visitas | Parcial | Proveedor de calendario. Hoy la visita queda como "pendiente de confirmación" |
| Opinión de valor | Parcial | Endpoint del motor de opinión de valor de Cecil |
| Asistente | Parcial | Responde con reglas. La capa de IA necesita llave (como secreto del proyecto, nunca en el chat) |
| Panel de administración (roles, MFA) | Pendiente | Cloudflare Access (SSO + MFA) y definición de roles |
| Cuentas de usuario | Pendiente | Proveedor de correo para enlaces de acceso |
| Sincronización con EasyBroker | Pendiente | `EASYBROKER_API_KEY` como secreto del proyecto. Hoy el inventario es una copia del 21/12/2026 |
| Colecciones exclusivas, vendidas e inversión | Pendiente | Autorización por ficha |
| Números de casa visibles en fotos | Pendiente | Revisar las 4,377 imágenes (se descartó EB-IG1794 en la portada) |
| Aviso de privacidad | Pendiente | Revisión jurídica: agregar nuevo dominio, asistente y cuentas |
| Repo `gruponavarro-mx/navarro-web` | Pendiente | Crearlo (privado) y reconectar el proyecto Pages |
| Mapas con contrato | Pendiente | Llave de MapTiler, Stadia o Mapbox antes de recibir tráfico real |
| Pruebas e2e en WebKit (iPhone) | Pendiente | Hoy hay 7 pruebas unitarias y revisión visual en Chromium |

# Plan de migración futuro (no ejecutado)
1. Congelar contenido y hacer un inventario de las URLs del sitio actual (sitemap: 274 `/property/<slug>` y 10 páginas).
2. Las fichas conservan el mismo slug `/property/<slug>`, así que no necesitan redirección. Mapa 301: `/properties` → `/propiedades`, `/rentals` → `/renta`, `/about` → `/nosotros`, `/contact` → `/contacto`, `/aviso-de-privacidad` sin cambio, `/legal` → `/informacion-legal`, `/Contrato` → `/contrato-de-adhesion`, `/vacation_rentals` → `/renta`.
3. Agregar `gruponavarro.mx` como dominio personalizado del proyecto **solo el día del cambio**, poner `PUBLIC_INDEXING=true` y quitar el `noindex` de `_headers`.
4. Cambiar el DNS con TTL bajo (300 s). Verificar HTTPS, formularios y WhatsApp.
5. Enviar el sitemap a Search Console.
6. **Rollback**: regresar el DNS al proveedor actual (el TTL bajo permite revertir en minutos), quitar el dominio del proyecto Pages y restaurar el `noindex`.
