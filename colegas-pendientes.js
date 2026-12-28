// ─────────────────────────────────────────────────────────────────────────
// colegas-pendientes.js · "Propiedades de colegas por completar"
//
// Borradores que Cecilia armó con lo que un colega compartió por WhatsApp y
// que todavía no están completos. Viven en su propia pestaña de Inmuebles, que
// solo aparece si hay alguno (o si llegas desde la notificación). El asesor
// decide: abrir el chat, darla de alta así (queda "Ajena") o descartarla.
// Lo carga propiedades-plus.js; usa getValidToken y mostrarToast de
// propiedades.html.
// ─────────────────────────────────────────────────────────────────────────
(function () {
  'use strict';
  var API = window.API_BASE || 'https://api.broquer.app';

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function dinero(n) { n = Number(n); return n > 0 ? '$' + n.toLocaleString('es-MX', { maximumFractionDigits: 0 }) : ''; }
  async function api(path, method) {
    var token = await getValidToken();
    var r = await fetch(API + '/whatsapp2' + path, { method: method || 'GET', headers: { Authorization: 'Bearer ' + token } });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  }

  function titulo(d) {
    var t = (d.tipo || 'Propiedad'); t = t.charAt(0).toUpperCase() + t.slice(1);
    var lugar = d.colonia || d.ciudad || '';
    return t + (d.operacion ? ' en ' + d.operacion : '') + (lugar ? ' en ' + lugar : '');
  }

  function tarjeta(b) {
    var d = b.datos || {};
    var horas = Math.floor((Date.now() - new Date(b.created_at).getTime()) / 36e5);
    var estado = b.estado === 'por_completar'
      ? '<span class="cp-badge cp-vencido">Sin respuesta en 72 h</span>'
      : '<span class="cp-badge">Esperando al colega · ' + horas + ' h</span>';
    var chat = b.conversacion_id ? '<a class="cp-btn" href="whatsapp.html?c=' + encodeURIComponent(b.conversacion_id) + '#chats">Abrir chat</a>' : '';
    return '<div class="cp-item" data-id="' + esc(b.id) + '">' +
      '<div class="cp-main"><strong>' + esc(titulo(d)) + '</strong> ' + esc(dinero(d.precio)) + ' ' + estado +
      '<div class="cp-sub">De ' + esc(b.colega_nombre || b.colega_telefono || '') +
      (b.colega_telefono && b.colega_nombre ? ' · ' + esc(b.colega_telefono) : '') +
      ' · ' + (b.num_fotos || 0) + ' fotos</div>' +
      '<div class="cp-sub">Falta: ' + esc((b.faltantes || []).join(', ') || '—') + '</div></div>' +
      '<div class="cp-acc">' + chat +
      '<button type="button" class="cp-btn" data-acc="crear">Darla de alta así</button>' +
      '<button type="button" class="cp-btn cp-sec" data-acc="descartar">Descartar</button></div></div>';
  }

  // Pestañas de Inmuebles: la lista de siempre y esta.
  function abrir(colegas) {
    document.body.classList.toggle('cp-ver-colegas', colegas);
    document.querySelectorAll('#cp-tabs [data-cp]').forEach(function (b) {
      var on = (b.dataset.cp === 'colegas') === colegas;
      b.classList.toggle('is-active', on); b.setAttribute('aria-selected', on);
    });
  }
  function abierta() { return document.body.classList.contains('cp-ver-colegas'); }
  function ponerPestanas(n) {
    var tabs = document.getElementById('cp-tabs');
    if (!tabs) {
      var barra = document.querySelector('.props-toolbar');
      barra.insertAdjacentHTML('beforebegin', '<div class="bk-tabs cp-tabs" id="cp-tabs" role="tablist" aria-label="Inmuebles">' +
        '<button type="button" class="bk-tab is-active" role="tab" aria-selected="true" data-cp="lista">Inmuebles</button>' +
        '<button type="button" class="bk-tab" role="tab" aria-selected="false" data-cp="colegas">Propiedades de colegas por completar <span id="cp-n"></span></button></div>');
      tabs = document.getElementById('cp-tabs');
      tabs.addEventListener('click', function (e) { var b = e.target.closest('[data-cp]'); if (b) abrir(b.dataset.cp === 'colegas'); });
    }
    document.getElementById('cp-n').textContent = n;
  }

  var desdeAviso = !!new URLSearchParams(location.search).get('colegas');
  async function cargar() {
    var grid = document.getElementById('props-grid');
    if (!grid || typeof getValidToken !== 'function') return;
    var data;
    try { data = await api('/alta-colegas/pendientes'); } catch (e) { return; }
    var lista = (data && data.borradores) || [];
    var box = document.getElementById('colegas-pendientes');
    if (!lista.length && !desdeAviso && !abierta()) {
      var tabs = document.getElementById('cp-tabs');
      if (tabs) tabs.remove(); if (box) box.remove(); return;
    }
    ponerPestanas(lista.length);
    if (!box) {
      box = document.createElement('section');
      box.id = 'colegas-pendientes';
      box.className = 'cp-box';
      grid.parentNode.insertBefore(box, grid);
      box.addEventListener('click', accion);
    }
    box.innerHTML = lista.length ? lista.map(tarjeta).join('') : '<p class="cp-sub">No hay propiedades de colegas por completar.</p>';
    if (desdeAviso) { desdeAviso = false; abrir(true); }
  }

  async function accion(ev) {
    var btn = ev.target.closest('button[data-acc]');
    if (!btn) return;
    var id = btn.closest('.cp-item').getAttribute('data-id');
    var acc = btn.getAttribute('data-acc');
    if (acc === 'descartar' && !confirm('¿Descartar esta propiedad del colega?')) return;
    btn.disabled = true;
    try {
      var r = await api('/alta-colegas/' + encodeURIComponent(id) + '/' + acc, 'POST');
      if (typeof mostrarToast === 'function') mostrarToast(acc === 'crear' ? 'Propiedad dada de alta como Ajena' : 'Descartada');
      await cargar();
      if (acc === 'crear' && typeof loadProps === 'function') {
        abrir(false);
        await loadProps();
        if (r && r.propiedad_id && typeof openPropDetail === 'function') openPropDetail(r.propiedad_id);
      }
    } catch (e) {
      btn.disabled = false;
      if (typeof mostrarToast === 'function') mostrarToast('No se pudo: ' + e.message);
    }
  }

  var css = document.createElement('style');
  css.textContent = '.cp-tabs{margin:0 0 12px;overflow-x:auto}.cp-tabs .bk-tab{white-space:nowrap}#cp-n{opacity:.6}' +
    '#colegas-pendientes{display:none}.cp-ver-colegas #colegas-pendientes{display:block}' +
    '.cp-ver-colegas .props-toolbar,.cp-ver-colegas #props-grid,.cp-ver-colegas #props-pager,.cp-ver-colegas #px-map,.cp-ver-colegas #px-map-aviso{display:none!important}' +
    '.cp-box{border:1px solid var(--border,#e5e5e5);border-radius:12px;padding:12px 14px;margin:0 0 16px;background:var(--surface,#fff)}' +
    '.cp-item{display:flex;gap:12px;justify-content:space-between;align-items:center;padding:10px 0;border-top:1px solid var(--border,#eee);flex-wrap:wrap}.cp-item:first-child{border-top:0}' +
    '.cp-sub{font-size:13px;opacity:.75;margin-top:2px}.cp-acc{display:flex;gap:6px;flex-wrap:wrap}' +
    '.cp-btn{font:inherit;font-size:13px;padding:6px 10px;border-radius:8px;border:1px solid var(--border,#ddd);background:transparent;color:inherit;cursor:pointer;text-decoration:none}' +
    '.cp-sec{opacity:.7}.cp-badge{font-size:12px;padding:2px 8px;border-radius:99px;background:rgba(0,0,0,.06);margin-left:6px}' +
    '.cp-vencido{background:rgba(220,120,0,.15)}';
  document.head.appendChild(css);

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', cargar);
  else cargar();
})();
