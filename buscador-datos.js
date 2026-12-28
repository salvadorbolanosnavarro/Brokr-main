/* Trabajador del buscador (buscador-global.js): responde al instante con la copia
   local de contactos e inmuebles (lista-por-partes.js) sin trabar la pantalla.
   Lo demás (notas, chats, tareas…) y lo más nuevo lo contesta el servidor.
   Entiende precio y recámaras igual que public.buscar_todo. */
'use strict';
var C = [], I = [], VOC = new Map(), FRASES = [];
function norm(t) { return String(t == null ? '' : t).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
function digitos(t) { return String(t || '').replace(/\D/g, ''); }

function leer(uid) {
  return new Promise(function (ok) {
    var req = indexedDB.open('bk-listas', 1);
    req.onupgradeneeded = function () { req.result.createObjectStore('contactos'); };
    req.onerror = function () { ok([[], []]); };
    req.onsuccess = function () {
      var db = req.result, s = db.transaction('contactos').objectStore('contactos'), a = s.get(uid), b = s.get(uid + '|propiedades');
      s.transaction.oncomplete = function () { db.close(); ok([a.result || [], b.result || []]); };
      s.transaction.onerror = function () { db.close(); ok([[], []]); };
    };
  });
}
var ROL = { arrendador: 'propietario dueno', colega: 'colega agente' };
function preparar(d) {
  var frases = new Map();
  function frase(t, peso) { t = String(t || '').trim(); if (t.length < 4 || /\d{5}/.test(t)) return; var k = norm(t), f = frases.get(k); if (f) f.n += peso; else frases.set(k, { k: k, t: t, n: peso }); }
  function palabras(t) { norm(t).split(/[^a-z0-9]+/).forEach(function (w) { if (w.length > 3 && !/\d/.test(w)) VOC.set(w, (VOC.get(w) || 0) + 1); }); }
  C = d[0].map(function (c) {
    var n = norm([c.nombre, c.apellido].filter(Boolean).join(' '));
    palabras(n); frase(c.nombre, 1);
    return { id: c.id, nombre: c.nombre, telefono: c.telefono, tipo: c.tipo, estatus: c.estatus, empresa: c.empresa, es_potencial: c.es_potencial,
      u: Date.parse(c.updated_at) || 0, n: n, d: digitos([c.telefono, c.wa, JSON.stringify(c.telefonos || '')].join(' ')),
      h: norm([n, c.empresa, c.puesto, c.email, c.fuente, c.colonia, (c.etiquetas || []).join(' '), ROL[c.tipo] || c.tipo].filter(Boolean).join(' ')) };
  });
  I = d[1].map(function (p) {
    palabras(p.colonia); frase(p.colonia, 5);
    return { id: p.id, titulo: p.titulo, clave: p.clave_interna || p.eb_public_id, colonia: p.colonia, ciudad: p.ciudad, precio: Number(p.precio) || 0, moneda: p.moneda,
      estatus: p.estatus, operacion: p.operacion, foto: (p.fotos || [])[0], ti: norm(p.tipo), rec: Number(p.recamaras) || 0, ban: Number(p.banos) || 0, u: Date.parse(p.updated_at) || 0,
      k: norm([p.eb_public_id, p.clave_interna].filter(Boolean).join(' ')), t: norm(p.titulo), co: norm(p.colonia),
      h: norm([p.titulo, p.tipo, p.subtipo, p.operacion, p.colonia, p.ciudad, p.calle, p.clave_interna, p.eb_public_id, p.estatus, p.estatus === 'ajena' ? 'colega' : '', (p.etiquetas || []).join(' ')].filter(Boolean).join(' ')) };
  });
  FRASES = Array.from(frases.values()).sort(function (a, b) { return b.n - a.n; });
}

var U = '(millones|millon|mdp|mil|m|k)?', N = '\\$?([0-9][0-9.,]*) ?';
var RANGO = new RegExp('(?:entre|de) ' + N + U + ' (?:y|a) ' + N + U + '\\b'), TOPE = new RegExp('(?:menos de|hasta|maximo|max|por debajo de) ' + N + U + '\\b(?: de pesos| pesos)?'),
  PISO = new RegExp('(?:mas de|desde|minimo|arriba de) ' + N + U + '\\b(?: de pesos| pesos)?'), REC = /([0-9]{1,2}) ?(?:recamaras?|recs?|cuartos?|habitaciones|habitacion)\b/, BAN = /([0-9]{1,2}) ?banos?\b/;
var VACIAS = /^(de|la|el|los|las|en|con|y|a|del|para|por|un|una|que|al)$/;
function monto(n, u) { var v = Number(String(n).replace(/[.,]+$/, '').replace(/,/g, '')); return !v ? null : v * (u === 'mil' || u === 'k' ? 1e3 : u || v < 1000 ? 1e6 : 1); }
function entender(q) {
  q = norm(q).replace(/\s+/g, ' ').trim();
  var e = { min: null, max: null, rec: null, ban: null, tel: null, pal: [] }, m, r = q;
  if (/^[0-9 +().-]+$/.test(q) && digitos(q).length >= 4) { e.tel = digitos(q).slice(-10); return e; }
  if ((m = r.match(RANGO))) { e.min = monto(m[1], m[2] || m[4]); e.max = monto(m[3], m[4]); r = r.replace(m[0], ' '); }
  if ((m = r.match(TOPE))) { e.max = monto(m[1], m[2]); r = r.replace(m[0], ' '); }
  if ((m = r.match(PISO))) { e.min = monto(m[1], m[2]); r = r.replace(m[0], ' '); }
  if ((m = r.match(REC))) { e.rec = +m[1]; r = r.replace(m[0], ' '); }
  if ((m = r.match(BAN))) { e.ban = +m[1]; r = r.replace(m[0], ' '); }
  e.renta = /renta/.test(q);
  e.filtros = !!(e.min || e.max || e.rec || e.ban);
  e.pal = r.split(/[^a-z0-9@_-]+/).filter(function (w) { return /[a-z0-9]/.test(w) && !VACIAS.test(w); }).slice(0, 12).map(function (w) {
    var tipo = w.match(/^(casa|depa|terreno|local|oficina|bodega|edificio)/); if (tipo) e.tipo = e.tipo || tipo[1];
    return /^dep(a|as|to|tos)$/.test(w) ? 'depa' : w.length >= 5 && /[aeiou]s$/.test(w) ? w.slice(0, -1) : w;
  });
  return e;
}
function tiene(h, w) { if (w.length > 2) return h.indexOf(w) >= 0; var i = h.indexOf(w); while (i >= 0) { if (!i || !/[a-z0-9]/.test(h[i - 1])) return true; i = h.indexOf(w, i + 1); } return false; }
function todas(h, pal) { for (var i = 0; i < pal.length; i++) if (!tiene(h, pal[i])) return false; return true; }
function mejores(l, n) { return l.sort(function (a, b) { return b[0] - a[0] || b[1].u - a[1].u; }).slice(0, n).map(function (x) { var o = Object.assign({}, x[1]); delete o.h; delete o.n; delete o.d; delete o.t; delete o.k; delete o.co; delete o.ti; return o; }); }
var EST = { activa: 20, reservada: 16, en_proceso: 16, ajena: 4 };
function buscar(q, lim) {
  var e = entender(q), ct = [], pr = [], hay = e.tel || e.pal.length;
  if (hay && !e.filtros) C.forEach(function (c) {
    if (e.tel ? c.d.indexOf(e.tel) < 0 : !todas(c.h, e.pal)) return;
    var p = e.tel ? 80 : todas(c.n, e.pal) ? (c.n.indexOf(e.pal[0]) === 0 ? 100 : 80) : 45;
    ct.push([p + (c.es_potencial ? 6 : 0) + (c.tipo === 'arrendador' ? 4 : 0) - (c.estatus === 'descartado' || c.estatus === 'spam' ? 8 : 0), c]);
  });
  if ((hay || e.filtros) && !e.tel) I.forEach(function (p) {
    if ((e.min && p.precio < e.min) || (e.max && (!p.precio || p.precio > e.max)) || (e.max >= 3e5 && !e.min && !e.renta && p.operacion === 'renta') || (e.rec && p.rec < e.rec) || (e.ban && p.ban < e.ban)) return;
    if (e.filtros && !EST[p.estatus]) return;
    if (!todas(p.h, e.pal) || (e.tipo && p.ti.indexOf(e.tipo) < 0)) return;
    pr.push([(e.pal[0] && p.k.indexOf(e.pal[0]) >= 0 ? 60 : 0) + (e.pal.some(function (w) { return p.co.indexOf(w) >= 0; }) ? 25 : 0) + (e.pal.length && todas(p.t, e.pal) ? 30 : 0) + (EST[p.estatus] || 0), p]);
  });
  var n = { c: ct.length, p: pr.length };
  return { entendido: e, inmuebles: { n: n.p, filas: mejores(pr, lim) }, contactos: { n: n.c, filas: mejores(ct, lim) },
    completa: completar(q), quiso: n.c + n.p || e.tel ? null : corregir(q) };
}
// "casa en alto" → "casa en Altozano": completa con colonias y nombres propios.
function completar(q) {
  var k = norm(q).replace(/\s+/g, ' '); if (/\s$/.test(k) || k.length < 3) return null;
  var pal = k.split(' ');
  for (var i = 0; i < Math.min(pal.length, 4); i++) {
    var cola = pal.slice(i).join(' '); if (cola.length < 3) continue;
    for (var j = 0; j < FRASES.length; j++) if (FRASES[j].k.indexOf(cola) === 0 && FRASES[j].k.length > cola.length) return FRASES[j].t.slice(cola.length);
  }
  return null;
}
function distancia(a, b, tope) {
  var prev = [], i, j; for (j = 0; j <= b.length; j++) prev[j] = j;
  for (i = 1; i <= a.length; i++) {
    var act = [i], min = i;
    for (j = 1; j <= b.length; j++) { act[j] = Math.min(prev[j] + 1, act[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)); if (act[j] < min) min = act[j]; }
    if (min > tope) return 99; prev = act;
  }
  return prev[b.length];
}
function corregir(q) {
  var cambio = false, r = norm(q).trim().split(/\s+/).map(function (w) {
    if (w.length < 4 || /\d/.test(w) || VOC.has(w) || /^(casa|renta|venta|menos|hasta|entre|millon|terreno|oficina|bodega|local|departamento|recamara)/.test(w)) return w;
    var tope = w.length > 6 ? 2 : 1, mejor = null, md = tope + 1, mn = 0;
    VOC.forEach(function (n, v) { if (Math.abs(v.length - w.length) > tope) return; var d = distancia(w, v, tope); if (d < md || (d === md && d <= tope && n > mn)) { mejor = v; md = d; mn = n; } });
    if (mejor && md <= tope) { cambio = true; return mejor; }
    return w;
  });
  return cambio ? r.join(' ') : null;
}
self.onmessage = async function (e) {
  var m = e.data;
  if (m.cargar) { VOC = new Map(); preparar(m.valido ? await leer(m.cargar) : [[], []]); postMessage({ listo: true, contactos: C.length, inmuebles: I.length }); }
  else if (m.q != null) postMessage({ id: m.id, r: buscar(m.q, m.lim || 5) });
};
