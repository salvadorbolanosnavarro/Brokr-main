// Seguimiento automático: interruptor y ajustes en "Recepción IA".
// Se guarda solo al moverlo (no depende del botón "Guardar" del formulario).
// Vive fuera de whatsapp.html (techo de tamaño); lo carga whatsapp-estados.js.
(function () {
  function aviso(t) { if (typeof toast === 'function') toast(t); }
  function numeroActual() { return typeof W2_ENTREN_NUMERO !== 'undefined' ? (W2_ENTREN_NUMERO || '') : ''; }

  function ponerSeccion() {
    if (document.getElementById('w2-seg-wrap')) return true;
    var ancla = Array.prototype.find.call(document.querySelectorAll('#w2-view-entrenamiento .bk-eyebrow'),
      function (e) { return /Cuando tú respondes a mano/.test(e.textContent); });
    if (!ancla) return false;
    var caja = document.createElement('div');
    caja.id = 'w2-seg-wrap';
    caja.innerHTML =
      '<span class="bk-eyebrow">Seguimiento automático</span>' +
      '<div class="bk-field" style="margin-top:var(--sp-3);">' +
        '<label class="bk-switch"><input type="checkbox" id="w2-seg-activo"/><span class="bk-switch__track"></span> ' +
        'Que la IA le vuelva a escribir al cliente que dejó de contestar</label>' +
        '<div class="bk-hint">Sin costo: solo escribe dentro de las 24 horas desde el último mensaje del cliente, cuando WhatsApp no cobra. ' +
        'Nunca manda plantillas pagadas. Solo de 9 de la mañana a 8 de la noche, y nunca en chats con la IA apagada o en pausa. ' +
        'Este interruptor se guarda solo.</div>' +
      '</div>' +
      '<div class="w2-form-grid" id="w2-seg-ajustes" style="max-width:640px;">' +
        '<div class="bk-field">' +
          '<label class="bk-label" for="w2-seg-horas">¿Cuánto esperar antes de escribirle?</label>' +
          '<select class="bk-select" id="w2-seg-horas">' +
            '<option value="2">2 horas sin respuesta</option>' +
            '<option value="4">4 horas sin respuesta</option>' +
            '<option value="8">8 horas sin respuesta</option>' +
            '<option value="12">12 horas sin respuesta</option>' +
          '</select>' +
        '</div>' +
        '<div class="bk-field">' +
          '<label class="bk-label" for="w2-seg-max">¿Cuántas veces le escribe?</label>' +
          '<select class="bk-select" id="w2-seg-max">' +
            '<option value="1">Una sola vez</option>' +
            '<option value="2">Hasta dos veces</option>' +
          '</select>' +
        '</div>' +
      '</div>' +
      '<div class="bk-divider"></div>';
    ancla.parentNode.insertBefore(caja, ancla);
    ['w2-seg-activo', 'w2-seg-horas', 'w2-seg-max'].forEach(function (id) {
      document.getElementById(id).addEventListener('change', guardar);
    });
    return true;
  }

  function pintar(c) {
    document.getElementById('w2-seg-activo').checked = !!c.activo;
    document.getElementById('w2-seg-horas').value = String(c.horas || 4);
    document.getElementById('w2-seg-max').value = String(c.max || 1);
    document.getElementById('w2-seg-ajustes').hidden = !c.activo;
  }

  async function cargar() {
    if (!ponerSeccion()) return;
    var n = numeroActual();
    try {
      var r = await fetch(API_BASE + '/whatsapp2/seguimiento' + (n ? '?numero_id=' + encodeURIComponent(n) : ''),
        { headers: w2Auth() });
      if (!r.ok) return;
      if (numeroActual() === n) pintar(await r.json());
    } catch (e) { /* sin conexión: se queda como está */ }
  }

  async function guardar() {
    var activo = document.getElementById('w2-seg-activo').checked;
    document.getElementById('w2-seg-ajustes').hidden = !activo;
    var cuerpo = {
      numero_id: numeroActual() || null, activo: activo,
      horas: parseInt(document.getElementById('w2-seg-horas').value, 10) || 4,
      max: parseInt(document.getElementById('w2-seg-max').value, 10) || 1
    };
    try {
      var r = await fetch(API_BASE + '/whatsapp2/seguimiento', {
        method: 'PUT', headers: Object.assign({ 'Content-Type': 'application/json' }, w2Auth()),
        body: JSON.stringify(cuerpo)
      });
      var d = await r.json().catch(function () { return {}; });
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'No se pudo guardar el seguimiento.');
      pintar(d);
      aviso(d.activo ? 'Seguimiento automático encendido.' : 'Seguimiento automático apagado.');
    } catch (e) {
      aviso(e.message);
      cargar();
    }
  }

  function enganchar() {
    if (typeof window.w2CargarEntrenamiento === 'function' && !window.w2CargarEntrenamiento._conSeguimiento) {
      var original = window.w2CargarEntrenamiento;
      window.w2CargarEntrenamiento = async function () {
        var r = await original.apply(this, arguments);
        cargar();
        return r;
      };
      Object.keys(original).forEach(function (k) { window.w2CargarEntrenamiento[k] = original[k]; });
      window.w2CargarEntrenamiento._conSeguimiento = true;
    }
    if (!document.getElementById('w2-view-entrenamiento').hidden) cargar();
    else ponerSeccion();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', enganchar);
  else enganchar();
})();
