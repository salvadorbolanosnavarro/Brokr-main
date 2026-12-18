// opinion-valor.js · Opinión de valor en vivo (routers/opinion_valor.py).
// Captura → búsqueda en portales en ese momento (hasta ~1 minuto) → valor
// sugerido, rango, confianza y tabla de comparables con liga al anuncio.
// El cálculo vive en el servidor (core/opinion_valor.py); aquí sólo se pinta.
(function () {
  'use strict';
  var esc = window.bkEsc, api = window.bkApi;
  var raiz = document.getElementById('ov-root');
  var TIPOS = [['casa', 'Casa'], ['departamento', 'Departamento'], ['terreno', 'Terreno'], ['local', 'Local comercial']];
  var ESTADOS = ['Aguascalientes', 'Baja California', 'Baja California Sur', 'Campeche', 'Chiapas', 'Chihuahua',
    'Ciudad de México', 'Coahuila', 'Colima', 'Durango', 'Estado de México', 'Guanajuato', 'Guerrero', 'Hidalgo',
    'Jalisco', 'Michoacán', 'Morelos', 'Nayarit', 'Nuevo León', 'Oaxaca', 'Puebla', 'Querétaro', 'Quintana Roo',
    'San Luis Potosí', 'Sinaloa', 'Sonora', 'Tabasco', 'Tamaulipas', 'Tlaxcala', 'Veracruz', 'Yucatán', 'Zacatecas'];
  var CONF = { alta: ['Confianza alta', 'bk-badge--success'], media: ['Confianza media', 'bk-badge--warn'],
    baja: ['Confianza baja', 'bk-badge--danger'], sin_datos: ['Sin datos suficientes', ''] };
  var EST_PORTAL = { ok: 'respondió', sin_anuncios: 'sin anuncios útiles', sin_paginas: 'sin resultados',
    fallo: 'no respondió', sin_tiempo: 'no alcanzó a responder', bloqueado_pruebas: 'apagado en pruebas' };
  var S = { op: 'venta', lat: null, lng: null, ultimo: null, excluir: [] };

  function g(id) { return document.getElementById(id); }
  function num(v) { var n = parseFloat(String(v == null ? '' : v).replace(/[^0-9.]/g, '')); return isFinite(n) && n > 0 ? n : null; }
  function dinero(v) { return v == null ? '—' : '$' + Math.round(v).toLocaleString('es-MX'); }
  function m2(v) { return v ? Math.round(v).toLocaleString('es-MX') + ' m²' : '—'; }
  function dist(c) {
    if (c.distancia_m == null) return c.misma_colonia ? 'Misma colonia' : '—';
    var t = c.distancia_m >= 1000 ? (c.distancia_m / 1000).toFixed(1) + ' km' : Math.round(c.distancia_m) + ' m';
    return (c.precision_ubicacion === 'exacta' ? '' : '≈ ') + t;
  }
  function opts(lista, sel) { return lista.map(function (o) { var v = Array.isArray(o) ? o : [o, o]; return '<option value="' + esc(v[0]) + '"' + (v[0] === sel ? ' selected' : '') + '>' + esc(v[1]) + '</option>'; }).join(''); }
  function campo(id, label, attrs) {
    return '<div class="bk-field"><label class="bk-label" for="' + id + '">' + label + '</label><input class="bk-input" id="' + id + '" ' + (attrs || '') + '/></div>';
  }

  function formulario() {
    raiz.innerHTML =
      '<p class="ov-sub" style="margin-bottom:var(--sp-4)">Busca en este momento anuncios parecidos en Inmuebles24, Vivanuncios, Lamudi, Propiedades.com y Mercado Libre, y te da un valor con su rango. Funciona en todo México.</p>' +
      '<form class="bk-card bk-card--pad bk-card--raise bk-stack" id="ov-form" autocomplete="off">' +
      '<div class="ov-grid2">' +
      '<div class="bk-field"><label class="bk-label" for="f-tipo">Tipo de inmueble</label><select class="bk-select" id="f-tipo">' + opts(TIPOS, 'casa') + '</select></div>' +
      '<div class="bk-field"><span class="bk-label">Operación</span><div class="bk-seg" id="f-op"><button type="button" class="bk-seg__btn is-active" data-op="venta">Venta</button><button type="button" class="bk-seg__btn" data-op="renta">Renta</button></div></div>' +
      '</div>' +
      '<div class="bk-field ov-sugs"><label class="bk-label" for="f-colonia">Colonia o dirección</label><input class="bk-input" id="f-colonia" placeholder="Ej. Chapultepec Norte o Av. Camelinas 3233" required/>' +
      '<div class="ov-sugs__lista" id="f-sugs" hidden></div></div>' +
      '<div class="ov-grid2">' + campo('f-mun', 'Municipio', 'required placeholder="Ej. Morelia"') +
      '<div class="bk-field"><label class="bk-label" for="f-edo">Estado</label><select class="bk-select" id="f-edo" required><option value="">Elige el estado</option>' + opts(ESTADOS, '') + '</select></div></div>' +
      '<div class="ov-grid4">' + campo('f-m2c', 'm² de construcción', 'inputmode="decimal"') + campo('f-m2t', 'm² de terreno', 'inputmode="decimal"') +
      campo('f-rec', 'Recámaras', 'inputmode="numeric"') + campo('f-ban', 'Baños', 'inputmode="decimal"') + '</div>' +
      '<div class="ov-grid3">' + campo('f-edad', 'Edad en años (opcional)', 'inputmode="numeric"') +
      '<div class="bk-field"><label class="bk-label" for="f-cons">Estado de conservación</label><select class="bk-select" id="f-cons">' +
      opts([['excelente', 'Excelente / remodelada'], ['bueno', 'Bueno'], ['regular', 'Regular'], ['remodelar', 'Para remodelar']], 'bueno') + '</select></div>' +
      campo('f-desc', 'Descuento de negociación (%)', 'inputmode="decimal" value="5"') + '</div>' +
      '<div class="bk-cluster" style="justify-content:flex-end"><button class="bk-btn bk-btn--forest" type="submit" id="f-ir">Calcular valor</button></div>' +
      '</form><div id="ov-res"></div>';

    g('f-op').addEventListener('click', function (e) {
      var b = e.target.closest('[data-op]'); if (!b) return;
      S.op = b.dataset.op;
      g('f-op').querySelectorAll('.bk-seg__btn').forEach(function (x) { x.classList.toggle('is-active', x === b); });
    });
    var timer = null;
    g('f-colonia').addEventListener('input', function () {
      S.lat = S.lng = null;
      clearTimeout(timer);
      var txt = this.value.trim();
      if (txt.length < 3) { g('f-sugs').hidden = true; return; }
      timer = setTimeout(async function () {
        try {
          var d = await api('/api/colonias?texto=' + encodeURIComponent(txt) + '&pais=MX');
          var cols = (d && d.colonias) || [];
          g('f-sugs').innerHTML = cols.map(function (c, i) { return '<button type="button" class="ov-sugs__op" data-i="' + i + '">' + esc(c.display || c.nombre) + '</button>'; }).join('');
          g('f-sugs').hidden = !cols.length;
          g('f-sugs').onclick = function (e) {
            var b = e.target.closest('[data-i]'); if (!b) return;
            var c = cols[+b.dataset.i];
            g('f-colonia').value = c.nombre || '';
            if (c.ciudad) g('f-mun').value = c.ciudad;
            if (c.estado) { var edo = ESTADOS.find(function (x) { return x.toLowerCase().indexOf(c.estado.toLowerCase().split(' de ')[0]) === 0; }); if (edo) g('f-edo').value = edo; }
            S.lat = c.latitud || null; S.lng = c.longitud || null;
            g('f-sugs').hidden = true;
          };
        } catch (e) { g('f-sugs').hidden = true; }
      }, 350);
    });
    g('ov-form').addEventListener('submit', function (e) { e.preventDefault(); S.excluir = []; calcular(false); });
  }

  function datos() {
    var txt = g('f-colonia').value.trim();
    var esDireccion = /\d/.test(txt) || /^(calle|av|avenida|blvd|privada|priv|circuito|calz)/i.test(txt);
    return {
      colonia: esDireccion ? '' : txt, direccion: esDireccion ? txt : '',
      municipio: g('f-mun').value.trim(), estado: g('f-edo').value,
      tipo: g('f-tipo').value, operacion: S.op,
      m2_construccion: num(g('f-m2c').value), m2_terreno: num(g('f-m2t').value),
      recamaras: num(g('f-rec').value), banos: num(g('f-ban').value),
      edad: g('f-edad').value.trim() === '' ? null : parseFloat(g('f-edad').value),
      descuento_pct: g('f-desc').value.trim() === '' ? 5 : parseFloat(g('f-desc').value),
      conservacion: g('f-cons').value,
      lat: S.lat, lng: S.lng,
    };
  }

  async function calcular(actualizar) {
    var body = datos();
    body.actualizar = !!actualizar;
    body.excluir = S.excluir.slice();
    var res = g('ov-res'), btn = g('f-ir');
    btn.disabled = true;
    var t0 = Date.now(), seg = 0;
    res.innerHTML = '<div class="bk-card bk-card--pad ov-res"><div class="ov-cargando"><span class="bk-spinner"></span><div><strong>Buscando anuncios en los portales…</strong>' +
      '<div class="ov-sub" id="ov-seg">Tarda hasta un minuto la primera vez en cada zona.</div></div></div></div>';
    var reloj = setInterval(function () { seg = Math.round((Date.now() - t0) / 1000); var el = g('ov-seg'); if (el) el.textContent = seg + ' s · tarda hasta un minuto la primera vez en cada zona.'; }, 1000);
    try {
      var r = await api('/opinion-valor/estimar', { method: 'POST', json: body });
      S.ultimo = r;
      pintar(r);
    } catch (e) {
      res.innerHTML = '<div class="bk-alert bk-alert--error ov-res">' + esc(e.message) + '</div>';
    } finally {
      clearInterval(reloj);
      btn.disabled = false;
    }
  }

  function chipPortal(p) {
    var cls = p.estado === 'ok' ? 'bk-chip--success' : (p.estado === 'bloqueado_pruebas' ? '' : 'bk-chip--warn');
    var txt = p.portal + ': ' + (p.estado === 'ok' ? p.anuncios + ' anuncios' : (EST_PORTAL[p.estado] || p.estado));
    return '<span class="bk-chip ' + cls + '">' + esc(txt) + '</span>';
  }

  function pintar(r) {
    if (r.mantenimiento) {
      g('ov-res').innerHTML = '<div class="bk-alert bk-alert--info ov-res">' + esc(r.mensaje ||
        'Por el momento el equipo de Cecil está dando mantenimiento a este módulo. Por favor intenta más tarde y disculpa las molestias') + '.</div>';
      g('ov-res').scrollIntoView({ behavior: 'smooth', block: 'start' });
      return;
    }
    var conf = CONF[r.confianza] || CONF.sin_datos;
    var op = r.sujeto.operacion === 'renta' ? ' al mes' : '';
    var cab = r.emitido
      ? '<span class="bk-eyebrow">Valor sugerido' + (r.sujeto.operacion === 'renta' ? ' de renta' : '') + '</span>' +
        '<div class="ov-valor">' + dinero(r.valor) + op + '</div>' +
        '<div class="ov-sub">Rango: ' + dinero(r.rango[0]) + ' a ' + dinero(r.rango[1]) + op + '</div>'
      : '<span class="bk-eyebrow">Sin valor</span><div class="ov-valor" style="font-size:var(--fs-h3)">No hay suficientes anuncios parecidos</div>' +
        '<div class="ov-sub">Se necesitan al menos 3. Prueba con otra colonia cercana o revisa los m².</div>';
    var kpis = '<div class="ov-kpis">' +
      '<div><div class="ov-kpi__l">Comparables</div><div class="ov-kpi__v">' + r.n_comparables + '</div></div>' +
      '<div><div class="ov-kpi__l">Zona usada</div><div class="ov-kpi__v">' + esc(r.anillo_texto) + '</div></div>' +
      '<div><div class="ov-kpi__l">Precio por m²</div><div class="ov-kpi__v">' + (r.precio_m2 ? dinero(r.precio_m2) : '—') + '</div></div>' +
      '</div>';
    var origen = r.origen && r.origen.cache
      ? 'Búsqueda guardada del ' + new Date(r.origen.fecha).toLocaleDateString('es-MX', { day: 'numeric', month: 'short' }) + ' (se guarda 7 días). <a href="#" id="ov-actualizar">Buscar de nuevo</a>'
      : 'Buscado hoy en ' + r.segundos + ' s.';
    var k = r.conteo || {}, d = k.descartados || {};
    var limpieza = 'Se leyeron ' + (k.anuncios_leidos || 0) + ' anuncios; se quitaron ' + (k.duplicados || 0) + ' repetidos, ' +
      ((d.remate || 0) + (k.fuera_de_mercado || 0)) + ' remates o precios fuera de mercado y ' + (k.atipicos || 0) + ' fuera de rango. ';
    var html = '<div class="bk-card bk-card--pad bk-card--raise ov-res">' +
      '<div class="bk-cluster" style="justify-content:space-between;align-items:flex-start"><div>' + cab + '</div>' +
      '<span class="bk-badge bk-badge--dot ' + conf[1] + '">' + conf[0] + '</span></div>' + kpis +
      '<div class="ov-portales">' + (r.portales || []).map(chipPortal).join('') + '</div>' +
      '<div class="ov-pie">' + limpieza + origen + ' Ya incluye ' + r.descuento_pct + ' % de descuento de negociación sobre precios de anuncio' +
      (r.conservacion_pct ? ' y ' + (r.conservacion_pct > 0 ? '+' : '') + r.conservacion_pct + ' % por estado de conservación' : '') + '. ' +
      'Cuando un anuncio no trae m² de construcción se compara por m² de lote. ' +
      'Si escribes la edad, se ajusta contra la edad o el estado que diga cada anuncio (si no dice, se toma como de 15 años). ' +
      'Es una opinión de valor comercial con anuncios públicos, no un avalúo.</div></div>';
    if (r.mismo_inmueble && r.mismo_inmueble.length) {
      html += '<div class="bk-alert bk-alert--info ov-res">Parece que esta misma propiedad ya está anunciada en ' +
        r.mismo_inmueble.map(function (c) { return (c.url ? '<a href="' + esc(c.url) + '" target="_blank" rel="noopener">' : '') + dinero(c.precio) + ' (' + esc(c.portal || '') + ')' + (c.url ? '</a>' : ''); }).join(', ') +
        '. No se usó como comparable de sí misma. Si no es la misma, cambia un poco los m² y vuelve a calcular.</div>';
    }
    html += '<div class="ov-sec"><h2>Comparables usados (' + r.n_comparables + ')</h2>' +
      '<p class="ov-sub" style="margin-bottom:var(--sp-3)">Si uno no se parece o es la misma propiedad que estás valuando, dale «Quitar» y se recalcula.' +
      (r.quitados_a_mano ? ' Quitaste ' + r.quitados_a_mano + '. <a href="#" id="ov-reincluir">Volver a incluirlos</a>' : '') + '</p>' +
      tabla(r.comparables, true) + '</div>';
    if (r.atipicos && r.atipicos.length) {
      html += '<div class="ov-sec"><h2>Descartados por precio fuera de rango (' + r.atipicos.length + ')</h2>' + tabla(r.atipicos) + '</div>';
    }
    g('ov-res').innerHTML = html;
    g('ov-res').querySelectorAll('[data-quitar]').forEach(function (b) {
      b.addEventListener('click', function () { S.excluir.push(b.getAttribute('data-quitar')); calcular(false); });
    });
    var reinc = g('ov-reincluir');
    if (reinc) reinc.addEventListener('click', function (e) { e.preventDefault(); S.excluir = []; calcular(false); });
    var act = g('ov-actualizar');
    if (act) act.addEventListener('click', function (e) { e.preventDefault(); calcular(true); });
    g('ov-res').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function tabla(lista, quitar) {
    if (!lista || !lista.length) return '<div class="ov-sub">Ninguno.</div>';
    return '<table class="ov-tabla"><thead><tr><th></th><th>Anuncio</th><th class="num">Precio</th><th class="num">m²</th><th class="num">Precio/m²</th><th class="num">Distancia</th>' + (quitar ? '<th></th>' : '') + '</tr></thead><tbody>' +
      lista.map(function (c) {
        var foto = c.foto_url
          ? '<img class="ov-foto" loading="lazy" referrerpolicy="no-referrer" src="' + esc(c.foto_url) + '" alt="" onerror="this.outerHTML=\'<div class=&quot;ov-foto ov-foto--vacia&quot;>Sin foto</div>\'"/>'
          : '<div class="ov-foto ov-foto--vacia">Sin foto</div>';
        var tit = esc(c.titulo || 'Anuncio');
        var liga = c.url ? '<a href="' + esc(c.url) + '" target="_blank" rel="noopener">' + tit + '</a>' : tit;
        var sub = esc([c.portal].concat(c.tambien_en || []).join(' · ')) + (c.colonia ? ' · ' + esc(c.colonia) : '') +
          (c.edad_estimada != null ? ' · ' + (c.edad_estimada === 0 ? 'nueva' : '≈ ' + Math.round(c.edad_estimada) + ' años') : '');
        var lote = c.base === 'terreno' && S.ultimo && S.ultimo.sujeto.tipo !== 'terreno';
        var precio = dinero(c.precio) + (c.moneda && c.moneda !== 'MXN' ? ' ' + esc(c.moneda) : '');
        return '<tr><td class="ov-c-foto">' + foto + '</td>' +
          '<td><div class="ov-tit">' + liga + '</div><div class="ov-sub">' + sub + '</div></td>' +
          '<td class="num" data-l="Precio">' + precio + '</td>' +
          '<td class="num" data-l="Superficie">' + m2(c.m2_mostrado || c.m2_base) + (lote ? ' de lote' : '') + '</td>' +
          '<td class="num" data-l="Precio/m²">' + dinero(c.precio_m2_mostrado || c.precio_m2) + (lote ? ' de lote' : '') + '</td>' +
          '<td class="num" data-l="Distancia">' + esc(dist(c)) + '</td>' +
          (quitar && c.url ? '<td><button type="button" class="bk-btn bk-btn--ghost bk-btn--sm" data-quitar="' + esc(c.url) + '">Quitar</button></td>' : (quitar ? '<td></td>' : '')) + '</tr>';
      }).join('') + '</tbody></table>';
  }

  formulario();
})();
