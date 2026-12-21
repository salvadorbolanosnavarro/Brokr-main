// Utilidades comunes de las Pages Functions. Nunca registran datos personales.
export interface Env { LEADS: KVNamespace; IP_SALT?: string; ENVIRONMENT?: string }

const SEC = { 'X-Robots-Tag': 'noindex, nofollow', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' };
export const json = (data: unknown, status = 200, extra: Record<string, string> = {}) =>
  new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json; charset=utf-8', ...SEC, ...extra } });

export async function sha(s: string): Promise<string> {
  const b = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');
}

// Huella de la IP con sal: permite limitar abusos sin guardar la IP.
export async function clientTag(req: Request, env: Env) {
  const ip = req.headers.get('CF-Connecting-IP') || 'local';
  return (await sha((env.IP_SALT || 'navarro-web') + '|' + ip)).slice(0, 24);
}

/** Ventana fija en KV. Devuelve true si se superó el límite. */
export async function limited(env: Env, bucket: string, tag: string, max: number, windowSec: number) {
  if (!env.LEADS) return false;
  const w = Math.floor(Date.now() / 1000 / windowSec);
  const k = `rl:${bucket}:${tag}:${w}`;
  const n = Number(await env.LEADS.get(k)) || 0;
  if (n >= max) return true;
  await env.LEADS.put(k, String(n + 1), { expirationTtl: Math.max(60, windowSec * 2) });
  return false;
}

export function sameOrigin(req: Request) {
  const o = req.headers.get('Origin'); if (!o) return true; // envío sin JS: el navegador puede omitirlo
  try { return new URL(o).host === new URL(req.url).host; } catch { return false; }
}
