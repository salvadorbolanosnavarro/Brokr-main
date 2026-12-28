/* Facebook Ads → pestaña "Comentarios" y "Ver anuncios" de cada campaña.
 *
 * Se carga desde facebook-ads.html (Broquer y Cecil). Usa lo que esa página
 * ya define en el ámbito global: API_BASE, getToken, escapeHtml, switchTab,
 * show/hide, toast y stopCampaignsPolling.
 *
 * Permisos de Meta que ejercita (App Review):
 *  - pages_read_engagement / pages_read_user_content: leer publicaciones y comentarios.
 *  - pages_manage_engagement: responder como la página y ocultar/mostrar comentarios.
 *  - ads_read / ads_management: ver los anuncios de una campaña y pausarlos/activarlos.
 */
(function(){
  'use strict';
  var esc = function(s){ return (typeof escapeHtml === 'function') ? escapeHtml(s) : String(s||'').replace(/[&<>'"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c];}); };
  var api = function(){ return (typeof API_BASE !== 'undefined' ? API_BASE : 'https://api.broquer.app'); };
  var tok = function(){ return (typeof getToken === 'function') ? getToken() : (localStorage.getItem('sb_token')||sessionStorage.getItem('sb_token')); };
  var avisar = function(m){ if(typeof toast === 'function') toast(m); else alert(m); };
  var fecha = function(iso){ if(!iso) return ''; try{ return new Date(iso).toLocaleString('es-MX',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}); }catch(_){ return ''; } };
  var num = function(n){ return Number(n||0).toLocaleString('es-MX'); };

  async function pedir(path, opts){
    opts = opts || {};
    var headers = {Authorization:'Bearer '+tok()};
    if(opts.body){ headers['Content-Type'] = 'application/json'; }
    var r = await fetch(api()+path, {method: opts.method||'GET', headers: headers, body: opts.body ? JSON.stringify(opts.body) : undefined});
    var d = {};
    try{ d = await r.json(); }catch(_){}
    if(!r.ok){ throw new Error((d && (typeof d.detail === 'string' ? d.detail : '')) || 'Error de conexión con Facebook.'); }
    return d;
  }

  /* ── Estilos ─────────────────────────────────────────────── */
  var css = ''
    + '.fc-post{background:var(--bone);border:1px solid var(--line);border-radius:var(--r-lg);padding:16px;margin-bottom:11px}'
    + '.fc-post-head{display:flex;gap:12px;align-items:flex-start}'
    + '.fc-post-img{width:64px;height:64px;border-radius:var(--r);background:var(--paper-2) center/cover no-repeat;flex:none}'
    + '.fc-post-msg{font-size:var(--fs-sm);color:var(--ink);line-height:1.5;white-space:pre-wrap;word-break:break-word}'
    + '.fc-post-meta{font-size:var(--fs-caption);color:var(--mute);margin-top:6px;display:flex;gap:12px;flex-wrap:wrap}'
    + '.fc-post-meta a{color:var(--mute)}'
    + '.fc-btn{border:1px solid var(--line-2);border-radius:var(--r);padding:7px 12px;font:700 var(--fs-xs) var(--font-sans);cursor:pointer;background:var(--paper);color:var(--ink)}'
    + '.fc-btn:disabled{opacity:.5;cursor:default}'
    + '.fc-btn-primary{background:var(--ink);color:var(--paper);border-color:var(--ink)}'
    + '.fc-actions{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}'
    + '.fc-comments{margin-top:12px;border-top:1px solid var(--line);padding-top:10px}'
    + '.fc-c{padding:10px 0;border-bottom:1px solid var(--line)}'
    + '.fc-c:last-child{border-bottom:0}'
    + '.fc-c.is-reply{margin-left:22px;padding:8px 0 4px;border-bottom:0}'
    + '.fc-c-who{font-size:var(--fs-xs);font-weight:700;color:var(--ink)}'
    + '.fc-c-who small{font-weight:500;color:var(--mute);margin-left:6px}'
    + '.fc-c-msg{font-size:var(--fs-sm);color:var(--ink);line-height:1.5;margin-top:3px;white-space:pre-wrap;word-break:break-word}'
    + '.fc-c.is-hidden .fc-c-msg{opacity:.55}'
    + '.fc-tag{display:inline-block;font-size:var(--fs-label-3);font-weight:800;border-radius:var(--r-pill);padding:2px 7px;margin-left:6px;background:var(--paper);border:1px solid var(--line-2);color:var(--mute)}'
    + '.fc-tag.page{background:var(--brand-facebook);color:#fff;border-color:var(--brand-facebook)}'
    + '.fc-c-actions{display:flex;gap:12px;margin-top:5px}'
    + '.fc-link{background:none;border:0;padding:0;font:700 var(--fs-caption) var(--font-sans);color:var(--mute);cursor:pointer}'
    + '.fc-link:hover{color:var(--ink)}'
    + '.fc-reply{display:flex;gap:8px;margin-top:8px}'
    + '.fc-reply textarea{flex:1;min-height:40px;max-height:160px;resize:vertical;background:var(--paper);border:1px solid var(--line-2);border-radius:var(--r);padding:9px 11px;font:14px var(--font-sans);color:var(--ink);outline:none}'
    + '.fc-reply textarea:focus{border-color:var(--ink)}'
    + '.fc-note{font-size:var(--fs-caption);color:var(--mute);margin:0 2px 12px}'
    + '.fc-ads{margin-top:12px;border-top:1px solid var(--line);padding-top:10px}'
    + '.fc-ad{display:flex;gap:12px;align-items:center;padding:9px 0;border-bottom:1px solid var(--line)}'
    + '.fc-ad:last-child{border-bottom:0}'
    + '.fc-ad-thumb{width:44px;height:44px;border-radius:var(--r-sm);background:var(--paper-2) center/cover no-repeat;flex:none}'
    + '.fc-ad-info{flex:1;min-width:0}'
    + '.fc-ad-name{font-size:var(--fs-sm);font-weight:700;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}'
    + '.fc-ad-sub{font-size:var(--fs-caption);color:var(--mute)}';
  var style = document.createElement('style'); style.textContent = css; document.head.appendChild(style);

  /* ── Pestaña Comentarios ─────────────────────────────────── */
  var cargado = false;
  function montarPestana(){
    var tabs = document.querySelector('.fa-tabs');
    var camps = document.getElementById('fa-tab-camps');
    if(!tabs || !camps || document.getElementById('fa-tabbtn-coment')) return;
    var btn = document.createElement('button');
    btn.className = 'fa-tab'; btn.id = 'fa-tabbtn-coment'; btn.type = 'button';
    btn.textContent = 'Comentarios';
    btn.addEventListener('click', function(){ window.switchTab('coment'); });
    tabs.appendChild(btn);
    var panel = document.createElement('div');
    panel.id = 'fa-tab-coment'; panel.style.display = 'none';
    panel.innerHTML = '<p class="fc-note">Comentarios de las publicaciones de tu página. Responde como la página u oculta los que no quieras mostrar.</p>'
      + '<div style="display:flex;justify-content:flex-end;margin-bottom:10px"><button type="button" class="fc-btn" id="fc-refresh">Actualizar</button></div>'
      + '<div id="fc-posts"><div class="fa-empty">Cargando publicaciones…</div></div>';
    camps.parentNode.insertBefore(panel, camps.nextSibling);
    document.getElementById('fc-refresh').addEventListener('click', cargarPublicaciones);

    var original = window.switchTab;
    window.switchTab = function(tab){
      var b = document.getElementById('fa-tabbtn-coment');
      var p = document.getElementById('fa-tab-coment');
      if(tab === 'coment'){
        ['fa-tabbtn-crear','fa-tabbtn-camps'].forEach(function(id){ var el = document.getElementById(id); if(el) el.classList.remove('active'); });
        b.classList.add('active');
        ['fa-tab-crear','fa-tab-camps'].forEach(function(id){ var el = document.getElementById(id); if(el) el.style.display = 'none'; });
        p.style.display = '';
        if(typeof stopCampaignsPolling === 'function') stopCampaignsPolling();
        if(!cargado) cargarPublicaciones();
        return;
      }
      b.classList.remove('active'); p.style.display = 'none';
      return original.apply(this, arguments);
    };
  }

  async function cargarPublicaciones(){
    cargado = true;
    var cont = document.getElementById('fc-posts');
    cont.innerHTML = '<div class="fa-empty">Cargando publicaciones…</div>';
    try{
      var d = await pedir('/facebook/page-posts');
      var posts = d.posts || [];
      if(!posts.length){ cont.innerHTML = '<div class="fa-empty">Tu página aún no tiene publicaciones.</div>'; return; }
      cont.innerHTML = posts.map(function(p){
        return '<div class="fc-post" data-post="'+esc(p.id)+'">'
          + '<div class="fc-post-head">'
          + (p.image ? '<span class="fc-post-img" style="background-image:url(\''+esc(p.image)+'\')"></span>' : '')
          + '<div style="min-width:0;flex:1"><div class="fc-post-msg">'+(esc(p.message) || '<em style="color:var(--mute)">Publicación sin texto</em>')+'</div>'
          + '<div class="fc-post-meta"><span>'+esc(fecha(p.created_time))+'</span><span>'+num(p.reactions)+' reacciones</span><span>'+num(p.comments)+' comentarios</span>'
          + (p.permalink ? '<a href="'+esc(p.permalink)+'" target="_blank" rel="noopener">Ver en Facebook</a>' : '')
          + '</div></div></div>'
          + '<div class="fc-actions"><button type="button" class="fc-btn" data-ver="'+esc(p.id)+'">Ver comentarios ('+num(p.comments)+')</button></div>'
          + '<div class="fc-comments" style="display:none"></div>'
          + '</div>';
      }).join('');
    }catch(e){
      cont.innerHTML = '<div class="fa-empty">'+esc(e.message)+'</div>';
    }
  }

  function htmlComentario(c, postId, esRespuesta){
    var clases = 'fc-c' + (esRespuesta ? ' is-reply' : '') + (c.is_hidden ? ' is-hidden' : '');
    var acciones = '';
    if(!c.es_pagina){
      if(!esRespuesta && c.can_comment) acciones += '<button type="button" class="fc-link" data-responder="'+esc(c.id)+'">Responder</button>';
      if(c.can_hide) acciones += '<button type="button" class="fc-link" data-ocultar="'+esc(c.id)+'" data-oculto="'+(c.is_hidden?'1':'0')+'">'+(c.is_hidden?'Mostrar':'Ocultar')+'</button>';
    }
    return '<div class="'+clases+'" data-comment="'+esc(c.id)+'">'
      + '<div class="fc-c-who">'+esc(c.autor)
      + (c.es_pagina ? '<span class="fc-tag page">Tu página</span>' : '')
      + (c.is_hidden ? '<span class="fc-tag">Oculto</span>' : '')
      + '<small>'+esc(fecha(c.created_time))+'</small></div>'
      + '<div class="fc-c-msg">'+esc(c.message)+'</div>'
      + (acciones ? '<div class="fc-c-actions">'+acciones+'</div>' : '')
      + (esRespuesta ? '' : '<div class="fc-replies">'+(c.respuestas||[]).map(function(r){ return htmlComentario(r, postId, true); }).join('')+'</div>')
      + (esRespuesta ? '' : '<div class="fc-reply" style="display:none"><textarea maxlength="8000" placeholder="Escribe tu respuesta como la página…"></textarea><button type="button" class="fc-btn fc-btn-primary" data-enviar="'+esc(c.id)+'">Enviar</button></div>')
      + '</div>';
  }

  async function cargarComentarios(postId, box){
    box.style.display = '';
    box.innerHTML = '<div class="fa-empty" style="padding:12px 0">Cargando comentarios…</div>';
    try{
      var d = await pedir('/facebook/page-comments?post_id='+encodeURIComponent(postId));
      var lista = d.comentarios || [];
      box.innerHTML = lista.length ? lista.map(function(c){ return htmlComentario(c, postId, false); }).join('')
        : '<div class="fa-empty" style="padding:12px 0">Esta publicación no tiene comentarios.</div>';
    }catch(e){
      box.innerHTML = '<div class="fa-empty" style="padding:12px 0">'+esc(e.message)+'</div>';
    }
  }

  document.addEventListener('click', async function(ev){
    var t = ev.target;
    if(!t || !t.closest) return;
    var ver = t.closest('[data-ver]');
    if(ver){
      var post = ver.closest('.fc-post'); var box = post.querySelector('.fc-comments');
      if(box.style.display !== 'none' && box.dataset.abierto === '1'){ box.style.display = 'none'; box.dataset.abierto = '0'; return; }
      box.dataset.abierto = '1';
      cargarComentarios(ver.getAttribute('data-ver'), box);
      return;
    }
    var resp = t.closest('[data-responder]');
    if(resp){
      var c = resp.closest('.fc-c'); var form = c.querySelector(':scope > .fc-reply');
      form.style.display = form.style.display === 'none' ? '' : 'none';
      if(form.style.display === '') form.querySelector('textarea').focus();
      return;
    }
    var enviar = t.closest('[data-enviar]');
    if(enviar){
      var cc = enviar.closest('.fc-c'); var ta = cc.querySelector(':scope > .fc-reply textarea');
      var texto = (ta.value || '').trim();
      if(!texto){ ta.focus(); return; }
      enviar.disabled = true; enviar.textContent = 'Enviando…';
      try{
        await pedir('/facebook/page-comments/reply', {method:'POST', body:{comment_id: enviar.getAttribute('data-enviar'), message: texto}});
        avisar('Respuesta publicada en Facebook.');
        var postEl = cc.closest('.fc-post');
        cargarComentarios(postEl.getAttribute('data-post'), postEl.querySelector('.fc-comments'));
      }catch(e){ avisar(e.message); enviar.disabled = false; enviar.textContent = 'Enviar'; }
      return;
    }
    var ocultar = t.closest('[data-ocultar]');
    if(ocultar){
      var oculto = ocultar.getAttribute('data-oculto') === '1';
      ocultar.disabled = true;
      try{
        await pedir('/facebook/page-comments/hide', {method:'POST', body:{comment_id: ocultar.getAttribute('data-ocultar'), hidden: !oculto}});
        avisar(oculto ? 'El comentario vuelve a ser visible.' : 'Comentario oculto. Solo su autor y sus amigos lo ven.');
        var p2 = ocultar.closest('.fc-post');
        cargarComentarios(p2.getAttribute('data-post'), p2.querySelector('.fc-comments'));
      }catch(e){ avisar(e.message); ocultar.disabled = false; }
      return;
    }
    var verAds = t.closest('[data-ver-ads]');
    if(verAds){ abrirAnuncios(verAds); return; }
    var adToggle = t.closest('[data-ad-toggle]');
    if(adToggle){ cambiarAnuncio(adToggle); return; }
  });

  /* ── Anuncios de cada campaña ────────────────────────────── */
  function idDeCampana(card){
    var b = card.querySelector('.fa-toggle');
    var m = b && /toggleCampaign\('([0-9]+)'/.exec(b.getAttribute('onclick') || '');
    return m ? m[1] : '';
  }
  function decorarCampanas(){
    document.querySelectorAll('#fa-camps-list .fa-campaign-card').forEach(function(card){
      if(card.querySelector('[data-ver-ads]')) return;
      var id = idDeCampana(card); if(!id) return;
      var div = document.createElement('div'); div.className = 'fc-actions';
      div.innerHTML = '<button type="button" class="fc-btn" data-ver-ads="'+esc(id)+'">Ver anuncios</button>';
      card.appendChild(div);
      var box = document.createElement('div'); box.className = 'fc-ads'; box.style.display = 'none';
      card.appendChild(box);
    });
  }
  async function abrirAnuncios(btn){
    var card = btn.closest('.fa-campaign-card'); var box = card.querySelector('.fc-ads');
    if(box.style.display !== 'none'){ box.style.display = 'none'; btn.textContent = 'Ver anuncios'; return; }
    box.style.display = ''; btn.textContent = 'Ocultar anuncios';
    box.innerHTML = '<div class="fa-empty" style="padding:12px 0">Cargando anuncios…</div>';
    try{
      var d = await pedir('/facebook/campaign/ads?campaign_id='+encodeURIComponent(btn.getAttribute('data-ver-ads')));
      var ads = d.ads || [];
      box.innerHTML = ads.length ? ads.map(function(a){
        var activo = a.status === 'ACTIVE';
        return '<div class="fc-ad">'
          + '<span class="fc-ad-thumb"'+(a.thumbnail ? ' style="background-image:url(\''+esc(a.thumbnail)+'\')"' : '')+'></span>'
          + '<div class="fc-ad-info"><div class="fc-ad-name">'+esc(a.name)+'<span class="fa-status-pill '+(activo?'active':'paused')+'">'+(activo?'Activo':'Pausado')+'</span></div>'
          + '<div class="fc-ad-sub">'+num(a.impressions)+' impresiones · '+num(a.clicks)+' clics · $'+Number(a.spend||0).toFixed(0)+' gastado (7 días)</div></div>'
          + '<button type="button" class="fa-toggle '+(activo?'is-active':'')+'" data-ad-toggle="'+esc(a.id)+'" data-status="'+(activo?'PAUSED':'ACTIVE')+'">'+(activo?'Pausar':'Activar')+'</button>'
          + '</div>';
      }).join('') : '<div class="fa-empty" style="padding:12px 0">Esta campaña no tiene anuncios.</div>';
    }catch(e){ box.innerHTML = '<div class="fa-empty" style="padding:12px 0">'+esc(e.message)+'</div>'; }
  }
  async function cambiarAnuncio(btn){
    var previo = btn.textContent; btn.disabled = true; btn.textContent = '…';
    try{
      var d = await pedir('/facebook/ad/toggle', {method:'POST', body:{ad_id: btn.getAttribute('data-ad-toggle'), status: btn.getAttribute('data-status')}});
      if(!d.ok) avisar('Facebook aún no confirma el cambio. Revisa en unos segundos.');
      var card = btn.closest('.fa-campaign-card'); var ver = card.querySelector('[data-ver-ads]');
      card.querySelector('.fc-ads').style.display = 'none';
      abrirAnuncios(ver);
    }catch(e){ avisar(e.message); btn.disabled = false; btn.textContent = previo; }
  }

  function iniciar(){
    montarPestana();
    var lista = document.getElementById('fa-camps-list');
    if(lista && window.MutationObserver) new MutationObserver(decorarCampanas).observe(lista, {childList:true});
  }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar); else iniciar();
})();
