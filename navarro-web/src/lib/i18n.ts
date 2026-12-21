import type { Lang } from './taxonomy.ts';

export const SITE = {
  name: 'Navarro',
  legalName: 'Grupo Navarro',
  since: 2006,
  whatsapp: '524434101638', // número central publicado en gruponavarro.mx y en EasyBroker (verificado 2026-12-21)
  whatsappDisplay: '443 410 1638',
  email: 'contacto@gruponavarro.mx', // publicado en el pie de gruponavarro.mx
  social: { facebook: 'https://www.facebook.com/gruponavarro.mxc/', instagram: 'https://instagram.com/gruponavarro.mx', youtube: 'https://youtube.com/channel/UCxCy_H0B9lqlN1DQKYSwi9g', linkedin: 'https://www.linkedin.com/company/grupo-navarro/', tiktok: 'https://www.tiktok.com/@gruponavarro.mx' },
  city: 'Morelia, Michoacán',
  currentSite: 'https://www.gruponavarro.mx',
};

export function path(lang: Lang, p: string): string {
  const clean = p.startsWith('/') ? p : '/' + p;
  if (lang === 'es') return clean;
  return clean === '/' ? '/en/' : '/en' + clean;
}
export function altPath(lang: Lang, p: string): string {
  // p es la ruta sin prefijo de idioma
  return path(lang === 'es' ? 'en' : 'es', p);
}

type Dict = Record<string, { es: string; en: string }>;
export const T: Dict = {
  buy: { es: 'Comprar', en: 'Buy' }, rent: { es: 'Rentar', en: 'Rent' }, developments: { es: 'Desarrollos', en: 'Developments' },
  explore: { es: 'Explora Morelia', en: 'Explore Morelia' }, about: { es: 'Nosotros', en: 'About' }, sell: { es: 'Vender mi propiedad', en: 'Sell my property' },
  favorites: { es: 'Favoritos', en: 'Saved' }, account: { es: 'Cuenta', en: 'Account' }, language: { es: 'English', en: 'Español' },
  menu: { es: 'Menú', en: 'Menu' }, close: { es: 'Cerrar', en: 'Close' },
  eyebrow: { es: 'Inmobiliaria en Morelia desde 2006', en: 'Real estate in Morelia since 2006' },
  heroTitle: { es: '¿Dónde quieres vivir?', en: 'Where do you want to live?' },
  opBuy: { es: 'Comprar', en: 'Buy' }, opRent: { es: 'Rentar', en: 'Rent' },
  where: { es: 'Colonia, fraccionamiento o lo que buscas', en: 'Neighborhood, community or what you need' },
  wherePh: { es: 'Colonia o fraccionamiento', en: 'Neighborhood or community' },
  type: { es: 'Tipo de inmueble', en: 'Property type' }, anyType: { es: 'Cualquier tipo', en: 'Any type' },
  budget: { es: 'Presupuesto', en: 'Budget' }, anyBudget: { es: 'Sin límite', en: 'No limit' },
  search: { es: 'Buscar', en: 'Search' }, searchProps: { es: 'Buscar propiedades', en: 'Search properties' },
  selection: { es: 'Selección Navarro', en: 'Navarro Selection' }, seeAll: { es: 'Ver todas', en: 'See all' },
  guide: { es: 'Guía Navarro', en: 'Navarro Guide' }, zoneByZone: { es: 'Morelia, zona por zona', en: 'Morelia, area by area' },
  compareZones: { es: 'Comparar zonas', en: 'Compare areas' },
  owners: { es: 'Para propietarios', en: 'For owners' }, howMuch: { es: '¿Cuánto vale tu propiedad?', en: 'What is your property worth?' },
  requestOpinion: { es: 'Solicitar opinión de valor', en: 'Request a value opinion' },
  beds: { es: 'recámaras', en: 'bedrooms' }, bed1: { es: 'recámara', en: 'bedroom' }, baths: { es: 'baños', en: 'baths' }, bath1: { es: 'baño', en: 'bath' },
  parking: { es: 'autos', en: 'parking' }, built: { es: 'construcción', en: 'built' }, lot: { es: 'terreno', en: 'lot' },
  forSale: { es: 'En venta', en: 'For sale' }, forRent: { es: 'En renta', en: 'For rent' }, presale: { es: 'Preventa', en: 'Pre-sale' },
  perMonth: { es: '/mes', en: '/month' }, perM2: { es: 'por m²', en: 'per m²' },
  save: { es: 'Guardar', en: 'Save' }, saved: { es: 'Guardada', en: 'Saved' }, compare: { es: 'Comparar', en: 'Compare' },
  share: { es: 'Compartir', en: 'Share' }, schedule: { es: 'Agendar visita', en: 'Book a visit' }, requestVisit: { es: 'Solicitar visita', en: 'Request a visit' },
  whatsapp: { es: 'WhatsApp', en: 'WhatsApp' }, ask: { es: 'Consultar', en: 'Ask' },
  approx: { es: 'Ubicación aproximada', en: 'Approximate location' },
  results: { es: 'resultados', en: 'results' }, noResults: { es: 'No encontramos inmuebles con esos filtros.', en: 'No listings match those filters.' },
  clear: { es: 'Limpiar filtros', en: 'Clear filters' }, filters: { es: 'Filtros', en: 'Filters' }, map: { es: 'Mapa', en: 'Map' }, list: { es: 'Lista', en: 'List' },
  sort: { es: 'Ordenar', en: 'Sort' }, loading: { es: 'Cargando…', en: 'Loading…' }, error: { es: 'Algo falló. Intenta de nuevo.', en: 'Something went wrong. Please try again.' },
  contact: { es: 'Contacto', en: 'Contact' }, services: { es: 'Servicios', en: 'Services' }, magazine: { es: 'Revista', en: 'Magazine' }, legal: { es: 'Legal', en: 'Legal' },
  privacy: { es: 'Aviso de privacidad', en: 'Privacy notice' }, terms: { es: 'Términos', en: 'Terms' }, cookies: { es: 'Cookies', en: 'Cookies' },
  assistantTitle: { es: 'Asistente Navarro', en: 'Navarro Assistant' }, assistantPh: { es: 'Escribe lo que buscas…', en: 'Tell us what you need…' },
};
export const t = (k: keyof typeof T | string, lang: Lang) => (T as any)[k]?.[lang] ?? k;
