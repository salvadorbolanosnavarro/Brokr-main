// Estado de cada mensaje que sale en la bandeja de WhatsApp: enviado,
// entregado, leído o NO entregado (con la razón en español claro).
// Vive fuera de whatsapp.html porque ese archivo está en su techo de tamaño.
// También refresca el estado de los mensajes ya pintados: el aviso de Meta
// ("entregado", "leído" o "falló") llega segundos o minutos después del envío.
(function () {
  var ETIQUETAS = { enviado: '✓ Enviado', entregado: '✓✓ Entregado', leido: '✓✓ Leído' };

  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  window.w2EstadoMsg = function (m) {
    if (!m || m.direction !== 'out' || m.sender === 'sistema' || m._pendiente) return '';
    if (m.status === 'fallido' || m.entrega_error) {
      var razon = m.entrega_error || 'WhatsApp no aceptó este mensaje: el cliente no lo recibió.';
      return '<div class="w2-bubble__fallo" role="alert" style="color:var(--danger);font-weight:600;margin-top:4px;white-space:normal;">' +
        '⚠ No le llegó al cliente. ' + esc(razon) + '</div>';
    }
    var e = ETIQUETAS[m.status];
    return e ? '· ' + e : '';
  };

  // Después de cada refresco de fondo, pide el estado de los últimos
  // mensajes que salieron y repinta solo si algo cambió.
  async function refrescarEstados() {
    if (typeof W2_CONV_ACTUAL === 'undefined' || !W2_CONV_ACTUAL || !Array.isArray(W2_MSGS)) return;
    var ids = W2_MSGS.filter(function (m) {
      return m.id && !m._pendiente && m.direction === 'out' && m.sender !== 'sistema' &&
        m.status !== 'leido' && m.status !== 'fallido';
    }).slice(-30).map(function (m) { return m.id; });
    if (!ids.length) return;
    try {
      var r = await fetch(API_BASE + '/whatsapp2/mensajes/estados?conversacion_id=' +
        encodeURIComponent(W2_CONV_ACTUAL.id) + '&ids=' + encodeURIComponent(ids.join(',')),
        { headers: w2Auth() });
      if (!r.ok) return;
      var d = await r.json();
      var cambio = false;
      (d.estados || []).forEach(function (e) {
        var m = W2_MSGS.find(function (x) { return x.id === e.id; });
        if (m && (m.status !== e.status || m.entrega_error !== e.entrega_error)) {
          m.status = e.status; m.entrega_error = e.entrega_error; cambio = true;
        }
      });
      if (cambio) {
        var box = document.getElementById('w2-thread-msgs');
        var top = box ? box.scrollTop : 0;
        w2PintarMensajes();
        if (box) box.scrollTop = top;
      }
    } catch (e) { /* refresco de fondo: silencioso */ }
  }

  function engancharRefresco() {
    if (typeof window.w2RefrescarMensajes !== 'function' || window.w2RefrescarMensajes._conEstados) return;
    var original = window.w2RefrescarMensajes;
    var envuelta = async function () {
      var res = await original.apply(this, arguments);
      await refrescarEstados();
      return res;
    };
    envuelta._conEstados = true;
    window.w2RefrescarMensajes = envuelta;
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', engancharRefresco);
  else engancharRefresco();

  // Fotos, videos, notas de voz, archivos y botones en la bandeja: en su
  // propio archivo (whatsapp.html está en su techo de tamaño).
  var adj = document.createElement('script');
  adj.src = 'whatsapp-adjuntos.js?v=1';
  adj.defer = true;
  document.head.appendChild(adj);
  // Plantillas y flujos con foto, video, documento y botones.
  var pla = document.createElement('script');
  pla.src = 'whatsapp-plantillas.js?v=1';
  pla.defer = true;
  document.head.appendChild(pla);
  // Asignar cada chat a alguien del equipo.
  var asg = document.createElement('script');
  asg.src = 'whatsapp-asignacion.js?v=2';
  asg.defer = true;
  document.head.appendChild(asg);
  // Seguimiento automático (interruptor en Recepción IA).
  var seg = document.createElement('script');
  seg.src = 'whatsapp-seguimiento.js?v=2';
  seg.defer = true;
  document.head.appendChild(seg);
  // Conectar la cuenta propia de Claude o ChatGPT (Recepción IA).
  var iap = document.createElement('script');
  iap.src = 'whatsapp-ia-propia.js?v=1';
  iap.defer = true;
  document.head.appendChild(iap);
})();
