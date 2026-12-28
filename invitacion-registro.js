/* Registro con invitación de una empresa (login.html?inv=…).
   El correo queda fijo y no se ofrece entrar con otra cuenta. Si la persona ya
   se registró con el enlace y no terminó, solo pide su contraseña.
   Usa las funciones globales de login.html: setTab, showMsg, sbAuth, SB_URL… */
(function () {
  'use strict';
  if (!INV_TOKEN) return;
  var API = 'https://api.broquer.app';
  var aUnirse = 'unirse.html?inv=' + encodeURIComponent(INV_TOKEN);
  var ver = function (id, si) { var n = document.getElementById(id); if (n) n.style.display = si ? '' : 'none'; };
  var texto = function (id, t) { document.getElementById(id).textContent = t; };
  var regreso = location.origin + location.pathname + '?inv=' + encodeURIComponent(INV_TOKEN);
  var correo = '';

  // Mientras se revisa la invitación no se muestra ningún formulario abierto.
  document.querySelectorAll('.bk-seg, .bk-oauth, .bk-divider, .bk-faceid').forEach(function (n) { n.style.display = 'none'; });
  ver('form-login', false);
  ver('form-signup', false);
  texto('form-title', 'Tu invitación');
  texto('form-sub', 'Revisando tu invitación…');

  // De regreso del correo de confirmación, si falta completar el perfil Inicio la retoma.
  if (location.hash.indexOf('access_token=') > -1) { try { localStorage.setItem('inv_pendiente', INV_TOKEN); } catch (_) {} }

  // La cuenta nace ligada a la invitación; el backend lo comprueba al aceptar.
  var original = window.sbAuth;
  window.sbAuth = async function (path, body) {
    // Si el registro sigue en otra página (perfil, contraseña), Inicio la retoma.
    try { localStorage.setItem('inv_pendiente', INV_TOKEN); } catch (_) {}
    if (path === 'signup') body = Object.assign({}, body, { data: { inv: INV_TOKEN }, redirect_to: regreso });
    var data = await original(path, body);
    var error = String((data && (data.error_code || '')) + ' ' + (data && (data.error_description || data.msg || data.error || ''))).toLowerCase();
    if (path.indexOf('token') === 0 && /email.not.confirmed/.test(error)) {
      await original('resend', { type: 'signup', email: correo, redirect_to: regreso });
      return { error: 'sin_confirmar', error_description: 'Falta confirmar tu correo. Te enviamos otro enlace a ' + correo + '.' };
    }
    return data;
  };

  function fijar(id) {
    var n = document.getElementById(id);
    n.value = correo;
    n.readOnly = true;
    n.setAttribute('aria-readonly', 'true');
  }

  async function iniciar() {
    var d;
    try {
      var r = await fetch(API + '/org/invitacion/' + encodeURIComponent(INV_TOKEN));
      if (!r.ok) throw new Error();
      d = await r.json();
    } catch (_) {
      texto('form-sub', 'No pudimos revisar tu invitación.');
      showMsg('Revisa tu internet y vuelve a abrir el enlace.');
      return;
    }
    if (!d.valida || d.cuenta === 'existente') { location.replace(aUnirse); return; }
    correo = String(d.email || '').trim().toLowerCase();
    fijar('l-email');
    fijar('s-email');
    texto('inv-empresa', d.empresa || 'Una inmobiliaria');
    texto('inv-email', correo);
    document.getElementById('inv-banner').classList.add('is-on');
    var pendiente = d.cuenta === 'pendiente';
    var aviso = document.getElementById('msg');
    var antes = [aviso.textContent, aviso.className];
    setTab(pendiente ? 'login' : 'signup');
    aviso.textContent = antes[0];
    aviso.className = antes[1];
    texto('form-title', pendiente ? 'Termina tu registro' : 'Crea tu cuenta');
    texto('form-sub', pendiente ? 'Ya creaste tu cuenta con este correo. Escribe tu contraseña para entrar al equipo.'
      : 'Con esta cuenta entras al equipo.');
  }
  iniciar();
})();
