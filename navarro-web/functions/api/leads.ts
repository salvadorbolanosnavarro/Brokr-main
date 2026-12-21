// Recepción de solicitudes (consulta, visita, vender, rentar, opinión de valor, contacto, registro).
// Queda en cola con estado "pendiente-cecil": la entrega a Cecil se conecta cuando haya contrato de API.
import { json, clientTag, limited, sameOrigin, sha, type Env } from '../_lib/http.ts';

const KINDS = ['consulta', 'visita', 'vender', 'rentar', 'opinion', 'contacto', 'registrar'] as const;
const MIN_MS = 2500; // un humano tarda más que esto en llenar el formulario
const str = (v: unknown, max: number) => (typeof v === 'string' ? v.replace(/[\u0000-\u001f\u007f]/g, ' ').trim().slice(0, max) : '');
const int = (v: unknown, max: number) => { const n = Number(v); return v !== '' && v != null && Number.isFinite(n) && n >= 0 && n <= max ? Math.round(n) : null; };

function folio() {
  const a = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'; const r = crypto.getRandomValues(new Uint8Array(6));
  return 'NV-' + [...r].map(x => a[x % a.length]).join('');
}

export const onRequestPost: PagesFunction<Env> = async ({ request, env }) => {
  if (!sameOrigin(request)) return json({ error: 'Origen no permitido' }, 403);
  const ct = request.headers.get('Content-Type') || '';
  const isForm = !ct.includes('application/json');
  let d: Record<string, unknown>;
  try { d = isForm ? Object.fromEntries((await request.formData()).entries()) : await request.json(); }
  catch { return json({ error: 'Solicitud inválida' }, 400); }
  if (typeof d !== 'object' || !d) return json({ error: 'Solicitud inválida' }, 400);

  const lang = d.lang === 'en' ? 'en' : 'es'; const es = lang === 'es';
  const nextRaw = str(d.next, 200);
  const next = /^\/(en\/)?solicitud-recibida\?tipo=[a-z]+$/.test(nextRaw) ? nextRaw : (es ? '/solicitud-recibida?tipo=contacto' : '/en/solicitud-recibida?tipo=contacto');
  const done = (ref: string) => isForm ? new Response(null, { status: 303, headers: { Location: next + '&ref=' + ref } }) : json({ ok: true, ref, status: 'pendiente-cecil' });

  // Antispam: campo trampa y tiempo mínimo. Se responde como éxito para no dar pistas, sin guardar nada.
  const t0 = Number(d.t0);
  if (str(d.website, 200) || (Number.isFinite(t0) && t0 > 0 && Date.now() - t0 < MIN_MS)) return done('NV-' + 'RECIBIDO');

  const tag = await clientTag(request, env);
  if (await limited(env, 'leads', tag, 6, 600)) return json({ error: es ? 'Demasiadas solicitudes. Intenta más tarde.' : 'Too many requests. Try later.' }, 429);

  const kind = (KINDS as readonly string[]).includes(String(d.kind)) ? String(d.kind) : 'contacto';
  const name = str(d.name, 80); const phone = str(d.phone, 30).replace(/[^\d+]/g, ''); const email = str(d.email, 120);
  const errs: string[] = [];
  if (name.length < 2) errs.push(es ? 'nombre' : 'name');
  const digits = phone.replace(/\D/g, '');
  if (digits.length < 10 || digits.length > 13) errs.push(es ? 'teléfono' : 'phone');
  if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) errs.push(es ? 'correo' : 'email');
  if (d.consent !== '1' && d.consent !== true && d.consent !== 'on') errs.push(es ? 'consentimiento' : 'consent');
  if (errs.length) return json({ error: (es ? 'Revisa: ' : 'Please check: ') + errs.join(', ') }, 422);

  const idem = str(request.headers.get('Idempotency-Key') || d.idem, 80);
  const idemKey = idem ? 'idem:' + (await sha(idem)).slice(0, 32) : '';
  if (idemKey && env.LEADS) { const prev = await env.LEADS.get(idemKey); if (prev) return done(prev); }

  if (!env.LEADS) return json({ error: es ? 'El registro de solicitudes no está disponible.' : 'Requests are unavailable.' }, 503);

  const listing = /^nv[0-9a-f]{10}$/.test(String(d.listing || '')) ? String(d.listing) : null;
  const ref = folio();
  let utm: Record<string, string> = {};
  try { const u = JSON.parse(str(d.utm, 600) || '{}'); for (const k of ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term']) if (typeof u[k] === 'string') utm[k] = u[k].slice(0, 80); } catch { utm = {}; }
  const record = {
    ref, kind, lang, listing, status: 'pendiente-cecil', createdAt: new Date().toISOString(),
    contact: { name, phone: digits, email: email || null, prefersWhatsApp: d.contact_wa === '1' || d.contact_wa === 'on' },
    message: str(d.message, 1500) || null,
    visit: kind === 'visita' ? { date: /^\d{4}-\d{2}-\d{2}$/.test(String(d.pref_date)) ? String(d.pref_date) : null, time: ['manana', 'tarde', 'noche'].includes(String(d.pref_time)) ? String(d.pref_time) : null, confirmed: false } : null,
    property: ['vender', 'rentar', 'opinion', 'registrar'].includes(kind) ? { type: str(d.ptype, 40) || null, colonia: str(d.colonia, 80) || null, built: int(d.built, 100000), lot: int(d.lot, 1000000), beds: int(d.beds, 30), baths: int(d.baths, 30), age: int(d.age, 200), goal: str(d.goal, 20) || null } : null,
    consent: { accepted: true, at: new Date().toISOString(), notice: '/aviso-de-privacidad' },
    utm, source: 'navarro-web', env: env.ENVIRONMENT || 'production',
  };
  // Retención en esta cola: 180 días. Al conectar Cecil, el registro pasa allá y se borra de aquí.
  await env.LEADS.put('lead:' + ref, JSON.stringify(record), { expirationTtl: 180 * 86400, metadata: { kind, status: 'pendiente-cecil', at: record.createdAt } });
  if (idemKey) await env.LEADS.put(idemKey, ref, { expirationTtl: 86400 });
  console.log(JSON.stringify({ evt: 'lead', kind, ref, listing: !!listing })); // sin datos personales
  return done(ref);
};

export const onRequest: PagesFunction<Env> = () => json({ error: 'Método no permitido' }, 405, { Allow: 'POST' });
