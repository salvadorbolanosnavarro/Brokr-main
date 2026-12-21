// Taxonomía pública compartida por importador, rutas, filtros y asistente.
// Las claves (slug) son estables: forman parte de URL y favoritos.

export type Lang = 'es' | 'en';

export interface TypeDef { slug: string; es: string; en: string; esPl: string; enPl: string; group: 'residencial' | 'terreno' | 'comercial'; eb: string[] }

export const TYPES: TypeDef[] = [
  { slug: 'casas', es: 'Casa', en: 'House', esPl: 'Casas', enPl: 'Houses', group: 'residencial', eb: ['Casa', 'Casa con uso de suelo'] },
  { slug: 'casas-en-condominio', es: 'Casa en condominio', en: 'House in gated community', esPl: 'Casas en condominio', enPl: 'Houses in gated communities', group: 'residencial', eb: ['Casa en condominio'] },
  { slug: 'departamentos', es: 'Departamento', en: 'Apartment', esPl: 'Departamentos', enPl: 'Apartments', group: 'residencial', eb: ['Departamento'] },
  { slug: 'terrenos-residenciales', es: 'Terreno residencial', en: 'Residential lot', esPl: 'Terrenos residenciales', enPl: 'Residential lots', group: 'terreno', eb: ['Terreno'] },
  { slug: 'terrenos-comerciales', es: 'Terreno comercial', en: 'Commercial lot', esPl: 'Terrenos comerciales', enPl: 'Commercial lots', group: 'terreno', eb: ['Terreno comercial'] },
  { slug: 'terrenos-industriales', es: 'Terreno industrial', en: 'Industrial lot', esPl: 'Terrenos industriales', enPl: 'Industrial lots', group: 'terreno', eb: ['Terreno industrial'] },
  { slug: 'locales', es: 'Local comercial', en: 'Retail space', esPl: 'Locales comerciales', enPl: 'Retail spaces', group: 'comercial', eb: ['Local comercial', 'Local en centro comercial'] },
  { slug: 'oficinas', es: 'Oficina', en: 'Office', esPl: 'Oficinas', enPl: 'Offices', group: 'comercial', eb: ['Oficina'] },
  { slug: 'bodegas', es: 'Bodega', en: 'Warehouse', esPl: 'Bodegas', enPl: 'Warehouses', group: 'comercial', eb: ['Bodega comercial', 'Bodega industrial'] },
  { slug: 'edificios', es: 'Edificio', en: 'Building', esPl: 'Edificios', enPl: 'Buildings', group: 'comercial', eb: ['Edificio'] },
  { slug: 'ranchos', es: 'Rancho', en: 'Ranch', esPl: 'Ranchos', enPl: 'Ranches', group: 'terreno', eb: ['Rancho', 'Quinta', 'Hacienda'] },
  { slug: 'uso-mixto', es: 'Uso mixto', en: 'Mixed use', esPl: 'Uso mixto', enPl: 'Mixed use', group: 'comercial', eb: ['Uso mixto'] },
];

export const typeBySlug = (s: string) => TYPES.find(t => t.slug === s);
export const typeFromEb = (eb: string) => TYPES.find(t => t.eb.includes(eb));

export type Op = 'venta' | 'renta';
export const OPS: Record<Op, { es: string; en: string; enSlug: string; label: Record<Lang, string> }> = {
  venta: { es: 'venta', en: 'sale', enSlug: 'venta', label: { es: 'En venta', en: 'For sale' } },
  renta: { es: 'renta', en: 'rent', enSlug: 'renta', label: { es: 'En renta', en: 'For rent' } },
};

export interface ZoneDef {
  slug: string; name: string; municipality: string;
  colonias: string[];            // nombres de colonia/fraccionamiento como llegan del proveedor
  ref: { name: string; lat: number; lng: number }; // punto PÚBLICO de referencia para trayectos
  summary: Record<Lang, string>;
  reviewed: boolean;             // false = texto pendiente de revisión editorial
}

// Puntos de referencia: lugares públicos conocidos (no domicilios).
export const ZONES: ZoneDef[] = [
  { slug: 'altozano', name: 'Altozano', municipality: 'Morelia', colonias: ['Altozano', 'Altozano el Nuevo Morelia'],
    ref: { name: 'Plaza Altozano', lat: 19.6640, lng: -101.1680 },
    summary: { es: 'Desarrollo planeado al sur de Morelia, con club de golf, fraccionamientos privados, colegios y comercio propio.', en: 'Master-planned area south of Morelia with a golf club, gated communities, schools and its own retail.' }, reviewed: false },
  { slug: 'tres-marias', name: 'Tres Marías', municipality: 'Morelia', colonias: ['Tres Marías', 'Cañadas del Bosque', 'Club Campestre Tres Marías'],
    ref: { name: 'Club de Golf Tres Marías', lat: 19.6720, lng: -101.1530 },
    summary: { es: 'Zona residencial del sureste de Morelia alrededor de un club de golf, con desarrollos verticales y casas en condominio.', en: 'Residential area in southeast Morelia around a golf club, with apartment developments and gated homes.' }, reviewed: false },
  { slug: 'chapultepec', name: 'Chapultepec', municipality: 'Morelia', colonias: ['Chapultepec Norte', 'Chapultepec Sur', 'Chapultepec Oriente'],
    ref: { name: 'Av. Acueducto', lat: 19.6990, lng: -101.1760 },
    summary: { es: 'Colonias consolidadas cercanas a la Av. Acueducto y al centro, con casas amplias y servicios a pie.', en: 'Established neighborhoods near Av. Acueducto and downtown, with large houses and walkable services.' }, reviewed: false },
  { slug: 'vista-bella', name: 'Vista Bella', municipality: 'Morelia', colonias: ['Vista Bella', 'Lomas de Vista Bella'],
    ref: { name: 'Av. Camelinas', lat: 19.6870, lng: -101.1820 }, summary: { es: 'Zona residencial en las lomas del sur de Morelia con vista a la ciudad.', en: 'Residential hillside area in south Morelia with city views.' }, reviewed: false },
  { slug: 'jesus-del-monte', name: 'Jesús del Monte', municipality: 'Morelia', colonias: ['Jesús Del Monte', 'Ejido Jesús del Monte'],
    ref: { name: 'Tenencia Jesús del Monte', lat: 19.6560, lng: -101.1450 }, summary: { es: 'Tenencia al sureste de Morelia con fraccionamientos privados entre bosque y nuevas vialidades.', en: 'Southeast Morelia district with gated communities between woodland and new roads.' }, reviewed: false },
  { slug: 'santa-maria', name: 'Santa María', municipality: 'Morelia', colonias: ['Santa Maria de Guido', 'Santa María de Guido', 'Lomas de Santa María'],
    ref: { name: 'Santa María de Guido', lat: 19.6800, lng: -101.1900 }, summary: { es: 'Lomas del sur de Morelia, cercanas a Av. Camelinas, con vistas y calles de pendiente.', en: 'South Morelia hills close to Av. Camelinas, with views and sloped streets.' }, reviewed: false },
  { slug: 'las-americas', name: 'Las Américas', municipality: 'Morelia', colonias: ['Las Américas', 'Americana'],
    ref: { name: 'Plaza Las Américas', lat: 19.6895, lng: -101.1640 }, summary: { es: 'Zona comercial y residencial en torno a Plaza Las Américas.', en: 'Retail and residential area around Plaza Las Américas.' }, reviewed: false },
  { slug: 'centro-historico', name: 'Centro Histórico', municipality: 'Morelia', colonias: ['Centro Historico', 'Centro Histórico', 'Centro'],
    ref: { name: 'Catedral de Morelia', lat: 19.7026, lng: -101.1923 }, summary: { es: 'Centro Histórico de Morelia, Patrimonio de la Humanidad por la UNESCO desde 1991.', en: 'Historic center of Morelia, a UNESCO World Heritage Site since 1991.' }, reviewed: true },
  { slug: 'bosques-camelinas', name: 'Bosques Camelinas', municipality: 'Morelia', colonias: ['Bosque Camelinas', 'Bosques Camelinas', 'Camelinas', 'Residencial Bosques'],
    ref: { name: 'Av. Camelinas', lat: 19.6850, lng: -101.1700 }, summary: { es: 'Colonias junto a Av. Camelinas, con acceso rápido a comercios, oficinas y hospitales.', en: 'Neighborhoods along Av. Camelinas with quick access to shops, offices and hospitals.' }, reviewed: false },
  { slug: 'mil-cumbres', name: 'Mil Cumbres', municipality: 'Morelia', colonias: ['Puerto de Buenavista', 'San José del Cerrito'],
    ref: { name: 'Salida a Mil Cumbres', lat: 19.6900, lng: -101.1300 }, summary: { es: 'Fraccionamientos al oriente de Morelia sobre la salida a Mil Cumbres.', en: 'Communities in east Morelia along the road to Mil Cumbres.' }, reviewed: false },
  { slug: 'tarimbaro', name: 'Tarímbaro', municipality: 'Tarímbaro', colonias: [],
    ref: { name: 'Cabecera de Tarímbaro', lat: 19.7960, lng: -101.1750 }, summary: { es: 'Municipio vecino al norte de Morelia con fraccionamientos de precio accesible.', en: 'Neighboring municipality north of Morelia with accessibly priced communities.' }, reviewed: false },
];

export function zoneFor(colonia: string, city: string): ZoneDef | undefined {
  const n = norm(colonia);
  const z = ZONES.find(z => norm(z.municipality) === norm(city) && z.colonias.some(c => norm(c) === n));
  if (z) return z;
  if (norm(city) === 'tarimbaro') return ZONES.find(z => z.slug === 'tarimbaro');
  return undefined;
}

export function norm(s: string): string {
  return (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
}
export function slugify(s: string): string {
  return norm(s).replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}

// Amenidades: clave estable + etiquetas. Solo las marcadas por el asesor en el proveedor.
export const AMENITIES: Record<string, { es: string; en: string; eb: string[] }> = {
  jardin: { es: 'Jardín', en: 'Garden', eb: ['Jardín'] },
  mascotas: { es: 'Mascotas permitidas', en: 'Pets allowed', eb: ['Mascotas permitidas'] },
  'sin-mascotas': { es: 'No se aceptan mascotas', en: 'No pets', eb: ['No se aceptan mascotas'] },
  'recamara-pb': { es: 'Recámara en planta baja', en: 'Ground-floor bedroom', eb: ['Recámara en planta baja'] },
  'una-planta': { es: 'Una sola planta', en: 'Single storey', eb: ['Una sola planta'] },
  'fracc-privado': { es: 'Fraccionamiento privado', en: 'Gated community', eb: ['Fraccionamiento privado'] },
  seguridad: { es: 'Seguridad 24 horas', en: '24-hour security', eb: ['Seguridad 24 horas'] },
  alberca: { es: 'Alberca', en: 'Pool', eb: ['Alberca'] },
  terraza: { es: 'Terraza', en: 'Terrace', eb: ['Terraza'] },
  roof: { es: 'Roof garden', en: 'Roof garden', eb: ['Roof garden'] },
  elevador: { es: 'Elevador', en: 'Elevator', eb: ['Elevador'] },
  estudio: { es: 'Estudio', en: 'Study', eb: ['Estudio'] },
  'cuarto-servicio': { es: 'Cuarto de servicio', en: 'Staff room', eb: ['Cuarto de servicio'] },
  gimnasio: { es: 'Gimnasio', en: 'Gym', eb: ['Gimnasio'] },
  'cocina-integral': { es: 'Cocina integral', en: 'Fitted kitchen', eb: ['Cocina integral', 'Cocina equipada'] },
  amueblado: { es: 'Amueblado', en: 'Furnished', eb: ['Amueblado'] },
  'panel-solar': { es: 'Panel solar', en: 'Solar panels', eb: ['Panel solar'] },
  'accesible': { es: 'Accesible para personas con discapacidad', en: 'Wheelchair accessible', eb: ['Accesible para personas con discapacidad'] },
  'adultos-mayores': { es: 'Accesible para adultos mayores', en: 'Senior-friendly', eb: ['Accesible para adultos mayores'] },
  'estacionamiento-techado': { es: 'Estacionamiento techado', en: 'Covered parking', eb: ['Estacionamiento techado'] },
  bodega: { es: 'Bodega', en: 'Storage room', eb: ['Bodega'] },
  balcon: { es: 'Balcón', en: 'Balcony', eb: ['Balcón'] },
  chimenea: { es: 'Chimenea', en: 'Fireplace', eb: ['Chimenea'] },
  'aire-acondicionado': { es: 'Aire acondicionado', en: 'Air conditioning', eb: ['Aire acondicionado'] },
  'juegos-infantiles': { es: 'Área de juegos infantiles', en: 'Playground', eb: ['Área de juegos infantiles'] },
  'usos-multiples': { es: 'Salón de usos múltiples', en: 'Multipurpose room', eb: ['Salón de usos múltiples'] },
  cisterna: { es: 'Cisterna', en: 'Water cistern', eb: ['Cisterna'] },
  vestidor: { es: 'Vestidor', en: 'Walk-in closet', eb: ['Vestidor'] },
  'cancha-tenis': { es: 'Cancha de tenis', en: 'Tennis court', eb: ['Cancha de tenis'] },
  'vista-mar': { es: 'Vista al mar', en: 'Sea view', eb: ['Vista al mar'] },
};
export const amenityKeyFromEb = (eb: string) => Object.entries(AMENITIES).find(([, v]) => v.eb.includes(eb))?.[0];
