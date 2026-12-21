// Matriz única de rutas públicas. Alimenta getStaticPaths, el sitemap, el mapa del sitio y el panel.
import { LISTINGS, DEVELOPMENTS, COLLECTIONS, ZONES, TYPES, catalogCombos } from './data.ts';

export type View =
  | 'home' | 'search' | 'map' | 'property' | 'favorites' | 'compare'
  | 'collection' | 'developments' | 'development' | 'prototype'
  | 'zones' | 'zone' | 'zonesCompare' | 'living' | 'market'
  | 'owners' | 'valuation' | 'page' | 'contact' | 'faq' | 'legal' | 'sitemap'
  | 'calculators' | 'mortgage' | 'account' | 'schedule' | 'received';

export interface RouteDef { path: string; view: View; params?: Record<string, any>; status: 'listo' | 'parcial' | 'pendiente'; note?: string; index?: boolean }

export function allRoutes(): RouteDef[] {
  const r: RouteDef[] = [];
  const add = (path: string, view: View, params: Record<string, any> = {}, status: RouteDef['status'] = 'listo', note?: string, index = true) => r.push({ path, view, params, status, note, index });

  add('/', 'home');
  add('/propiedades', 'search', { preset: {} });
  add('/venta', 'search', { preset: { op: 'venta' } });
  add('/renta', 'search', { preset: { op: 'renta' } });
  add('/buscar', 'search', { preset: {}, natural: true });
  add('/mapa', 'map', {}, 'listo');
  add('/favoritos', 'favorites', {}, 'listo', 'Favoritos en el dispositivo; fusión con cuenta pendiente de cuentas.', false);
  add('/comparar', 'compare', {}, 'listo', undefined, false);
  for (const l of LISTINGS) add('/property/' + l.slug, 'property', { id: l.id });
  for (const l of LISTINGS) add('/agendar/' + l.slug, 'schedule', { id: l.id }, 'parcial', 'Solicitud de visita; confirmación automática pendiente de calendario.', false);

  for (const [slug, c] of Object.entries(COLLECTIONS)) if (c.ready) add('/' + slug, 'collection', { slug });

  for (const v of catalogCombos().values()) {
    const p = '/' + [v.op, v.type, v.city, v.zone].filter(Boolean).join('/');
    add(p, 'search', { preset: { op: v.op, tipo: [v.type], ...(v.zone ? { zona: [v.zone] } : {}) }, city: v.city, catalog: true });
  }

  add('/desarrollos', 'developments');
  for (const d of DEVELOPMENTS) {
    const units = LISTINGS.filter(l => l.dev === d.slug);
    if (!units.length) continue;
    add('/desarrollos/' + d.slug, 'development', { slug: d.slug });
    const seen = new Set<string>();
    for (const u of units) { const p = d.prototype(u); if (p && !seen.has(p.slug)) { seen.add(p.slug); add(`/desarrollos/${d.slug}/${p.slug}`, 'prototype', { dev: d.slug, proto: p.slug }); } }
  }

  add('/zonas', 'zones');
  for (const z of ZONES) add('/zonas/' + z.slug, 'zone', { slug: z.slug }, z.reviewed ? 'listo' : 'parcial', z.reviewed ? undefined : 'Texto de zona pendiente de revisión editorial.');
  add('/zonas/comparar', 'zonesCompare');
  add('/zonas/mapa', 'map', { zones: true });
  add('/vivir-en-morelia', 'living', {}, 'parcial', 'Contenido editorial pendiente de ampliar.');
  add('/mercado-inmobiliario', 'market', {}, 'parcial', 'Solo precios de oferta propios; sin cierres verificados.');

  add('/vender', 'owners', { kind: 'vender' });
  add('/rentar-mi-propiedad', 'owners', { kind: 'rentar' });
  add('/cuanto-vale-mi-propiedad', 'valuation', {}, 'parcial', 'Motor de opinión de valor de Cecil pendiente de credenciales; se registra solicitud para revisión humana.');
  add('/opinion-de-valor', 'valuation', {}, 'parcial');
  add('/como-vendemos', 'owners', { kind: 'como' });
  add('/registrar-propiedad', 'owners', { kind: 'registrar' });
  add('/solicitud-recibida', 'received', {}, 'listo', undefined, false);

  add('/servicios', 'page', { slug: 'servicios' });
  add('/compradores', 'page', { slug: 'compradores' });
  add('/vendedores', 'owners', { kind: 'vender' });
  add('/asesoria-juridica', 'page', { slug: 'asesoria-juridica' });
  add('/creditos-hipotecarios', 'page', { slug: 'creditos-hipotecarios' });
  add('/calculadoras', 'calculators');
  add('/calculadoras/hipoteca', 'mortgage');

  add('/nosotros', 'page', { slug: 'nosotros' });
  add('/historia', 'page', { slug: 'historia' });
  add('/contacto', 'contact');
  add('/preguntas-frecuentes', 'faq');
  add('/trabaja-con-nosotros', 'page', { slug: 'trabaja-con-nosotros' });

  add('/aviso-de-privacidad', 'legal', { slug: 'aviso-de-privacidad' }, 'parcial', 'Aviso vigente importado; falta incluir este dominio, cuentas y asistente.');
  add('/terminos', 'legal', { slug: 'terminos' }, 'parcial', 'Requiere revisión jurídica.');
  add('/cookies', 'legal', { slug: 'cookies' });
  add('/contrato-de-adhesion', 'legal', { slug: 'contrato' }, 'parcial', 'Contrato publicado en el sitio actual; verificar registro vigente ante PROFECO.');
  add('/informacion-legal', 'legal', { slug: 'informacion-legal' });
  add('/mapa-del-sitio', 'sitemap');

  for (const p of ['/ingresar', '/registro', '/verificar', '/recuperar', '/restablecer', '/cuenta', '/cuenta/perfil', '/cuenta/favoritos', '/cuenta/busquedas', '/cuenta/alertas', '/cuenta/visitas', '/cuenta/recientes', '/cuenta/privacidad', '/cuenta/eliminar'])
    add(p, 'account', { slug: p.slice(1) }, 'pendiente', 'Cuentas pendientes de proveedor de correo para verificación.', false);
  return r;
}

// Rutas del documento que aún no se publican (sin contenido validado): se registran para el panel.
export const PENDING_ROUTES = [
  { path: '/exclusivas', reason: COLLECTIONS.exclusivas.pendingReason },
  { path: '/vendidas', reason: COLLECTIONS.vendidas.pendingReason },
  { path: '/inversion', reason: COLLECTIONS.inversion.pendingReason },
  { path: '/inversionistas', reason: 'Servicio sin contenido validado.' },
  { path: '/casos-de-exito', reason: 'Requiere casos con autorización de clientes.' },
  { path: '/testimonios', reason: 'Requiere testimonios autorizados.' },
  { path: '/alianzas', reason: 'Requiere lista de alianzas autorizada.' },
  { path: '/revista y subrutas', reason: 'Sin artículos publicados todavía.' },
  { path: '/boletin', reason: 'Requiere proveedor de correo y doble opt-in.' },
  { path: '/calculadoras/escrituracion', reason: 'Fórmula pendiente de revisión notarial.' },
  { path: '/calculadoras/rendimiento', reason: 'Supuestos pendientes de validación.' },
  { path: '/calculadoras/isr', reason: 'Requiere revisión fiscal profesional.' },
];
export { TYPES };
