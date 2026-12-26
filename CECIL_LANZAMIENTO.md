# Lanzamiento de Cecil: broquer.app → cecilapp.co

Decisión de Salvador (10/dic/2026): Cecil sustituye a Broquer. Las cuentas, los cobros (Stripe), la base de datos y la API ya son las mismas; el lanzamiento es un cambio de casa, no de sistema. Nadie migra datos.

## Qué hay en el código (rama claude/zen-noether-ojl8ml)

Tres interruptores en Railway, **todos apagados por defecto**:

| Variable | Qué hace |
|---|---|
| `CECIL_UI_ENABLED` | Interruptor general (ya existía). Sin él, nada de lo demás funciona. |
| `CECIL_UI_TODOS` | Cecil para **todas** las cuentas, no solo las de `CECIL_UI_USER_IDS` y su equipo (los miembros activos de las empresas de esas cuentas, que entran solos). |
| `CECIL_MUDANZA` | Cada cuenta elegible que abre broquer.app pasa sola a la misma página en cecilapp.co, **con su sesión**. |

Mudanza (`ui/cecil-rollout.js` → `ui/cecil-llegada.js`):
- Solo en la web real broquer.app (nunca en la app de iOS, staging ni pruebas).
- Lleva la sesión en el fragmento `#cecil-sesion=` de la URL: el fragmento no llega a ningún servidor. Cecil lo lee antes que cualquier otro script, lo borra de la barra y del historial, comprueba versión, caducidad (2 min), forma de los tokens y que el token sea de esa cuenta. Si algo no cuadra, la persona solo inicia sesión una vez.
- Broquer borra su copia de la sesión antes de irse, para no reutilizar el refresh token que Cecil renovará (Supabase cerraría la sesión).
- Si hay un formulario sin guardar, espera a que se guarde.
- Respeta la página, los parámetros y el `#` donde estaba la persona.

Pruebas: `tests/test_cecil_ui.py` (CI) y `node tests/check_cecil_mudanza.cjs` (navegador, manual, 16 casos).

## Antes del día D (lo hace Salvador, fuera del código)

1. **Respaldo externo** de la base y de Storage (#225).
2. **Supabase → Authentication → URL Configuration**: agregar `https://cecilapp.co` y `https://cecilapp.co/**` a Redirect URLs. Cambiar Site URL a `https://cecilapp.co` el día D.
3. **Meta (WhatsApp / Facebook)**: en la app de Meta agregar `cecilapp.co` a los dominios y `https://cecilapp.co/whatsapp-callback.html` y `https://cecilapp.co/facebook-callback.html` a las URI de redirección OAuth válidas. Sin quitar las de broquer.app.
4. **Google (inicio con Google)**: si el cliente OAuth de Google restringe orígenes, agregar `https://cecilapp.co`.
5. **Resend**: verificar el dominio cecilapp.co (DNS en Cloudflare) y, el día D, `RESEND_FROM=Cecil <hola@cecilapp.co>`.
6. **Stripe**: revisar que el portal del cliente y los correos de Stripe digan Cecil (nombre público y dominio en la configuración de la cuenta).
7. **App de iOS**: ver abajo; enviarla a revisión de Apple unos días antes.

## Día D (en este orden)

1. Fusionar esta rama a main y esperar los dos despliegues (Pages y Railway). Con los interruptores apagados nada cambia para nadie.
2. Probar con la cuenta de Salvador: `CECIL_UI_ENABLED=true` (ya), `CECIL_MUDANZA=true` → abrir broquer.app → debe aparecer en cecilapp.co ya dentro.
3. `CECIL_UI_TODOS=true` y `CECIL_MUDANZA=true` juntos. (Solo `TODOS` sin `MUDANZA` mostraría a todos el botón "Probar el diseño Cecil" en broquer.app.)
4. Worker `cecil-app` (`cloudflare/cecil-app-worker.js`): quitar `X-Robots-Tag: noindex` para que Google indexe cecilapp.co.
5. Revisar: inicio de sesión, cobro, WhatsApp, firmas, sitio público de un asesor.

## Reversa

- `CECIL_MUDANZA=false`: deja de mudar. Quien ya está en cecilapp.co se queda y sigue funcionando.
- `CECIL_UI_TODOS=false`: Cecil vuelve a ser solo para `CECIL_UI_USER_IDS`; los demás regresan a broquer.app y deberán iniciar sesión una vez ahí.

## Después

- broquer.app se queda **para siempre** como redirección: hay links vivos (sitios públicos de asesores `broquer.app/<slug>`, links de firma, correos). Cuando ya no se use la web de Broquer, redirigir todo el dominio a cecilapp.co por ruta.
- Borrar el código viejo de Broquer.

## App de iOS: Broquer → Cecil

Hecho en el código (esta rama): `ios-app/` ya es Cecil. Nombre y scheme "Cecil", ícono de la aleta y pantalla de inicio (salen de `ios-app/cecil-icon.png` vía `ios-app/gen-master-assets.py`, que también genera con `--marca` los iconos de la API, Zapier y cecilapp.co), y `ios-app/sync-web.sh` empaqueta la construcción de Cecil con la misma forma que cecilapp.co. Dentro de la app, `ui/cecil-rollout.js` no hace nada (sin botón de piloto, sin redirecciones): ahí Cecil es toda la app, para **todas** las cuentas, sin importar `CECIL_UI_TODOS`. Por eso conviene que la versión salga en App Store el día D (en App Store Connect: "liberar manualmente"). Pruebas: `tests/test_ios_cecil.py` y `node tests/check_cecil_rollout_nativa.cjs`.

Plan:

- **Misma app, mismo bundle `com.broquer.app`** (Apple no deja cambiarlo; no se ve). Así quien ya la tiene recibe Cecil como actualización normal.
- `ios-app/sync-web.sh` debe empaquetar la construcción de Cecil (`scripts/build_cecil_canary.py`) en lugar de la raíz.
- `appName`/`scheme` "Cecil", ícono de la aleta y pantalla de inicio; en App Store Connect: nombre, capturas y descripción.
- Codemagic compila y sube; revisión de Apple 1–3 días.

## Módulos que Cecil toma directo de main (23/dic/2026)

El diseño de Cecil es una foto fija (`DESIGN_REF`), pero `scripts/build_cecil_canary.py` toma de `main` en cada publicación los archivos de `MODULOS_PRODUCCION`: los seis `whatsapp-*.js` de la bandeja (estado de entrega, adjuntos y notas de voz, plantillas y flujos con archivo, asignar chats, seguimiento automático, IA propia) y `colegas-pendientes.js`. También el permiso `ver_whatsapp_equipo` de `equipo.html`. Cambiarlos en `main` los cambia en Broquer y en Cecil.

## Menú y cambios propios de Cecil (23/dic/2026)

`scripts/cecil_design.py` aplica sobre la foto fija lo que es solo de Cecil: el menú sin categorías (listas `MENU`, `CRM` y `MENU_MOVIL`, un solo lugar para cambiar el orden), las tarjetas de Inicio, Campañas y Video escondidos (sus páginas siguen abriendo por liga directa), Firma electrónica desde Contratos, Ficha técnica desde Inmuebles y Editor de imágenes, y Sitio web editable en el celular. También trae de `main` el aviso de suscripción al eliminar la cuenta, los links de WhatsApp sin doble 52, "Cambios que hizo la IA" en Contactos y los avisos de conexión de los números. Si el diseño cambia y algo ya no embona, la construcción se detiene.

En la app de iOS, `contentInset` es `always`: con `automatic` las pantallas de alto casi igual al del teléfono brincaban sin parar. Solo llega con una versión nueva de la app.
