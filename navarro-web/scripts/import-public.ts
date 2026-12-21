// Importador de inventario (fase 1): toma el volcado público de gruponavarro.mx
// (data-raw/gruponavarro-publico.json, generado en solo lectura) y produce el
// catálogo saneado src/data/inventory.json + tabla de equivalencias.
// No guarda coordenadas exactas: el volcado solo trae una celda de ~2.2 km.
// En producción esta fuente se sustituye por el proveedor EasyBroker API (src/lib/providers).
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { typeFromEb, zoneFor, amenityKeyFromEb, slugify } from '../src/lib/taxonomy.ts';

const raw = JSON.parse(readFileSync('data-raw/gruponavarro-publico.json', 'utf8')) as any[];
const extra = existsSync('data-raw/eb-meta.json') ? JSON.parse(readFileSync('data-raw/eb-meta.json', 'utf8')) : {};
const mapPath = 'src/data/provider-map.json';
const map: Record<string, string> = existsSync(mapPath) ? JSON.parse(readFileSync(mapPath, 'utf8')) : {};

const num = (s?: string) => { if (!s) return null; const m = s.replace(/,/g, '').match(/-?\d+(\.\d+)?/); return m ? Number(m[0]) : null; };
const PHONE = /(\+?52[\s-]?)?(\(?\d{2,3}\)?[\s.-]?)\d{3,4}[\s.-]?\d{4}/g;
const EMAIL = /[\w.+-]+@[\w-]+\.[\w.]+/g;
const ADDRESS = /(#\s?\d+|\bn[uú]m(ero)?\.?\s?\d+|\bno\.\s?\d+|\bint(erior)?\.?\s?\d+)/i;

const review: any[] = [];
const out = raw.map((r) => {
  const ebId: string = r.eb_id;
  if (!map[ebId]) map[ebId] = 'nv' + createHash('sha1').update('navarro:' + ebId).digest('hex').slice(0, 10);
  const id = map[ebId];
  const type = typeFromEb(r.details['Tipo']);
  const opLabel: string = r.ops[0]?.label || '';
  const op = /renta/i.test(opLabel) ? 'renta' : 'venta';
  const preventa = /preventa/i.test(opLabel) || /PRE-?VENTA/i.test(r.title);
  const priceTxt: string = r.ops[0]?.price || '';
  const price = num(priceTxt);
  const currency = /USD/.test(priceTxt) ? 'USD' : 'MXN';
  const perM2 = /m²/.test(priceTxt);
  const [colonia, city, state] = r.location.length >= 3 ? r.location : [r.location[0], r.location[1], r.location[2]];
  const zone = zoneFor(colonia || '', city || '');
  let description: string = r.description || '';
  const flags: string[] = [];
  if (PHONE.test(description) || EMAIL.test(description)) { flags.push('contacto-en-descripcion'); description = description.replace(PHONE, '[teléfono retirado]').replace(EMAIL, '[correo retirado]'); }
  if (ADDRESS.test(description)) flags.push('posible-domicilio');
  if (!r.cell) flags.push('sin-celda-publica');
  if (!type) flags.push('tipo-sin-mapear:' + r.details['Tipo']);
  if (flags.length) review.push({ id, ebId, slug: r.slug, flags });
  const f = r.features || {};
  const amen = Array.from(new Set((r.amenities as string[]).map(amenityKeyFromEb).filter(Boolean))) as string[];
  const m = extra[ebId] || {};
  const maint = r.details['Mantenimiento'];
  return {
    id, key: ebId, slug: r.slug, title: r.title.replace(/\s+/g, ' ').trim(),
    type: type?.slug || 'otros', op, preventa,
    price, currency, perM2, showPrice: price != null,
    beds: num(f['Recámaras']), baths: num(f['Baños']), halfBaths: num(f['Medios baños']), parking: num(f['Estacionamientos']),
    built: num(f['de construcción']), lot: num(f['de terreno']),
    floors: num(r.details['Pisos']), age: r.details['Antigüedad'] || null, condition: f['Condición'] || null,
    maintenance: maint ? (/incluido/i.test(maint) ? 'incluido' : num(maint)) : null,
    colonia: colonia || '', city: city || '', state: state || '', zone: zone?.slug || null, coloniaSlug: slugify(colonia || ''), citySlug: slugify(city || ''),
    cell: r.cell, // centro de celda pública (~2.2 km); nunca el punto real
    amenities: amen, amenitiesRaw: r.amenities,
    description,
    images: (r.images as string[]).slice(0, 40),
    updatedAt: m.updated_at || null, createdAt: m.created_at || null,
    // Capa comercial aprobada: vacía hasta que el equipo la confirme en el panel.
    credits: null as null | string[],
    status: 'published', source: 'easybroker', ownership: 'propia-publicada',
  };
});

writeFileSync('src/data/inventory.json', JSON.stringify(out));
writeFileSync(mapPath, JSON.stringify(map, null, 1));
writeFileSync('src/data/review-queue.json', JSON.stringify(review, null, 1));
writeFileSync('src/data/sync-log.json', JSON.stringify({ source: 'gruponavarro.mx (público, solo lectura)', importedAt: new Date().toISOString(), count: out.length, flagged: review.length }, null, 1));
console.log('inventario', out.length, 'revisión', review.length);
