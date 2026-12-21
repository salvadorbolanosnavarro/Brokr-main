// Filtros y búsqueda compartidos por navegador, servidor y asistente.
// Se ejecutan sobre el índice público (sin datos privados).
import { norm, ZONES, TYPES, AMENITIES, type Lang } from './taxonomy.ts';

export interface PublicListing {
  id: string; key: string; slug: string; title: string; type: string; op: 'venta' | 'renta'; preventa: boolean;
  price: number | null; currency: string; perM2: boolean;
  beds: number | null; baths: number | null; halfBaths: number | null; parking: number | null; built: number | null; lot: number | null;
  colonia: string; city: string; state: string; zone: string | null; cell: [number, number] | null;
  amenities: string[]; image: string; images?: string[]; dev?: string | null;
}

export interface Filters {
  op?: 'venta' | 'renta'; tipo?: string[]; zona?: string[]; q?: string;
  min?: number; max?: number; rec?: number; banos?: number; autos?: number; m2min?: number; m2max?: number;
  amen?: string[]; orden?: 'recientes' | 'precio-asc' | 'precio-desc' | 'm2-desc'; pag?: number;
  bbox?: [number, number, number, number]; // sur, oeste, norte, este (área de mapa)
}

const LIST_KEYS = ['tipo', 'zona', 'amen'] as const;
const NUM_KEYS = ['min', 'max', 'rec', 'banos', 'autos', 'm2min', 'm2max', 'pag'] as const;

export function parseFilters(sp: URLSearchParams): Filters {
  const f: Filters = {};
  const op = sp.get('op'); if (op === 'venta' || op === 'renta') f.op = op;
  for (const k of LIST_KEYS) { const v = sp.get(k); if (v) (f as any)[k] = v.split(',').filter(Boolean).slice(0, 12); }
  for (const k of NUM_KEYS) { const v = Number(sp.get(k)); if (sp.get(k) && Number.isFinite(v) && v >= 0) (f as any)[k] = v; }
  const q = sp.get('q'); if (q) f.q = q.slice(0, 120);
  const o = sp.get('orden'); if (o === 'precio-asc' || o === 'precio-desc' || o === 'm2-desc' || o === 'recientes') f.orden = o;
  const b = sp.get('bbox'); if (b) { const p = b.split(',').map(Number); if (p.length === 4 && p.every(Number.isFinite)) f.bbox = p as any; }
  return f;
}

export function filtersToParams(f: Filters): URLSearchParams {
  const sp = new URLSearchParams();
  if (f.op) sp.set('op', f.op);
  if (f.q) sp.set('q', f.q);
  for (const k of LIST_KEYS) { const v = (f as any)[k]; if (v?.length) sp.set(k, v.join(',')); }
  for (const k of NUM_KEYS) { const v = (f as any)[k]; if (v != null && !(k === 'pag' && v <= 1)) sp.set(k, String(v)); }
  if (f.orden && f.orden !== 'recientes') sp.set('orden', f.orden);
  if (f.bbox) sp.set('bbox', f.bbox.map(n => n.toFixed(4)).join(','));
  return sp;
}

export function matches(l: PublicListing, f: Filters): boolean {
  if (f.op && l.op !== f.op) return false;
  if (f.tipo?.length && !f.tipo.includes(l.type)) return false;
  if (f.zona?.length && !(l.zone && f.zona.includes(l.zone))) return false;
  const p = l.perM2 ? null : l.price;
  if (f.min != null && (p == null || p < f.min)) return false;
  if (f.max != null && (p == null || p > f.max)) return false;
  if (f.rec != null && (l.beds ?? 0) < f.rec) return false;
  if (f.banos != null && (l.baths ?? 0) < f.banos) return false;
  if (f.autos != null && (l.parking ?? 0) < f.autos) return false;
  const m2 = l.built ?? l.lot;
  if (f.m2min != null && (m2 == null || m2 < f.m2min)) return false;
  if (f.m2max != null && (m2 == null || m2 > f.m2max)) return false;
  if (f.amen?.length && !f.amen.every(a => l.amenities.includes(a))) return false;
  if (f.bbox) {
    if (!l.cell) return false;
    const [s, w, n, e] = f.bbox; const [la, lo] = l.cell;
    if (la < s || la > n || lo < w || lo > e) return false;
  }
  if (f.q) {
    const hay = norm(`${l.title} ${l.colonia} ${l.city} ${l.key}`);
    const words = norm(f.q).split(/\s+/).filter(w => w.length > 1);
    if (!words.every(w => hay.includes(w))) return false;
  }
  return true;
}

export function search(all: PublicListing[], f: Filters, perPage = 24) {
  let r = all.filter(l => matches(l, f));
  const o = f.orden || 'recientes';
  if (o === 'precio-asc') r = r.slice().sort((a, b) => (a.price ?? Infinity) - (b.price ?? Infinity));
  if (o === 'precio-desc') r = r.slice().sort((a, b) => (b.price ?? -1) - (a.price ?? -1));
  if (o === 'm2-desc') r = r.slice().sort((a, b) => ((b.built ?? b.lot) ?? 0) - ((a.built ?? a.lot) ?? 0));
  const total = r.length; const pages = Math.max(1, Math.ceil(total / perPage));
  const page = Math.min(Math.max(1, f.pag || 1), pages);
  return { total, pages, page, items: r.slice((page - 1) * perPage, page * perPage), all: r };
}

// ───────── Búsqueda natural (determinista) ─────────
// Convierte una frase en filtros estructurados + notas de lo que no se puede filtrar.
export interface NLResult { filters: Filters; understood: string[]; pending: string[] }

const NUMWORDS: Record<string, number> = { un: 1, una: 1, uno: 1, dos: 2, tres: 3, cuatro: 4, cinco: 5, seis: 6, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6 };
const toNum = (s: string) => NUMWORDS[s] ?? Number(s);

export function parseNatural(text: string, lang: Lang = 'es'): NLResult {
  const t = norm(text);
  const f: Filters = {}; const understood: string[] = []; const pending: string[] = [];
  if (/\b(renta|rentar|alquiler|rent|rental|lease)\b/.test(t)) { f.op = 'renta'; understood.push(lang === 'es' ? 'Operación: renta' : 'Operation: rent'); }
  else if (/\b(compra|comprar|venta|vender|buy|sale|purchase)\b/.test(t)) { f.op = 'venta'; understood.push(lang === 'es' ? 'Operación: compra' : 'Operation: buy'); }

  const typeHints: [RegExp, string][] = [
    [/\b(departamento|depa|depto|apartment|flat|condo)s?\b/, 'departamentos'],
    [/\b(casa|casas|house|home)s?\b.*\b(condominio|privad|fraccionamiento privado|gated)/, 'casas-en-condominio'],
    [/\b(terreno|lote|lot|land)s?\b/, 'terrenos-residenciales'],
    [/\b(local|locales|retail)\b/, 'locales'], [/\b(oficina|office)s?\b/, 'oficinas'], [/\b(bodega|warehouse)s?\b/, 'bodegas'],
    [/\b(rancho|ranch)s?\b/, 'ranchos'], [/\b(edificio|building)s?\b/, 'edificios'],
    [/\b(casa|casas|house|houses|home)\b/, 'casa*'],
  ];
  for (const [re, slug] of typeHints) if (re.test(t)) {
    f.tipo = slug === 'casa*' ? ['casas', 'casas-en-condominio'] : [slug];
    const td = TYPES.find(x => x.slug === f.tipo![0]);
    understood.push((lang === 'es' ? 'Tipo: ' : 'Type: ') + (slug === 'casa*' ? (lang === 'es' ? 'casas' : 'houses') : (lang === 'es' ? td?.esPl : td?.enPl)));
    break;
  }
  for (const z of ZONES) {
    const names = [z.name, ...z.colonias].map(norm);
    if (names.some(n => n && new RegExp(`\\b${n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`).test(t))) { (f.zona ||= []).push(z.slug); understood.push((lang === 'es' ? 'Zona: ' : 'Area: ') + z.name); }
  }
  // Presupuesto: "hasta 6 millones", "menos de 4.5 mdp", "max 20 mil", "up to 6 million"
  const money = /(hasta|menos de|maximo|max|tope|up to|under|below|less than)\s*\$?\s*([\d.,]+)\s*(millones|millon|millions|million|mdp|mil|k|m)?\b/.exec(t);
  if (money) {
    let n = Number(money[2].replace(/,/g, ''));
    const u = money[3] || '';
    if (/^(millones|millon|mdp|m|million|millions)$/.test(u)) n *= 1_000_000; else if (/^(mil|k)$/.test(u)) n *= 1000;
    if (n > 0) { f.max = n; understood.push((lang === 'es' ? 'Presupuesto máximo: $' : 'Max budget: $') + n.toLocaleString('es-MX')); }
  }
  const minMoney = /(desde|mas de|minimo|from|over|at least)\s*\$?\s*([\d.,]+)\s*(millones|millon|millions|million|mdp|mil|k|m)?\b/.exec(t);
  if (minMoney) {
    let n = Number(minMoney[2].replace(/,/g, '')); const u = minMoney[3] || '';
    if (/^(millones|millon|mdp|m|million|millions)$/.test(u)) n *= 1_000_000; else if (/^(mil|k)$/.test(u)) n *= 1000;
    if (n > 0) { f.min = n; understood.push((lang === 'es' ? 'Presupuesto mínimo: $' : 'Min budget: $') + n.toLocaleString('es-MX')); }
  }
  const beds = /(\d|un|una|dos|tres|cuatro|cinco|seis|one|two|three|four|five|six)\s*(recamaras?|habitaciones?|cuartos?|bedrooms?|beds?)/.exec(t);
  if (beds) { f.rec = toNum(beds[1]); understood.push((lang === 'es' ? 'Recámaras: ' : 'Bedrooms: ') + f.rec + '+'); }
  const baths = /(\d|un|uno|dos|tres|cuatro|one|two|three|four)\s*(banos?|bathrooms?|baths?)/.exec(t);
  if (baths) { f.banos = toNum(baths[1]); understood.push((lang === 'es' ? 'Baños: ' : 'Bathrooms: ') + f.banos + '+'); }

  const amen: [RegExp, string][] = [
    [/\b(jardin|garden|yard)\b/, 'jardin'], [/\b(alberca|piscina|pool)\b/, 'alberca'],
    [/(recamara|habitacion|bedroom)[a-z ]*(planta baja|ground floor)/, 'recamara-pb'], [/\b(una sola planta|un solo piso|single storey|single story|one floor)\b/, 'una-planta'],
    [/\b(amueblad[oa]|furnished)\b/, 'amueblado'], [/\b(terraza|terrace)\b/, 'terraza'], [/\b(elevador|elevator)\b/, 'elevador'],
    [/\b(fraccionamiento privado|privada|coto|gated)\b/, 'fracc-privado'], [/\b(seguridad|vigilancia|security)\b/, 'seguridad'],
    [/\b(estudio|study|home office)\b/, 'estudio'], [/\b(gimnasio|gym)\b/, 'gimnasio'],
  ];
  for (const [re, k] of amen) if (re.test(t)) { (f.amen ||= []).push(k); understood.push(AMENITIES[k][lang]); }
  // Mascotas: un jardín NO implica permiso. Solo se filtra si el asesor lo marcó.
  if (/\b(mascota|mascotas|perro|perros|gato|gatos|pet|pets|dog|dogs|cat|cats)\b/.test(t)) {
    (f.amen ||= []).push('mascotas');
    understood.push(AMENITIES.mascotas[lang]);
    if (f.op !== 'renta') pending.push(lang === 'es' ? 'En compra, el permiso de mascotas depende del reglamento del fraccionamiento; lo confirmamos con el asesor.' : 'For purchases, pet rules depend on the community regulations; an advisor will confirm.');
  }
  // Cercanía a lugares: no hay trayectos verificados todavía.
  const near = /(cerca de|cerca del|junto a|near|close to)\s+([a-z0-9 ]{2,40})/.exec(t);
  if (near) pending.push(lang === 'es' ? `Cercanía a “${near[2].trim()}”: todavía no tenemos trayectos verificados; lo revisamos contigo.` : `Proximity to “${near[2].trim()}”: we don't have verified travel times yet; we'll review it with you.`);
  if (/\b(credito|infonavit|fovissste|hipoteca|mortgage|loan)\b/.test(t)) pending.push(lang === 'es' ? 'Créditos: solo indicamos los confirmados por ficha; hoy ninguna ficha tiene créditos confirmados.' : 'Mortgages: we only show financing confirmed per listing; none is confirmed yet.');
  // Sin operación explícita, un presupuesto de compra (≥ 300 mil) implica venta.
  if (!f.op && ((f.max ?? 0) >= 300_000 || (f.min ?? 0) >= 300_000)) { f.op = 'venta'; understood.unshift(lang === 'es' ? 'Operación: compra' : 'Operation: buy'); }
  if (!understood.length && t.trim()) f.q = text.trim().slice(0, 80);
  return { filters: f, understood, pending };
}
