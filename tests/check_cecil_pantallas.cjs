const assert = require('node:assert/strict');
global.window = { addEventListener() {} };
global.document = { addEventListener() {} };
require('../scripts/cecil_pantallas.js');
const V = window.CecilVistas, ahora = new Date(2027, 0, 1, 15, 0);
const t = (id, d, h, extra) => ({ id, titulo: id, fecha_entrega: d && new Date(2027, 0, d, h).toISOString(), ...extra });

// Inicio: the next appointment first; hundreds of old tasks never push today's out.
const viejas = Array.from({ length: 368 }, (_, i) => t('vieja' + i, -1 - i, 10));
let v = V.repartir([...viejas, t('firma', 1, 18), t('visita', 1, 17), t('llamada', 1, 9), t('gasto', 1, 12, { sin_hora: true }), t('suelta', null)], ahora);
assert.equal(v.foco.id, 'visita'); assert.equal(v.sigue.id, 'firma');
assert.deepEqual(v.otras.map(x => x.id), ['llamada', 'gasto', 'suelta']);
assert.equal(v.total, 3); assert.equal(v.vencidas, 368);
v = V.repartir([t('lejos', 20, 10), t('hoy', 1, 9)], ahora);
assert.equal(v.foco.id, 'hoy'); assert.equal(v.sigue.id, 'lejos');
assert.equal(V.repartir(viejas, ahora).foco, null);
assert.equal(V.repartir([t('sinhora', 1, 9, { sin_hora: true })], ahora).vencidas, 0); // today without time is not late
assert.equal(V.repartir([t('x', 1, 17, { completada: true })], ahora).foco, null);

// The appointment agreed in a chat.
const m = (direction, body, min = 10) => ({ direction, body, sender: direction === 'in' ? 'contacto' : 'ia', created_at: new Date(ahora - min * 60000).toISOString() });
const cita = (...ms) => { const c = V.citaDe(ms, ahora); return c && `${c.getDate()}/${c.getMonth() + 1} ${c.getHours()}:${String(c.getMinutes()).padStart(2, '0')}`; };
assert.equal(cita(m('in', '¿Puedo verla hoy?'), m('out', 'Tengo espacio a las 5.'), m('in', 'Sí, por favor')), '1/1 17:00');
assert.equal(cita(m('in', 'Mañana a las 11:30 puedo')), '2/1 11:30');
assert.equal(cita(m('in', 'El lunes a las 10 de la mañana')), '4/1 10:00');
assert.equal(cita(m('in', 'El 15 de enero a las 4 pm')), '15/1 16:00');
assert.equal(cita(m('out', '¿Mañana a las 5?')), null);                       // nobody answered
assert.equal(cita(m('in', 'hoy'), m('out', 'a las 5'), m('in', 'No puedo')), null);
assert.equal(cita(m('in', 'Hoy a las 9 de la mañana')), null);                 // already past
assert.equal(cita(m('in', 'Cuesta 5 millones y tiene 3 recámaras')), null);
assert.equal(cita(m('in', 'Llego a las 5')), null);                            // no day: nothing is guessed

// Directory: alphabetical with letters, accents together, numbers at the end; a search keeps its own order.
const d = V.directorio([{ nombre: 'Óscar' }, { nombre: '443 123' }, { nombre: 'ana' }, { nombre: 'Omar' }, { nombre: 'Álvaro' }], false);
assert.deepEqual(d.map(c => c.nombre), ['Álvaro', 'ana', 'Omar', 'Óscar', '443 123']);
assert.deepEqual(d.map(c => c._cxLetra || ''), ['A', '', 'O', '', '#']);
assert.deepEqual(V.directorio([{ nombre: 'b' }, { nombre: 'a' }], true).map(c => c.nombre), ['b', 'a']);
const raros = V.directorio([{ nombre: '? WhatsApp' }, { nombre: '?AlondrA?' }, { nombre: '🏠 Casas' }, { nombre: '' }, { nombre: 'Zoe' }], false);
assert.equal(raros[0].nombre, 'Zoe');
assert.deepEqual(raros.map(c => c._cxLetra || ''), ['Z', '#', '', '', '']);
