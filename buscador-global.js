/* Buscador de toda la app: siempre a la mano abajo a la izquierda, ⌘K / Ctrl+K o "/".
   Contesta primero con la copia local (buscador-datos.js) y completa con el
   servidor (public.buscar_todo), que respeta los permisos de cada quien.
   app-shell.js lo arranca: bkBuscador({ uid, modulos, icono }). */
(function () {
  'use strict';
  window.bkBuscador = function (cfg) {
    if (document.getElementById('bkb')) return;
    var ico = cfg.icono, mac = /Mac|iPhone|iPad/.test(navigator.platform), LLAVE = 'bk_busca:' + cfg.uid;
    var tactil = matchMedia('(max-width: 720px)');
    function esc(t) { return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; }); }
    function norm(t) { return String(t == null ? '' : t).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
    function mod(k) { return cfg.modulos.find(function (m) { return m.key === k; }); }
    function guardado() { try { return JSON.parse(localStorage.getItem(LLAVE) || '[]'); } catch (_) { return []; } }
    function recordar(r) {
      try {
        var l = guardado().filter(function (x) { return x.url !== r.url; });
        l.unshift({ clase: r.clase, url: r.url, t: r.t, s: r.s, foto: r.foto || '', id: r.id });
        localStorage.setItem(LLAVE, JSON.stringify(l.slice(0, 12)));
      } catch (_) {}
    }

    var css = document.createElement('link'); css.rel = 'stylesheet'; css.href = 'buscador-global.css'; document.head.appendChild(css);
    var raiz = document.createElement('div'); raiz.id = 'bkb'; raiz.className = 'bkb';
    raiz.innerHTML =
      '<button type="button" class="bkb-pill" data-ui-kind="busca" aria-haspopup="dialog" aria-keyshortcuts="Meta+K Control+K">' + ico('search', 20, 1.9) +
        '<span class="bkb-pill__t">Buscar en todo</span><kbd>' + (mac ? '⌘' : 'Ctrl') + ' K</kbd></button>' +
      '<div class="bkb-velo" hidden></div>' +
      '<section class="bkb-panel" role="dialog" aria-modal="true" aria-label="Buscar en todo" hidden>' +
        '<div class="bkb-caja">' + ico('search', 22, 1.8) +
          '<div class="bkb-campo"><span class="bkb-fantasma" aria-hidden="true"></span>' +
          '<input id="bkb-q" type="text" role="combobox" aria-expanded="true" aria-controls="bkb-lista" aria-autocomplete="list" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="search" data-rollout-ignore placeholder="Nombre, teléfono, colonia, clave, precio…"/></div>' +
          '<button type="button" class="bkb-x" data-ui-kind="busca" aria-label="Cerrar">' + (tactil.matches ? 'Cerrar' : '<kbd>esc</kbd>') + '</button><i class="bkb-carga" aria-hidden="true"></i></div>' +
        '<div class="bkb-tabs" role="tablist" aria-label="Dónde buscar"></div>' +
        '<div class="bkb-cuerpo"><div class="bkb-lista" id="bkb-lista" role="listbox" aria-label="Resultados"></div><aside class="bkb-vista" aria-live="off"></aside></div>' +
        '<footer class="bkb-pie"><span><kbd>↑</kbd><kbd>↓</kbd> moverte</span><span><kbd>↵</kbd> abrir</span><span><kbd>' + (mac ? '⌘' : 'Ctrl') + '</kbd><kbd>↵</kbd> en otra pestaña</span><span class="bkb-pie__tab"><kbd>tab</kbd> completar</span></footer>' +
      '</section>';
    document.body.appendChild(raiz);
    var $ = function (s) { return raiz.querySelector(s); };
    var pill = $('.bkb-pill'), velo = $('.bkb-velo'), panel = $('.bkb-panel'), input = $('#bkb-q'), lista = $('.bkb-lista'), vista = $('.bkb-vista'), tabs = $('.bkb-tabs'), fantasma = $('.bkb-fantasma');

    /* ── Qué se puede buscar (sólo módulos encendidos para la cuenta) ── */
    var SECC = [
      { k: 'inmuebles', n: 'Inmuebles', m: 'props' }, { k: 'contactos', n: 'Contactos', m: 'contactos' }, { k: 'tareas', n: 'Agenda', m: 'tareas' },
      { k: 'chats', n: 'Chats', m: 'whatsapp' }, { k: 'notas', n: 'Notas', m: 'contactos' }, { k: 'buzon', n: 'Buzón', m: 'buzon' },
      { k: 'cierres', n: 'Cierres', m: 'props' }, { k: 'documentos', n: 'Documentos' },
    ].filter(function (s) { return !s.m || mod(s.m); });
    var EST = { activa: ['Activa', 'ok'], reservada: ['Reservada', 'info'], en_proceso: ['En proceso', 'info'], vendida: ['Vendida', ''], rentada: ['Rentada', ''], suspendida: ['Suspendida', 'aviso'], no_activa: ['No activa', ''], ajena: ['De colega', 'aviso'] };
    var ROL = { comprador: 'Comprador', arrendador: 'Propietario', arrendatario: 'Arrendatario', colega: 'Colega', vendedor: 'Vendedor', inversionista: 'Inversionista' };
    function pesos(n, mon) { n = Number(n); return n ? '$' + Math.round(n).toLocaleString('es-MX') + (mon && mon !== 'MXN' ? ' ' + mon : '') : 'Sin precio'; }
    function corto(n) { return n >= 1e6 ? '$' + (n / 1e6).toLocaleString('es-MX', { maximumFractionDigits: 2 }) + ' M' : '$' + n.toLocaleString('es-MX'); }
    function fecha(iso, hora) {
      if (!iso) return ''; var d = new Date(iso), hoy = new Date(); hoy.setHours(0, 0, 0, 0);
      var dia = new Date(d); dia.setHours(0, 0, 0, 0); var n = Math.round((dia - hoy) / 864e5);
      var t = n === 0 ? 'Hoy' : n === 1 ? 'Mañana' : n === -1 ? 'Ayer' : d.toLocaleDateString('es-MX', { day: 'numeric', month: 'short', year: d.getFullYear() === hoy.getFullYear() ? undefined : 'numeric' });
      return t + (hora ? ', ' + d.toLocaleTimeString('es-MX', { hour: 'numeric', minute: '2-digit' }) : '');
    }
    function tel(t) { var d = String(t || '').replace(/\D/g, '').slice(-10); return d.length === 10 ? d.slice(0, 3) + ' ' + d.slice(3, 6) + ' ' + d.slice(6) : String(t || ''); }
    // El pedazo del texto donde está lo buscado.
    function trozo(t, largo) {
      t = String(t || '').replace(/\s+/g, ' ').trim(); var h = norm(t), i = -1;
      marcas.some(function (w) { i = h.indexOf(w); return i >= 0; });
      var ini = i > largo * 0.55 ? i - Math.round(largo * 0.35) : 0;
      return (ini ? '…' : '') + t.slice(ini, ini + largo) + (t.length > ini + largo ? '…' : '');
    }
    var marcas = [];
    function vencida(t) { if (!t.fecha_entrega) return false; var hoy = new Date(); if (t.sin_hora) hoy.setHours(0, 0, 0, 0); return new Date(t.fecha_entrega) < hoy; }
    function resalta(t) {
      t = String(t || ''); if (!marcas.length) return esc(t);
      var h = '', i; for (i = 0; i < t.length; i++) { var c = norm(t[i]); h += c.length === 1 ? c : t[i]; }  // mismo largo que t
      var on = new Array(t.length).fill(false);
      marcas.forEach(function (w) { if (!w) return; for (var p = h.indexOf(w); p >= 0; p = h.indexOf(w, p + w.length)) { if (w.length < 3 && p && /[a-z0-9]/.test(h[p - 1])) continue; for (var j = p; j < p + w.length; j++) on[j] = true; } });
      var s = '', abierto = false;
      for (i = 0; i < t.length; i++) { if (on[i] !== abierto) { s += on[i] ? '<mark>' : '</mark>'; abierto = on[i]; } s += esc(t[i]); }
      return s + (abierto ? '</mark>' : '');
    }
    var A = {
      inmuebles: function (p) { return { clase: 'inmueble', id: p.id, url: 'propiedades.html?id=' + p.id, foto: p.foto, ico: 'building', t: p.titulo || 'Sin título', s: [pesos(p.precio, p.moneda) + (p.operacion === 'renta' ? ' al mes' : ''), p.colonia, p.clave].filter(Boolean).join(' · '), extra: p.dueno ? 'Propietario: ' + p.dueno : '', est: EST[p.estatus], d: p }; },
      contactos: function (c) { return { clase: 'contacto', id: c.id, url: 'contactos.html?id=' + encodeURIComponent(c.id), ini: 1, t: c.nombre || 'Sin nombre', s: [ROL[c.tipo], tel(c.telefono), c.empresa].filter(Boolean).join(' · ') || 'Contacto', est: c.es_dueno_de ? ['Dueño de ' + c.es_dueno_de, 'ok'] : c.es_potencial ? ['Potencial', 'info'] : null, d: c }; },
      tareas: function (t) { return { clase: 'tarea', id: t.id, url: 'tareas.html?id=' + t.id, ico: 'check', t: t.titulo || 'Tarea', s: [fecha(t.fecha_entrega, !t.sin_hora), t.contacto, t.inmueble].filter(Boolean).join(' · '), est: t.completada ? ['Hecha', 'ok'] : vencida(t) ? ['Vencida', 'mal'] : null, d: t }; },
      chats: function (c) { return { clase: 'chat', id: c.id, url: 'whatsapp.html?c=' + c.id + '#chats', ico: 'whatsapp', t: /^\d+$/.test(c.nombre) ? tel(c.nombre) : c.nombre, s: c.body ? trozo(c.body, 90) : [tel(c.wa_id), 'último mensaje ' + fecha(c.last_message_at).toLowerCase()].join(' · '), est: c.unread_count ? [c.unread_count + ' sin leer', 'ok'] : null, d: c }; },
      notas: function (n) { return { clase: 'nota', id: n.id, url: n.contacto_id ? 'contactos.html?id=' + encodeURIComponent(n.contacto_id) : n.propiedad_id ? 'propiedades.html?id=' + n.propiedad_id : '', ico: 'pencil', t: trozo(n.texto, 80), s: [n.contacto || n.inmueble, fecha(n.created_at)].filter(Boolean).join(' · '), d: n }; },
      buzon: function (b) { return { clase: 'lead', id: b.id, url: 'buzon.html?id=' + b.id, ico: 'inbox', t: b.nombre || tel(b.telefono) || 'Lead', s: [b.canal, fecha(b.created_at), trozo(b.mensaje, 60)].filter(Boolean).join(' · '), d: b }; },
      cierres: function (c) { return { clase: 'cierre', id: c.id, url: c.propiedad_id ? 'propiedades.html?id=' + c.propiedad_id : '', ico: 'apreton', t: c.inmueble || 'Cierre', s: [c.tipo_operacion === 'renta' ? 'Renta' : 'Venta', c.precio_cierre && pesos(c.precio_cierre, c.moneda_cierre), fecha(c.fecha_cierre), c.contacto].filter(Boolean).join(' · '), d: c }; },
      documentos: function (o) { return { clase: o.clase, id: o.id, url: { firma: 'firmas.html', expediente: 'cumplimiento.html', movimiento: 'finanzas.html' }[o.clase], ico: { firma: 'pencil', expediente: 'shield', movimiento: 'wallet' }[o.clase], t: o.titulo || 'Documento', s: [{ firma: 'Firma electrónica', expediente: 'Expediente PLD', movimiento: 'Finanzas' }[o.clase], o.detalle, fecha(o.fecha)].filter(Boolean).join(' · '), d: o }; },
    };
    var ACCIONES = [
      { t: 'Nuevo contacto', url: 'contactos.html?nuevo=1', m: 'contactos', b: 'agregar crear cliente persona alta' }, { t: 'Nuevo inmueble', url: 'propiedades.html?nuevo=1', m: 'props', b: 'agregar crear propiedad casa alta captar' },
      { t: 'Nueva tarea o cita', url: 'tareas.html?nuevo=1', m: 'tareas', b: 'agregar crear agendar recordatorio visita' },
    ].filter(function (a) { return mod(a.m); }).map(function (a) { return { clase: 'accion', url: a.url, ico: 'plus', t: a.t, s: '', b: a.b }; });
    var SINON = { whatsapp: 'chats mensajes conversaciones', props: 'propiedades casas inventario', tareas: 'agenda citas pendientes calendario', contratos: 'contrato arrendamiento compraventa promesa', isr: 'impuesto calculadora', 'opinion-valor': 'avaluo precio acm', cumplimiento: 'pld lavado expediente', finanzas: 'dinero ingresos gastos comisiones', 'image-cleaner': 'fotos limpiar', 'mi-sitio': 'pagina web', estadisticas: 'reportes numeros metricas', clientes: 'pipeline embudo tablero' };
    var MODULOS = cfg.modulos.map(function (m) { return { clase: 'modulo', url: m.href, ico: m.icon, t: m.label, s: '', b: SINON[m.key] || '' }; });

    /* ── Copia local, en un trabajador aparte ── */
    var tr = null, trListo = null, espera = {}, sec = 0, apagar = null;
    function prender() {
      clearTimeout(apagar);
      if (tr) return trListo;
      try { tr = new Worker('buscador-datos.js'); } catch (_) { return (trListo = Promise.resolve(false)); }
      trListo = new Promise(function (ok) {
        tr.onmessage = function (e) { if (e.data.listo) ok(e.data.contactos + e.data.inmuebles > 0); else if (espera[e.data.id]) { espera[e.data.id](e.data.r); delete espera[e.data.id]; } };
        tr.onerror = function () { ok(false); };
      });
      var valido = false; try { valido = localStorage.getItem('brokr_contactos_cache:' + cfg.uid) === 'idb'; } catch (_) {}
      tr.postMessage({ cargar: cfg.uid, valido: valido });
      return trListo;
    }
    function local(q, lim) { return prender().then(function () { return tr ? new Promise(function (ok) { var id = ++sec; espera[id] = ok; tr.postMessage({ id: id, q: q, lim: lim }); }) : null; }); }

    /* ── Servidor ── */
    var memoria = new Map(), sinServidor = false;
    function rpc(fn, cuerpo) {
      return window.brokrSb.fetch('rest/v1/rpc/' + fn, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo || {}) }).then(function (r) {
        if (r.status === 404) sinServidor = true;
        if (!r.ok) throw new Error(r.status);
        return r.json();
      });
    }

    /* ── Estado y pintado ── */
    var abierto = false, turno = 0, seccion = '', filas = [], sel = 0, tocado = false, datos = null, sugeridas = null, antesFoco = null, tEspera = null;
    function filaHtml(r, i) {
      var cara = r.foto ? '<img class="bkb-f__foto" src="' + esc(window.bkFoto ? bkFoto(r.foto) : r.foto) + '" alt="" loading="lazy" decoding="async">'
        : r.ini ? '<span class="bkb-f__ini">' + esc((r.t.replace(/[^\p{L} ]/gu, '').trim().split(/\s+/).slice(0, 2).map(function (p) { return p[0]; }).join('') || '#').toUpperCase()) + '</span>'
        : '<span class="bkb-f__ico">' + ico(r.ico || 'search', 18, 1.7) + '</span>';
      return '<div class="bkb-f' + (i === sel ? ' es-sel' : '') + '" id="bkb-f' + i + '" role="option" aria-selected="' + (i === sel) + '" data-i="' + i + '">' + cara +
        '<span class="bkb-f__c"><span class="bkb-f__t">' + resalta(r.t) + '</span>' + (r.s ? '<span class="bkb-f__s">' + resalta(r.s) + '</span>' : '') + (r.extra ? '<span class="bkb-f__s bkb-f__x">' + resalta(r.extra) + '</span>' : '') + '</span>' +
        (r.est ? '<span class="bkb-est bkb-est--' + r.est[1] + '">' + esc(r.est[0]) + '</span>' : '') + '</div>';
    }
    function pintar(grupos, extraArriba) {
      var antes = filas[sel] && tocado ? filas[sel].clase + filas[sel].id + filas[sel].url : null, h = extraArriba || '';
      filas = []; grupos.forEach(function (g) { g.de = filas.length; filas = filas.concat(g.filas); });
      sel = 0; if (antes) { var k = filas.findIndex(function (r) { return r.clase + r.id + r.url === antes; }); if (k >= 0) sel = k; }
      grupos.forEach(function (g) {
        if (!g.filas.length) return;
        h += '<div class="bkb-g"><span>' + esc(g.n) + '</span>' + (g.mas ? '<button type="button" data-ui-kind="busca" data-sec="' + g.k + '">' + (g.total > 40 ? 'Ver más' : 'Ver los ' + g.total) + '</button>' : '') + '</div>';
        h += g.filas.map(function (r, i) { return filaHtml(r, g.de + i); }).join('');
      });
      lista.innerHTML = h; marcar(false);
    }
    function marcar(mover) {
      lista.querySelectorAll('.bkb-f').forEach(function (el) { var on = Number(el.dataset.i) === sel; el.classList.toggle('es-sel', on); el.setAttribute('aria-selected', on); if (on && mover) el.scrollIntoView({ block: 'nearest' }); });
      input.setAttribute('aria-activedescendant', filas.length ? 'bkb-f' + sel : '');
      verVista(filas[sel]);
    }

    /* ── Vista previa: lo importante sin salir de donde estás ── */
    var vinculos = new Map(), tVista = null, vistaDe = '';
    function boton(url, t, i, prin) { return '<a class="bkb-b' + (prin ? ' bkb-b--1' : '') + '" href="' + esc(url) + '" data-ir="1">' + ico(i, 16, 1.8) + '<span>' + t + '</span></a>'; }
    function verVista(r) {
      if (tactil.matches) return;
      var con = r && (r.clase === 'inmueble' || r.clase === 'contacto' || r.clase === 'nota' || (r.clase === 'chat' && r.d && r.d.body) || r.clase === 'lead') && r.d;
      panel.classList.toggle('con-vista', !!con);
      if (!con) { vista.innerHTML = ''; vistaDe = ''; return; }
      var llave = r.clase + r.id + JSON.stringify(r.d).length; if (vistaDe === llave) return; vistaDe = llave;
      var d = r.d, h = '', num = String(d.telefono || d.wa_id || '').replace(/\D/g, '');
      if (r.foto) h += '<img class="bkb-v__foto" src="' + esc(window.bkFoto ? bkFoto(r.foto) : r.foto) + '" alt="">';
      if (r.clase === 'contacto') h += '<span class="bkb-f__ini bkb-v__ini">' + esc((r.t.trim()[0] || '#').toUpperCase()) + '</span>';
      if (r.clase === 'inmueble') h += '<p class="bkb-v__precio">' + pesos(d.precio, d.moneda) + (d.operacion === 'renta' ? '<small> al mes</small>' : '') + '</p>';
      h += '<h3>' + esc(r.clase === 'nota' ? (d.contacto || d.inmueble || 'Nota') : r.t) + '</h3>';
      if (r.clase === 'nota' || r.clase === 'lead' || (r.clase === 'chat' && d.body)) h += '<p class="bkb-v__txt">' + resalta(trozo(d.texto || d.mensaje || d.body, 420)) + '</p>';
      h += '<p class="bkb-v__s">' + esc(r.clase === 'inmueble' ? [d.colonia, d.ciudad, d.clave].filter(Boolean).join(' · ') : r.clase === 'nota' ? fecha(d.created_at) : r.clase === 'chat' && d.body ? tel(d.wa_id) + ' · ' + fecha(d.cuando) : r.s) + '</p>';
      if (r.est) h += '<span class="bkb-est bkb-est--' + r.est[1] + '">' + esc(r.est[0]) + '</span>';
      h += '<div class="bkb-v__b">' + boton(r.url, 'Abrir', 'document', 1);
      if (num && r.clase !== 'chat') h += boton(mod('whatsapp') ? 'whatsapp.html?tel=' + num + '#chats' : 'https://wa.me/' + (num.length === 10 ? '52' + num : num), 'WhatsApp', 'whatsapp');
      if (num) h += '<a class="bkb-b" href="tel:' + num.slice(-10) + '">' + '<svg width="16" height="16" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8"><path stroke-linecap="round" stroke-linejoin="round" d="M2.25 6.75c0 8.284 6.716 15 15 15h2.25a2.25 2.25 0 002.25-2.25v-1.372a1.125 1.125 0 00-.852-1.091l-4.423-1.106a1.125 1.125 0 00-1.173.417l-.97 1.293a12.04 12.04 0 01-7.143-7.143l1.293-.97a1.125 1.125 0 00.417-1.173L6.963 3.102A1.125 1.125 0 005.872 2.25H4.5A2.25 2.25 0 002.25 4.5v2.25z"/></svg>' + '<span>Llamar</span></a>';
      vista.innerHTML = h + '</div><div class="bkb-v__l"></div>';
      if (r.clase === 'inmueble' || r.clase === 'contacto') { clearTimeout(tVista); tVista = setTimeout(function () { ligados(r, llave); }, vinculos.has(r.clase + r.id) ? 0 : 160); }
    }
    function ligados(r, llave) {
      var k = r.clase + r.id, inm = r.clase === 'inmueble';
      if (!vinculos.has(k)) vinculos.set(k, window.brokrSb.rest('contactos_propiedades?select=relacion,' + (inm ? 'contactos(id,nombre,telefono)' : 'propiedades(id,titulo,precio,moneda,estatus,fotos)') + '&' + (inm ? 'propiedad_id' : 'contacto_id') + '=eq.' + encodeURIComponent(r.id) + '&limit=60').catch(function () { return []; }));
      vinculos.get(k).then(function (l) {
        if (vistaDe !== llave) return;
        l = l.filter(function (v) { return v.contactos || v.propiedades; }).sort(function (a, b) { return (b.relacion === 'propietario') - (a.relacion === 'propietario'); });
        if (!l.length) return;
        vista.querySelector('.bkb-v__l').innerHTML = '<h4>' + (inm ? 'Personas ligadas' : 'Inmuebles ligados') + '</h4>' + l.slice(0, 4).map(function (v) {
          var x = v.contactos || v.propiedades;
          return '<a data-ir="1" href="' + (inm ? 'contactos' : 'propiedades') + '.html?id=' + encodeURIComponent(x.id) + '"><b>' + esc(x.nombre || x.titulo || 'Sin nombre') + '</b><span>' + (v.relacion === 'propietario' ? 'Propietario' : 'Interesado') + (inm ? '' : ' · ' + pesos(x.precio, x.moneda)) + '</span></a>';
        }).join('') + (l.length > 4 ? '<p class="bkb-v__s">y ' + (l.length - 4) + ' más</p>' : '');
      });
    }

    /* ── Sin escribir nada: lo que probablemente vienes a buscar ── */
    function inicio() {
      marcas = []; fantasma.innerHTML = ''; panel.classList.remove('buscando'); tabs.hidden = true;
      var rec = guardado().slice(0, 5).map(function (r) { return Object.assign({ ini: r.clase === 'contacto', ico: { tarea: 'check', chat: 'whatsapp', nota: 'pencil', lead: 'inbox', cierre: 'apreton' }[r.clase] || 'building' }, r); });
      var s = sugeridas || { tareas: [], chats: [] }, g = [];
      if (rec.length) g.push({ n: 'Recientes', filas: rec });
      if (mod('tareas') && s.tareas.length) g.push({ n: 'Para hoy', filas: s.tareas.map(A.tareas) });
      if (mod('whatsapp') && s.chats.length) g.push({ n: 'Te escribieron', filas: s.chats.map(A.chats) });
      g.push({ n: 'Hacer', filas: ACCIONES });
      if (!rec.length) g.push({ n: 'Ir a', filas: MODULOS.slice(0, 6) });
      pintar(g, '<div class="bkb-ideas"><span>Prueba con</span>' + IDEAS.map(function (t) { return '<button type="button" data-ui-kind="busca" data-q="' + esc(t) + '">' + esc(t) + '</button>'; }).join('') + '</div>');
    }
    var IDEAS = ['casa menos de 3 millones', 'depa en renta 2 recámaras', 'propietario', 'terreno en venta'];
    if (!mod('props')) IDEAS = ['propietario', 'comprador'];

    /* ── Afinar: un toque agrega el filtro que falta ── */
    function afinar(q, e) {
      var n = norm(q), o = [];
      if (!/venta|renta/.test(n)) { o.push('en venta'); if (!((e.max || e.precio_max) >= 3e5)) o.push('en renta'); }
      if (!/casa|dep|terreno|local|oficina|bodega/.test(n)) o.push('casa', 'departamento', 'terreno');
      if (!(e.rec || e.recamaras) && !/terreno|local|oficina|bodega/.test(n)) o.push('3 recámaras');
      if (!(e.max || e.precio_max) && !/renta/.test(n)) o.push('hasta 5 millones');
      return '<div class="bkb-ideas bkb-ideas--mas">' + o.slice(0, 5).map(function (t) { return '<button type="button" data-ui-kind="busca" data-mas="' + esc(t) + '">+ ' + esc(t) + '</button>'; }).join('') + '</div>';
    }
    function entendido(e) {
      var min = e.precio_min || e.min, max = e.precio_max || e.max, rec = e.recamaras || e.rec, ban = e.banos || e.ban, o = [];
      if (min && max) o.push('de ' + corto(min) + ' a ' + corto(max)); else if (max) o.push('hasta ' + corto(max)); else if (min) o.push('desde ' + corto(min));
      if (rec) o.push(rec + ' o más recámaras'); if (ban) o.push(ban + ' o más baños');
      return o.length ? '<p class="bkb-ent">Inmuebles ' + esc(o.join(', ')) + '</p>' : '';
    }
    function pintarBusqueda(q, d, final) {
      datos = d; var n = norm(q).trim(), pal = n.split(/\s+/).filter(Boolean), g = [], tot = {}, e = d.entendido || {};
      function casa(r) { var h = norm(r.t + ' ' + (r.b || '')); return pal.every(function (w) { return (' ' + h).indexOf(' ' + w) >= 0; }); }
      var ir = seccion ? [] : ACCIONES.concat(MODULOS).filter(casa).slice(0, 4);
      SECC.forEach(function (s) {
        var x = d[s.k]; if (!x || !x.filas.length) return; tot[s.k] = x.n;
        if (seccion && seccion !== s.k) return;
        var f = x.filas.map(A[s.k]).filter(function (r) { return r.url; });
        g.push({ k: s.k, n: s.n, filas: seccion ? f : f.slice(0, 5), total: x.n, mas: !seccion && x.n > 5 });
      });
      // Un nombre o teléfono: primero la persona. Lo demás, primero el inmueble.
      var c = g.find(function (x) { return x.k === 'contactos'; }), top = c && c.filas[0], mejor = top && (e.telefono || e.tel || pal.every(function (w) { return norm(top.t).indexOf(w) >= 0; }));
      var clave = d.inmuebles && d.inmuebles.filas[0] && norm(d.inmuebles.filas[0].clave || '') === n;
      if (mejor && !clave && !seccion) { g.splice(g.indexOf(c), 1); g.unshift(c); }
      if (ir.length) { var exacto = ir.some(function (r) { return norm(r.t).indexOf(n) === 0 && n.length > 2; }), gi = { n: 'Ir a', filas: ir }; if (exacto || !g.length) g.unshift(gi); else g.push(gi); }
      var hay = g.some(function (x) { return x.filas.length; }), h = entendido(e);
      if (tot.inmuebles && (!seccion || seccion === 'inmuebles') && !(mejor && !seccion) && !(e.telefono || e.tel)) h += afinar(q, e);
      if (!hay) h += final ? '<div class="bkb-nada"><strong>Nada con “' + esc(q.trim()) + '”</strong>' + (d.quiso ? '<button type="button" data-ui-kind="busca" data-q="' + esc(d.quiso) + '">¿Quisiste decir <b>' + esc(d.quiso) + '</b>?</button>' : '<span>Prueba con menos palabras, un teléfono o una clave.</span>') + '</div>' : '<div class="bkb-nada"><span>Buscando…</span></div>';
      if (!seccion && document.getElementById('bk-shk-input')) g.push({ n: 'Cecilia', filas: [{ clase: 'cecilia', url: '#', ico: 'sparkAi', t: 'Preguntarle a Cecilia', s: '“' + q.trim() + '”' }] });
      tabs.hidden = !hay && !seccion;
      tabs.innerHTML = '<button type="button" role="tab" data-ui-kind="busca" data-sec="" aria-selected="' + !seccion + '">Todo</button>' + SECC.filter(function (s) { return tot[s.k] || s.k === seccion; }).map(function (s) {
        return '<button type="button" role="tab" data-ui-kind="busca" data-sec="' + s.k + '" aria-selected="' + (seccion === s.k) + '">' + s.n + ' <i>' + (tot[s.k] || 0).toLocaleString('es-MX') + '</i></button>'; }).join('');
      pintar(g, h);
    }

    function buscar() {
      var q = input.value, yo = ++turno; clearTimeout(tEspera); tocado = false;
      if (q.trim().length < 2) { seccion = ''; inicio(); return; }
      marcas = norm(q).split(/[^a-z0-9@_-]+/).filter(function (w) { return w && !/^\d{1,2}$/.test(w) && !/^(de|la|el|los|las|en|con|y|a|del|para|por|un|una|que|al|menos|hasta|millones|mas|desde)$/.test(w); });
      var tp = q.replace(/\D/g, ''); if (/^[0-9 +().-]+$/.test(q) && tp.length > 3) marcas = [tel(tp)].concat(marcas);
      fantasma.innerHTML = '';
      var llave = seccion + '|' + norm(q).trim().replace(/\s+/g, ' '), ya = memoria.get(llave), loc = null, lim = seccion ? 40 : 5;
      local(q, lim).then(function (r) {
        if (yo !== turno) return; loc = r;
        if (r && r.completa && !/\s$/.test(q)) fantasma.innerHTML = '<span>' + esc(q) + '</span>' + esc(r.completa);
        if (ya) { if (datos) datos.quiso = r && r.quiso; return; }
        if (r && (r.contactos.n + r.inmuebles.n || sinServidor)) pintarBusqueda(q, r, sinServidor);
        else if (!datos) pintarBusqueda(q, {}, false);
      });
      if (ya) { pintarBusqueda(q, ya, true); panel.classList.remove('buscando'); return; }
      if (sinServidor) return;
      panel.classList.add('buscando');
      tEspera = setTimeout(function () {
        rpc('buscar_todo', { p_q: q, p_limite: lim, p_seccion: seccion || null }).then(function (d) {
          if (memoria.size > 60) memoria.clear(); memoria.set(llave, d);
          if (yo !== turno) return;
          d.quiso = loc && loc.quiso;
          if (seccion && loc) SECC.forEach(function (s) { if (s.k !== seccion && datos && datos[s.k] && !d[s.k].n) d[s.k] = datos[s.k]; });
          pintarBusqueda(q, d, true); panel.classList.remove('buscando');
        }).catch(function () { if (yo === turno) { panel.classList.remove('buscando'); pintarBusqueda(q, loc || {}, true); } });
      }, 130);
    }

    /* ── Abrir, cerrar, ir ── */
    function abrir(q) {
      if (abierto) { input.focus(); return; }
      abierto = true; antesFoco = document.activeElement;
      velo.hidden = panel.hidden = false; raiz.classList.add('es-abierto');
      input.value = typeof q === 'string' ? q : ''; seccion = ''; datos = null; vistaDe = '';
      input.focus(); buscar(); prender();
      if (!sugeridas && window.brokrSb) rpc('buscar_sugerencias').then(function (s) { sugeridas = s; if (abierto && input.value.trim().length < 2 && !tocado) inicio(); }).catch(function () {});
    }
    function cerrar() {
      if (!abierto) return; abierto = false; turno++;
      raiz.classList.remove('es-abierto'); velo.hidden = panel.hidden = true; panel.classList.remove('buscando');
      if (antesFoco && antesFoco.focus && document.contains(antesFoco)) antesFoco.focus({ preventScroll: true });
      sugeridas = null;
      apagar = setTimeout(function () { if (tr) { tr.terminate(); tr = null; memoria.clear(); vinculos.clear(); } }, 90000);
    }
    function ir(r, otra) {
      if (!r) return;
      if (r.clase === 'cecilia') {
        var q = input.value.trim(); cerrar(); document.querySelector('.bk-design-assistant').click();
        setTimeout(function () { var i = document.getElementById('bk-shk-input'); if (i) { i.value = q; i.focus(); } }, 120); return;
      }
      if (r.t && r.clase !== 'accion' && r.clase !== 'modulo') recordar(r);
      if (otra) { window.open(r.url, '_blank'); return; }
      var aqui = window.bkFichaDirecta && window.bkFichaDirecta.abrir(r.url);
      if (aqui) { cerrar(); return; }
      raiz.classList.add('es-yendo'); location.href = r.url;
    }
    // Una foto que ya no existe no deja el cuadro roto.
    raiz.addEventListener('error', function (e) { if (e.target.tagName === 'IMG') e.target.classList.add('sin-foto'); }, true);
    pill.addEventListener('click', function () { abrir(); });
    pill.addEventListener('pointerenter', function () { prender(); });
    velo.addEventListener('click', cerrar);
    $('.bkb-x').addEventListener('click', cerrar);
    input.addEventListener('input', buscar);
    panel.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (!filas.length) return; tocado = true; sel = (sel + (e.key === 'ArrowDown' ? 1 : -1) + filas.length) % filas.length; marcar(true); }
      else if (e.key === 'Enter' && e.target === input) { e.preventDefault(); ir(filas[sel], e.metaKey || e.ctrlKey); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); if (input.value) { input.value = ''; buscar(); input.focus(); } else cerrar(); }
      else if ((e.key === 'Tab' || (e.key === 'ArrowRight' && input.selectionStart === input.value.length)) && !e.shiftKey && e.target === input && fantasma.innerHTML) { e.preventDefault(); input.value = fantasma.textContent; buscar(); }
      else if (e.key === 'Tab') { // el foco no se sale de la ventana
        var f = Array.from(panel.querySelectorAll('input,button,a[href]')).filter(function (x) { return x.getClientRects().length; }), a = f[0], z = f[f.length - 1];
        if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); } else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
      }
    });
    lista.addEventListener('mousemove', function (e) { var f = e.target.closest('.bkb-f'); if (f && Number(f.dataset.i) !== sel) { sel = Number(f.dataset.i); tocado = true; marcar(false); } });
    panel.addEventListener('click', function (e) {
      var b = e.target.closest('[data-q],[data-mas],[data-sec],[data-ir],.bkb-f'); if (!b) return;
      if (b.dataset.q != null) { input.value = b.dataset.q; buscar(); input.focus(); }
      else if (b.dataset.mas) { input.value = input.value.trim() + ' ' + b.dataset.mas; buscar(); input.focus(); }
      else if (b.dataset.sec != null) { seccion = b.dataset.sec; buscar(); lista.scrollTop = 0; if (!tactil.matches) input.focus(); }
      else if (b.dataset.ir) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); ir({ url: b.getAttribute('href') }); }
      else ir(filas[Number(b.dataset.i)], e.metaKey || e.ctrlKey);
    });
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === 'k') { e.preventDefault(); if (abierto) cerrar(); else abrir(); }
      else if (e.key === '/' && !abierto && !e.metaKey && !e.ctrlKey && !(e.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName))) { e.preventDefault(); abrir(); }
    });
    // Al volver con "Atrás" la página puede salir de la memoria con la ventana abierta.
    addEventListener('pageshow', function (e) { if (e.persisted) { raiz.classList.remove('es-yendo'); cerrar(); } });
    window.brokrCmdk = { open: abrir, close: cerrar };
  };
})();
