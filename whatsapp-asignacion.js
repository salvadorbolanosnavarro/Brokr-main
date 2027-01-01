// Asignar cada chat de WhatsApp a alguien del equipo.
// Diseño: no le quita espacio a nada de lo que ya existe.
//  · En la conversación: un botón redondo más (igual que los demás íconos)
//    con las iniciales de quien lo atiende; al tocarlo sale un menú chico.
//  · En la lista: un circulito con iniciales junto a la hora, sin tocar el nombre.
//  · Un solo filtro nuevo, "Mis chats", para que los filtros quepan en un renglón.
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
  function iniciales(n) {
    var p = String(n || '?').trim().split(/\s+/);
    return ((p[0] || '?')[0] + (p.length > 1 ? p[1][0] : '')).toUpperCase();
  }

  (function estilos() {
    if (document.getElementById('w2-asig-css')) return;
    var s = document.createElement('style');
    s.id = 'w2-asig-css';
    s.textContent =
      '.w2-asig{position:relative;flex:none;}' +
      '.w2-asig__ini{width:26px;height:26px;border-radius:50%;display:flex;align-items:center;justify-content:center;' +
        'font-size:11px;font-weight:800;background:var(--sky-canvas,#e8f0fe);color:var(--sky-blue,#1a73e8);}' +
      '.w2-asig__menu{position:absolute;right:0;top:calc(100% + 6px);z-index:50;min-width:210px;padding:6px;' +
        'background:var(--bone,#fff);border:1px solid var(--line,#e5e5e5);border-radius:14px;box-shadow:0 10px 30px rgba(0,0,0,.12);}' +
      '.w2-asig__tit{font-size:var(--fs-caption,12px);color:var(--mute,#777);padding:6px 10px 4px;}' +
      '.w2-asig__op{display:flex;align-items:center;gap:10px;width:100%;padding:8px 10px;border:0;background:none;' +
        'border-radius:10px;cursor:pointer;font:inherit;font-size:var(--fs-sm,14px);color:var(--ink,#111);text-align:left;}' +
      '.w2-asig__op:hover{background:var(--shell,#f4f4f4);}' +
      '.w2-asig__op.is-on{font-weight:700;}' +
      '.w2-asig__op.is-on::after{content:"✓";margin-left:auto;color:var(--sky-blue,#1a73e8);}' +
      '.w2-conv__asig{width:18px;height:18px;border-radius:50%;flex:none;display:flex;align-items:center;justify-content:center;' +
        'font-size:9px;font-weight:800;background:var(--sky-canvas,#e8f0fe);color:var(--sky-blue,#1a73e8);}' +
      // En celular el encabezado del chat no cabía en un renglón (ya pasaba antes
      // de la asignación): los botones bajan a un segundo renglón completo.
      '@media (max-width:720px){' +
        '.w2-thread__head{flex-wrap:wrap;row-gap:8px;}' +
        '.w2-thread__acts{order:3;width:100%;justify-content:space-between;position:relative;}' +
        '.w2-thread__acts .w2-asig{position:static;}' +
      '}';
    document.head.appendChild(s);
  })();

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

  // La asignación de la conversación no identifica al autor de un mensaje.
  window.w2AutorMensaje = function (mensaje, numeroId) {
    var personas = EQUIPOS[numeroId || '_'];
    var id = mensaje._pendiente ? YO : mensaje.autor_id;
    if (!personas || !personas.length) return null;
    var ids = personas.map(function (p) { return p.user_id; }).sort();
    var i = ids.indexOf(id);
    if (i < 0) return { nombre: personas.length === 1 ? 'Asesor' : 'Equipo' };
    var colores = ['#dceaff', '#eae2ff', '#f9e0ed', '#d7effb', '#e0e3ff'];
    return {
      nombre: miembro(numeroId, id).nombre || 'Asesor',
      color: colores[i] || 'hsl(' + (190 + (i * 53) % 145) + ', 70%, 91%)'
    };
  };

  function miembro(numeroId, userId) {
    return (EQUIPOS[numeroId || '_'] || EQUIPOS._ || []).find(function (x) { return x.user_id === userId; });
  }
  function nombreDe(numeroId, userId) {
    var m = miembro(numeroId, userId);
    return m ? m.nombre : 'alguien del equipo';
  }
  function hayEquipo() {
    return Object.keys(EQUIPOS).some(function (k) { return (EQUIPOS[k] || []).length > 1; });
  }

  var ICONO_SIN = '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="10" cy="8" r="3.4"/><path d="M3.5 20c0-3.6 2.9-5.6 6.5-5.6 1.3 0 2.5.3 3.5.8"/><path d="M18 14v6M15 17h6"/></svg>';

  function cerrarMenu() {
    var m = document.querySelector('.w2-asig__menu');
    if (m) m.remove();
    document.removeEventListener('click', fueraDelMenu, true);
  }
  function fueraDelMenu(e) { if (!e.target.closest('.w2-asig')) cerrarMenu(); }

  function pintarBoton(btn, conv) {
    var quien = conv.asignado_a;
    if (quien) {
      var n = quien === YO ? 'ti' : nombreDe(conv.numero_id, quien);
      btn.title = 'Lo atiende ' + n + ' · tocar para cambiar';
      btn.innerHTML = '<span class="w2-asig__ini">' + esc(iniciales(quien === YO ? (miembro(conv.numero_id, quien) || {}).nombre || 'Yo' : n)) + '</span>';
    } else {
      btn.title = 'Asignar este chat a alguien del equipo';
      btn.innerHTML = ICONO_SIN;
    }
  }

  async function asignar(conv, nuevo, btn) {
    cerrarMenu();
    if ((conv.asignado_a || null) === (nuevo || null)) return;
    btn.disabled = true;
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
      pintarBoton(btn, conv);
      aviso(nuevo ? 'Chat asignado a ' + (nuevo === YO ? 'ti' : nombreDe(conv.numero_id, nuevo)) + '.' : 'El chat quedó sin asignar.');
      if (typeof w2RefrescarMensajes === 'function') await w2RefrescarMensajes();
      w2RenderLista();
    } catch (e) {
      aviso(e.message);
    } finally { btn.disabled = false; }
  }

  function abrirMenu(cont, btn, conv, miembros) {
    if (cont.querySelector('.w2-asig__menu')) { cerrarMenu(); return; }
    cerrarMenu();
    var menu = document.createElement('div');
    menu.className = 'w2-asig__menu';
    var ops = [{ user_id: '', nombre: 'Sin asignar' }].concat(miembros);
    menu.innerHTML = '<div class="w2-asig__tit">¿Quién atiende este chat?</div>' + ops.map(function (m) {
      var on = (conv.asignado_a || '') === m.user_id;
      var txt = m.user_id && m.user_id === YO ? esc(m.nombre) + ' (yo)' : esc(m.nombre);
      var ini = m.user_id ? '<span class="w2-asig__ini">' + esc(iniciales(m.nombre)) + '</span>' : '<span class="w2-asig__ini" style="background:var(--shell,#f4f4f4);color:var(--mute,#777);">–</span>';
      return '<button type="button" class="w2-asig__op' + (on ? ' is-on' : '') + '" data-u="' + esc(m.user_id) + '">' + ini + '<span>' + txt + '</span></button>';
    }).join('');
    menu.addEventListener('click', function (e) {
      var op = e.target.closest('.w2-asig__op');
      if (op) asignar(conv, op.dataset.u || null, btn);
    });
    cont.appendChild(menu);
    setTimeout(function () { document.addEventListener('click', fueraDelMenu, true); }, 0);
  }

  // ── Botón en la conversación ────────────────────────────────────────
  async function ponerBoton() {
    var conv = typeof W2_CONV_ACTUAL !== 'undefined' ? W2_CONV_ACTUAL : null;
    var cita = document.querySelector('.w2-iconbtn[title="Agendar cita"]');
    if (!conv || !cita || document.getElementById('w2-asignar')) return;
    var miembros = await equipo(conv.numero_id);
    if (W2_CONV_ACTUAL !== conv || !document.body.contains(cita) || document.getElementById('w2-asignar')) return;
    // El historial puede llegar antes que la lista. No reconstruir audios ni cambiar el scroll.
    document.querySelectorAll('#w2-thread-msgs .cecil-author[data-author]:not([data-author=""])').forEach(function (firma) {
      var autor = window.w2AutorMensaje({ autor_id: firma.dataset.author }, conv.numero_id);
      if (!autor) return;
      firma.textContent = autor.nombre;
      firma.parentElement.style.setProperty('--autor', autor.color || '#dceaff');
    });
    if (miembros.length < 2 && !conv.asignado_a) return;   // equipo de una persona: nada que asignar
    var cont = document.createElement('div');
    cont.className = 'w2-asig';
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'w2-asignar';
    btn.className = 'w2-iconbtn';
    pintarBoton(btn, conv);
    btn.onclick = function (e) { e.stopPropagation(); abrirMenu(cont, btn, conv, miembros); };
    cont.appendChild(btn);
    cita.parentNode.insertBefore(cont, cita);
  }

  // ── Lista: circulito con iniciales y filtro "Mis chats" ─────────────
  function ponerChip() {
    var chips = document.querySelector('.w2-chips');
    if (!chips || chips.querySelector('[data-filtro="mios"]') || !hayEquipo()) return;
    var b = document.createElement('button');
    b.className = 'w2-chip'; b.dataset.filtro = 'mios'; b.textContent = 'Mis chats';
    b.onclick = function () { w2Filtrar('mios'); };
    chips.appendChild(b);
  }

  function marcar() {
    var cont = document.getElementById('w2-list');
    if (!cont) return;
    var porId = {};
    (W2_CONVS || []).forEach(function (c) { porId[c.id] = c; });
    var faltan = {};
    cont.querySelectorAll('.w2-conv').forEach(function (el) {
      var m = /w2AbrirConversacion\('([^']+)'\)/.exec(el.getAttribute('onclick') || '');
      var c = m && porId[m[1]];
      if (!c || !c.asignado_a || el.querySelector('.w2-conv__asig')) return;
      if (!EQUIPOS[c.numero_id || '_'] && !EQUIPOS._) { faltan[c.numero_id || '_'] = true; return; }
      var hora = el.querySelector('.w2-conv__time');
      if (!hora) return;
      var n = c.asignado_a === YO ? 'ti' : nombreDe(c.numero_id, c.asignado_a);
      var mi = miembro(c.numero_id, c.asignado_a);
      var tag = document.createElement('span');
      tag.className = 'w2-conv__asig';
      tag.title = 'Lo atiende ' + n;
      tag.textContent = iniciales(mi ? mi.nombre : n);
      // Hora y circulito juntos a la derecha; el nombre conserva todo su espacio.
      var grupo = document.createElement('span');
      grupo.style.cssText = 'display:flex;align-items:center;gap:6px;flex:none;';
      hora.parentNode.insertBefore(grupo, hora);
      grupo.appendChild(tag);
      grupo.appendChild(hora);
    });
    var pendientes = Object.keys(faltan);
    if (pendientes.length) {
      Promise.all(pendientes.map(function (n) { return equipo(n === '_' ? null : n); })).then(function () { w2RenderLista(); });
    }
  }

  function enganchar() {
    if (typeof window.w2RenderThread === 'function' && !window.w2RenderThread._conAsignar) {
      var render = window.w2RenderThread;
      window.w2RenderThread = function () { cerrarMenu(); var r = render.apply(this, arguments); ponerBoton(); return r; };
      window.w2RenderThread._conAsignar = true;
      // Si otro archivo ya había envuelto la función, conserva sus marcas.
      ['_conAdjuntos'].forEach(function (k) { if (render[k]) window.w2RenderThread[k] = true; });
    }
    if (typeof window.w2RenderLista === 'function' && !window.w2RenderLista._conAsignar) {
      var lista = window.w2RenderLista;
      window.w2RenderLista = function () {
        var filtro = W2_FILTRO;
        if (filtro !== 'mios') { var r0 = lista.apply(this, arguments); marcar(); return r0; }
        var todas = W2_CONVS;
        W2_CONVS = todas.filter(function (c) { return YO && c.asignado_a === YO; });
        W2_FILTRO = 'todos';
        try { lista.apply(this, arguments); }
        finally { W2_CONVS = todas; W2_FILTRO = filtro; }
        var cont = document.getElementById('w2-list');
        if (cont && !cont.querySelector('.w2-conv')) {
          cont.innerHTML = '<div class="bk-hint" style="padding:var(--sp-4);">No tienes chats asignados.</div>';
        }
        marcar();
      };
      window.w2RenderLista._conAsignar = true;
    }
    equipo(null).then(function () { ponerChip(); if (typeof w2RenderLista === 'function') w2RenderLista(); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', enganchar);
  else enganchar();
})();
