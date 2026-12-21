// Plantilla única de tarjeta: la usan las páginas estáticas y la búsqueda en el navegador.
import type { PublicListing } from './search.ts';
import { money, escapeHtml as e } from './format.ts';
import { TYPES, type Lang } from './taxonomy.ts';

const ICON: Record<string, string> = {
  bed: '<path d="M3 18v-7.5A1.5 1.5 0 0 1 4.5 9h15a1.5 1.5 0 0 1 1.5 1.5V18M3 14.5h18M3 18v2M21 18v2M6 9V6.5A1.5 1.5 0 0 1 7.5 5h9A1.5 1.5 0 0 1 18 6.5V9"/>',
  bath: '<path d="M4 12h16v2a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5v-2ZM6 12V6a2 2 0 0 1 3.7-1M7 19l-1 2M17 19l1 2"/>',
  area: '<rect x="4" y="4" width="16" height="16" rx="1"/><path d="M4 9h5V4M20 15h-5v5"/>',
  lot: '<path d="M3 20h18M5 20V9l7-5 7 5v11"/><path d="M9 20v-6h6v6"/>',
  car: '<path d="M5 16.5V12l2-5h10l2 5v4.5M3.5 12h17M6.5 16.5v2M17.5 16.5v2M5 16.5h14"/>',
  heart: '<path d="M12 20.3s-7.6-4.6-9.3-9.2C1.4 7.6 3.6 4 7.2 4c2 0 3.6 1.1 4.8 2.8C13.2 5.1 14.8 4 16.8 4c3.6 0 5.8 3.6 4.5 7.1-1.7 4.6-9.3 9.2-9.3 9.2Z"/>',
};
export const svg = (n: string, cls = 'icon') => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICON[n] || ''}</svg>`;

// Títulos del proveedor vienen en mayúsculas parciales ("Casa en VENTA en…"). Se normalizan sin alterar nombres propios.
const KEEP = new Set(['TV', 'PB', 'SUM', 'II', 'III', 'IV', 'CDMX', 'UMSNH', 'ITM', 'IMSS', 'SAT']);
export function displayTitle(t: string): string {
  let s = t.replace(/^\*+\s*/, '').replace(/\s+/g, ' ').replace(/\.$/, '').trim();
  s = s.replace(/\b([A-ZÁÉÍÓÚÑÜ]{2,})\b/g, (w) => KEEP.has(w) ? w : (w.length > 3 && /^(CIRANTANA|LOMALTA)$/.test(w) ? w[0] + w.slice(1).toLowerCase() : w.toLowerCase()));
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function opLabel(l: Pick<PublicListing, 'op' | 'preventa'>, lang: Lang) {
  if (l.preventa) return lang === 'es' ? 'Preventa' : 'Pre-sale';
  return l.op === 'renta' ? (lang === 'es' ? 'En renta' : 'For rent') : (lang === 'es' ? 'En venta' : 'For sale');
}

export function priceHtml(l: PublicListing, lang: Lang) {
  if (!l.price) return `<span class="price">${lang === 'es' ? 'Precio a consultar' : 'Price on request'}</span>`;
  const suffix = l.perM2 ? ` <small>${lang === 'es' ? 'por m²' : 'per m²'}</small>` : l.op === 'renta' ? ` <small>${lang === 'es' ? '/mes' : '/month'}</small>` : '';
  return `<span class="price">${money(l.price, l.currency, lang)}${suffix}</span>`;
}

export function attrsHtml(l: PublicListing, lang: Lang) {
  const es = lang === 'es'; const out: string[] = [];
  if (l.beds) out.push(`<span>${svg('bed')}${l.beds} ${es ? (l.beds === 1 ? 'recámara' : 'recámaras') : (l.beds === 1 ? 'bed' : 'beds')}</span>`);
  if (l.baths) out.push(`<span>${svg('bath')}${l.baths}${l.halfBaths ? '½' : ''} ${es ? (l.baths === 1 ? 'baño' : 'baños') : (l.baths === 1 ? 'bath' : 'baths')}</span>`);
  if (l.built) out.push(`<span>${svg('area')}${Math.round(l.built)} m²</span>`);
  else if (l.lot) out.push(`<span>${svg('lot')}${Math.round(l.lot)} m² ${es ? 'terreno' : 'lot'}</span>`);
  return out.length ? `<div class="attrs">${out.join('')}</div>` : '';
}

export function cardHtml(l: PublicListing, lang: Lang, opts: { eager?: boolean } = {}) {
  const href = (lang === 'en' ? '/en' : '') + '/property/' + l.slug;
  const title = displayTitle(l.title);
  const typeName = TYPES.find(t => t.slug === l.type)?.[lang] || '';
  const img = `/media/${l.id}-800.webp`;
  return `<article class="card" data-id="${e(l.id)}">
  <div class="ph">
    <img src="${img}" srcset="/media/${l.id}-480.webp 480w, ${img} 800w" sizes="(max-width: 620px) 100vw, (max-width: 960px) 50vw, 33vw" alt="${e(title)}" width="800" height="600" ${opts.eager ? 'fetchpriority="high"' : 'loading="lazy" decoding="async"'} />
    <span class="tag">${opLabel(l, lang)}</span>
    <button class="fav" type="button" data-fav="${e(l.id)}" aria-pressed="false" aria-label="${lang === 'es' ? 'Guardar en favoritos' : 'Save to favorites'}: ${e(title)}">${svg('heart', '')}</button>
  </div>
  <div class="body">
    ${priceHtml(l, lang)}
    <h3><a class="stretched" href="${href}">${e(title)}</a></h3>
    <div class="loc">${e(typeName)} · ${e([l.colonia, l.city].filter(Boolean).join(', '))}</div>
    ${attrsHtml(l, lang)}
  </div>
</article>`;
}
