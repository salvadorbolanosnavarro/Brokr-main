// Asistente persistente: la conversación vive en sessionStorage (por pestaña) y el inmueble activo
// se actualiza al navegar sin reiniciar el chat. El servidor valida cada ID y responde con datos frescos.
import { Recent } from './store.ts';

const lang = (document.body.dataset.lang || 'es') as 'es' | 'en';
const es = lang === 'es';
const K = 'nv.asst';
type Msg = { r: 'u' | 'a'; html: string; t: number };
interface St { msgs: Msg[]; open: boolean; ctx: { id: string; name: string } | null; sid: string }
const load = (): St => { try { const s = JSON.parse(sessionStorage.getItem(K) || ''); if (s && Array.isArray(s.msgs)) return s; } catch { /* */ } return { msgs: [], open: false, ctx: null, sid: crypto.randomUUID?.() || String(Math.random()) }; };
let st = load();
const save = () => { try { sessionStorage.setItem(K, JSON.stringify({ ...st, msgs: st.msgs.slice(-40) })); } catch { /* */ } };

const box = document.getElementById('assistant')!;
const launch = document.querySelector<HTMLButtonElement>('[data-asst-open]')!;
const log = box.querySelector<HTMLElement>('[data-asst-log]')!;
const form = box.querySelector<HTMLFormElement>('[data-asst-form]')!;
const input = box.querySelector<HTMLTextAreaElement>('#asst-in')!;
const ctxEl = box.querySelector<HTMLElement>('[data-asst-ctx]')!;
const ctxName = box.querySelector<HTMLElement>('[data-asst-ctx-name]')!;
const pick = box.querySelector<HTMLElement>('[data-asst-pick]')!;
const sugg = box.querySelector<HTMLElement>('[data-asst-sugg]')!;

// Al abrir una ficha, el contexto pasa a esa ficha (sin borrar la conversación)
const pageListing = document.body.dataset.listing;
if (pageListing && st.ctx?.id !== pageListing) {
  const prev = st.ctx;
  st.ctx = { id: pageListing, name: document.body.dataset.listingName || '' };
  if (prev && st.msgs.length) st.msgs.push({ r: 'a', t: Date.now(), html: esc(es ? `Ahora consultando: ${st.ctx.name}.` : `Now asking about: ${st.ctx.name}.`) });
  save();
}
let ctxVersion = 0; // descarta respuestas tardías de otra ficha

function esc(s: string) { return s.replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]!)); }
function paint() {
  log.innerHTML = st.msgs.length ? st.msgs.map(m => `<div class="msg-${m.r}">${m.html}</div>`).join('') :
    `<div class="msg-a">${esc(es ? 'Hola. Puedo buscar inmuebles por ti, responder con los datos publicados de una ficha o pasarte con un asesor. ¿Qué buscas?' : 'Hi. I can search listings for you, answer from a listing\'s published data, or connect you with an advisor. What are you looking for?')}</div>`;
  log.scrollTop = log.scrollHeight;
  ctxEl.hidden = !st.ctx;
  if (st.ctx) ctxName.textContent = st.ctx.name;
  const s = st.ctx
    ? (es ? ['¿Se puede comprar con crédito?', '¿Cuánto mide?', 'Quiero visitarla', 'Ver similares'] : ['Can I buy it with a mortgage?', 'How big is it?', 'I want to visit', 'Show similar'])
    : (es ? ['Casa en Altozano hasta 6 millones con jardín', 'Departamento en renta en Chapultepec', '¿Cuánto vale mi casa?'] : ['House in Altozano up to 6 million with garden', 'Apartment for rent in Chapultepec', 'What is my home worth?']);
  sugg.innerHTML = st.msgs.length > 2 ? '' : s.map(x => `<button type="button" class="chip">${esc(x)}</button>`).join('');
}
function setOpen(o: boolean) {
  st.open = o; save();
  box.hidden = !o; launch.hidden = o; launch.setAttribute('aria-expanded', String(o));
  if (o) { paint(); setTimeout(() => input.focus({ preventScroll: true }), 30); }
}
launch.addEventListener('click', () => setOpen(true));
box.querySelector('[data-asst-min]')!.addEventListener('click', () => { setOpen(false); launch.focus(); });
box.addEventListener('keydown', e => { if (e.key === 'Escape') { setOpen(false); launch.focus(); } });
box.querySelector('[data-asst-reset]')!.addEventListener('click', () => { st = { msgs: [], open: true, ctx: pageListing ? st.ctx : null, sid: crypto.randomUUID?.() || String(Math.random()) }; save(); paint(); });
sugg.addEventListener('click', e => { const b = (e.target as HTMLElement).closest('button'); if (b) { input.value = b.textContent || ''; form.requestSubmit(); } });

// Cambiar el inmueble consultado: recientes de esta sesión o ninguno
box.querySelector('[data-asst-ctx-change]')!.addEventListener('click', async () => {
  if (!pick.hidden) { pick.hidden = true; return; }
  const ids = Recent.all().slice(0, 8);
  pick.innerHTML = `<button type="button" data-none>${esc(es ? 'Ningún inmueble (búsqueda general)' : 'No listing (general search)')}</button>`;
  try {
    const r = await fetch('/data/listings.json', { cache: 'force-cache' }); const all = await r.json();
    for (const id of ids) { const l = all.find((x: any) => x.id === id); if (l) pick.insertAdjacentHTML('beforeend', `<button type="button" data-id="${esc(l.id)}" data-name="${esc(l.title)}">${esc(l.title)}</button>`); }
  } catch { /* */ }
  pick.hidden = false;
});
pick.addEventListener('click', e => {
  const b = (e.target as HTMLElement).closest<HTMLButtonElement>('button'); if (!b) return;
  st.ctx = b.dataset.none !== undefined ? null : { id: b.dataset.id!, name: b.dataset.name! };
  ctxVersion++; pick.hidden = true; save(); paint();
});

input.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
input.addEventListener('input', () => { input.style.height = 'auto'; input.style.height = Math.min(120, input.scrollHeight) + 'px'; });

let busy = false;
form.addEventListener('submit', async (e) => {
  e.preventDefault();
  const q = input.value.trim(); if (!q || busy) return;
  busy = true; input.value = ''; input.style.height = '';
  st.msgs.push({ r: 'u', html: esc(q), t: Date.now() }); save(); paint();
  const typing = document.createElement('div'); typing.className = 'msg-a typing'; typing.textContent = es ? 'Consultando…' : 'Checking…'; log.append(typing); log.scrollTop = log.scrollHeight;
  const myVersion = ctxVersion; const myCtx = st.ctx?.id || null;
  try {
    const r = await fetch('/api/assistant', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ q, lang, listing: myCtx, sid: st.sid, route: document.body.dataset.route, history: st.msgs.slice(-8).map(m => ({ r: m.r, text: m.html.replace(/<[^>]+>/g, ' ').slice(0, 400) })) }) });
    const j = await r.json();
    if (myVersion !== ctxVersion || (st.ctx?.id || null) !== myCtx) return; // respuesta tardía de otro contexto: se descarta
    if (!r.ok) throw new Error(j.error || 'err');
    st.msgs.push({ r: 'a', html: renderAnswer(j), t: Date.now() });
  } catch {
    st.msgs.push({ r: 'a', t: Date.now(), html: `${esc(es ? 'No pude responder en este momento. Puedes usar la búsqueda tradicional o escribirnos por WhatsApp.' : 'I could not answer right now. You can use the regular search or message us on WhatsApp.')}<div class="actions"><a class="chip" href="${es ? '' : '/en'}/propiedades">${es ? 'Buscar' : 'Search'}</a><a class="chip" href="https://wa.me/524434101638" target="_blank" rel="noopener">WhatsApp</a></div>` });
  } finally { typing.remove(); busy = false; save(); paint(); }
});

function renderAnswer(j: any): string {
  let h = esc(j.text || '');
  if (j.results?.length) h += `<div class="res">${j.results.map((l: any) => `<a href="${esc(l.url)}"><img src="/media/${esc(l.id)}-480.webp" alt="" loading="lazy"><span><b>${esc(l.price || '')}</b>${esc(l.title)}</span></a>`).join('')}</div>`;
  if (j.actions?.length) h += `<div class="actions">${j.actions.map((a: any) => `<a class="chip" href="${esc(a.href)}"${a.href.startsWith('http') ? ' target="_blank" rel="noopener"' : ''}>${esc(a.label)}</a>`).join('')}</div>`;
  return h;
}

// Teclado del iPhone: ajusta altura al viewport visible
if (window.visualViewport) {
  const vv = window.visualViewport;
  const f = () => document.documentElement.style.setProperty('--vvh', vv.height + 'px');
  vv.addEventListener('resize', f); f();
}
if (st.open) setOpen(true); else box.hidden = true;
