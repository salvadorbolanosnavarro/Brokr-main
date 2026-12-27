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

/* Carga de contactos e inmuebles: pinta los primeros en cuanto llegan, baja el
   resto en paralelo y guarda una copia en IndexedDB (con miles de registros no
   cabe en localStorage) para abrir al instante la próxima vez.
   La copia es por cuenta y se borra al cerrar sesión: sólo vale mientras exista
   su marca en localStorage, que app-shell.js quita al salir. */
window.bkLista = function (cfg) {
  // cfg: tabla, orden, que (nombre visible), llave (sufijo de la copia), primera (filas de la 1.ª petición)
  var PAGINA = 1000, A_LA_VEZ = 5, PRIMERA = cfg.primera || 1000, BASE = 'bk-listas', PREFIJO = 'brokr_contactos_cache:';
  var estado = 'cargando', cola = Promise.resolve(), timer = null, alDia = false, listo;
  var primeraVez = new Promise(function (ok) { listo = function () { alDia = true; ok(); }; });
  function cuenta() {
    try { return JSON.parse(localStorage.getItem('sb_user') || sessionStorage.getItem('sb_user') || '{}').id || null; }
    catch (_) { return null; }
  }
  function conBase(modo, fn) {
    return new Promise(function (ok, mal) {
      var req = indexedDB.open(BASE, 1);
      req.onupgradeneeded = function () { req.result.createObjectStore('contactos'); };
      req.onerror = function () { mal(req.error); };
      req.onsuccess = function () {
        var db = req.result, tx = db.transaction('contactos', modo), r = fn(tx.objectStore('contactos'));
        db.onversionchange = function () { db.close(); };
        tx.oncomplete = function () { db.close(); ok(r && r.result); };
        tx.onerror = tx.onabort = function () { db.close(); mal(tx.error); };
      };
    });
  }
  async function leer() {
    // La página pinta con funciones de sus otros archivos (defer): esperarlos.
    if (document.readyState === 'loading') await new Promise(function (ok) { document.addEventListener('DOMContentLoaded', ok, { once: true }); });
    try {
      // Copias de versiones anteriores (las dos primeras no eran por cuenta).
      ['brokr_contactos_cache', 'brokr_clientes_cache', 'brokr_clientes_cache:' + cuenta()].forEach(function (k) { localStorage.removeItem(k); });
      var uid = cuenta(), vale = uid && localStorage.getItem(PREFIJO + uid) === 'idb';
      // Sin marca, o de otra cuenta: esa copia no se enseña, se borra.
      await conBase('readwrite', function (s) {
        s.openCursor().onsuccess = function (e) {
          var c = e.target.result; if (!c) return;
          if (!vale || String(c.key).split('|')[0] !== uid) c.delete();
          c.continue();
        };
      });
      if (!vale) return [];
      var filas = await conBase('readonly', function (s) { return s.get(uid + cfg.llave); });
      if (!Array.isArray(filas) || !filas.length) return [];
      if (estado === 'cargando') estado = 'listo';
      return filas;
    } catch (_) { return []; }
  }
  function guardar(filas) {
    if (estado !== 'listo') return;
    clearTimeout(timer);
    timer = setTimeout(async function () {
      try {
        var uid = cuenta(); if (!uid) return;
        await conBase('readwrite', function (s) { return s.put(filas, uid + cfg.llave); });
        if (cuenta() === uid) localStorage.setItem(PREFIJO + uid, 'idb');
      } catch (_) {}
    }, 600);
  }
  async function pagina(desde, cuantas) {
    var ruta = 'rest/v1/' + cfg.tabla + '?select=*&order=' + cfg.orden + '&limit=' + (cuantas || PAGINA) + '&offset=' + desde, r;
    for (var i = 0; i < 2; i++) {
      try { r = await window.brokrSb.fetch(ruta, desde ? {} : { headers: { Prefer: 'count=exact' } }); } catch (e) { if (i) throw e; continue; }
      if (r.ok) break;
    }
    if (!r || !r.ok) throw new Error('No se pudieron cargar los ' + cfg.que + ' (' + (r ? r.status : 'sin conexión') + ')');
    var filas = await r.json();
    return { filas: Array.isArray(filas) ? filas : [], total: Number((r.headers.get('content-range') || '').split('/')[1]) || 0 };
  }
  async function bajar(alPrimera) {
    // Con una primera petición chica, la siguiente sale a la vez para no esperar.
    var segunda = PRIMERA < PAGINA ? pagina(PRIMERA) : null;
    if (segunda) segunda.catch(function () {});
    var una = await pagina(0, PRIMERA), partes = [una.filas], total = una.total, sig = 1;
    var tramo = function (k) { return k === 1 && segunda ? segunda : pagina(PRIMERA + (k - 1) * PAGINA); };
    if (una.filas.length === PRIMERA && total !== PRIMERA) {
      if (alPrimera) {
        alPrimera(una.filas);
        var cuantos = document.getElementById(cfg.conteo);
        if (cuantos) cuantos.textContent = 'Cargando…';
      }
      if (total) {
        var n = 1 + Math.ceil((total - PRIMERA) / PAGINA);
        await Promise.all(Array.from({ length: Math.min(A_LA_VEZ, n - 1) }, async function () {
          while (sig < n) { var k = sig++; partes[k] = (await tramo(k)).filas; }
        }));
      } else {
        do { partes[sig] = (await tramo(sig)).filas; } while (partes[sig++].length === PAGINA);
      }
    }
    var vistos = new Set();
    function nuevas(filas) { return filas.filter(function (c) { return !vistos.has(c.id) && vistos.add(c.id); }); }
    var todos = nuevas([].concat.apply([], partes));
    // Algo cambió de lugar mientras bajaban: lo nuevo va al principio de la lista.
    if (todos.length < total) todos = nuevas((await pagina(0)).filas).concat(todos);
    return todos;
  }
  return {
    leer: leer,
    guardar: guardar,
    // Una descarga a la vez, para que una vieja no pise a una más reciente.
    traer: function (alPrimera) {
      var turno = cola.then(function () { return bajar(alPrimera); }).then(function (filas) {
        estado = 'listo'; listo(); guardar(filas); return filas;
      }, function (e) { listo(); if (estado === 'cargando') estado = 'error'; throw e; });
      cola = turno.catch(function () {});
      return turno;
    },
    // Un formulario no se llena con la copia de la visita anterior: pisaría lo que
    // otro cambió. Si aún no llega lo nuevo, regresa true y llama a `abrir` después.
    esperar: function (abrir) {
      if (alDia) return false;
      Promise.race([primeraVez, new Promise(function (ok) { setTimeout(ok, 8000); })]).then(function () {
        alDia = true; setTimeout(abrir, 0);  // después de que la página reciba las filas
      });
      return true;
    },
    completo: function () { return estado === 'listo'; },
    // Qué decir con la lista vacía mientras no se sabe si de verdad lo está.
    aviso: function (que) {
      que = que || cfg.que;
      return estado === 'listo' ? '' : '<div class="' + (cfg.clase || 'empty') + '" style="flex:1"><strong>' +
        (estado === 'cargando' ? 'Cargando ' + que + '…' : 'No se pudieron cargar tus ' + que) + '</strong>' +
        (estado === 'cargando' ? '' : '<p>Recarga la página.</p>') + '</div>';
    }
  };
};
// Contactos y Clientes comparten la misma copia.
window.bkContactos = bkLista({ tabla: 'contactos', orden: 'updated_at.desc,id.asc', que: 'contactos', llave: '', conteo: 'count-badge' });
window.bkInmuebles = bkLista({ tabla: 'propiedades', orden: 'created_at.desc,id.asc', que: 'inmuebles', llave: '|propiedades', primera: 100, clase: 'props-empty', conteo: 'props-count' });
