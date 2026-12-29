/* La ficha de un inmueble o contacto se abre al momento, en la misma pantalla.

   * Desde la lista: sin pestaña nueva y sin recargar. La liga cambia para poder
     compartirla, "Atrás" del navegador o del celular cierra la ficha y la lista
     conserva filtros, página y posición. Ctrl/⌘ + clic: pestaña nueva.
   * Con una liga (?id=…): pide sólo ese registro y enseña la ficha; la lista se
     prepara detrás y no se ve hasta cerrarla (html.bk-directo, lo pone la página).

   Envuelve las funciones de la página (openPropDetail, abrirDetalle…): va después
   de todas las que las definen. */
(function () {
  'use strict';
  var app = document.body.dataset.app;
  var P = {
    props: { pagina: 'propiedades.html', tabla: 'propiedades', ov: 'prop-detail-modal', abrir: 'openPropDetail', cerrar: 'closePropDetail',
      listas: function () { return bkInmuebles; }, filas: function () { return allProps; }, poner: function (f) { allProps = f; },
      actual: function () { return currentDetailId; }, que: 'ese inmueble', nuevo: function () { openPropForm(); } },
    contactos: { pagina: 'contactos.html' }, clientes: { pagina: 'clientes.html' },
  }[app];
  if (!P) return;
  if (app !== 'props') Object.assign(P, { tabla: 'contactos', ov: 'detail-ov', abrir: 'abrirDetalle', cerrar: 'cerrarDetalle',
    listas: function () { return bkContactos; }, filas: function () { return _contactosMem; }, poner: function (f) { _contactosMem = f; },
    actual: function () { return detContacto && detContacto.id; }, que: 'ese contacto', nuevo: function () { abrirModal(); } });

  var raiz = document.documentElement, params = new URLSearchParams(location.search);
  var directo = params.get('id') || params.get('propiedad') || params.get('contacto');
  var empujada = false, atendido = '', volverA = '', cerradaEn = { id: '', t: 0 };
  var _abrir = window[P.abrir], _cerrar = window[P.cerrar];
  function abierta() { var o = document.getElementById(P.ov); return !!o && o.classList.contains('is-open'); }
  function liga(id) { return P.pagina + '?id=' + encodeURIComponent(id); }
  function buscar(id) { return P.filas().find(function (x) { return String(x.id) === String(id); }); }
  function aviso(t) { (window.mostrarToast || window.showToast || function () {})(t); }
  function destapar() { raiz.classList.remove('bk-directo', 'bk-directo--listo'); }

  window[P.abrir] = function (id) {
    _abrir.apply(this, arguments);
    if (!abierta() || String(P.actual()) !== String(id)) return;
    raiz.classList.add('bk-directo--listo');
    var st = history.state;
    if (st && st.bkFicha) { if (st.bkFicha !== String(id)) history.replaceState({ bkFicha: String(id) }, '', liga(id)); }
    else if (String(id) === String(directo)) history.replaceState({ bkFicha: String(id) }, '');
    else { history.pushState({ bkFicha: String(id) }, '', liga(id)); empujada = true; }
  };
  window[P.cerrar] = function () {
    if (abierta()) cerradaEn = { id: String(P.actual()), t: Date.now() };
    _cerrar.apply(this, arguments);
    destapar(); directo = null;
    if (!(history.state && history.state.bkFicha)) return;
    if (empujada) { empujada = false; history.back(); } else history.replaceState(null, '', P.pagina);
  };
  addEventListener('popstate', function (e) {
    var id = e.state && e.state.bkFicha;
    if (!id) { empujada = false; if (abierta()) { _cerrar(); destapar(); } }
    else if (!abierta() || String(P.actual()) !== id) { empujada = true; if (buscar(id)) _abrir(id); else traer(id); }
  });

  // Editar desde la ficha regresa a la ficha, ya con lo guardado.
  if (app === 'props') {
    var _form = window.openPropForm, _cerrarForm = window.closePropModal;
    window.openPropForm = function (id) {
      if (id && cerradaEn.id === String(id) && Date.now() - cerradaEn.t < 300) volverA = String(id);
      return _form.apply(this, arguments);
    };
    window.closePropModal = function () {
      _cerrarForm.apply(this, arguments);
      if (volverA && document.getElementById('prop-modal').style.display === 'none') {
        var id = volverA; volverA = '';
        if (buscar(id)) setTimeout(function () { if (!abierta()) window[P.abrir](id); }, 30);
      }
    };
    window.abrirPropiedadEnPestana = function (id) {
      var e = window.event;
      if (e && (e.metaKey || e.ctrlKey || e.shiftKey)) window.open(liga(id), '_blank'); else window[P.abrir](id);
    };
    document.addEventListener('auxclick', function (e) {
      var t = e.button === 1 && e.target.closest && e.target.closest('.prop-card[data-id]');
      if (t) { e.preventDefault(); window.open(liga(t.dataset.id), '_blank'); }
    });
  }

  function conShell() {
    return window.brokrSb ? Promise.resolve() : new Promise(function (ok) { addEventListener('brokr-shell-ready', function () { ok(); }, { once: true }); });
  }
  // Pide un solo registro. Si ya estaba en memoria se enseña de inmediato y se
  // vuelve a pintar únicamente si llegó distinto.
  async function traer(id) {
    await conShell();
    var pide = window.brokrSb.rest(P.tabla + '?select=*&id=eq.' + encodeURIComponent(id)).then(function (f) { return f[0] || null; }, function () { return undefined; });
    await Promise.all([P.listas().leida, typeof cargarEtapas === 'function' && app !== 'props' ? cargarEtapas().catch(function () {}) : null]);
    var enMemoria = buscar(id);
    if (enMemoria) window[P.abrir](id);
    var fila = await pide;
    if (!fila) {
      if (!enMemoria) { destapar(); directo = null; history.replaceState(null, '', P.pagina); aviso(fila === null ? 'No encontramos ' + P.que + ' o no tienes acceso.' : 'No se pudo abrir. Revisa tu conexión.'); }
      return false;
    }
    var antes = buscar(id);
    if (!antes) P.poner(P.filas().concat([fila]));
    else if (JSON.stringify(antes) !== JSON.stringify(fila)) P.poner(P.filas().map(function (x) { return String(x.id) === String(id) ? fila : x; }));
    if (!enMemoria) window[P.abrir](id);
    else if (JSON.stringify(enMemoria) !== JSON.stringify(fila) && abierta() && String(P.actual()) === String(id) && !ocupada()) _abrir(id);
    return abierta();
  }
  // Alguien está escribiendo o ya cambió de pestaña: no se le repinta la ficha.
  function ocupada() {
    var o = document.getElementById(P.ov), a = document.activeElement, sel = o.querySelector('[role=tab][aria-selected=true]');
    return (a && o.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) || (sel && sel !== o.querySelector('[role=tab]'));
  }

  window.bkFichaDirecta = {
    // La página ya no tiene que abrir ?id= al terminar de bajar la lista.
    atendida: function (id) { return String(id) === atendido; },
    // Buscador: ¿esta liga es de la pantalla en la que ya estamos?
    abrir: function (url) {
      var u = new URL(url, location.href);
      if (u.pathname.split('/').pop() !== P.pagina) return false;
      if (u.searchParams.get('nuevo')) { P.nuevo(); return true; }
      var id = u.searchParams.get('id');
      if (!id) return false;
      if (buscar(id)) window[P.abrir](id); else traer(id);
      return true;
    },
  };

  if (directo) {
    atendido = String(directo);
    setTimeout(function () { if (!abierta()) destapar(); }, 12000);
    traer(directo).then(function (ok) {
      var tab = params.get('tab');
      if (ok && tab && typeof setDetTab === 'function') setDetTab(tab);
    }).catch(destapar);
  } else if (params.get('nuevo')) {
    history.replaceState(null, '', P.pagina);
    conShell().then(function () { return P.listas().leida; }).then(function () { P.nuevo(); });
  }
})();
