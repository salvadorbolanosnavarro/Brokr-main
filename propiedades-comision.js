// ─────────────────────────────────────────────────────────────────────────
// propiedades-comision.js · Comisión del inmueble: porcentaje (venta), meses
// (renta) o monto fijo (cualquiera), y el porcentaje que se comparte.
// Lo usan propiedades.html (formulario y ficha) y estadisticas.html.
// ─────────────────────────────────────────────────────────────────────────
(function () {
  'use strict';
  var CLASES = {
    venta: { normal: 'comision_venta_pct', monto: 'comision_venta_monto', moneda: 'comision_venta_moneda',
      label: 'Comisión de venta', unidad: '% del precio', ph: '5' },
    renta: { normal: 'comision_renta_meses', monto: 'comision_renta_monto', moneda: 'comision_renta_moneda',
      label: 'Comisión de renta', unidad: 'Meses de renta', ph: '1' }
  };
  function hay(v) { return v !== null && v !== undefined && v !== ''; }
  function el(id) { return document.getElementById(id); }
  function clase(op) { return op === 'venta' ? 'venta' : (op ? 'renta' : ''); }
  function clases(p) {
    var ops = Array.isArray(p.operaciones) ? p.operaciones.map(function (o) { return o && o.tipo; }).filter(Boolean) : [];
    if (!ops.length) ops = [p.operacion || 'venta'];
    return ['venta', 'renta'].filter(function (c) { return ops.some(function (o) { return clase(o) === c; }); });
  }
  function dinero(n, moneda) { return '$' + Number(n).toLocaleString('es-MX') + ' ' + (moneda || 'MXN'); }
  function textoDe(p, c) {
    var k = CLASES[c];
    if (hay(p[k.monto])) return dinero(p[k.monto], p[k.moneda]);
    if (!hay(p[k.normal])) return '';
    var n = Number(p[k.normal]);
    return c === 'venta' ? n + '%' : n + (n === 1 ? ' mes' : ' meses');
  }

  // Monto estimado de la operación principal (la de las columnas precio/operacion).
  function estimada(p) {
    var c = p.operacion === 'renta' ? 'renta' : 'venta', k = CLASES[c];
    if (hay(p[k.monto])) return Number(p[k.monto]) || 0;
    var v = (Number(p.precio) || 0) * (Number(p[k.normal]) || 0);
    return c === 'venta' ? v / 100 : v;
  }
  function texto(p) {
    var con = clases(p).map(function (c) { return [c, textoDe(p, c)]; }).filter(function (x) { return x[1]; });
    if (clases(p).length < 2) return con.length ? con[0][1] : '';
    return con.map(function (x) { return (x[0] === 'venta' ? 'Venta: ' : 'Renta: ') + x[1]; }).join(' · ');
  }
  function textoComparte(p) {
    if (p.comision_compartida === false) return 'No';
    if (p.comision_compartida !== true) return 'No indicado';
    return hay(p.comision_compartida_pct) ? 'Sí, ' + Number(p.comision_compartida_pct) + '%' : 'Sí';
  }

  // ── Formulario ── (sin atributo name: no son columnas)
  function monedas(actual) {
    var base = window.bkPaisCfg ? bkPaisCfg().moneda : 'MXN';
    return [base, 'USD', actual].filter(function (m, i, a) { return m && a.indexOf(m) === i; });
  }
  function cargar(p) {
    var cont = el('pf-comision'); if (!cont) return;
    p = p || {};
    cont.innerHTML = ['venta', 'renta'].map(function (c) {
      var k = CLASES[c], fijo = hay(p[k.monto]);
      return '<div class="pf-field" data-com="' + c + '"><label for="pf-com-' + c + '">' + k.label + '</label>' +
        '<input type="number" id="pf-com-' + c + '" min="0" step="any" placeholder="' + k.ph + '"/></div>' +
        '<div class="pf-field" data-com="' + c + '"><label for="pf-com-' + c + '-u">Se cobra como</label><select id="pf-com-' + c + '-u">' +
        '<option value="">' + k.unidad + '</option>' + monedas(p[k.moneda]).map(function (m) {
          return '<option value="' + m.replace(/[^A-Z]/g, '') + '"' + (fijo && m === (p[k.moneda] || 'MXN') ? ' selected' : '') + '>Monto fijo (' + m.replace(/[^A-Z]/g, '') + ')</option>';
        }).join('') + '</select></div>';
    }).join('');
    ['venta', 'renta'].forEach(function (c) {
      var k = CLASES[c], v = hay(p[k.monto]) ? p[k.monto] : p[k.normal];
      el('pf-com-' + c).value = hay(v) ? v : '';
    });
    var ops = []; document.querySelectorAll('#px-ops [data-k="tipo"]').forEach(function (s) { ops.push(s.value); });
    mostrar(ops.length ? ops : clases(p));
    mostrarComparte();
  }
  // Sólo se ven (y se guardan) las comisiones de las operaciones que se ofrecen.
  function mostrar(ops) {
    var ver = (ops || []).map(clase);
    document.querySelectorAll('#pf-comision [data-com]').forEach(function (d) { d.hidden = ver.indexOf(d.dataset.com) === -1; });
  }
  function mostrarComparte() {
    var s = el('pf-comp-sel'), d = el('pf-comp-pct');
    if (s && d) d.hidden = s.value !== 'si';
  }
  // Deja en data las columnas de comisión; lo que no aplica va en null.
  function aplicar(data) {
    ['venta', 'renta'].forEach(function (c) {
      var k = CLASES[c], inp = el('pf-com-' + c), u = el('pf-com-' + c + '-u');
      data[k.normal] = data[k.monto] = data[k.moneda] = null;
      if (!inp || inp.closest('[data-com]').hidden || inp.value === '') return;
      if (u.value) { data[k.monto] = Number(inp.value); data[k.moneda] = u.value; }
      else data[k.normal] = Number(inp.value);
    });
    data.comision_compartida_pct = data.comision_compartida === true && hay(data.comision_compartida_pct)
      ? Number(data.comision_compartida_pct) : null;
  }

  window.bkComision = { estimada: estimada, texto: texto, textoComparte: textoComparte,
    cargar: cargar, mostrar: mostrar, mostrarComparte: mostrarComparte, aplicar: aplicar };
})();
