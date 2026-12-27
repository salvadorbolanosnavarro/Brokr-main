/* Listas largas por partes: con miles de contactos, dibujar todas las tarjetas
   de golpe traba la pantalla entera (cada ventana que se abre las recalcula).
   Pinta las primeras y agrega más conforme se acerca el final. */
(function () {
  var PASO = 100;
  function mismos(a, b) {
    if (!a || a.length !== b.length) return false;
    for (var i = 0; i < a.length; i++) if (a[i] !== b[i].id) return false;
    return true;
  }
  window.bkPintarPorPartes = function (cont, filas, html) {
    var previo = cont._bkPartes;
    if (previo && previo.obs) previo.obs.disconnect();
    // Misma lista (p. ej. al marcar una casilla): conservar lo ya desplegado.
    var n = previo && mismos(previo.ids, filas) ? Math.max(PASO, previo.n) : PASO;
    var est = cont._bkPartes = { ids: filas.map(function (f) { return f.id; }), n: Math.min(n, filas.length), obs: null };
    cont.innerHTML = filas.slice(0, est.n).map(html).join('');
    if (est.n >= filas.length) return;
    var fin = document.createElement('div');
    fin.setAttribute('aria-hidden', 'true');
    fin.style.cssText = 'height:1px;flex:none';
    cont.appendChild(fin);
    est.obs = new IntersectionObserver(function (v) {
      if (!v.some(function (e) { return e.isIntersecting; })) return;
      if (!fin.isConnected) { est.obs.disconnect(); return; }
      fin.insertAdjacentHTML('beforebegin', filas.slice(est.n, est.n + PASO).map(html).join(''));
      est.n = Math.min(est.n + PASO, filas.length);
      est.obs.unobserve(fin);
      if (est.n < filas.length) est.obs.observe(fin); else fin.remove();
    }, { rootMargin: '1200px' });
    est.obs.observe(fin);
  };
})();
