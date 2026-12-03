// Asignar cada chat de WhatsApp a alguien del equipo: selector en la
// conversación, etiqueta en la lista y filtros "Mis chats" / "Sin asignar".
// Vive fuera de whatsapp.html (techo de tamaño); lo carga whatsapp-estados.js.
(function () {
  var EQUIPOS = {};      // numero_id -> [{user_id, nombre}]
  var CARGANDO = {};
  var YO = null;

  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function aviso(t) { if (typeof toast === 'function') toast(t); }

  async function equipo(numeroId) {
    var clave = numeroId || '_';
    if (EQUIPOS[clave]) return EQUIPOS[clave];
    if (!CARGANDO[clave]) {
      CARGANDO[clave] = fetch(API_BASE + '/whatsapp2/equipo' + (numeroId ? '?numero_id=' + encodeURIComponent(numeroId) : ''),
        { headers: w2Auth() }).then(function (r) { return r.ok ? r.json() : { miembros: [] }; })
        .then(function (d) { YO = d.yo || YO; EQUIPOS[clave] = d.miembros || []; return EQUIPOS[clave]; })
        .catch(function () { EQUIPOS[clave] = []; return []; });
    }
    return CARGANDO[clave];
  }

  function nombreDe(numeroId, userId) {
    var m = (EQUIPOS[numeroId || '_'] || []).find(function (x) { return x.user_id === userId; });
    if (userId && userId === YO) return 'Ti';
    return m ? m.nombre : 'alguien del equipo';
  }

  // ── Selector en la conversación ─────────────────────────────────────
  async function ponerSelector() {
    var conv = typeof W2_CONV_ACTUAL !== 'undefined' ? W2_CONV_ACTUAL : null;
    var cita = document.querySelector('.w2-iconbtn[title="Agendar cita"]');
    if (!conv || !cita || document.getElementById('w2-asignar')) return;
    var sel = document.createElement('select');
    sel.id = 'w2-asignar';
    sel.className = 'bk-select';
    sel.title = 'A quién le toca atender este chat';
    sel.style.cssText = 'width:auto;max-width:170px;height:36px;padding-top:0;padding-bottom:0;font-size:var(--fs-xs,13px);';
    sel.innerHTML = '<option value="">Sin asignar</option>';
    cita.parentNode.insertBefore(sel, cita);
    var miembros = await equipo(conv.numero_id);
    if (!document.body.contains(sel) || W2_CONV_ACTUAL !== conv) return;
    if (miembros.length < 2 && !conv.asignado_a) { sel.remove(); return; }   // equipo de una persona
    sel.innerHTML = '<option value="">Sin asignar</option>' + miembros.map(function (m) {
      return '<option value="' + esc(m.user_id) + '">' + (m.user_id === YO ? 'Yo (' + esc(m.nombre) + ')' : esc(m.nombre)) + '</option>';
    }).join('');
    sel.value = conv.asignado_a || '';
    sel.onchange = async function () {
      var antes = conv.asignado_a || '';
      var nuevo = sel.value;
      sel.disabled = true;
      try {
        var r = await fetch(API_BASE + '/whatsapp2/conversaciones/' + encodeURIComponent(conv.id) + '/asignar', {
          method: 'POST', headers: Object.assign({ 'Content-Type': 'application/json' }, w2Auth()),
          body: JSON.stringify({ asignado_a: nuevo || null })
        });
        var d = await r.json().catch(function () { return {}; });
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'No se pudo asignar el chat.');
        conv.asignado_a = nuevo || null;
        var enLista = (W2_CONVS || []).find(function (c) { return c.id === conv.id; });
        if (enLista) enLista.asignado_a = conv.asignado_a;
        aviso(nuevo ? 'Chat asignado a ' + (nuevo === YO ? 'ti' : nombreDe(conv.numero_id, nuevo)) + '.' : 'El chat quedó sin asignar.');
        if (typeof w2RefrescarMensajes === 'function') await w2RefrescarMensajes();
        w2RenderLista();
      } catch (e) {
        sel.value = antes;
        aviso(e.message);
      } finally { sel.disabled = false; }
    };
  }

  // ── Lista: etiqueta y filtros ─────────────────────────────────────────
  function ponerChips() {
    var chips = document.querySelector('.w2-chips');
    if (!chips || chips.querySelector('[data-filtro="mios"]')) return;
    [['mios', 'Mis chats'], ['sin_asignar', 'Sin asignar']].forEach(function (f) {
      var b = document.createElement('button');
      b.className = 'w2-chip'; b.dataset.filtro = f[0]; b.textContent = f[1];
      b.onclick = function () { w2Filtrar(f[0]); };
      chips.appendChild(b);
    });
  }

  function etiquetar() {
    var cont = document.getElementById('w2-list');
    if (!cont) return;
    var porId = {};
    (W2_CONVS || []).forEach(function (c) { porId[c.id] = c; });
    var faltan = {};
    cont.querySelectorAll('.w2-conv').forEach(function (el) {
      var m = /w2AbrirConversacion\('([^']+)'\)/.exec(el.getAttribute('onclick') || '');
      var c = m && porId[m[1]];
      if (!c || !c.asignado_a) return;
      if (!EQUIPOS[c.numero_id || '_']) { faltan[c.numero_id || '_'] = true; return; }
      var top = el.querySelector('.w2-conv__name');
      if (!top || el.querySelector('.w2-conv__asig')) return;
      var tag = document.createElement('span');
      tag.className = 'w2-conv__asig';
      tag.style.cssText = 'margin-left:6px;font-size:11px;font-weight:600;color:var(--sky-blue,#1a73e8);white-space:nowrap;';
      tag.textContent = '→ ' + (c.asignado_a === YO ? 'Ti' : nombreDe(c.numero_id, c.asignado_a));
      top.appendChild(tag);
    });
    var pendientes = Object.keys(faltan);
    if (pendientes.length) {
      Promise.all(pendientes.map(function (n) { return equipo(n === '_' ? null : n); })).then(function () { w2RenderLista(); });
    }
  }

  function enganchar() {
    if (typeof window.w2RenderThread === 'function' && !window.w2RenderThread._conAsignar) {
      var render = window.w2RenderThread;
      window.w2RenderThread = function () { var r = render.apply(this, arguments); ponerSelector(); return r; };
      window.w2RenderThread._conAsignar = true;
      // Si otro archivo ya había envuelto la función, conserva sus marcas.
      ['_conAdjuntos'].forEach(function (k) { if (render[k]) window.w2RenderThread[k] = true; });
    }
    if (typeof window.w2RenderLista === 'function' && !window.w2RenderLista._conAsignar) {
      var lista = window.w2RenderLista;
      window.w2RenderLista = function () {
        var filtro = W2_FILTRO;
        if (filtro !== 'mios' && filtro !== 'sin_asignar') { var r0 = lista.apply(this, arguments); etiquetar(); return r0; }
        var todas = W2_CONVS;
        W2_CONVS = todas.filter(function (c) {
          return filtro === 'mios' ? (YO && c.asignado_a === YO) : !c.asignado_a;
        });
        W2_FILTRO = 'todos';
        try { lista.apply(this, arguments); }
        finally { W2_CONVS = todas; W2_FILTRO = filtro; }
        var cont = document.getElementById('w2-list');
        if (cont && !cont.querySelector('.w2-conv')) {
          cont.innerHTML = '<div class="bk-hint" style="padding:var(--sp-4);">' +
            (filtro === 'mios' ? 'No tienes chats asignados.' : 'Todos los chats tienen a alguien asignado.') + '</div>';
        }
        etiquetar();
      };
      window.w2RenderLista._conAsignar = true;
    }
    ponerChips();
    equipo(null).then(function () { if (typeof w2RenderLista === 'function') w2RenderLista(); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', enganchar);
  else enganchar();
})();
