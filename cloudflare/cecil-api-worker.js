/* api.cecilapp.co → API, MCP y OAuth de Cecil.
 *
 * El backend vive en api.broquer.app bajo /cecil (paquete cecil_api/). Este
 * Worker le da a Cecil su propia dirección pública sin mover el servidor:
 *
 *   api.cecilapp.co/v1/...                 → api.broquer.app/cecil/v1/...
 *   api.cecilapp.co/mcp                    → api.broquer.app/cecil/mcp
 *   api.cecilapp.co/oauth/...              → api.broquer.app/cecil/oauth/...
 *   api.cecilapp.co/.well-known/oauth-...  → api.broquer.app/cecil/.well-known/oauth-...
 *   api.cecilapp.co/llaves                 → api.broquer.app/cecil/llaves
 *
 * Pasa método, cuerpo y encabezados tal cual (Authorization incluido) y nunca
 * guarda en caché: todas las respuestas son privadas de cada cuenta.
 * Ruta del Worker: api.cecilapp.co/*  (zona cecilapp.co).
 */
const ORIGIN = 'https://api.broquer.app';
const PREFIX = '/cecil';
const HOST = 'api.cecilapp.co';

export function upstreamUrl(requestUrl) {
  const url = new URL(requestUrl);
  const path = url.pathname === '/' ? '/v1' : url.pathname;
  return ORIGIN + PREFIX + path + url.search;
}

export default {
  async fetch(request) {
    const url = new URL(request.url);
    if (url.hostname !== HOST) return new Response('No encontrado', { status: 404 });
    const headers = new Headers(request.headers);
    headers.delete('Host');
    headers.delete('Cookie');
    const ip = request.headers.get('CF-Connecting-IP');
    if (ip) headers.set('X-Cecil-IP', ip);
    const upstream = await fetch(upstreamUrl(request.url), {
      method: request.method,
      headers,
      body: ['GET', 'HEAD'].includes(request.method) ? undefined : request.body,
      redirect: 'manual',
      cf: { cacheTtl: 0, cacheEverything: false },
    });
    const out = new Headers(upstream.headers);
    // Redirecciones del propio backend (/cecil/...) se quedan en api.cecilapp.co.
    const location = out.get('Location');
    if (location && location.startsWith(ORIGIN + PREFIX + '/')) {
      out.set('Location', 'https://' + HOST + location.slice((ORIGIN + PREFIX).length));
    }
    out.set('Strict-Transport-Security', 'max-age=31536000');
    out.set('X-Robots-Tag', 'noindex, nofollow');
    out.delete('Set-Cookie');
    return new Response(upstream.body, { status: upstream.status, statusText: upstream.statusText, headers: out });
  },
};
