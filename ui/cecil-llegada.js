/* Llegada a Cecil con la sesión de Broquer (mudanza broquer.app → cecilapp.co).
 *
 * Broquer manda a la persona a https://cecilapp.co/<misma página>#cecil-sesion=<datos>.
 * El fragmento (#...) nunca viaja al servidor ni en el Referer. Este script corre
 * en línea, antes que cualquier otro de la página (lo inserta
 * scripts/build_cecil_canary.py al inicio de <head>), y:
 *   1. borra el fragmento de la barra y del historial de inmediato;
 *   2. valida los datos (versión, caducidad de 2 minutos, forma de los tokens y
 *      que el token sea de esa misma cuenta);
 *   3. guarda la sesión con las mismas llaves que usa login.html.
 * Si algo no cuadra no guarda nada: la persona solo tendrá que iniciar sesión.
 */
(function () {
  'use strict';
  var MARCA = '#cecil-sesion=';
  var hash;
  try { hash = location.hash || ''; } catch (_) { return; }
  if (hash.indexOf(MARCA) !== 0) return;

  function b64url(texto) {
    var s = String(texto).replace(/-/g, '+').replace(/_/g, '/');
    while (s.length % 4) s += '=';
    var bin = atob(s), bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder().decode(bytes);
  }

  var datos = null;
  try {
    var crudo = hash.slice(MARCA.length);
    if (crudo.length <= 16384) datos = JSON.parse(b64url(crudo));
  } catch (_) { datos = null; }

  // 1. Fuera de la barra y del historial, pase lo que pase.
  var resto = (datos && typeof datos.h === 'string' && datos.h.charAt(0) === '#' && datos.h.length < 2000 &&
    datos.h.indexOf(MARCA) !== 0) ? datos.h : '';
  try { history.replaceState(history.state, '', location.pathname + location.search + resto); } catch (_) {}

  // 2. Validación.
  if (!datos || typeof datos !== 'object' || datos.v !== 1) return;
  if (typeof datos.x !== 'number' || datos.x < Date.now() || datos.x > Date.now() + 10 * 60 * 1000) return;
  var JWT = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
  if (typeof datos.t !== 'string' || datos.t.length > 8192 || !JWT.test(datos.t)) return;
  if (typeof datos.r !== 'string' || !datos.r || datos.r.length > 2048 || !/^[\x21-\x7e]+$/.test(datos.r)) return;
  var u = datos.u;
  if (!u || typeof u !== 'object' || typeof u.id !== 'string' || !u.id) return;
  var sub = null;
  try { sub = JSON.parse(b64url(datos.t.split('.')[1])).sub; } catch (_) { sub = null; }
  if (sub !== u.id) return;

  // 3. Guardar la sesión (mismas llaves que login.html).
  try {
    var antes = null;
    try { antes = JSON.parse(localStorage.getItem('sb_user') || sessionStorage.getItem('sb_user') || 'null'); } catch (_) {}
    if (!antes || antes.id !== u.id) {
      // Otra cuenta tenía sesión en este navegador: quitar sus copias locales.
      Object.keys(localStorage)
        .filter(function (k) { return k.indexOf('brokr_contactos_cache') === 0 || k.indexOf('brokr_clientes_cache') === 0; })
        .forEach(function (k) { localStorage.removeItem(k); });
    }
    var usuario = JSON.stringify(u);
    localStorage.setItem('sb_token', datos.t);
    localStorage.setItem('sb_refresh', datos.r);
    localStorage.setItem('sb_user', usuario);
    localStorage.setItem('sesion_activa', 'true');
    sessionStorage.setItem('sb_token', datos.t);
    sessionStorage.setItem('sb_user', usuario);
  } catch (_) {}
})();
