import type { Lang } from './taxonomy.ts';

export function money(n: number | null | undefined, currency = 'MXN', lang: Lang = 'es'): string {
  if (n == null) return lang === 'es' ? 'Precio a consultar' : 'Price on request';
  const s = new Intl.NumberFormat(lang === 'es' ? 'es-MX' : 'en-US', { maximumFractionDigits: 0 }).format(n);
  return `$${s} ${currency}`;
}

export function compactMoney(n: number, lang: Lang = 'es'): string {
  if (n >= 1_000_000) return `$${(n / 1_000_000).toLocaleString(lang === 'es' ? 'es-MX' : 'en-US', { maximumFractionDigits: 1 })} M`;
  if (n >= 1000) return `$${Math.round(n / 1000)} mil`.replace(' mil', lang === 'es' ? ' mil' : 'k');
  return `$${n}`;
}

export function area(n: number | null | undefined): string {
  if (n == null) return '';
  return `${new Intl.NumberFormat('es-MX', { maximumFractionDigits: 2 }).format(n)} m²`;
}

export function escapeHtml(s: string): string {
  return s.replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]!));
}

// Imágenes del CDN del proveedor: siempre versiones redimensionadas (nunca el original).
export function img(url: string, width: number): string {
  if (!url) return '';
  const sep = url.includes('?') ? '&' : '?';
  return `${url}${sep}width=${width}`;
}
export function srcset(url: string, widths = [480, 800, 1200, 1600]): string {
  return widths.map(w => `${img(url, w)} ${w}w`).join(', ');
}
