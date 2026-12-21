import { search, parseFilters, filtersToParams, parseNatural, type Filters, type PublicListing } from '../lib/search.ts';
import { cardHtml, displayTitle } from '../lib/card.ts';
import { ZONES, TYPES, AMENITIES } from '../lib/taxonomy.ts';
import { money } from '../lib/format.ts';

const app = document.querySelector<HTMLElement>('[data-search-app]');
if (app) init(app);

async function init(app: HTMLElement) {
  const lang = (document.body.dataset.lang || 'es') as 'es' | 'en';
  const es = lang === 'es';
  const preset: Filters = JSON.parse(app.dataset.preset || '{}');
  const $ = <T extends Element>(s: string) => app.querySelector<T>(s)!;
  const results = $<HTMLElement>('[data-results]');
  const totalEl = $<HTMLElement>('[data-total]');
  const empty = $<HTMLElement>('[data-empty]');
  const pager = $<HTMLElement>('[data-pager]');
  const form = $<HTMLFormElement>('[data-filters]');
  const understood = $<HTMLElement>('[data-understood]');
  const clearBtn = $<HTMLAnchorElement>('[data-clear]');
  let pending: string[] = [];

  let all: PublicListing[] = [];
  try {
    const r = await fetch('/data/listings.json', { cache: 'force-cache' });
    if (!r.ok) throw new Error(String(r.status));
    all = await r.json();
  } catch {
    results.insertAdjacentHTML('beforebegin', `<p class="notice" role="alert">${es ? 'No pudimos actualizar los resultados. Mostramos la última versión cargada.' : 'We could not refresh results. Showing the last loaded version.'}</p>`);
    return;
  }

  // Estado = preset de la ruta + parámetros de la URL
  let state: Filters = { ...preset, ...parseFilters(new URLSearchParams(location.search)) };
  if (state.q) {
    const nl = parseNatural(state.q, lang);
    pending = nl.pending;
    state = { ...state, ...nl.filters, q: nl.filters.q };
    if (!nl.filters.q) delete state.q;
    ($<HTMLInputElement>('#nl-q')).value = new URLSearchParams(location.search).get('q') || '';
  }

  // ───── Mapa (Leaflet, carga diferida) ─────
  let L: any = null, map: any = null, layer: any = null;
  const markers = new Map<string, any>();
  const mapEl = document.getElementById('smap')!;
  let mapP: Promise<void> | null = null;
  function ensureMap() { return mapP ||= initMap(); }
  async function initMap() {
    const mod = await import('leaflet'); await import('leaflet/dist/leaflet.css');
    L = (mod as any).default || mod;
    map = L.map(mapEl, { scrollWheelZoom: false, zoomControl: true, attributionControl: true }).setView([19.69, -101.18], 12);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 17, className: 'nv-tiles', attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }).addTo(map);
    map.on('moveend', () => { if (bboxToggle.checked && !syncing) { const b = map.getBounds(); state.bbox = [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; state.pag = 1; run(false); } });
    layer = L.layerGroup().addTo(map);
    map.on('dragstart', () => { userMoved = true; });
    // El contenedor cambia de tamaño (alternar mapa/lista, rotar el iPhone): se recalcula y, si el usuario no lo movió, se reencuadra.
    let raf = 0;
    new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => { map.invalidateSize(); if (!userMoved && mapEl.offsetHeight > 0) paintMap(current, true); }); }).observe(mapEl);
  }
  let userMoved = false;
  let syncing = false;
  function paintMap(items: PublicListing[], fit: boolean) {
    if (!map) return;
    layer.clearLayers(); markers.clear();
    const groups = new Map<string, PublicListing[]>();
    for (const l of items) if (l.cell) { const k = l.cell.join(','); (groups.get(k) || groups.set(k, []).get(k)!).push(l); }
    const pts: any[] = [];
    for (const [k, ls] of groups) {
      const [la, lo] = k.split(',').map(Number);
      const label = ls.length > 1 ? `${ls.length}` : (ls[0].price ? shortPrice(ls[0].price!) : '•');
      const icon = L.divIcon({ className: 'mk-wrap', html: `<span class="mk">${label}</span>`, iconSize: [0, 0] });
      const m = L.marker([la, lo], { icon, keyboard: true, title: `${ls.length} ${es ? 'inmuebles' : 'listings'}` }).addTo(layer);
      const pre = location.pathname.startsWith('/en') ? '/en' : '';
      m.bindPopup(`<div class="pop"><strong>${ls.length} ${es ? (ls.length === 1 ? 'inmueble' : 'inmuebles') : 'listings'}</strong> · ${es ? 'zona aproximada' : 'approximate area'}<ul>${ls.slice(0, 12).map(l => `<li><a href="${pre}/property/${l.slug}">${esc(displayTitle(l.title))}</a><br>${l.price ? money(l.price, l.currency, lang) : ''}</li>`).join('')}</ul>${ls.length > 12 ? `<p>+${ls.length - 12}</p>` : ''}</div>`);
      for (const l of ls) markers.set(l.id, m);
      pts.push([la, lo]);
    }
    // Encuadre: se ignoran puntos aislados fuera de la zona metropolitana (p. ej. fichas en otras ciudades).
    let fitPts = pts;
    if (pts.length > 3) { const med = (a: number[]) => a.slice().sort((x, y) => x - y)[Math.floor(a.length / 2)]; const cla = med(pts.map(p => p[0])), clo = med(pts.map(p => p[1])); const near = pts.filter(p => Math.abs(p[0] - cla) < 0.12 && Math.abs(p[1] - clo) < 0.14); if (near.length >= pts.length * 0.6) fitPts = near; }
    if (fit && fitPts.length && !state.bbox) { syncing = true; map.fitBounds(fitPts, { padding: [40, 40], maxZoom: 14 }); setTimeout(() => syncing = false, 400); }
  }
  const shortPrice = (n: number) => n >= 1e6 ? `$${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M` : `$${Math.round(n / 1000)}k`;
  const esc = (s: string) => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));

  const mq = window.matchMedia('(max-width: 900px)');
  const bboxToggle = $<HTMLInputElement>('[data-bbox-toggle]');
  bboxToggle.checked = !!state.bbox;
  bboxToggle.addEventListener('change', () => { if (!bboxToggle.checked) { delete state.bbox; run(true); } else if (map) { const b = map.getBounds(); state.bbox = [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; run(false); } });
  const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { ensureMap().then(() => { map.invalidateSize(); paintMap(current, true); }); io.disconnect(); } });
  io.observe(mapEl);

  // Alternar mapa/lista en móvil conservando posición de la lista
  const vt = $<HTMLButtonElement>('[data-view-toggle]');
  let listScroll = 0;
  const setView = (showMap: boolean) => {
    if (showMap) listScroll = window.scrollY;
    app.classList.toggle('show-map', showMap);
    vt.setAttribute('aria-pressed', String(showMap));
    vt.querySelector('[data-vt-map]')!.toggleAttribute('hidden', showMap);
    vt.querySelector('[data-vt-list]')!.toggleAttribute('hidden', !showMap);
    if (showMap) ensureMap().then(() => { map.invalidateSize(); paintMap(current, true); });
    else requestAnimationFrame(() => window.scrollTo(0, listScroll));
  };
  vt.addEventListener('click', () => setView(!app.classList.contains('show-map')));
  if (app.dataset.mapfirst && mq.matches) setView(true);

  // ───── Formulario de filtros ↔ estado ─────
  function toForm() {
    const set = (n: string, v: any) => { const el = form.elements.namedItem(n) as HTMLInputElement | null; if (el && 'value' in el) el.value = v ?? ''; };
    set('tipo', state.tipo?.[0]); set('zona', state.zona?.[0]); set('min', state.min); set('max', state.max); set('rec', state.rec);
    set('banos', state.banos); set('autos', state.autos); set('m2min', state.m2min); set('m2max', state.m2max);
    form.querySelectorAll<HTMLInputElement>('input[name=amen]').forEach(c => c.checked = !!state.amen?.includes(c.value));
    form.querySelectorAll<HTMLButtonElement>('[data-set-op]').forEach(b => b.setAttribute('aria-pressed', String((b.dataset.setOp || undefined) === state.op)));
    ($<HTMLSelectElement>('[data-sort]')).value = state.orden || 'recientes';
    const nMore = [state.banos, state.autos, state.m2min, state.m2max].filter(v => v != null).length + (state.amen?.length || 0);
    $<HTMLElement>('[data-more-n]').textContent = nMore ? String(nMore) : '';
  }
  function fromForm() {
    const fd = new FormData(form);
    const num = (k: string) => { const v = fd.get(k); return v === '' || v == null ? undefined : Number(v); };
    const list = (k: string) => { const v = fd.get(k) as string; return v ? [v] : undefined; };
    // tipo "casa*" desde búsqueda natural (casas + condominio) se conserva si el usuario no tocó el selector
    const tipo = list('tipo') ?? (state.tipo && state.tipo.length > 1 ? state.tipo : undefined);
    state = { ...state, tipo, zona: list('zona'), min: num('min'), max: num('max'), rec: num('rec'),
      banos: num('banos'), autos: num('autos'), m2min: num('m2min'), m2max: num('m2max'), amen: (fd.getAll('amen') as string[]).filter(Boolean), pag: 1 };
    if (!state.amen?.length) delete state.amen;
  }
  form.addEventListener('change', (e) => { if ((e.target as HTMLElement).closest('[data-set-op]')) return; fromForm(); run(true); });
  form.addEventListener('submit', e => e.preventDefault());
  form.querySelectorAll<HTMLButtonElement>('[data-set-op]').forEach(b => b.addEventListener('click', () => { state.op = (b.dataset.setOp || undefined) as any; state.pag = 1; run(true); }));
  $<HTMLSelectElement>('[data-sort]').addEventListener('change', (e) => { state.orden = (e.target as HTMLSelectElement).value as any; state.pag = 1; run(false); });
  const moreBtn = $<HTMLButtonElement>('[data-more]'); const more = $<HTMLElement>('#more-filters');
  moreBtn.addEventListener('click', () => { const o = more.hidden; more.hidden = !o; moreBtn.setAttribute('aria-expanded', String(o)); });
  clearBtn.addEventListener('click', (e) => { e.preventDefault(); state = { ...preset }; pending = []; ($<HTMLInputElement>('#nl-q')).value = ''; run(true); });

  // Búsqueda natural: frase → filtros visibles y editables
  $<HTMLFormElement>('[data-nl]').addEventListener('submit', (e) => {
    e.preventDefault();
    const q = ($<HTMLInputElement>('#nl-q')).value.trim();
    if (!q) return;
    const nl = parseNatural(q, lang);
    pending = nl.pending;
    state = { ...preset, ...nl.filters, pag: 1 };
    run(true);
  });

  pager.addEventListener('click', (e) => {
    const a = (e.target as HTMLElement).closest('a'); if (!a) return;
    e.preventDefault(); state.pag = Number(new URL(a.href).searchParams.get('pag')); run(false);
    app.querySelector('.s-bar')!.scrollIntoView({ behavior: 'smooth' });
  });

  // Resaltar marcador al pasar por la tarjeta
  results.addEventListener('mouseover', (e) => {
    const c = (e.target as HTMLElement).closest<HTMLElement>('.card'); if (!c || !map) return;
    document.querySelectorAll('.mk.on').forEach(m => m.classList.remove('on'));
    const m = markers.get(c.dataset.id!); m?.getElement()?.querySelector('.mk')?.classList.add('on');
  });

  function chips() {
    const parts: { label: string; drop: () => void }[] = [];
    const typeName = (s: string) => { const t = TYPES.find(x => x.slug === s); return t ? (es ? t.esPl : t.enPl) : s; };
    if (state.op && !preset.op) parts.push({ label: state.op === 'renta' ? (es ? 'Renta' : 'Rent') : (es ? 'Compra' : 'Buy'), drop: () => delete state.op });
    if (state.tipo?.length) parts.push({ label: state.tipo.length > 1 ? (es ? 'Casas' : 'Houses') : typeName(state.tipo[0]), drop: () => delete state.tipo });
    state.zona?.forEach(z => parts.push({ label: ZONES.find(x => x.slug === z)?.name || z, drop: () => { state.zona = state.zona!.filter(x => x !== z); } }));
    if (state.min != null) parts.push({ label: `${es ? 'Desde' : 'From'} ${money(state.min, 'MXN', lang)}`, drop: () => delete state.min });
    if (state.max != null) parts.push({ label: `${es ? 'Hasta' : 'Up to'} ${money(state.max, 'MXN', lang)}`, drop: () => delete state.max });
    if (state.rec != null) parts.push({ label: `${state.rec}+ ${es ? 'recámaras' : 'beds'}`, drop: () => delete state.rec });
    if (state.banos != null) parts.push({ label: `${state.banos}+ ${es ? 'baños' : 'baths'}`, drop: () => delete state.banos });
    state.amen?.forEach(a => parts.push({ label: AMENITIES[a]?.[lang] || a, drop: () => { state.amen = state.amen!.filter(x => x !== a); } }));
    if (state.q) parts.push({ label: `“${state.q}”`, drop: () => delete state.q });
    if (state.bbox) parts.push({ label: es ? 'Área del mapa' : 'Map area', drop: () => { delete state.bbox; bboxToggle.checked = false; } });
    return parts;
  }

  let current: PublicListing[] = [];
  function run(fit: boolean, push = true) {
    const res = search(all, state, 24);
    current = res.all;
    results.innerHTML = res.items.map(l => cardHtml(l, lang)).join('');
    window.dispatchEvent(new Event('navarro:favs'));
    totalEl.textContent = String(res.total);
    empty.hidden = res.total > 0;
    pager.innerHTML = res.pages > 1 ? Array.from({ length: res.pages }, (_, i) => `<a href="?pag=${i + 1}"${i + 1 === res.page ? ' aria-current="page"' : ''}>${i + 1}</a>`).join('') : '';
    const cs = chips();
    clearBtn.hidden = !cs.length;
    understood.hidden = !cs.length && !pending.length;
    understood.innerHTML = cs.length ? `<span class="lbl">${es ? 'Buscando:' : 'Searching:'}</span>` : '';
    cs.forEach((c, i) => {
      const s = document.createElement('span'); s.className = 'chip';
      s.innerHTML = `${esc(c.label)} <button type="button" aria-label="${es ? 'Quitar' : 'Remove'} ${esc(c.label)}"><svg class="icon" style="width:16px;height:16px" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button>`;
      s.querySelector('button')!.addEventListener('click', () => { cs[i].drop(); state.pag = 1; run(true); });
      understood.append(s);
    });
    for (const p of pending) { const n = document.createElement('p'); n.className = 'pend'; n.textContent = p; understood.append(n); }
    // Sin resultados: proponer ampliar criterios (con conteo real), nunca ampliar sin permiso
    const sug = $<HTMLElement>('[data-suggest]'); sug.innerHTML = '';
    if (!res.total) cs.forEach(c => {
      const backup = structuredClone(state); c.drop(); const n = search(all, state).total; state = backup;
      if (n > 0) { const b = document.createElement('button'); b.type = 'button'; b.className = 'chip'; b.textContent = `${es ? 'Sin' : 'Without'} “${c.label}” (${n})`; b.addEventListener('click', () => { c.drop(); run(true); }); sug.append(b); }
    });
    toForm();
    const sp = filtersToParams(diff(state, preset));
    const url = location.pathname + (sp.toString() ? '?' + sp : '');
    if (push) history.replaceState(null, '', url);
    paintMap(current, fit);
  }
  function diff(s: Filters, p: Filters): Filters { const o: any = { ...s }; for (const k of Object.keys(p)) if (JSON.stringify((s as any)[k]) === JSON.stringify((p as any)[k])) delete o[k]; return o; }

  run(true);
}
