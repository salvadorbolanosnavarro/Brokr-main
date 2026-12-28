# Cecil: API, MCP y app de Zapier

Solo para Cecil. Broquer no cambia: el código vive en `cecil_api/` y `zapier/cecil/`, las rutas quedan fuera del OpenAPI de Broquer y todo arranca **apagado**.

## Qué es

| Pieza | Dónde | Para qué |
|---|---|---|
| API REST | `https://api.cecilapp.co/v1` | Cualquier sistema (scripts, Make, n8n, GPTs). Descripción completa en `/v1/openapi.json`. |
| Servidor MCP | `https://api.cecilapp.co/mcp` | Claude (web, escritorio, Claude Code), Cursor y cualquier cliente MCP. |
| App de Zapier | `zapier/cecil/` | 11 disparadores, 12 acciones, 2 búsquedas (con “buscar o crear”). |
| Llaves | `https://api.cecilapp.co/llaves` | Crear, ver y revocar llaves. Las conexiones por OAuth (Claude y Zapier) también aparecen aquí. |

Las 43 operaciones (inmuebles, contactos/leads, etapas, tareas, notas, equipo, WhatsApp, estadísticas, finanzas, cierres, campañas de Meta y WhatsApp, ISR y ACM) se declaran **una sola vez** en `cecil_api/ops_*.py`. De ahí salen la ruta REST, la herramienta MCP y el disparador o acción de Zapier.

## Permisos: quién ve qué

1. **Quién puede usarla:** las cuentas de `CECIL_UI_USER_IDS` y los miembros activos de las empresas cuyo dueño está en esa lista. También los miembros activos de las empresas de `CECIL_API_ORG_IDS` (hoy Grupo Navarro); esa lista abre solo la API, el MCP y Zapier, no la interfaz de Cecil. Además, `usuarios.activo` debe ser verdadero (`cecil_api/acceso.py`).
2. **Qué ve cada llave:** lo mismo que su dueño en Cecil. La API obtiene una sesión real de esa cuenta (`cecil_api/sesion.py`) y con ella:
   - lee y escribe en la base con RLS: `org_permiso('ver_inventario_completo')`, `ver_contactos_equipo`, registros asignados, quién puede borrar, etc.;
   - para finanzas, estadísticas, campañas, ACM, WhatsApp y la edición de contactos, llama a los mismos endpoints que usa la app.

   Por eso un agente de una empresa nunca ve más que en la app, y un admin ve a su equipo igual que en pantalla. No hay reglas de permisos duplicadas.
3. **Permisos de la llave:** recortan lo anterior, nunca lo amplían. Se escriben `leer:*`, `escribir:*` o por módulo, como `leer:finanzas` o `escribir:tareas`. Una llave de solo lectura ni siquiera ve las herramientas de escritura en el MCP.
4. **Bitácora:** cada uso queda en `cecil_api_bitacora` (cuenta, llave, operación, canal, código, milisegundos). Nunca se guardan datos de clientes.

Las llaves se guardan como huella SHA-256 y la llave completa se muestra una sola vez. Al revocar una llave, deja de funcionar en un máximo de 30 segundos.

## Encender (una vez)

Encendida el 3 de diciembre de 2026: tablas creadas, Worker `cecil-api` en `api.cecilapp.co` y variables puestas en Railway (`brokrebapi`, producción) y app de Zapier subida.


1. **Base de datos:** correr `sql-manual/20261203-cecil-api.sql`. Crea dos tablas nuevas y no toca las existentes.
2. **Railway** (servicio `brokrebapi`):
   - `CECIL_API_ACTIVA=true`
   - `CECIL_API_SECRETO=<cadena larga al azar>`: cifra los códigos OAuth. Si falta, se usa la llave de servicio.
   - `CECIL_API_URL`: opcional; por defecto `https://api.cecilapp.co`.
3. **Cloudflare**, zona `cecilapp.co`: publicar el Worker `cloudflare/cecil-api-worker.js` con el nombre `cecil-api` y asignarle el dominio propio `api.cecilapp.co` (Workers → cecil-api → Settings → Domains & Routes). Cloudflare crea el DNS y el certificado.
4. Probar en `https://api.cecilapp.co/v1`, que debe responder `"activa": true`.

Para apagar todo: `CECIL_API_ACTIVA=false`. La API, el MCP y el OAuth responden 503 y las llaves dejan de servir.

## Conectar

- **Claude (claude.ai o la app):** Configuración → Conectores → Agregar conector personalizado → `https://api.cecilapp.co/mcp`. Se abre la página de Cecil para entrar con correo y contraseña y elegir si puede escribir. Quien entra con Google pega ahí una llave creada en `/llaves`.
- **Claude Code:**
  ```
  claude mcp add --transport http cecil https://api.cecilapp.co/mcp --header "Authorization: Bearer cecil_sk_…"
  ```
- **Zapier:** la app privada “Cecil” ya está registrada (id `252306`, versión 1.0.0). Para subir cambios: en `zapier/cecil/` crea `.zapierapprc` con `{"id": 252306, "key": "App252306"}` y corre `npx zapier-platform-cli push`. Para invitar a alguien: developer.zapier.com → Cecil → Sharing. El cliente fijo `zapier` del OAuth no necesita client secret.
- **API directa:**
  ```
  curl -H "Authorization: Bearer cecil_sk_…" https://api.cecilapp.co/v1/contactos?q=Ana
  ```

## Mantenimiento

- Para agregar una operación, declárala con `@operacion(...)` en `cecil_api/ops_*.py` y corre `python -m cecil_api.zapier_export`. El control de calidad falla si `zapier/cecil/catalogo.json` quedó desactualizado.
- El ISR de la API (`cecil_api/isr.py`) es una réplica de `calcISR` de `isr.html`. `tests/test_cecil_api_isr.py` ejecuta la calculadora original en Node y compara ambas cifra por cifra: si cambias una, cambia la otra.
- Pruebas: `python -m unittest tests.test_cecil_api tests.test_cecil_api_isr` y, para Zapier, `cd zapier/cecil && npm install && npm test`.
