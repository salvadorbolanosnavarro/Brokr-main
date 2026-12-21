import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseNatural, matches, parseFilters, filtersToParams } from '../../src/lib/search.ts';
import { monthlyPayment } from '../../src/lib/mortgage.ts';

test('frase de ejemplo del documento', () => {
  const r = parseNatural('Busco casa en Altozano hasta 6 millones, con jardín para mis perros y recámara en planta baja, cerca del Tec', 'es');
  assert.deepEqual(r.filters.tipo, ['casas', 'casas-en-condominio']);
  assert.deepEqual(r.filters.zona, ['altozano']);
  assert.equal(r.filters.max, 6_000_000);
  assert.ok(r.filters.amen?.includes('jardin'));
  assert.ok(r.filters.amen?.includes('recamara-pb'));
  assert.ok(r.filters.amen?.includes('mascotas'), 'mascotas se pide explícitamente, no se deduce del jardín');
  assert.ok(r.pending.some(p => /tec/i.test(p)), 'cercanía queda pendiente, sin trayectos inventados');
});

test('un jardín no implica mascotas', () => {
  const r = parseNatural('casa con jardín en Tres Marías', 'es');
  assert.ok(!r.filters.amen?.includes('mascotas'));
});

test('renta y presupuesto en miles', () => {
  const r = parseNatural('departamento en renta hasta 20 mil', 'es');
  assert.equal(r.filters.op, 'renta'); assert.deepEqual(r.filters.tipo, ['departamentos']); assert.equal(r.filters.max, 20_000);
});

test('inglés', () => {
  const r = parseNatural('house for sale up to 5 million with 3 bedrooms', 'en');
  assert.equal(r.filters.op, 'venta'); assert.equal(r.filters.max, 5_000_000); assert.equal(r.filters.rec, 3);
});

test('filtros ida y vuelta por URL', () => {
  const f = parseFilters(new URLSearchParams('op=venta&tipo=casas&zona=altozano&max=6000000&rec=3&amen=jardin'));
  assert.deepEqual(parseFilters(filtersToParams(f)), f);
});

const base = { id: 'nv0000000000', key: 'EB-X', slug: 'x', title: 'Casa', type: 'casas', op: 'venta' as const, preventa: false, price: 5_000_000, currency: 'MXN', perM2: false,
  beds: 3, baths: 2, halfBaths: null, parking: 2, built: 200, lot: 250, colonia: 'Altozano', city: 'Morelia', state: 'Michoacán', zone: 'altozano', cell: [19.65, -101.17] as [number, number], amenities: ['jardin'], image: '' };

test('matches: precio, recámaras, amenidades y precio por m²', () => {
  assert.ok(matches(base, { max: 6_000_000, rec: 3, amen: ['jardin'] }));
  assert.ok(!matches(base, { max: 4_000_000 }));
  assert.ok(!matches(base, { amen: ['mascotas'] }));
  assert.ok(!matches({ ...base, perM2: true }, { max: 6_000_000 }), 'un precio por m² no se compara con presupuesto total');
});

test('hipoteca: amortización francesa', () => {
  // 1,000,000 a 10% anual, 20 años ≈ 9,650.22 al mes
  assert.ok(Math.abs(monthlyPayment(1_000_000, 10, 20) - 9650.22) < 0.5);
  assert.ok(Math.abs(monthlyPayment(1_200_000, 0, 10) - 10_000) < 0.01);
});
