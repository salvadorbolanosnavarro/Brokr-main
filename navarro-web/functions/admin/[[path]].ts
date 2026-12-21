// El panel no se publica todavía: se habilitará detrás de Cloudflare Access (SSO + MFA) con roles.
// Hasta entonces, /admin responde 403 a todos, sin excepción.
export const onRequest: PagesFunction = () => new Response('Panel no disponible. Requiere acceso con MFA.', {
  status: 403, headers: { 'Content-Type': 'text/plain; charset=utf-8', 'X-Robots-Tag': 'noindex, nofollow', 'Cache-Control': 'no-store' } });
