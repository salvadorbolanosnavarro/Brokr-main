// Plantillas y flujos de WhatsApp con foto, video, documento y botones.
// Vive fuera de whatsapp.html porque ese archivo está en su techo de tamaño;
// lo carga whatsapp-estados.js.
(function () {
  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function $(id) { return document.getElementById(id); }
  function aviso(t) { if (typeof toast === 'function') toast(t); }

  // Sube un archivo a la biblioteca del asesor y regresa {ruta, tipo, nombre, url}.
  async function subirMedio(archivo) {
    var fd = new FormData();
    fd.append('archivo', archivo, archivo.name);
    var r = await fetch(API_BASE + '/whatsapp2/medios', { method: 'POST', headers: w2Auth(), body: fd });
    var d = await r.json().catch(function () { return {}; });
    if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'No se pudo subir el archivo.');
    return d;
  }

  function miniatura(m) {
    if (!m || !m.url) return m && m.nombre ? '📄 ' + esc(m.nombre) : '';
    if (m.tipo === 'image') return '<img src="' + esc(m.url) + '" alt="" style="max-height:90px;border-radius:8px;"/>';
    if (m.tipo === 'video') return '<video src="' + esc(m.url) + '" style="max-height:90px;border-radius:8px;" muted></video>';
    return '📄 ' + esc(m.nombre || 'archivo');
  }

  /* ═══ Plantillas ═══════════════════════════════════════════════════════ */
  var PL = { encabezado: null, botones: [] };

  function pintarExtrasPlantilla() {
    var crear = $('w2-pl-crear');
    if (!crear || $('w2-pl-extra')) return;
    var boton = crear.querySelector('button[onclick="w2CrearPlantilla()"]');
    var caja = document.createElement('div');
    caja.id = 'w2-pl-extra';
    caja.innerHTML =
      '<div class="bk-field"><label class="bk-label" for="w2-pl-cab-tipo">Encabezado (opcional)</label>' +
      '<select class="bk-select" id="w2-pl-cab-tipo"><option value="">Sin encabezado</option>' +
      '<option value="texto">Un título</option><option value="imagen">Una foto</option>' +
      '<option value="video">Un video</option><option value="documento">Un PDF</option></select></div>' +
      '<div class="bk-field" id="w2-pl-cab-texto-wrap" hidden><input class="bk-input" id="w2-pl-cab-texto" maxlength="60" placeholder="Ej. Nueva casa en Altozano"/></div>' +
      '<div class="bk-field" id="w2-pl-cab-archivo-wrap" hidden>' +
      '<input type="file" id="w2-pl-cab-archivo" class="bk-input"/>' +
      '<div id="w2-pl-cab-vista" style="margin-top:8px;"></div>' +
      '<div class="bk-hint">Es la foto, video o PDF que llevará cada envío de esta plantilla (también en campañas). Fotos JPG o PNG hasta 5 MB, videos MP4 hasta 16 MB.</div></div>' +
      '<div class="bk-field"><label class="bk-label">Botones (opcional)</label><div id="w2-pl-botones"></div>' +
      '<button type="button" class="bk-btn bk-btn--ghost bk-btn--sm" id="w2-pl-boton-mas">+ Agregar botón</button>' +
      '<div class="bk-hint">Respuestas rápidas para que el cliente conteste con un toque, ligas (máx. 2) o un botón para llamarte (máx. 1).</div></div>';
    crear.insertBefore(caja, boton);
    $('w2-pl-cab-tipo').onchange = function () {
      var t = this.value;
      $('w2-pl-cab-texto-wrap').hidden = t !== 'texto';
      $('w2-pl-cab-archivo-wrap').hidden = !(t === 'imagen' || t === 'video' || t === 'documento');
      $('w2-pl-cab-archivo').accept = t === 'imagen' ? 'image/jpeg,image/png' : t === 'video' ? 'video/mp4,video/*' : 'application/pdf';
      PL.encabezado = null; $('w2-pl-cab-vista').innerHTML = ''; $('w2-pl-cab-archivo').value = '';
    };
    $('w2-pl-cab-archivo').onchange = async function () {
      var f = this.files[0]; if (!f) return;
      var vista = $('w2-pl-cab-vista');
      vista.textContent = 'Subiendo…';
      try { PL.encabezado = await subirMedio(f); vista.innerHTML = miniatura(PL.encabezado); }
      catch (e) { PL.encabezado = null; vista.textContent = ''; this.value = ''; aviso(e.message); }
    };
    $('w2-pl-boton-mas').onclick = function () {
      if (PL.botones.length >= 10) { aviso('WhatsApp permite hasta 10 botones.'); return; }
      PL.botones.push({ tipo: 'respuesta', texto: '' }); pintarBotones();
    };
    pintarBotones();
  }

  function pintarBotones() {
    var cont = $('w2-pl-botones'); if (!cont) return;
    cont.innerHTML = PL.botones.map(function (b, i) {
      var extra = b.tipo === 'liga'
        ? '<input class="bk-input" data-b="' + i + '" data-c="url" placeholder="https://…" value="' + esc(b.url || '') + '"/>'
        : b.tipo === 'llamar'
          ? '<input class="bk-input" data-b="' + i + '" data-c="telefono" placeholder="Tu teléfono (10 dígitos)" value="' + esc(b.telefono || '') + '"/>'
          : '';
      return '<div class="w2-fp__op" style="margin-bottom:6px;flex-wrap:wrap;">' +
        '<select class="bk-select" data-b="' + i + '" data-c="tipo" style="max-width:170px;">' +
        ['respuesta', 'liga', 'llamar'].map(function (t) {
          return '<option value="' + t + '"' + (b.tipo === t ? ' selected' : '') + '>' +
            { respuesta: 'Respuesta rápida', liga: 'Abrir liga', llamar: 'Llamar' }[t] + '</option>';
        }).join('') + '</select>' +
        '<input class="bk-input" data-b="' + i + '" data-c="texto" maxlength="25" placeholder="Texto del botón" value="' + esc(b.texto) + '"/>' +
        extra + '<button type="button" class="w2-fp__mini" data-quitar="' + i + '" title="Quitar">×</button></div>';
    }).join('');
    cont.querySelectorAll('[data-b]').forEach(function (el) {
      el[el.tagName === 'SELECT' ? 'onchange' : 'oninput'] = function () {
        var b = PL.botones[+el.getAttribute('data-b')];
        b[el.getAttribute('data-c')] = el.value;
        if (el.tagName === 'SELECT') pintarBotones();
      };
    });
    cont.querySelectorAll('[data-quitar]').forEach(function (el) {
      el.onclick = function () { PL.botones.splice(+el.getAttribute('data-quitar'), 1); pintarBotones(); };
    });
  }

  async function crearPlantilla() {
    var numero_id = $('w2-pl-numero-selector').value;
    var nombre = $('w2-pl-nombre').value.trim();
    var cuerpo = $('w2-pl-cuerpo').value.trim();
    if (!numero_id) { aviso('Elige un número primero.'); return; }
    if (!nombre || !cuerpo) { aviso('Falta el nombre o el texto del mensaje.'); return; }
    var tipo = $('w2-pl-cab-tipo') ? $('w2-pl-cab-tipo').value : '';
    if ((tipo === 'imagen' || tipo === 'video' || tipo === 'documento') && !PL.encabezado) {
      aviso('Sube el archivo del encabezado.'); return;
    }
    var body = {
      numero_id: numero_id, nombre: nombre, categoria: $('w2-pl-categoria').value, cuerpo: cuerpo,
      variables_ejemplo: w2Lista('w2-pl-ejemplo'), footer: $('w2-pl-footer').value.trim() || null,
      encabezado_tipo: tipo || null,
      encabezado_texto: tipo === 'texto' ? $('w2-pl-cab-texto').value.trim() : null,
      encabezado_ruta: PL.encabezado ? PL.encabezado.ruta : null,
      botones: PL.botones.filter(function (b) { return (b.texto || '').trim(); })
    };
    var btn = $('w2-pl-crear').querySelector('button[onclick="w2CrearPlantilla()"]');
    if (btn) btn.disabled = true;
    try {
      var r = await fetch(API_BASE + '/whatsapp2/plantillas', {
        method: 'POST', headers: Object.assign({ 'Content-Type': 'application/json' }, w2Auth()), body: JSON.stringify(body)
      });
      var d = await r.json().catch(function () { return {}; });
      if (!r.ok) { aviso(typeof d.detail === 'string' ? d.detail : 'No se pudo crear la plantilla.'); return; }
      aviso('Plantilla enviada a Meta para aprobación.');
      ['w2-pl-nombre', 'w2-pl-cuerpo', 'w2-pl-ejemplo', 'w2-pl-footer'].forEach(function (id) { $(id).value = ''; });
      PL = { encabezado: null, botones: [] };
      if ($('w2-pl-cab-tipo')) { $('w2-pl-cab-tipo').value = ''; $('w2-pl-cab-tipo').onchange(); }
      pintarBotones();
      await w2CargarPlantillas();
    } catch (e) { aviso('No se pudo crear la plantilla.'); }
    finally { if (btn) btn.disabled = false; }
  }

  var CAB = { imagen: '📷 Con foto', video: '🎬 Con video', documento: '📄 Con PDF', texto: 'Con título' };

  async function cargarPlantillas() {
    var numero_id = $('w2-pl-numero-selector').value;
    var cont = $('w2-pl-lista');
    if (!numero_id) return;
    cont.innerHTML = '<div class="bk-hint">Cargando…</div>';
    try {
      var r = await fetch(API_BASE + '/whatsapp2/plantillas?numero_id=' + numero_id, { headers: w2Auth() });
      var d = await r.json();
      var plantillas = d.plantillas || [];
      if (!plantillas.length) { cont.innerHTML = '<div class="bk-hint">Aún no tienes plantillas para este número.</div>'; return; }
      var estatusTxt = { APPROVED: 'Aprobada', PENDING: 'En revisión', REJECTED: 'Rechazada' };
      cont.innerHTML = plantillas.map(function (p) {
        var extras = [CAB[p.encabezado], (p.botones || []).length ? 'Botones: ' + p.botones.map(esc).join(' · ') : '']
          .filter(Boolean).join(' · ');
        return '<div class="w2-numero-row"><div class="w2-numero-row__info">' +
          '<div class="w2-numero-row__alias">' + esc(p.nombre) + ' <span class="bk-hint">' + esc(p.idioma) + '</span></div>' +
          '<div class="w2-numero-row__sub">' + esc((p.cuerpo || '').slice(0, 120)) + '</div>' +
          (extras ? '<div class="bk-hint">' + extras + '</div>' : '') +
          '</div><span class="bk-badge">' + esc(estatusTxt[p.estatus] || p.estatus) + '</span></div>';
      }).join('');
    } catch (e) { cont.innerHTML = '<div class="bk-hint">No se pudieron cargar las plantillas.</div>'; }
  }

  function previewConExtras(original) {
    var nueva = function () {
      var res = original.apply(this, arguments);
      try {
        var nombre = ($('w2-plm-nombre').value || '').split('|')[0];
        var p = (W2_PLANTILLAS_CHAT || []).find(function (x) { return x.nombre === nombre; });
        var extras = p ? [CAB[p.encabezado], (p.botones || []).length ? 'Botones: ' + p.botones.join(' · ') : '']
          .filter(Boolean).join(' · ') : '';
        if (extras) $('w2-plm-preview').textContent += '\n\n' + extras;
      } catch (e) { /* solo es la vista previa */ }
      return res;
    };
    nueva._conExtras = true;
    return nueva;
  }

  /* ═══ Flujos: paso "Enviar foto, video o archivo" ══════════════════════ */
  function cuerpoArchivo(i, paso) {
    return '<div class="w2-fp__op" style="flex-wrap:wrap;">' +
      '<input type="file" class="bk-input" data-fa="' + i + '" accept="image/*,video/*,audio/*,.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx"/>' +
      '<span data-fa-vista="' + i + '">' + (paso.ruta ? miniatura({ tipo: paso.media_tipo, url: paso.url, nombre: paso.nombre || 'Archivo listo' }) : '') + '</span></div>' +
      '<textarea class="bk-textarea" rows="2" maxlength="1000" placeholder="Texto que acompaña al archivo (opcional)" data-fa-texto="' + i + '">' +
      esc(paso.valor || '') + '</textarea>' +
      '<div class="w2-fp__hint">Fotos hasta 5 MB, videos y audios hasta 16 MB, documentos hasta 100 MB.</div>';
  }

  function despuesDeRender() {
    var cont = $('w2-au-pasos');
    if (!cont || typeof W2_FLUJO === 'undefined') return;
    var tarjetas = cont.querySelectorAll('.w2-fp');
    W2_FLUJO.pasos.forEach(function (paso, i) {
      var t = tarjetas[i]; if (!t) return;
      if (paso.tipo === 'opciones') {
        t.querySelectorAll('.w2-fp__hint').forEach(function (h) {
          if (/numeradas/.test(h.textContent)) h.textContent = 'Le llegan como botones de WhatsApp (o como lista si son más de 3 o muy largas).';
        });
      }
      if (paso.tipo !== 'archivo') return;
      var cuerpo = t.querySelector('.w2-fp__cuerpo');
      cuerpo.innerHTML = cuerpoArchivo(i, paso);
      cuerpo.querySelector('[data-fa-texto]').oninput = function () { paso.valor = this.value; };
      cuerpo.querySelector('[data-fa]').onchange = async function () {
        var f = this.files[0]; if (!f) return;
        var vista = cuerpo.querySelector('[data-fa-vista]');
        vista.textContent = 'Subiendo…';
        try {
          var m = await subirMedio(f);
          paso.ruta = m.ruta; paso.nombre = m.nombre; paso.media_tipo = m.tipo; paso.url = m.url;
          vista.innerHTML = miniatura(m);
        } catch (e) { vista.textContent = ''; this.value = ''; aviso(e.message); }
      };
    });
  }

  function serializar() {
    var acciones = [];
    W2_FLUJO.pasos.forEach(function (paso) {
      var tipo = paso.tipo, valor = (paso.valor || '').trim();
      if (tipo === 'mensaje' || tipo === 'pregunta') {
        if (!valor) return;
        var a = { tipo: tipo, valor: valor };
        if (tipo === 'pregunta') a.guardar = paso.guardar || 'nota';
        acciones.push(a);
      } else if (tipo === 'opciones') {
        var ops = (paso.opciones || []).map(function (o) {
          return { texto: (o.texto || '').trim(), ir: parseInt(o.ir || 0, 10) || 0 };
        }).filter(function (o) { return o.texto; });
        if (ops.length < 2) return;
        acciones.push({ tipo: tipo, valor: valor, opciones: ops });
      } else if (tipo === 'etiqueta') {
        if (valor) acciones.push({ tipo: tipo, valor: valor });
      } else if (tipo === 'archivo') {
        if (paso.ruta) acciones.push({ tipo: tipo, valor: valor, ruta: paso.ruta, nombre: paso.nombre || '' });
      } else if (tipo === 'humano' || tipo === 'ia') {
        acciones.push({ tipo: tipo, valor: '' });
      }
    });
    return acciones;
  }

  function enganchar() {
    if (typeof W2_FP_TIPOS === 'object' && !W2_FP_TIPOS.archivo) {
      W2_FP_TIPOS.archivo = 'Enviar una foto, video o archivo';
    }
    if (typeof window.w2CrearPlantilla === 'function') window.w2CrearPlantilla = crearPlantilla;
    if (typeof window.w2CargarPlantillas === 'function') window.w2CargarPlantillas = cargarPlantillas;
    if (typeof window.w2PintarPreviewPlantilla === 'function' && !window.w2PintarPreviewPlantilla._conExtras) {
      window.w2PintarPreviewPlantilla = previewConExtras(window.w2PintarPreviewPlantilla);
    }
    if (typeof window.w2FlujoRender === 'function' && !window.w2FlujoRender._conArchivo) {
      var render = window.w2FlujoRender;
      window.w2FlujoRender = function () { var r = render.apply(this, arguments); despuesDeRender(); return r; };
      window.w2FlujoRender._conArchivo = true;
    }
    if (typeof window.w2FlujoSerializar === 'function') window.w2FlujoSerializar = serializar;
    if (typeof window.w2AuEditar === 'function' && !window.w2AuEditar._conArchivo) {
      var editar = window.w2AuEditar;
      window.w2AuEditar = function (id) {
        var res = editar.apply(this, arguments);
        var a = (W2_AU_LISTA || []).find(function (x) { return x.id === id; });
        if (a && W2_FLUJO.editandoId === id) {
          (a.acciones || []).forEach(function (x, i) {
            if (x.tipo === 'archivo' && W2_FLUJO.pasos[i]) {
              W2_FLUJO.pasos[i].ruta = x.ruta; W2_FLUJO.pasos[i].nombre = x.nombre;
              W2_FLUJO.pasos[i].media_tipo = /\.(jpe?g|png)$/i.test(x.ruta || '') ? 'image' : /\.(mp4|3gp)$/i.test(x.ruta || '') ? 'video' : 'document';
            }
          });
          window.w2FlujoRender();
        }
        return res;
      };
      window.w2AuEditar._conArchivo = true;
    }
    pintarExtrasPlantilla();
    if ($('w2-au-pasos')) despuesDeRender();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', enganchar);
  else enganchar();
})();
