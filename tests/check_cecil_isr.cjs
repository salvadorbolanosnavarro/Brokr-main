// Ejecuta calcISR() de isr.html (la calculadora real de la app) con un DOM y
// un Banxico de mentira, y regresa _isrData. tests/test_cecil_api_isr.py lo
// compara contra cecil_api/isr.py. Entrada (stdin): lista de escenarios
// {form:{id:valor}, inpc:{"AAAA-M":{valor,anio,mes,fallback}}, udis:{fecha:valor}}.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const html = fs.readFileSync(process.argv[2] || path.join(__dirname, '..', 'isr.html'), 'utf8');
const inicio = html.indexOf('<script>\n/* ═');
const fin = html.indexOf('</script>', inicio);
if (inicio < 0 || fin < 0) throw new Error('No encontré el script de la calculadora en isr.html');
const codigo = html.slice(inicio + '<script>'.length, fin);

async function correr(escenario) {
  const elementos = {};
  const el = (id) => {
    if (!(id in escenario.form) && !elementos[id]) return null;
    if (!elementos[id]) {
      const v = escenario.form[id];
      elementos[id] = { value: typeof v === 'boolean' ? '' : String(v), checked: v === true, style: {},
                        innerHTML: '', textContent: '', disabled: false, className: '' };
    }
    return elementos[id];
  };
  // calcISR siempre toca el botón.
  escenario.form['calc-btn'] = escenario.form['calc-btn'] || '';
  let capturado = null;
  const respuesta = (status, datos) => ({ ok: status === 200, status, json: async () => datos });
  const ctx = {
    console, Math, Date, JSON, Number, parseInt, parseFloat, isNaN, isFinite, Infinity, String, Object, Array, Error, Promise,
    window: {},
    document: { getElementById: el, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] },
    alert: (m) => { throw new Error('alert: ' + m); },
    fetch: async (url) => {
      let m = /\/api\/inpc\/(\d+)\/(\d+)$/.exec(url);
      if (m) {
        const d = escenario.inpc[`${Number(m[1])}-${Number(m[2])}`];
        return d ? respuesta(200, d) : respuesta(404, { detail: 'sin INPC' });
      }
      m = /\/api\/udis\/([\d-]+)$/.exec(url);
      if (m) return respuesta(200, { valor: escenario.udis[m[1]] });
      throw new Error('fetch inesperado: ' + url);
    },
  };
  vm.createContext(ctx);
  vm.runInContext(codigo, ctx);
  ctx.renderResult = (d) => { capturado = d; };
  await ctx.calcISR();
  if (!capturado) throw new Error('calcISR no produjo resultado');
  return capturado;
}

let entrada = '';
process.stdin.on('data', (c) => { entrada += c; });
process.stdin.on('end', async () => {
  const salida = [];
  for (const e of JSON.parse(entrada)) {
    try { salida.push(await correr(e)); } catch (err) { salida.push({ __error: String(err.message || err) }); }
  }
  process.stdout.write(JSON.stringify(salida, (k, v) => (v === Infinity ? 'Infinity' : v)));
});
