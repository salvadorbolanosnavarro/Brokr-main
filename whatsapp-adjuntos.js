// Bandeja de WhatsApp: mandar fotos, videos, audios, notas de voz, archivos y
// mensajes con botones (mientras la ventana de 24 h está abierta).
// Vive fuera de whatsapp.html porque ese archivo está en su techo de tamaño;
// lo carga whatsapp-estados.js.
(function () {
  var ICONO = {
    clip: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M20 11.5 12.4 19a5 5 0 0 1-7.1-7.1L13 4.3a3.3 3.3 0 0 1 4.7 4.7l-7.6 7.6a1.7 1.7 0 0 1-2.4-2.4l7-7"/></svg>',
    mic: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>',
    botones: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="8" height="6" rx="2"/><rect x="13" y="14" width="8" height="6" rx="2"/></svg>'
  };

  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function $(id) { return document.getElementById(id); }
  function aviso(t) { if (typeof toast === 'function') toast(t); }

  // ── Modal genérico (mismo estilo que "Enviar plantilla") ──────────────
  function abrirModal(titulo, cuerpo, textoBoton, alEnviar) {
    cerrarModal();
    var ov = document.createElement('div');
    ov.className = 'bk-overlay'; ov.id = 'w2-modal-adjunto';
    ov.innerHTML = '<div class="bk-modal"><div class="bk-modal__head"><span class="bk-modal__title">' + esc(titulo) +
      '</span></div><div class="bk-modal__body">' + cuerpo + '</div><div class="bk-modal__foot">' +
      '<button class="bk-btn bk-btn--ghost" data-x="cancelar">Cancelar</button>' +
      '<button class="bk-btn bk-btn--forest" data-x="enviar">' + esc(textoBoton) + '</button></div></div>';
    ov.addEventListener('click', function (ev) {
      if (ev.target === ov || ev.target.getAttribute('data-x') === 'cancelar') cerrarModal();
      if (ev.target.getAttribute('data-x') === 'enviar') alEnviar(ev.target);
    });
    document.body.appendChild(ov);
    requestAnimationFrame(function () { ov.classList.add('is-open'); });
    return ov;
  }
  function cerrarModal() {
    var ov = $('w2-modal-adjunto');
    if (ov) { if (ov._limpiar) ov._limpiar(); ov.remove(); }
  }

  // ── Envío y respuesta del servidor ────────────────────────────────────
  function pendiente(body) {
    W2_MSGS.push({ id: 'tmp-' + Date.now(), direction: 'out', sender: 'agente', body: body,
      created_at: new Date().toISOString(), _pendiente: true });
    w2PintarMensajes(); w2IrAlFinal(true);
  }
  function quitarPendiente() { W2_MSGS = W2_MSGS.filter(function (m) { return !m._pendiente; }); w2PintarMensajes(); }

  async function despuesDeEnviar(r) {
    if (!r.ok) {
      var d = await r.json().catch(function () { return {}; });
      var det = d.detail || {};
      quitarPendiente();
      if (det.ventana_cerrada) {
        aviso(det.mensaje);
        if (typeof w2AbrirModalPlantilla === 'function') w2AbrirModalPlantilla();
      } else {
        aviso(typeof det === 'string' ? det : 'No se pudo enviar.');
      }
      return false;
    }
    var ok = await r.json().catch(function () { return {}; });
    if (ok.ia_pausada && W2_CONV_ACTUAL) {
      W2_CONV_ACTUAL.ia_sesion_nueva = false;
      if (ok.para_siempre) { W2_CONV_ACTUAL.ia_modo = 'off'; W2_CONV_ACTUAL.ai_enabled = false; }
      else W2_CONV_ACTUAL.ia_pausada_hasta = ok.ia_pausada_hasta;
      if (typeof w2PintarSegIa === 'function') w2PintarSegIa();
      if (typeof w2ActualizarEstadoIa === 'function') w2ActualizarEstadoIa();
    }
    await w2RefrescarMensajes();
    w2IrAlFinal(true);
    return true;
  }

  async function mandarArchivo(archivo, texto, voz) {
    if (!W2_CONV_ACTUAL) return;
    var fd = new FormData();
    fd.append('conversacion_id', W2_CONV_ACTUAL.id);
    fd.append('archivo', archivo, archivo.name || 'nota-de-voz');
    fd.append('texto', texto || '');
    fd.append('voz', voz ? 'true' : 'false');
    pendiente((voz ? '[nota de voz]' : '[enviando ' + (archivo.name || 'archivo') + '…]') + (texto ? ' ' + texto : ''));
    try {
      var r = await fetch(API_BASE + '/whatsapp2/mensajes/adjunto', { method: 'POST', headers: w2Auth(), body: fd });
      await despuesDeEnviar(r);
    } catch (e) { quitarPendiente(); aviso('No se pudo enviar. Revisa tu conexión.'); }
  }

  // ── Archivo, foto, video o audio ──────────────────────────────────────
  function elegirArchivo() {
    var inp = document.createElement('input');
    inp.type = 'file';
    inp.accept = 'image/*,video/*,audio/*,.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.zip,.txt,.csv';
    inp.onchange = function () { if (inp.files[0]) vistaPrevia(inp.files[0]); };
    inp.click();
  }

  function vistaPrevia(archivo) {
    var url = URL.createObjectURL(archivo);
    var t = archivo.type || '';
    var muestra = t.indexOf('image/') === 0 ? '<img src="' + url + '" alt="" style="max-width:100%;max-height:300px;border-radius:12px;display:block;margin:0 auto;"/>'
      : t.indexOf('video/') === 0 ? '<video src="' + url + '" controls style="max-width:100%;max-height:300px;border-radius:12px;display:block;margin:0 auto;"></video>'
      : t.indexOf('audio/') === 0 ? '<audio src="' + url + '" controls style="width:100%;"></audio>'
      : '<div class="bk-hint">📄 ' + esc(archivo.name) + ' · ' + (archivo.size / 1048576).toFixed(1) + ' MB</div>';
    var sinTexto = t.indexOf('audio/') === 0;
    var ov = abrirModal('Enviar archivo', muestra +
      '<div class="bk-field" style="margin-top:var(--sp-4);"><label class="bk-label" for="w2-adj-texto">' +
      (sinTexto ? 'Mensaje (se manda después del audio)' : 'Mensaje (opcional)') + '</label>' +
      '<textarea class="bk-textarea" id="w2-adj-texto" rows="2" maxlength="1024"></textarea></div>' +
      '<div class="bk-hint">Fotos hasta 5 MB, videos y audios hasta 16 MB, documentos hasta 100 MB.</div>',
      'Enviar', function () {
        var texto = ($('w2-adj-texto').value || '').trim();
        cerrarModal();
        mandarArchivo(archivo, texto, false);
      });
    ov._limpiar = function () { URL.revokeObjectURL(url); };
  }

  // ── Nota de voz ───────────────────────────────────────────────────────
  var grab = null;

  async function grabarVoz() {
    if (grab) return;
    if (!navigator.mediaDevices || !window.MediaRecorder) { aviso('Tu navegador no permite grabar audio.'); return; }
    var stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch (e) { aviso('Da permiso al micrófono para grabar notas de voz.'); return; }
    var tipos = ['audio/ogg;codecs=opus', 'audio/webm;codecs=opus', 'audio/webm', 'audio/mp4'];
    var tipo = tipos.find(function (x) { return MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(x); }) || '';
    var rec = new MediaRecorder(stream, tipo ? { mimeType: tipo } : undefined);
    var partes = [];
    rec.ondataavailable = function (e) { if (e.data && e.data.size) partes.push(e.data); };
    grab = { rec: rec, stream: stream, inicio: Date.now(), enviar: false };
    rec.onstop = function () {
      stream.getTracks().forEach(function (t) { t.stop(); });
      clearInterval(grab.reloj);
      var enviar = grab.enviar;
      grab = null;
      pintarBarraVoz(false);
      if (!enviar || !partes.length) return;
      var mime = rec.mimeType || tipo || 'audio/webm';
      var ext = mime.indexOf('ogg') >= 0 ? 'ogg' : mime.indexOf('mp4') >= 0 ? 'm4a' : 'webm';
      var archivo = new File(partes, 'nota-de-voz.' + ext, { type: mime.split(';')[0] });
      mandarArchivo(archivo, '', true);
    };
    rec.start();
    pintarBarraVoz(true);
    grab.reloj = setInterval(function () {
      var s = Math.floor((Date.now() - grab.inicio) / 1000);
      var el = $('w2-voz-tiempo');
      if (el) el.textContent = Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
      if (s >= 300) terminarVoz(true);   // 5 minutos máximo
    }, 250);
  }

  function terminarVoz(enviar) {
    if (!grab) return;
    grab.enviar = enviar;
    grab.rec.stop();
  }

  function pintarBarraVoz(grabando) {
    var comp = document.querySelector('.w2-composer');
    if (!comp) return;
    var barra = $('w2-voz-barra');
    if (!grabando) { if (barra) barra.remove(); comp.classList.remove('w2-grabando'); return; }
    comp.classList.add('w2-grabando');
    barra = document.createElement('div');
    barra.id = 'w2-voz-barra';
    barra.style.cssText = 'position:absolute;inset:0;display:flex;align-items:center;gap:12px;padding:0 16px;background:var(--surface,#fff);z-index:2;';
    barra.innerHTML = '<span style="width:10px;height:10px;border-radius:50%;background:var(--danger,#d33);animation:w2-latido 1s infinite;"></span>' +
      '<span style="flex:1;font-weight:600;">Grabando nota de voz · <span id="w2-voz-tiempo">0:00</span></span>' +
      '<button class="bk-btn bk-btn--ghost bk-btn--sm" data-voz="cancelar">Cancelar</button>' +
      '<button class="bk-btn bk-btn--forest bk-btn--sm" data-voz="enviar">Enviar</button>';
    barra.addEventListener('click', function (ev) {
      var a = ev.target.getAttribute('data-voz');
      if (a) terminarVoz(a === 'enviar');
    });
    comp.style.position = 'relative';
    comp.appendChild(barra);
  }

  // ── Mensaje con botones ───────────────────────────────────────────────
  function abrirBotones() {
    var cuerpo =
      '<div class="bk-hint" style="margin-bottom:var(--sp-4);">El cliente ve los botones debajo del mensaje y responde con un toque.</div>' +
      '<div class="bk-field"><label class="bk-label" for="w2-bt-texto">Mensaje</label>' +
      '<textarea class="bk-textarea" id="w2-bt-texto" rows="3" maxlength="1024" placeholder="Ej. ¿Te gustaría ver la casa esta semana?"></textarea></div>' +
      '<div class="bk-field"><label class="bk-label">Tipo de botón</label><select class="bk-select" id="w2-bt-tipo">' +
      '<option value="resp">Respuestas rápidas (hasta 3)</option><option value="liga">Un botón que abre una liga</option></select></div>' +
      '<div id="w2-bt-resp">' + [1, 2, 3].map(function (i) {
        return '<div class="bk-field"><input class="bk-input" id="w2-bt-' + i + '" maxlength="20" placeholder="Botón ' + i +
          (i === 1 ? ' (ej. Sí, agendar)' : ' (opcional)') + '"/></div>';
      }).join('') + '<div class="bk-hint">Hasta 20 letras por botón.</div></div>' +
      '<div id="w2-bt-liga" hidden>' +
      '<div class="bk-field"><label class="bk-label" for="w2-bt-ltit">Texto del botón</label><input class="bk-input" id="w2-bt-ltit" maxlength="20" placeholder="Ver ficha"/></div>' +
      '<div class="bk-field"><label class="bk-label" for="w2-bt-url">Liga</label><input class="bk-input" id="w2-bt-url" placeholder="https://…"/></div></div>';
    abrirModal('Mensaje con botones', cuerpo, 'Enviar', enviarBotones);
    $('w2-bt-tipo').onchange = function () {
      var liga = this.value === 'liga';
      $('w2-bt-liga').hidden = !liga; $('w2-bt-resp').hidden = liga;
    };
    var borrador = $('w2-composer-texto');
    if (borrador && borrador.value.trim()) $('w2-bt-texto').value = borrador.value.trim();
  }

  async function enviarBotones(btn) {
    var liga = $('w2-bt-tipo').value === 'liga';
    var datos = { conversacion_id: W2_CONV_ACTUAL.id, texto: ($('w2-bt-texto').value || '').trim(), botones: [] };
    if (liga) { datos.enlace_titulo = $('w2-bt-ltit').value.trim() || 'Ver más'; datos.enlace_url = $('w2-bt-url').value.trim(); }
    else datos.botones = [1, 2, 3].map(function (i) { return $('w2-bt-' + i).value.trim(); }).filter(Boolean);
    if (!datos.texto) { aviso('Escribe el mensaje.'); return; }
    if (!liga && !datos.botones.length) { aviso('Agrega al menos un botón.'); return; }
    if (liga && !/^https?:\/\//i.test(datos.enlace_url)) { aviso('La liga debe empezar con https://'); return; }
    btn.disabled = true;
    try {
      var r = await fetch(API_BASE + '/whatsapp2/mensajes/botones', {
        method: 'POST', headers: Object.assign({ 'Content-Type': 'application/json' }, w2Auth()),
        body: JSON.stringify(datos)
      });
      if (r.ok) {
        cerrarModal();
        var borrador = $('w2-composer-texto');
        if (borrador && borrador.value.trim() === datos.texto) borrador.value = '';
      }
      await despuesDeEnviar(r);
    } catch (e) { aviso('No se pudo enviar. Revisa tu conexión.'); }
    finally { btn.disabled = false; }
  }

  // ── Botones en la barra de escribir ───────────────────────────────────
  function ponerBotones() {
    var comp = document.querySelector('.w2-composer');
    var ta = $('w2-composer-texto');
    if (!comp || !ta || $('w2-adj-clip')) return;
    var caja = document.createElement('div');
    caja.style.cssText = 'display:flex;gap:2px;align-items:center;align-self:center;';
    caja.innerHTML =
      '<button class="w2-iconbtn" id="w2-adj-clip" title="Enviar foto, video, audio o archivo">' + ICONO.clip + '</button>' +
      '<button class="w2-iconbtn" id="w2-adj-botones" title="Mensaje con botones">' + ICONO.botones + '</button>';
    comp.insertBefore(caja, ta);
    var mic = document.createElement('button');
    mic.className = 'w2-iconbtn'; mic.id = 'w2-adj-mic'; mic.title = 'Grabar nota de voz';
    mic.style.alignSelf = 'center';
    mic.innerHTML = ICONO.mic;
    comp.insertBefore(mic, ta.nextSibling);
    $('w2-adj-clip').onclick = elegirArchivo;
    $('w2-adj-botones').onclick = abrirBotones;
    mic.onclick = grabarVoz;
    // Arrastrar un archivo a la conversación también lo manda.
    var hilo = $('w2-thread-msgs');
    if (hilo && !hilo._conSoltar) {
      hilo._conSoltar = true;
      hilo.addEventListener('dragover', function (e) { e.preventDefault(); });
      hilo.addEventListener('drop', function (e) {
        e.preventDefault();
        var f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
        if (f && $('w2-adj-clip')) vistaPrevia(f);
      });
    }
  }

  // Video y fotos que salen de la bandeja se ven dentro del chat, como en WhatsApp.
  function engancharVista() {
    if (typeof window.w2Adjunto === 'function' && !window.w2Adjunto._conVideo) {
      var original = window.w2Adjunto;
      var nueva = function (m) {
        var cuerpo = (m && m.body || '').toLowerCase();
        if (m && m.media_url && /^\[video/.test(cuerpo)) {
          var u = esc(m.media_url);
          return '<span class="w2-media"><video controls preload="metadata" src="' + u +
            '" style="max-width:260px;border-radius:10px;display:block;"></video>' +
            '<a class="w2-media__baja" href="' + u + '" download target="_blank" rel="noopener">Descargar video</a></span>';
        }
        if (m && m.media_url && /^\[audio/.test(cuerpo)) {
          var a = esc(m.media_url);
          return '<span class="w2-media"><audio controls preload="none" src="' + a + '"></audio></span>';
        }
        return original.apply(this, arguments);
      };
      nueva._conVideo = true;
      window.w2Adjunto = nueva;
    }
    if (typeof window.w2RenderThread === 'function' && !window.w2RenderThread._conAdjuntos) {
      var render = window.w2RenderThread;
      var envuelta = function () {
        var res = render.apply(this, arguments);
        ponerBotones();
        return res;
      };
      envuelta._conAdjuntos = true;
      window.w2RenderThread = envuelta;
    }
    var css = document.createElement('style');
    css.textContent = '@keyframes w2-latido{50%{opacity:.25}}';
    document.head.appendChild(css);
    ponerBotones();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', engancharVista);
  else engancharVista();
})();
