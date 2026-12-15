// IA propia: conectar la cuenta de Claude o ChatGPT del usuario para que la IA
// de su WhatsApp se cobre a esa cuenta. Tarjeta en "Recepción IA".
// Vive fuera de whatsapp.html (techo de tamaño); lo carga whatsapp-estados.js.
(function () {
  var AYUDA = {
    anthropic: { nombre: 'Claude', donde: 'console.anthropic.com → Settings → API Keys', ej: 'sk-ant-…' },
    openai: { nombre: 'ChatGPT', donde: 'platform.openai.com → API keys', ej: 'sk-…' }
  };
  function aviso(t) { if (typeof toast === 'function') toast(t); }
  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function tarjeta() {
    var card = document.getElementById('w2-iap');
    if (card) return card;
    var form = document.querySelector('#w2-view-entrenamiento form');
    if (!form) return null;
    card = document.createElement('div');
    card.id = 'w2-iap';
    card.className = 'bk-card bk-card--pad';
    card.style.marginTop = 'var(--sp-5)';
    form.parentNode.insertBefore(card, form.nextSibling);
    return card;
  }

  function cabeza() {
    return '<div class="bk-card__head"><div>' +
      '<h2 class="bk-card__title">Usa tu propia cuenta de IA (opcional)</h2>' +
      '<div class="bk-hint">Si conectas tu cuenta de Claude o de ChatGPT, lo que gasta la IA en tus WhatsApp (contestar, dar ' +
      'seguimiento, leer fotos, dar de alta propiedades de colegas y tus órdenes por WhatsApp) se cobra a esa cuenta. Aplica a ' +
      'todos tus números. Sin cuenta propia, las fotos se guardan sin leer. Si un día tu cuenta falla o se queda sin saldo, ' +
      'te avisamos y los chats pasan a manual.</div></div></div>';
  }

  function pintarConectada(e) {
    var card = tarjeta();
    if (!card) return;
    var estado = e.valida
      ? '<span style="color:var(--success);font-weight:700;">● Funcionando</span>'
      : '<span style="color:var(--danger);font-weight:700;">● No está funcionando</span>';
    card.innerHTML = cabeza() +
      '<div class="bk-cluster" style="align-items:center;gap:var(--sp-3);flex-wrap:wrap;margin-top:var(--sp-3);">' +
        '<div style="flex:1;min-width:220px;">' +
          '<div style="font-weight:700;">' + esc(e.nombre) + (e.termina_en ? ' · llave que termina en ' + esc(e.termina_en) : '') + '</div>' +
          '<div class="bk-hint">' + estado + (e.modelo ? ' · modelo ' + esc(e.modelo) : '') + '</div>' +
          (!e.valida && e.error ? '<div class="bk-hint" style="color:var(--danger);">' + esc(e.error) + ' Pega una llave nueva para volver a usar tu cuenta.</div>' : '') +
        '</div>' +
        '<button type="button" class="bk-btn bk-btn--ghost bk-btn--sm" id="w2-iap-cambiar">Cambiar llave</button>' +
        '<button type="button" class="bk-btn bk-btn--ghost bk-btn--sm" id="w2-iap-quitar">Desconectar</button>' +
      '</div>';
    document.getElementById('w2-iap-cambiar').onclick = function () { pintarFormulario(e.proveedor); };
    document.getElementById('w2-iap-quitar').onclick = quitar;
  }

  function pintarFormulario(proveedor) {
    var card = tarjeta();
    if (!card) return;
    proveedor = proveedor || 'anthropic';
    card.innerHTML = cabeza() +
      '<div class="w2-form-grid" style="margin-top:var(--sp-3);max-width:760px;">' +
        '<div class="bk-field"><label class="bk-label" for="w2-iap-prov">¿Cuál usas?</label>' +
          '<select class="bk-select" id="w2-iap-prov">' +
            '<option value="anthropic">Claude</option><option value="openai">ChatGPT</option>' +
          '</select></div>' +
        '<div class="bk-field"><label class="bk-label" for="w2-iap-llave">Tu llave (API key)</label>' +
          '<input class="bk-input" id="w2-iap-llave" type="password" autocomplete="off" spellcheck="false"/></div>' +
      '</div>' +
      '<div class="bk-hint" id="w2-iap-donde"></div>' +
      '<div class="bk-cluster" style="justify-content:flex-end;margin-top:var(--sp-3);">' +
        '<button type="button" class="bk-btn bk-btn--forest" id="w2-iap-guardar">Conectar</button>' +
      '</div>';
    var sel = document.getElementById('w2-iap-prov');
    sel.value = proveedor;
    function ayuda() {
      var a = AYUDA[sel.value];
      document.getElementById('w2-iap-llave').placeholder = a.ej;
      document.getElementById('w2-iap-donde').textContent = 'La sacas en ' + a.donde + '. Es distinta a tu suscripción mensual de ' +
        a.nombre + ': se paga por uso desde esa misma página. Broquer la guarda cifrada y nunca la vuelve a mostrar completa.';
    }
    sel.onchange = ayuda;
    ayuda();
    document.getElementById('w2-iap-guardar').onclick = guardar;
  }

  async function cargar() {
    if (!tarjeta()) return;
    try {
      var r = await fetch(API_BASE + '/whatsapp2/ia-propia', { headers: w2Auth() });
      var e = r.ok ? await r.json() : { conectada: false };
      if (e.conectada) pintarConectada(e); else pintarFormulario();
    } catch (err) { pintarFormulario(); }
  }

  async function guardar() {
    var btn = document.getElementById('w2-iap-guardar');
    var llave = document.getElementById('w2-iap-llave').value.trim();
    if (!llave) { aviso('Pega tu llave primero.'); return; }
    btn.disabled = true; btn.textContent = 'Probando la llave…';
    try {
      var r = await fetch(API_BASE + '/whatsapp2/ia-propia', {
        method: 'PUT', headers: Object.assign({ 'Content-Type': 'application/json' }, w2Auth()),
        body: JSON.stringify({ proveedor: document.getElementById('w2-iap-prov').value, llave: llave })
      });
      var d = await r.json().catch(function () { return {}; });
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'No se pudo conectar la llave.');
      pintarConectada(d);
      aviso('Listo: tu IA de WhatsApp ya usa tu cuenta de ' + d.nombre + '.');
    } catch (e) {
      aviso(e.message);
      btn.disabled = false; btn.textContent = 'Conectar';
    }
  }

  async function quitar() {
    if (!confirm('¿Desconectar tu cuenta? La IA dejará de leer fotos, dar de alta propiedades de colegas y atender tus órdenes por WhatsApp.')) return;
    try {
      var r = await fetch(API_BASE + '/whatsapp2/ia-propia', { method: 'DELETE', headers: w2Auth() });
      if (!r.ok) throw new Error();
      pintarFormulario();
      aviso('Cuenta desconectada.');
    } catch (e) { aviso('No se pudo desconectar. Intenta de nuevo.'); }
  }

  function enganchar() {
    if (typeof window.w2CargarEntrenamiento === 'function' && !window.w2CargarEntrenamiento._conIaPropia) {
      var original = window.w2CargarEntrenamiento;
      var envuelta = async function () {
        var r = await original.apply(this, arguments);
        if (!document.getElementById('w2-iap')) cargar();
        return r;
      };
      // Conserva las marcas de otros archivos que ya la envolvieron.
      Object.keys(original).forEach(function (k) { envuelta[k] = original[k]; });
      envuelta._conIaPropia = true;
      window.w2CargarEntrenamiento = envuelta;
    }
    if (!document.getElementById('w2-view-entrenamiento').hidden) cargar();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', enganchar);
  else enganchar();
})();
