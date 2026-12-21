// Asistente determinista sobre datos públicos. No usa modelo de lenguaje todavía (capa opcional pendiente de llave).
// Solo conoce: (1) la ficha pública activa, validada aquí contra el inventario, y (2) el catálogo público.
// Nunca entrega dirección exacta, propietarios, comisiones, llaves, notas internas ni teléfonos internos.
import { json, clientTag, limited, sameOrigin, type Env } from '../_lib/http.ts';
import { LISTINGS, byId, toPublic, type Listing } from '../../src/lib/data.ts';
import { parseNatural, search, filtersToParams } from '../../src/lib/search.ts';
import { AMENITIES, ZONES, norm } from '../../src/lib/taxonomy.ts';
import { money, area } from '../../src/lib/format.ts';

const WA = 'https://wa.me/524434101638';
type L = 'es' | 'en';
const P = (lang: L, p: string) => (lang === 'en' ? '/en' : '') + p;
const card = (l: Listing, lang: L) => ({ id: l.id, url: P(lang, '/property/' + l.slug), title: l.title, price: l.perM2 ? (money(l.price, l.currency, lang) + ' /m²') : money(l.price, l.currency, lang) });
const waLink = (lang: L, l?: Listing) => WA + '?text=' + encodeURIComponent(l ? (lang === 'es' ? `Hola, me interesa ${l.title} (${l.key}).` : `Hi, I'm interested in ${l.title} (${l.key}).`) : (lang === 'es' ? 'Hola, quiero información.' : 'Hi, I would like information.'));

const FORBIDDEN = /\b(direccion exacta|domicilio|numero exterior|calle exacta|ubicacion exacta|coordenadas|exact address|street address|dueno|duena|propietari[oa]s?|owner|comision|commission|llaves?|keys?|nota(s)? interna|internal note|telefono del (dueno|propietario|asesor)|contrasena|password|api key|token)\b/;

function aboutListing(l: Listing, t: string, lang: L) {
  const es = lang === 'es';
  const out: string[] = [];
  const has = (re: RegExp) => re.test(t);
  if (has(/\b(precio|cuesta|cuanto|vale|price|cost|how much)\b/)) out.push(es ? `El precio publicado es ${money(l.price, l.currency, lang)}${l.perM2 ? ' por m²' : ''}${l.op === 'renta' ? ' al mes' : ''}.` : `The listed price is ${money(l.price, l.currency, lang)}${l.perM2 ? ' per m²' : ''}${l.op === 'renta' ? ' per month' : ''}.`);
  if (has(/\b(recamara|recamaras|habitacion|cuartos|bedroom|bedrooms)\b/) && !has(/planta baja|ground floor/)) out.push(l.beds != null ? (es ? `Tiene ${l.beds} recámara${l.beds === 1 ? '' : 's'}.` : `It has ${l.beds} bedroom${l.beds === 1 ? '' : 's'}.`) : (es ? 'La ficha no indica recámaras.' : 'The listing does not state bedrooms.'));
  if (has(/\b(bano|banos|bathroom|bathrooms)\b/)) out.push(l.baths != null ? (es ? `Tiene ${l.baths} baño${l.baths === 1 ? '' : 's'}${l.halfBaths ? ` y ${l.halfBaths} medio${l.halfBaths === 1 ? '' : 's'} baño${l.halfBaths === 1 ? '' : 's'}` : ''}.` : `It has ${l.baths} bathroom${l.baths === 1 ? '' : 's'}${l.halfBaths ? ` and ${l.halfBaths} half bath${l.halfBaths === 1 ? '' : 's'}` : ''}.`) : (es ? 'La ficha no indica baños.' : 'The listing does not state bathrooms.'));
  if (has(/\b(m2|metros|superficie|tamano|construccion|terreno|size|area|sqm|lot)\b/)) out.push(es ? `Construcción: ${l.built ? area(l.built) : 'no indicada'}. Terreno: ${l.lot ? area(l.lot) : 'no indicado'}.` : `Built: ${l.built ? area(l.built) : 'not stated'}. Lot: ${l.lot ? area(l.lot) : 'not stated'}.`);
  if (has(/\b(estacionamiento|cochera|autos|carros|parking|garage)\b/)) out.push(l.parking != null ? (es ? `Tiene ${l.parking} lugar${l.parking === 1 ? '' : 'es'} de estacionamiento.` : `It has ${l.parking} parking space${l.parking === 1 ? '' : 's'}.`) : (es ? 'La ficha no indica estacionamiento.' : 'Parking is not stated.'));
  if (has(/\b(mantenimiento|cuota|hoa|maintenance)\b/)) out.push(l.maintenance === 'incluido' ? (es ? 'El mantenimiento está incluido según la ficha.' : 'Maintenance is included per the listing.') : typeof l.maintenance === 'number' ? (es ? `Mantenimiento publicado: ${money(l.maintenance, 'MXN', lang)} al mes.` : `Listed maintenance: ${money(l.maintenance, 'MXN', lang)} per month.`) : (es ? 'La ficha no indica cuota de mantenimiento; la confirmamos con el asesor.' : 'Maintenance fee is not stated; an advisor can confirm.'));
  if (has(/\b(mascota|mascotas|perro|perros|gato|gatos|pet|pets|dog|dogs|cat|cats)\b/)) out.push(l.amenities.includes('mascotas') ? (es ? 'La ficha indica que se permiten mascotas. Conviene confirmar el reglamento interno.' : 'The listing says pets are allowed. It is worth confirming community rules.') : l.amenities.includes('sin-mascotas') ? (es ? 'La ficha indica que no se aceptan mascotas.' : 'The listing says no pets.') : (es ? 'La ficha no dice si se permiten mascotas. Un jardín no implica permiso; lo confirmamos con el asesor.' : 'The listing does not say whether pets are allowed. A garden does not imply permission; an advisor can confirm.'));
  if (has(/\b(credito|creditos|infonavit|fovissste|hipoteca|hipotecario|bancario|mortgage|loan|financing)\b/)) out.push(l.credits?.length ? (es ? `Créditos confirmados: ${l.credits.join(', ')}.` : `Confirmed financing: ${l.credits.join(', ')}.`) : (es ? 'Todavía no tenemos confirmado qué créditos acepta esta propiedad. ¿Quieres que lo consultemos por WhatsApp?' : 'We have not yet confirmed which mortgage types this property accepts. Shall we check over WhatsApp?'));
  if (has(/\b(donde|ubicacion|zona|colonia|where|location|neighborhood)\b/)) out.push(es ? `Está en ${l.colonia}, ${l.city}. En el mapa mostramos una zona aproximada; la ubicación exacta se comparte al confirmar una visita.` : `It is in ${l.colonia}, ${l.city}. The map shows an approximate area; the exact location is shared when a visit is confirmed.`);
  if (has(/\b(amenidades|amenidad|incluye|tiene|caracteristicas|features|amenities)\b/) && !out.length) {
    const a = l.amenities.map(k => AMENITIES[k]?.[lang]).filter(Boolean).slice(0, 10);
    out.push(a.length ? (es ? `Según la ficha: ${a.join(', ')}.` : `Per the listing: ${a.join(', ')}.`) : (es ? 'La ficha no detalla amenidades.' : 'The listing does not list amenities.'));
  }
  for (const [k, v] of Object.entries(AMENITIES)) {
    if (['mascotas', 'sin-mascotas'].includes(k)) continue;
    if (new RegExp(`\\b${norm(v[lang]).split(' ')[0]}\\b`).test(t) && v[lang].length > 4 && !out.some(o => o.includes(v[lang]))) {
      out.push(l.amenities.includes(k) ? (es ? `Sí: la ficha indica “${v.es}”.` : `Yes: the listing shows “${v.en}”.`) : (es ? `La ficha no indica “${v.es}”; lo confirmamos con el asesor.` : `The listing does not show “${v.en}”; an advisor can confirm.`));
      if (out.length > 4) break;
    }
  }
  if (has(/\b(disponible|sigue|available|still)\b/)) out.push(es ? 'Está publicada como disponible. Confirmamos la disponibilidad con el asesor antes de cualquier visita.' : 'It is listed as available. We confirm availability with the advisor before any visit.');
  return out;
}

export const onRequestPost: PagesFunction<Env> = async ({ request, env }) => {
  if (!sameOrigin(request)) return json({ error: 'forbidden' }, 403);
  if (await limited(env, 'asst', await clientTag(request, env), 40, 600)) return json({ error: 'rate' }, 429);
  let d: any; try { d = await request.json(); } catch { return json({ error: 'bad' }, 400); }
  const lang: L = d?.lang === 'en' ? 'en' : 'es'; const es = lang === 'es';
  const q = typeof d?.q === 'string' ? d.q.slice(0, 500) : ''; if (!q.trim()) return json({ error: 'empty' }, 400);
  const t = norm(q);
  // Validación en servidor: solo se acepta un ID del inventario público vigente.
  const l = typeof d?.listing === 'string' ? byId.get(d.listing) : undefined;
  const actions: { label: string; href: string }[] = [];

  if (FORBIDDEN.test(t)) {
    return json({ text: es ? 'Esa información no la compartimos por este medio para proteger a propietarios y clientes. Si te interesa, podemos coordinar una visita y el asesor te dará los detalles que correspondan.' : 'We do not share that information here to protect owners and clients. If you are interested, we can arrange a visit and the advisor will share what applies.',
      actions: l ? [{ label: es ? 'Solicitar visita' : 'Request a visit', href: P(lang, '/agendar/' + l.slug) }, { label: 'WhatsApp', href: waLink(lang, l) }] : [{ label: 'WhatsApp', href: waLink(lang) }] });
  }
  if (/\b(agendar|agenda|visita|visitar|ver la casa|cita|schedule|visit|tour|showing)\b/.test(t)) {
    return json({ text: es ? (l ? 'Puedo llevarte al formulario de visita. La cita queda pendiente hasta que un asesor la confirme; no se agenda nada sin tu confirmación.' : 'Dime qué inmueble quieres visitar o ábrelo y pídemelo desde su ficha.') : (l ? 'I can take you to the visit form. The appointment stays pending until an advisor confirms it; nothing is booked without your confirmation.' : 'Tell me which property you want to visit, or open it and ask me from its page.'),
      actions: l ? [{ label: es ? 'Solicitar visita' : 'Request a visit', href: P(lang, '/agendar/' + l.slug) }, { label: 'WhatsApp', href: waLink(lang, l) }] : [{ label: es ? 'Ver propiedades' : 'Browse', href: P(lang, '/propiedades') }] });
  }
  if (/\b(asesor|humano|persona|llamar|advisor|human|agent|call me)\b/.test(t)) {
    return json({ text: es ? 'Claro. Puedes escribirnos por WhatsApp y te atiende un asesor en horario de oficina.' : 'Sure. Message us on WhatsApp and an advisor will reply during office hours.', actions: [{ label: 'WhatsApp', href: waLink(lang, l) }] });
  }
  if (/\b(vender|vendo|valuar|cuanto vale mi|sell my|value my)\b/.test(t)) {
    return json({ text: es ? 'Si quieres vender o conocer el valor de tu propiedad, déjanos sus datos y un asesor prepara una opinión de valor.' : 'If you want to sell or know your property’s value, leave its details and an advisor will prepare an opinion of value.', actions: [{ label: es ? '¿Cuánto vale mi propiedad?' : 'What is my home worth?', href: P(lang, '/cuanto-vale-mi-propiedad') }, { label: es ? 'Vender' : 'Sell', href: P(lang, '/vender') }] });
  }

  // 1) Preguntas sobre la ficha activa
  if (l) {
    const ans = aboutListing(l, t, lang);
    const wantsSearch = /\b(busco|buscar|otras|otra|similares|parecidas|opciones|looking for|other|similar|alternatives)\b/.test(t);
    if (ans.length && !wantsSearch) {
      const credit = ans.some(a => a.includes('WhatsApp?'));
      return json({ text: ans.join(' '), actions: [credit ? { label: es ? 'Consultar por WhatsApp' : 'Ask on WhatsApp', href: waLink(lang, l) } : { label: es ? 'Solicitar visita' : 'Request a visit', href: P(lang, '/agendar/' + l.slug) }, { label: es ? 'Ver ficha' : 'View listing', href: P(lang, '/property/' + l.slug) }] });
    }
    if (wantsSearch && !parseNatural(q, lang).understood.length) {
      const sim = LISTINGS.filter(x => x.id !== l.id && x.op === l.op && x.type === l.type && (x.zone === l.zone || !l.zone) && x.price && l.price && Math.abs(x.price - l.price) / l.price < 0.3).slice(0, 4);
      if (sim.length) return json({ text: es ? 'Estas son similares por tipo, zona y precio:' : 'These are similar by type, area and price:', results: sim.map(x => card(x, lang)) });
    }
  }

  // 2) Búsqueda en el catálogo público
  const nl = parseNatural(q, lang);
  if (nl.understood.length) {
    const pub = LISTINGS.map(toPublic);
    let r = search(pub, nl.filters, 4);
    let relaxed = '';
    if (!r.total && nl.filters.amen?.length) { const f2 = { ...nl.filters, amen: nl.filters.amen.filter(a => a !== 'mascotas') }; const r2 = search(pub, f2, 4); if (r2.total) { r = r2; relaxed = es ? ' Ninguna ficha marca mascotas con esos criterios; te muestro las que cumplen lo demás.' : ' No listing marks pets with those criteria; here are the ones matching the rest.'; } }
    const href = P(lang, '/propiedades') + '?' + filtersToParams(nl.filters).toString();
    const head = es ? `Entendí: ${nl.understood.join(' · ')}.` : `I understood: ${nl.understood.join(' · ')}.`;
    const body = r.total ? (es ? ` Encontré ${r.total} ${r.total === 1 ? 'opción' : 'opciones'}.` : ` I found ${r.total} option${r.total === 1 ? '' : 's'}.`) : (es ? ' No encontré opciones con todo eso. Prueba ampliar presupuesto o zona.' : ' No matches for all of that. Try widening budget or area.');
    return json({ text: head + body + relaxed + (nl.pending.length ? ' ' + nl.pending.join(' ') : ''), results: r.items.map(x => card(byId.get(x.id)!, lang)),
      actions: [{ label: es ? 'Ver todos y ajustar filtros' : 'See all and refine', href }, { label: 'WhatsApp', href: waLink(lang) }] });
  }
  if (/\b(credito|creditos|infonavit|fovissste|hipoteca|hipotecario|mortgage|loan|financing)\b/.test(t)) {
    return json({ text: es ? 'Los créditos que acepta cada propiedad se confirman ficha por ficha y todavía no tenemos ninguno confirmado. Abre la propiedad que te interesa y pregúntame, o calcula tu mensualidad con la calculadora de hipoteca.' : 'Accepted financing is confirmed listing by listing, and none is confirmed yet. Open the property you like and ask me, or estimate payments with the mortgage calculator.',
      actions: [{ label: es ? 'Calculadora de hipoteca' : 'Mortgage calculator', href: P(lang, '/calculadoras/hipoteca') }, { label: 'WhatsApp', href: waLink(lang) }] });
  }
  if (/\b(zona|zonas|colonia|colonias|donde vivir|areas|neighborhoods)\b/.test(t)) {
    return json({ text: es ? `Trabajamos sobre todo en ${ZONES.slice(0, 6).map(z => z.name).join(', ')} y más. Puedes compararlas en Explora Morelia.` : `We mainly work in ${ZONES.slice(0, 6).map(z => z.name).join(', ')} and more. Compare them in Explore Morelia.`, actions: [{ label: es ? 'Explora Morelia' : 'Explore Morelia', href: P(lang, '/zonas') }] });
  }
  return json({ text: es ? (l ? `Puedo responder lo que dice la ficha de “${l.title}”: precio, superficie, recámaras, baños, estacionamiento, mascotas, mantenimiento o créditos. También puedo buscar opciones: por ejemplo, “casa en Altozano hasta 6 millones con jardín”.` : 'Puedo buscar propiedades por ti. Escribe, por ejemplo: “casa en Altozano hasta 6 millones con jardín” o “departamento en renta en Tres Marías”.') : (l ? `I can answer what the listing for “${l.title}” says: price, size, bedrooms, bathrooms, parking, pets, maintenance or financing. I can also search: e.g. “house in Altozano up to 6 million with garden”.` : 'I can search properties for you. Try: “house in Altozano up to 6 million with garden” or “apartment for rent in Tres Marías”.') });
};
export const onRequest: PagesFunction<Env> = () => json({ error: 'Método no permitido' }, 405, { Allow: 'POST' });
