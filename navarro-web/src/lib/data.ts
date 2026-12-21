// Capa de datos de compilación/servidor. Solo expone campos públicos.
import inventory from '../data/inventory.json';
import collectionsSrc from '../data/collections-source.json';
import { TYPES, ZONES, typeBySlug, type Lang } from './taxonomy.ts';
import type { PublicListing } from './search.ts';

export interface Listing extends PublicListing {
  description: string; images: string[]; floors: number | null; age: string | null; condition: string | null;
  maintenance: number | 'incluido' | null; credits: string[] | null; coloniaSlug: string; citySlug: string;
  updatedAt: string | null; ownership: string; status: string; amenitiesRaw: string[];
}

export interface DevDef {
  slug: string; name: string; zone: string; site: string | null; match: (l: Listing) => boolean;
  prototype: (l: Listing) => { slug: string; name: Record<Lang, string> } | null;
  summary: Record<Lang, string>;
}

export const DEVELOPMENTS: DevDef[] = [
  { slug: 'paseo-del-parque', name: 'Paseo del Parque', zone: 'tres-marias', site: 'https://paseodelparque.gruponavarro.mx',
    match: l => /Paseo del Parque \(Prototipo/i.test(l.title),
    prototype: l => { const m = /Prototipo ([A-Z])/i.exec(l.title); return m ? { slug: 'prototipo-' + m[1].toLowerCase(), name: { es: 'Prototipo ' + m[1].toUpperCase(), en: 'Type ' + m[1].toUpperCase() } } : null; },
    summary: { es: 'Departamentos nuevos en Tres Marías. Cada prototipo muestra su precio y superficie publicados.', en: 'New apartments in Tres Marías. Each unit type shows its published price and size.' } },
  { slug: 'segale', name: 'Torre Segale', zone: 'vista-bella', site: 'https://segale.gruponavarro.mx',
    match: l => /Torre Segale/i.test(l.title),
    prototype: l => { const m = /\((\d{3})\)/.exec(l.title); return m ? { slug: 'depto-' + m[1], name: { es: 'Departamento ' + m[1], en: 'Unit ' + m[1] } } : null; },
    summary: { es: 'Departamentos nuevos de dos y tres recámaras en Vista Bella.', en: 'New two- and three-bedroom apartments in Vista Bella.' } },
];

const all = (inventory as any[]).filter(l => l.status === 'published' && l.ownership === 'propia-publicada') as Listing[];
for (const l of all) l.dev = DEVELOPMENTS.find(d => d.match(l))?.slug || null;

export const LISTINGS: Listing[] = all;
export const bySlug = new Map(all.map(l => [l.slug, l]));
export const byId = new Map(all.map(l => [l.id, l]));

export function toPublic(l: Listing): PublicListing {
  return { id: l.id, key: l.key, slug: l.slug, title: l.title, type: l.type, op: l.op, preventa: l.preventa, price: l.price, currency: l.currency, perM2: l.perM2,
    beds: l.beds, baths: l.baths, halfBaths: l.halfBaths, parking: l.parking, built: l.built, lot: l.lot, colonia: l.colonia, city: l.city, state: l.state,
    zone: l.zone, cell: l.cell, amenities: l.amenities, image: l.images[0] || '', dev: l.dev || null };
}

const novKeys: string[] = (collectionsSrc as any).novedades;
const byKey = new Map(all.map(l => [l.key, l]));

const residential = (l: Listing) => ['casas', 'casas-en-condominio', 'departamentos'].includes(l.type);
// Selección Navarro: hasta que el equipo la edite en el panel, se toma de las fichas residenciales en venta con galería amplia.
const SELECCION_KEYS = ['EB-XR1237', 'EB-MW2889', 'EB-WW3100', 'EB-MW3236', 'EB-RL6163', 'EB-KM6144'];

export const COLLECTIONS: Record<string, { title: Record<Lang, string>; intro: Record<Lang, string>; items: () => Listing[]; ready: boolean; pendingReason?: string }> = {
  novedades: { title: { es: 'Novedades', en: 'New listings' }, intro: { es: 'Las fichas que se publicaron más recientemente.', en: 'Our most recently published listings.' }, items: () => novKeys.map(k => byKey.get(k)).filter(Boolean) as Listing[], ready: true },
  preventa: { title: { es: 'Preventa', en: 'Pre-sale' }, intro: { es: 'Proyectos en preventa con precio publicado por el desarrollador.', en: 'Pre-sale projects with developer-published pricing.' }, items: () => all.filter(l => l.preventa), ready: true },
  coleccion: { title: { es: 'Selección Navarro', en: 'Navarro Selection' }, intro: { es: 'Una selección de casas y departamentos que recomendamos visitar.', en: 'A selection of homes we recommend visiting.' }, items: () => SELECCION_KEYS.map(k => byKey.get(k)).filter(Boolean) as Listing[], ready: true },
  exclusivas: { title: { es: 'Exclusivas', en: 'Exclusive listings' }, intro: { es: '', en: '' }, items: () => [], ready: false, pendingReason: 'El proveedor no expone qué fichas tienen contrato de exclusiva; requiere marcarlas en el panel.' },
  vendidas: { title: { es: 'Vendidas', en: 'Sold' }, intro: { es: '', en: '' }, items: () => [], ready: false, pendingReason: 'Publicar vendidas requiere autorización específica por inmueble.' },
  inversion: { title: { es: 'Inversión', en: 'Investment' }, intro: { es: '', en: '' }, items: () => [], ready: false, pendingReason: 'Criterios de inversión y rendimientos requieren validación profesional.' },
};
export const seleccion = () => COLLECTIONS.coleccion.items();
export { residential };

export function zoneStats(slug: string) {
  const items = all.filter(l => l.zone === slug);
  const sale = items.filter(l => l.op === 'venta' && !l.perM2 && l.price && ['casas', 'casas-en-condominio'].includes(l.type));
  const MIN_SAMPLE = 5;
  let median: number | null = null;
  if (sale.length >= MIN_SAMPLE) { const p = sale.map(l => l.price!).sort((a, b) => a - b); median = p[Math.floor(p.length / 2)]; }
  const cells = items.filter(l => l.cell).map(l => l.cell!);
  const center = cells.length ? [cells.reduce((a, c) => a + c[0], 0) / cells.length, cells.reduce((a, c) => a + c[1], 0) / cells.length] as [number, number] : null;
  return { count: items.length, saleCount: sale.length, median, minSample: MIN_SAMPLE, center, items };
}

export function catalogCombos() {
  // /[operacion]/[tipo]/[ciudad]/[zona] solo para combinaciones con inventario.
  const combos = new Map<string, { op: string; type: string; city?: string; zone?: string; count: number }>();
  const add = (k: string, v: any) => { const c = combos.get(k); if (c) c.count++; else combos.set(k, { ...v, count: 1 }); };
  for (const l of all) {
    add(`${l.op}/${l.type}`, { op: l.op, type: l.type });
    if (l.citySlug) add(`${l.op}/${l.type}/${l.citySlug}`, { op: l.op, type: l.type, city: l.citySlug });
    if (l.citySlug && l.zone) add(`${l.op}/${l.type}/${l.citySlug}/${l.zone}`, { op: l.op, type: l.type, city: l.citySlug, zone: l.zone });
  }
  return combos;
}

export const cityName = (slug: string) => all.find(l => l.citySlug === slug)?.city || slug;
export { TYPES, ZONES, typeBySlug };
