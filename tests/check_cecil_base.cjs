// Búsqueda por palabras y ventanas de la app de iPhone (cecil-base.js).
const assert = require('assert'), fs = require('fs'), path = require('path'), vm = require('vm');
const src = fs.readFileSync(path.join(__dirname, '..', 'cecil-base.js'), 'utf8');
function carga(nativa) {
  const abiertas = [], oyentes = [];
  const w = { open: u => { abiertas.push(u); return {}; }, Capacitor: nativa ? { isNativePlatform: () => true } : undefined };
  const location = { href: 'capacitor://localhost/propiedades.html', protocol: 'capacitor:', host: 'localhost' };
  vm.runInNewContext(src, { window: w, location, URL, history: { length: 2, back: () => abiertas.push('atrás') }, document: { addEventListener: (_e, f) => oyentes.push(f) } });
  return { w, location, abiertas, oyentes };
}
const si = carga(false).w.bkCoincide;
const casa = ['Casa en VENTA dentro del Fracc. El Olivar, Altozano en Morelia', 'Altozano', null, 'casa', 'PV0249', 4000000];
for (const q of ['Olivar altozano', 'altozano olivar', 'OLIVAR, Altozano', 'olivár', '', 'pv0249', '4,000,000', 'casa olivar morelia', '  olivar  ']) assert(si(q, casa), q);
for (const q of ['olivar tres marias', 'null', 'terreno olivar']) assert(!si(q, casa), q);
assert(si('4431071004', ['Ana', '443 107 1004'])); assert(si('443 107 1004', ['Ana', '+52 4431071004'])); assert(!si('4431071005', ['Ana', '443 107 1004']));
assert(si('ana@correo.com', ['Ana', 'ana@correo.com'])); assert(si('peña', ['PEÑA LÓPEZ'])); assert(si('lopez jose', ['José Luis López']));

let a = carga(true);
a.w.open('ficha-manual.html', 'x'); assert.strictEqual(a.location.href, 'capacitor://localhost/ficha-manual.html'); assert.deepStrictEqual(a.abiertas, []);
a = carga(true); a.w.open('https://wa.me/52443', '_blank'); assert.deepStrictEqual(a.abiertas, ['https://wa.me/52443']); assert.strictEqual(a.w.open(''), null);
const liga = h => { let quitado = false; a.oyentes[0]({ target: { closest: () => ({ getAttribute: () => h, removeAttribute: () => { quitado = true; } }) } }); return quitado; };
assert(liga('propiedades.html?id=1')); assert(!liga('https://easybroker.com')); assert(!liga('tel:443'));
a = carga(true); a.w.close(); assert.deepStrictEqual(a.abiertas, ['atrás']);
a = carga(false); a.w.open('ficha-manual.html'); assert.deepStrictEqual(a.abiertas, ['ficha-manual.html']); assert.strictEqual(a.oyentes.length, 0);
console.log('ok');
