/* Ventana única: conservar los datos de la cuenta anterior o ver lo mismo que
   el equipo. La carga app-shell.js. El backend dice a quién le toca (casi nadie)
   y guarda la elección, que es definitiva: por eso no se puede cerrar sin
   elegir. Al dueño le muestra el aviso cuando alguien decide conservarlos. */
(function () {
  'use strict';
  const RUTA = '/org/datos-anteriores';
  const ESPERA = 10 * 60 * 1000;   // a quien no le toca se le vuelve a revisar cada 10 min
  const TEXTO = 'Detectamos que algunos contactos e inmuebles no coinciden con los de tu equipo. ¿Quieres conservarlos? '
    + 'Si no, podemos actualizar tu cuenta para que veas exactamente lo mismo que tus compañeros. '
    + 'Si eliges conservarlos, le notificaremos al dueño de la empresa.';
  const CSS = `.bk-datos{position:fixed;inset:0;z-index:2147483000;display:grid;place-items:center;padding:var(--sp-5);background:color-mix(in srgb,var(--ink) 55%,transparent);overflow-y:auto}
.bk-datos__caja{width:min(100%,460px);padding:var(--sp-7) var(--sp-6);border:1px solid var(--line);border-radius:var(--r-xl);background:var(--paper);color:var(--ink);box-shadow:var(--shadow-md);outline:none;font-family:var(--font-sans)}
.bk-datos__caja p{margin:0 0 var(--sp-6);font-size:var(--fs-body);line-height:var(--lh);color:var(--ink)}
.bk-datos__caja .bk-datos__err{margin:0 0 var(--sp-4);font-size:var(--fs-sm);color:var(--danger)}
.bk-datos__btns{display:flex;flex-direction:column;gap:var(--sp-3)}
.bk-datos__btns .bk-btn{width:100%;min-height:var(--h);white-space:normal}`;

  function ventana(texto, botones) {
    const capa = document.createElement('div');
    capa.className = 'bk-datos';
    capa.innerHTML = '<style></style><div class="bk-datos__caja" role="alertdialog" aria-modal="true" aria-describedby="bk-datos-txt">'
      + '<p id="bk-datos-txt"></p><div class="bk-datos__err" role="alert" hidden></div><div class="bk-datos__btns"></div></div>';
    capa.querySelector('style').textContent = CSS;
    capa.querySelector('p').textContent = texto;
    const err = capa.querySelector('.bk-datos__err');
    const zona = capa.querySelector('.bk-datos__btns');
    botones.forEach(b => {
      const n = document.createElement('button');
      n.type = 'button';
      n.className = 'bk-btn bk-btn--ghost';
      n.textContent = b.texto;
      n.addEventListener('click', async () => {
        const todos = [...zona.children];
        todos.forEach(x => { x.disabled = true; });
        err.hidden = true;
        try { await b.accion(); } catch (e) {
          err.textContent = e.message || 'No se pudo guardar. Intenta de nuevo.';
          err.hidden = false;
          todos.forEach(x => { x.disabled = false; });
        }
      });
      zona.appendChild(n);
    });
    // Nada detrás se puede usar y ninguna tecla la cierra.
    const teclas = e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); }
      if (e.key !== 'Tab') return;
      const n = [...zona.children];
      const i = n.indexOf(document.activeElement);
      e.preventDefault();
      n[(i + (e.shiftKey ? n.length - 1 : 1) + n.length) % n.length].focus();
    };
    const overflow = document.documentElement.style.overflow;
    document.addEventListener('keydown', teclas, true);
    document.documentElement.style.overflow = 'hidden';
    document.body.appendChild(capa);
    capa.querySelector('.bk-datos__caja').tabIndex = -1;
    capa.querySelector('.bk-datos__caja').focus();
    return () => {
      document.removeEventListener('keydown', teclas, true);
      document.documentElement.style.overflow = overflow;
      capa.remove();
    };
  }

  // Copias guardadas en este navegador con lo que ya no debe verse.
  function borrarCopias() {
    try {
      Object.keys(localStorage).filter(k => /^brokr_(contactos|clientes)_cache/.test(k))
        .forEach(k => localStorage.removeItem(k));
      Object.keys(sessionStorage).filter(k => !k.startsWith('sb_')).forEach(k => sessionStorage.removeItem(k));
      indexedDB.deleteDatabase('bk-listas');
      caches.keys().then(ks => ks.forEach(k => caches.delete(k))).catch(() => {});
    } catch (_) {}
  }

  window.bkAvisoDatosEmpresa = async function ({ api, getToken, userId }) {
    const marca = 'bk_datos_empresa:' + userId;
    try { if (Date.now() - Number(sessionStorage.getItem(marca) || 0) < ESPERA) return; } catch (_) {}
    const pedir = async (ruta, body) => {
      let r;
      try {
        r = await fetch(api + ruta, {
          method: body ? 'POST' : 'GET',
          headers: { Authorization: 'Bearer ' + getToken(), 'Content-Type': 'application/json' },
          body: body ? JSON.stringify(body) : undefined,
        });
      } catch (_) { throw new Error('Sin conexión. Revisa tu internet e intenta de nuevo.'); }
      const d = await r.json().catch(() => ({}));
      if (!r.ok && r.status !== 409) throw new Error(d.detail || 'Algo salió mal. Intenta de nuevo.');
      return d;
    };

    let d;
    try { d = await pedir(RUTA); } catch (_) { return; }
    if (d.ventana) {
      const elegir = eleccion => async () => {
        await pedir(RUTA, { eleccion });   // 409: ya había elegido en otra pestaña
        borrarCopias();
        location.reload();
      };
      ventana(TEXTO, [
        { texto: 'Conservarlos', accion: elegir('conservar') },
        { texto: 'Ver lo mismo que mis compañeros', accion: elegir('equipo') },
      ]);
      return;
    }
    if (d.aviso) {
      const cerrar = ventana(d.aviso, [
        { texto: 'Entendido', accion: async () => { await pedir(RUTA + '/aviso-visto', {}); cerrar(); } },
      ]);
      return;
    }
    try { sessionStorage.setItem(marca, String(Date.now())); } catch (_) {}
  };
})();
