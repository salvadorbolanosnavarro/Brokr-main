'use strict';
// App de Zapier de Cecil. No define nada a mano: arma triggers, acciones y
// búsquedas desde catalogo.json, que se exporta del catálogo único de la API
// (python -m cecil_api.zapier_export). Cada acción respeta los permisos de la
// cuenta conectada en Cecil, incluidos los de su empresa.
const catalogo = require('./catalogo.json');

const BASE = process.env.CECIL_API_URL || 'https://api.cecilapp.co';
const MUESTRA_ID = '00000000-0000-0000-0000-000000000000';

const TIPOS = { string: 'string', integer: 'integer', number: 'number', boolean: 'boolean', array: 'string' };

const campoZapier = (c) => {
  const campo = {
    key: c.clave,
    label: c.clave.replace(/_/g, ' ').replace(/^./, (l) => l.toUpperCase()),
    helpText: c.descripcion || undefined,
    type: TIPOS[c.tipo] || 'string',
    required: !!c.requerido,
  };
  if (c.tipo === 'array') campo.list = true;
  if (c.opciones) campo.choices = c.opciones;
  if (c.defecto !== null && c.defecto !== undefined && typeof c.defecto !== 'object') campo.default = String(c.defecto);
  return campo;
};

// Sustituye {id} en la ruta con los datos y los quita del resto.
const armarRuta = (ruta, datos) => {
  const resto = Object.assign({}, datos);
  const url = ruta.replace(/{(\w+)}/g, (_, k) => {
    const v = resto[k];
    delete resto[k];
    if (v === undefined || v === null || v === '') throw new Error(`Falta ${k}.`);
    return encodeURIComponent(String(v));
  });
  return { url: BASE + url, resto };
};

const limpiar = (datos) => {
  const salida = {};
  Object.keys(datos || {}).forEach((k) => {
    const v = datos[k];
    if (v !== undefined && v !== null && v !== '') salida[k] = Array.isArray(v) ? v.join(',') : v;
  });
  return salida;
};

const pedir = async (z, def, datos) => {
  const { url, resto } = armarRuta(def.ruta, datos);
  const op = { url, method: def.metodo };
  if (def.metodo === 'GET' || def.metodo === 'DELETE') op.params = limpiar(resto);
  else op.body = Object.fromEntries(Object.entries(resto).filter(([, v]) => v !== undefined && v !== null && v !== ''));
  const r = await z.request(op);
  return r.data;
};

const elementos = (datos, lista) => {
  if (Array.isArray(datos)) return datos;
  if (datos && lista && Array.isArray(datos[lista])) return datos[lista];
  return [];
};

const trigger = (def) => ({
  key: def.clave,
  noun: def.etiqueta,
  display: { label: def.etiqueta, description: def.descripcion },
  operation: {
    perform: async (z) => {
      const filas = elementos(await pedir(z, def, def.args || {}), def.lista);
      // Un id que cambia con la fecha de cambio hace que Zapier vea cada
      // actualización como un elemento nuevo (y no repita los ya vistos).
      return filas.filter((f) => f && f.id).map((f) =>
        def.id_compuesto ? Object.assign({}, f, { id: `${f.id}:${f[def.id_compuesto] || ''}`, id_cecil: f.id }) : f);
    },
    sample: { id: MUESTRA_ID },
  },
});

const accion = (def) => ({
  key: def.clave,
  noun: def.etiqueta,
  display: { label: def.etiqueta, description: def.descripcion },
  operation: {
    inputFields: def.campos.map(campoZapier),
    perform: async (z, bundle) => {
      const datos = await pedir(z, def, bundle.inputData);
      return datos && typeof datos === 'object' && !Array.isArray(datos) ? datos : { resultado: datos };
    },
    sample: { id: MUESTRA_ID },
  },
});

const busqueda = (def) => ({
  key: def.clave,
  noun: def.etiqueta,
  display: { label: def.etiqueta, description: def.descripcion },
  operation: {
    inputFields: def.campos.map(campoZapier),
    perform: async (z, bundle) => elementos(await pedir(z, def, Object.assign({}, def.args, bundle.inputData, { limite: 10 })), def.lista),
    sample: { id: MUESTRA_ID },
  },
});

const autenticacion = {
  type: 'oauth2',
  oauth2Config: {
    authorizeUrl: {
      url: `${BASE}/oauth/authorize`,
      params: {
        client_id: 'zapier',
        state: '{{bundle.inputData.state}}',
        redirect_uri: '{{bundle.inputData.redirect_uri}}',
        response_type: 'code',
        scope: 'leer escribir',
      },
    },
    getAccessToken: {
      url: `${BASE}/oauth/token`,
      method: 'POST',
      headers: { 'content-type': 'application/x-www-form-urlencoded', accept: 'application/json' },
      body: {
        code: '{{bundle.inputData.code}}',
        client_id: 'zapier',
        redirect_uri: '{{bundle.inputData.redirect_uri}}',
        grant_type: 'authorization_code',
      },
    },
    autoRefresh: false,
  },
  test: { url: `${BASE}/v1/yo` },
  connectionLabel: '{{cuenta.nombre}} · {{cuenta.email}}',
};

const conLlave = (request, z, bundle) => {
  if (bundle.authData && bundle.authData.access_token) {
    request.headers.Authorization = `Bearer ${bundle.authData.access_token}`;
  }
  request.headers['X-Cecil-Cliente'] = 'zapier';
  return request;
};

const errores = (response, z) => {
  if (response.status >= 400) {
    const datos = response.json || {};
    const mensaje = (datos && (datos.error || datos.error_description)) || `Cecil respondió ${response.status}`;
    if (response.status === 401) throw new z.errors.RefreshAuthError(mensaje);
    throw new z.errors.Error(mensaje, 'cecil_' + response.status, response.status);
  }
  return response;
};

const porClave = (lista, armar) => Object.fromEntries(lista.map((d) => [d.clave, armar(d)]));

module.exports = {
  version: require('./package.json').version,
  platformVersion: require('zapier-platform-core').version,
  authentication: autenticacion,
  beforeRequest: [conLlave],
  afterResponse: [errores],
  triggers: porClave(catalogo.triggers, trigger),
  creates: porClave(catalogo.acciones, accion),
  searches: porClave(catalogo.busquedas, busqueda),
  // Para que el resultado de una búsqueda se pueda usar en "buscar o crear".
  searchOrCreates: {
    buscar_contacto: { key: 'buscar_contacto', display: { label: 'Buscar o crear contacto', description: 'Busca un contacto y lo crea si no existe.' }, search: 'buscar_contacto', create: 'crear_contacto' },
    buscar_propiedad: { key: 'buscar_propiedad', display: { label: 'Buscar o crear inmueble', description: 'Busca un inmueble y lo crea si no existe.' }, search: 'buscar_propiedad', create: 'crear_propiedad' },
  },
};

