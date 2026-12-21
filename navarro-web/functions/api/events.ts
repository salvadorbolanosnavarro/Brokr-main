// Métricas anónimas: un clic en WhatsApp cuenta como clic, nunca como contacto identificado.
import { json, clientTag, limited, sameOrigin, type Env } from '../_lib/http.ts';
const OK = new Set(['whatsapp_click', 'share', 'print', 'fav_add', 'compare_add']);

export const onRequestPost: PagesFunction<Env> = async ({ request, env }) => {
  if (!sameOrigin(request)) return new Response(null, { status: 204 });
  let d: any = {}; try { d = JSON.parse(await request.text()); } catch { return new Response(null, { status: 204 }); }
  const type = String(d.type || ''); if (!OK.has(type) || !env.LEADS) return new Response(null, { status: 204 });
  if (await limited(env, 'ev', await clientTag(request, env), 60, 600)) return new Response(null, { status: 204 });
  const day = new Date().toISOString().slice(0, 10);
  const listing = /^nv[0-9a-f]{10}$/.test(String(d.listing || '')) ? String(d.listing) : '-';
  const k = `ev:${day}:${type}:${listing}`;
  const n = Number(await env.LEADS.get(k)) || 0;
  await env.LEADS.put(k, String(n + 1), { expirationTtl: 400 * 86400 });
  return new Response(null, { status: 204 });
};
export const onRequest: PagesFunction<Env> = () => json({ error: 'Método no permitido' }, 405, { Allow: 'POST' });
