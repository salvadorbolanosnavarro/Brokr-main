'use strict';
const test = require('node:test');
const assert = require('node:assert');
const app = require('../index.js');
const schema = require('zapier-platform-core/src/tools/schema');

const zFalso = (respuesta) => {
  const pedidos = [];
  return {
    pedidos,
    request: async (op) => { pedidos.push(op); return { data: typeof respuesta === 'function' ? respuesta(op) : respuesta }; },
  };
};

test('la definición pasa la validación oficial de Zapier', () => {
  assert.deepStrictEqual(schema.validateApp(schema.prepareApp(app)), []);
});

test('trigger de contactos pide los más recientes y regresa la lista', async () => {
  const z = zFalso({ contactos: [{ id: 'c1', nombre: 'Ana' }, { nombre: 'sin id' }] });
  const filas = await app.triggers.contacto_nuevo.operation.perform(z, { inputData: {} });
  assert.deepStrictEqual(filas, [{ id: 'c1', nombre: 'Ana' }]);
  assert.strictEqual(z.pedidos[0].url, 'https://api.cecilapp.co/v1/contactos');
  assert.strictEqual(z.pedidos[0].params.orden, 'recientes');
});

test('triggers de actualización usan un id que cambia con la fecha', async () => {
  const z = zFalso({ contactos: [{ id: 'c1', updated_at: '2026-12-03T10:00:00Z' }] });
  const [fila] = await app.triggers.contacto_actualizado.operation.perform(z, { inputData: {} });
  assert.strictEqual(fila.id, 'c1:2026-12-03T10:00:00Z');
  assert.strictEqual(fila.id_cecil, 'c1');
});

test('acción con id en la ruta lo saca del cuerpo', async () => {
  const z = zFalso({ id: 'c1', estatus: 'cita' });
  await app.creates.mover_etapa.operation.perform(z, { inputData: { id: 'c 1', estatus: 'cita', probabilidad: '' } });
  assert.strictEqual(z.pedidos[0].url, 'https://api.cecilapp.co/v1/contactos/c%201/etapa');
  assert.strictEqual(z.pedidos[0].method, 'POST');
  assert.deepStrictEqual(z.pedidos[0].body, { estatus: 'cita' });
});

test('búsqueda limita resultados y regresa arreglo', async () => {
  const z = zFalso({ propiedades: [{ id: 'p1' }] });
  const r = await app.searches.buscar_propiedad.operation.perform(z, { inputData: { q: 'Polanco' } });
  assert.deepStrictEqual(r, [{ id: 'p1' }]);
  assert.strictEqual(z.pedidos[0].params.q, 'Polanco');
  assert.strictEqual(z.pedidos[0].params.limite, 10);
});

test('la autenticación usa el OAuth de Cecil con el cliente fijo de Zapier', () => {
  const o = app.authentication.oauth2Config;
  assert.strictEqual(o.authorizeUrl.url, 'https://api.cecilapp.co/oauth/authorize');
  assert.strictEqual(o.authorizeUrl.params.client_id, 'zapier');
  assert.strictEqual(o.getAccessToken.url, 'https://api.cecilapp.co/oauth/token');
});

test('cada petición lleva la llave y se identifica como Zapier', () => {
  const r = app.beforeRequest[0]({ headers: {} }, {}, { authData: { access_token: 'cecil_sk_x' } });
  assert.strictEqual(r.headers.Authorization, 'Bearer cecil_sk_x');
  assert.strictEqual(r.headers['X-Cecil-Cliente'], 'zapier');
});
