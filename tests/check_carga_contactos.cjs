// Carga de contactos (lista-por-partes.js) y páginas en paralelo de Cecil.
// Uso: node tests/check_carga_contactos.cjs <archivo con PAGINAS_EN_PARALELO>
const assert = require('assert'), fs = require('fs'), path = require('path'), vm = require('vm');
const codigo = fs.readFileSync(path.join(__dirname, '..', 'lista-por-partes.js'), 'utf8');
function servidor(n, op = {}) {
  const filas = Array.from({ length: n }, (_, i) => ({ id: 'c' + i }));
  const s = { filas, pedidas: 0, juntas: 0, max: 0 };
  s.fetch = async (ruta, init) => {
    const q = new URLSearchParams(ruta.split('?')[1]), o = +q.get('offset'), l = +q.get('limit');
    s.pedidas++; s.max = Math.max(s.max, ++s.juntas);
    const pag = filas.slice(o, o + l), total = filas.length;
    if (op.mover && o === 0 && s.pedidas === 1) filas.unshift(filas.splice(op.mover, 1)[0]);
    await new Promise(r => setTimeout(r, 2)); s.juntas--;
    if (op.falla && o >= op.falla) return { ok: false, status: 500, headers: { get: () => null } };
    const cuenta = !op.sinTotal && init && init.headers && init.headers.Prefer === 'count=exact';
    return { ok: true, status: 200, json: async () => pag, headers: { get: () => '0-0/' + (cuenta ? total : '*') } };
  };
  return s;
}
function modulo(s) {
  const nada = { getItem: () => null, setItem() {}, removeItem() {} };
  const w = { brokrSb: { fetch: s.fetch } };
  w.bkLista = null; vm.runInNewContext(codigo.replace(/= bkLista\(/g, '= window.bkLista('), { window: w, document: { getElementById: () => null, readyState: 'complete' }, localStorage: nada, sessionStorage: nada, setTimeout: () => 0, clearTimeout() {}, Promise, Set, Array, JSON, Number, Math, Error });
  w.bkContactos.w = w; return w.bkContactos;
}
const unicos = f => new Set(f.map(c => c.id)).size;
(async () => {
  for (const n of [0, 5, 1000, 1001, 2000, 16181]) for (const sinTotal of [false, true]) {
    const s = servidor(n, { sinTotal }), m = modulo(s);
    assert.match(m.aviso('contactos'), /Cargando contactos/);  // nunca «no hay» antes de saberlo
    let primera = 0; const f = await m.traer(p => { primera = p.length; });
    assert.strictEqual(f.length, n); assert.strictEqual(unicos(f), n);
    assert.deepStrictEqual(Array.from(f, c => c.id), s.filas.map(c => c.id));
    assert.strictEqual(m.aviso('contactos'), '');
    if (n > 1000) assert.strictEqual(primera, 1000);
    if (n > 5000 && !sinTotal) assert.strictEqual(s.max, 5);
  }
  let s = servidor(16181, { mover: 9500 });
  assert.strictEqual(unicos(await modulo(s).traer()), 16181);
  s = servidor(16181, { falla: 5000 }); let m = modulo(s);
  await assert.rejects(m.traer(), /500/); assert.match(m.aviso('contactos'), /No se pudieron cargar/); assert.strictEqual(m.completo(), false);
  // Inmuebles: primera petición de 100, las demás de 1000
  for (const n of [0, 5, 100, 101, 1100, 1101, 1966, 5000]) for (const sinTotal of [false, true]) {
    const s = servidor(n, { sinTotal }), i = modulo(s).w.bkInmuebles;
    let primera = 0, abrio = 0;
    assert.strictEqual(i.esperar(() => { abrio++; }), true);  // «Editar» espera a los datos nuevos
    const f = await i.traer(p => { primera = p.length; });
    assert.deepStrictEqual(Array.from(f, c => c.id), s.filas.map(c => c.id));
    if (n > 100) assert.strictEqual(primera, 100);
    await new Promise(r => setTimeout(r, 1)); assert.strictEqual(i.esperar(() => {}), false);
  }
  // sbRestAll de Cecil
  const cuerpo = fs.readFileSync(process.argv[2], 'utf8');
  const todo = new Function('sbApi', 'sbRest', 'path', 'params', 'pageSize', 'max', 'return (async () => {' + cuerpo + '})()');
  for (const n of [0, 5, 1000, 1001, 2000, 16181]) for (const sinTotal of [false, true]) {
    const s = servidor(n, { sinTotal });
    const f = await todo(s.fetch, async r => (await s.fetch(r)).json(), 'x', new URLSearchParams(), 1000, 100000);
    assert.deepStrictEqual(f.map(c => c.id), s.filas.map(c => c.id));
  }
  console.log('ok');
})().catch(e => { console.error(e); process.exit(1); });
