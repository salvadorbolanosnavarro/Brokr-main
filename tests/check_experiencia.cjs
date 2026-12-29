// La copia local pide sólo lo que cambió (lista-por-partes.js) y el buscador
// entiende lo escrito igual que el servidor (buscador-datos.js).
const assert = require('assert'), fs = require('fs'), path = require('path'), vm = require('vm');
const lee = f => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const seg = n => new Date(Date.UTC(2026, 0, 1) + n * 1000).toISOString();
function mundo(n, marca = true) {
  const w = { filas: Array.from({ length: n }, (_, i) => ({ id: 'c' + i, updated_at: seg(i), ...(marca ? { cambiado_en: seg(i) } : {}) })), bajadas: 0 };
  const orden = () => w.filas.slice().sort((a, b) => a.updated_at < b.updated_at ? 1 : -1);
  const fetch = async ruta => {
    const q = new URLSearchParams(ruta.split('?')[1]); let f = q.get('order') === 'id.asc' ? w.filas.slice().sort((a, b) => a.id < b.id ? -1 : 1) : orden();
    const desde = (q.get('cambiado_en') || '').replace('gte.', ''); if (desde) f = f.filter(c => c.cambiado_en >= desde);
    const total = f.length; f = f.slice(+q.get('offset'), +q.get('offset') + +q.get('limit'));
    if (q.get('select') === '*') w.bajadas += f.length; else f = f.map(c => ({ id: c.id }));
    return { ok: true, status: 200, json: async () => f.map(c => ({ ...c })), headers: { get: () => '0-0/' + total } };
  };
  const guardado = {}, ls = { getItem: k => guardado[k] ?? null, setItem(k, v) { guardado[k] = v; }, removeItem(k) { delete guardado[k]; } };
  ls.setItem('sb_user', '{"id":"u1"}');
  const win = { brokrSb: { fetch } };
  vm.runInNewContext(lee('lista-por-partes.js').replace(/= bkLista\(/g, '= window.bkLista('), { window: win, document: { getElementById: () => null, readyState: 'complete' }, localStorage: ls, sessionStorage: ls,
    setTimeout: () => 0, clearTimeout() {}, encodeURIComponent, Promise, Set, Map, Array, JSON, Number, Math, Error, Date, String });
  w.m = win.bkContactos; w.igual = f => assert.deepStrictEqual(Array.from(f, c => c.id), orden().map(c => c.id)); return w;
}
(async () => {
  let w = mundo(5000); w.igual(await w.m.traer()); assert.strictEqual(w.bajadas, 5000);
  w.bajadas = 0; w.igual(await w.m.traer()); assert(w.bajadas < 700, 'sin cambios: ' + w.bajadas);
  Object.assign(w.filas[10], { nombre: 'Nuevo nombre', cambiado_en: seg(9000), updated_at: seg(9000) });
  w.filas.push({ id: 'nuevo', updated_at: seg(9001), cambiado_en: seg(9001) }); w.filas.splice(200, 3);
  w.bajadas = 0; const f = await w.m.traer(); w.igual(f); assert(w.bajadas < 700);
  assert.strictEqual(f.find(c => c.id === 'c10').nombre, 'Nuevo nombre');
  // Dejó de ver unos y empezó a ver otros sin cambio reciente: lista completa.
  w.filas.splice(100, 5); w.filas.push(...Array.from({ length: 4 }, (_, i) => ({ id: 'viejo' + i, updated_at: seg(-i - 1), cambiado_en: seg(-i - 1) })));
  w.bajadas = 0; w.igual(await w.m.traer());
  // Una importación grande no cabe en la actualización corta.
  w.filas.forEach(c => { c.cambiado_en = seg(50000); }); w.igual(await w.m.traer());
  w = mundo(3000, false); await w.m.traer(); w.bajadas = 0; w.igual(await w.m.traer()); assert.strictEqual(w.bajadas, 3000);  // base sin la columna

  const c = { self: {}, postMessage() {} }; vm.runInNewContext(lee('buscador-datos.js') + '\nself.p=preparar;self.b=buscar;self.e=entender;', c);
  const { p, b, e } = c.self;
  p([[{ id: 1, nombre: 'José Peñaloza', telefono: '+52 555 010 1004', tipo: 'arrendador' }],
    [{ id: 'a', titulo: 'Casa', tipo: 'casa', operacion: 'venta', colonia: 'Altozano', precio: 2.8e6, recamaras: 3, estatus: 'activa', eb_public_id: 'EB-AB12' }, { id: 'b', titulo: 'Casa', tipo: 'casa', operacion: 'renta', colonia: 'Altozano', precio: 15000, estatus: 'activa' }, { id: 't', titulo: 'Terreno para casa', tipo: 'terreno', operacion: 'venta', colonia: 'Altozano', precio: 9e5, estatus: 'activa' }]]);
  const ids = q => Array.from(b(q, 5).inmuebles.filas, x => x.id).sort().join('');
  assert.strictEqual(ids('casa altozano menos de 3 millones'), 'a'); assert.strictEqual(ids('casas en renta hasta 20 mil'), 'b'); assert.strictEqual(ids('eb-ab12'), 'a'); assert.strictEqual(ids('terrenos'), 't');
  for (const q of ['penaloza', '5550101004', '555 010 1004', 'PEÑALOZA']) assert.strictEqual(b(q, 5).contactos.n, 1, q);
  assert.strictEqual(b('casa en alto', 5).completa, 'zano'); assert.strictEqual(b('altosano', 5).quiso, 'altozano');
  const r = e('entre 2 y 4.5 millones'); assert.deepStrictEqual([r.min, r.max], [2e6, 4.5e6]);
  for (const q of ['', '((', 'a|b', '\\', '%']) b(q, 5);
  console.log('ok');
})().catch(x => { console.error(x); process.exit(1); });
