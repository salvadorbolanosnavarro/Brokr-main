// cecil-base.js · Lo que comparten todas las pantallas de Cecil.
(function () {
  'use strict';
  // ── Buscar por palabras ──
  // «Olivar altozano» encuentra «Fracc. El Olivar, Altozano»: importan las
  // palabras, no el orden, los acentos, las comas ni lo que haya en medio.
  function plano(v) {
    return String(v == null ? '' : v).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
      .replace(/(\d),(?=\d{3})/g, '$1').replace(/[^a-z0-9@._+-]+/g, ' ').trim();
  }
  window.bkCoincide = function (q, campos) {
    var texto = plano(campos.filter(Boolean).join(' ')), busca = plano(q);
    if (!busca) return true;
    // Un teléfono se compara sin espacios ni guiones.
    var numero = busca.replace(/[^0-9]/g, '');
    if (numero.length >= 4 && !/[a-z@]/.test(busca) && texto.replace(/[ +().-]/g, '').indexOf(numero) >= 0) return true;
    return busca.split(' ').every(function (p) { p = p.replace(/^[._+-]+|[._+-]+$/g, ''); return !p || texto.indexOf(p) >= 0; });
  };

  // ── App de iPhone: las pantallas de Cecil se abren dentro de la app ──
  // «Ventana nueva» le pide a iOS abrir capacitor://…, y otra app que use la
  // misma dirección (Metricool) contesta: «Cecil quiere abrir Metricool».
  var cap = window.Capacitor;
  if (!(cap && cap.isNativePlatform && cap.isNativePlatform())) return;
  function propia(u) {
    try { var d = new URL(u, location.href); return d.protocol === location.protocol && d.host === location.host ? d.href : ''; } catch (_) { return ''; }
  }
  var abrir = window.open.bind(window);
  window.open = function (u) {
    if (!u) return null; // en la app no hay ventanas vacías: quien la pide navega aquí
    var aqui = propia(u);
    if (aqui) { location.href = aqui; return window; }
    return abrir.apply(null, arguments);
  };
  // «Cerrar» la pantalla que se abrió aquí mismo (la Ficha al terminar) es regresar.
  window.close = function () { if (history.length > 1) history.back(); };
  document.addEventListener('click', function (e) {
    var a = e.target && e.target.closest && e.target.closest('a[target][href]');
    if (a && propia(a.getAttribute('href'))) a.removeAttribute('target');
  }, true);
})();
