"""Cecil speed and search (owner, 2026-12-28), over the pinned design snapshot.

build_cecil_canary.py calls `apply` on every file after the production modules.
Every replacement must match exactly once: if the design changes, the build stops.

* Boot: the shell drew nothing until five requests in a row had answered, on
  every page. Now it draws with what the last page learned about the account
  (profile, plan, company) and confirms it right after, in the background.
  Forgotten on logout, after 12 hours and whenever account data is saved.
* Property and contact sheets open in place (ficha-directa.js).
* Search bar on every page (buscador-global.js), replacing the old ⌘K palette.
* Links load on hover, and pages cross-fade instead of flashing white.
* Lists use the light version of each photo (fotos-ligeras.js).
* Agenda and the home page open with each person's own tasks (owner, 2026-12-29);
  the filter still shows everyone's.
* Cecilia's fin swims into its icon when the chat opens (cecil_mobile_fields.css);
  her card is gone from the home page.
"""
import re

FICHAS = ('propiedades.html', 'contactos.html', 'clientes.html')


def _once(text, old, new, what):
    if text.count(old) != 1:
        raise ValueError('Cecil design changed: cannot install ' + what)
    return text.replace(old, new, 1)


MEMORIA = """  /* Lo que la página anterior ya averiguó de la cuenta (perfil, plan, empresa):
     se dibuja con eso y se confirma en segundo plano (revalidarArranque). Los
     permisos de verdad los pone el servidor en cada consulta. */
  const ARRANQUE = 'bk_arranque:';
  function olvidarArranque() {
    try { Object.keys(localStorage).filter(k => k.startsWith(ARRANQUE)).forEach(k => localStorage.removeItem(k)); } catch (_) {}
  }
  function sesionVigente(tok) {
    try { return JSON.parse(atob(tok.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))).exp * 1000 > Date.now() + 60000; } catch (_) { return false; }
  }
  function leerArranque(uid) {
    if (/[?&](suscripcion|sub)=ok/.test(location.search)) return null;
    try {
      const m = JSON.parse(localStorage.getItem(ARRANQUE + uid) || 'null');
      return m && Date.now() - m.t < 12 * 3600e3 && m.perfil && m.pais && m.pais.pais ? m : null;
    } catch (_) { return null; }
  }
  const pedirPerfil = uid => sbFetch(`usuarios?id=eq.${uid}&select=nombre,telefono,rol,modulos_desactivados,acceso_completo_hasta`).catch(() => []);
  const pedirPais = uid => sbFetch(`usuarios?id=eq.${uid}&select=pais`).catch(() => []);
  const pedirOrg = () => fetch(API_BASE + '/org', { headers: getToken() ? { Authorization: 'Bearer ' + getToken() } : {} }).then(r => r.ok ? r.json() : null).catch(() => null);
  const pedirConfig = () => fetch(API_BASE + '/config/public').then(r => r.ok ? r.json() : null).catch(() => null);
  let _arranque = null, _perfilCrudo = null;
  function guardarArranque(uid, sub, org, cfg) {
    // Sólo con todo confirmado: un tropiezo de red no se queda guardado.
    if (!_perfilCrudo || !_perfilCrudo.perfil || !_perfilCrudo.pais || !org || !cfg || getToken() === null) return;
    try { localStorage.setItem(ARRANQUE + uid, JSON.stringify({ t: Date.now(), perfil: _perfilCrudo.perfil, pais: _perfilCrudo.pais, sub, org, cfg })); } catch (_) {}
  }
  async function revalidarArranque(profile) {
    const uid = profile.user.id;
    const [p, pais, sub, org, cfg] = await Promise.all([pedirPerfil(uid), pedirPais(uid), checkSubscriptionActive(profile), pedirOrg(), pedirConfig()]);
    if (sub === null || !p[0]) return;
    _perfilCrudo = { perfil: p[0], pais: pais[0] };
    const eraActiva = window.__BK_SUB_ACTIVE;
    window.__BK_SUB_ACTIVE = sub === true;
    if (eraActiva && !window.__BK_SUB_ACTIVE) bkInstallFreemiumGate();
    if (org) { profile.org = org; profile.esEmpresa = !!(org.tiene_org && org.es_empresa); }
    guardarArranque(uid, sub, org, cfg);
    if (activeKey !== 'home' && (p[0].modulos_desactivados || []).includes(activeKey)) {
      alert('Un administrador desactivó este módulo para tu cuenta.');
      location.href = 'index.html';
    }
  }

"""

PERFIL_VIEJO = """    let profile = [];
    try {
      profile = await sbFetch(`usuarios?id=eq.${user.id}&select=nombre,telefono,rol,modulos_desactivados,acceso_completo_hasta`);
    } catch (e) {}
    await paisesListo;
"""
PERFIL_NUEVO = """    if (!sesionVigente(tok)) tok = await tryRefreshToken() || tok;
    _arranque = sesionVigente(tok) ? leerArranque(user.id) : null;
    let profile, paisFila;
    if (_arranque) { profile = [{ ..._arranque.perfil }]; paisFila = _arranque.pais; }
    else {
      const [p, c] = await Promise.all([pedirPerfil(user.id), pedirPais(user.id)]);
      profile = p; paisFila = c[0]; _perfilCrudo = { perfil: p[0] && { ...p[0] }, pais: paisFila };
    }
    await paisesListo;
"""

ESPERA_VIEJA = """    const _tok = getToken();
    const [subActive, _org, _cfg] = await Promise.all([
      checkSubscriptionActive(profile),
      fetch(API_BASE + '/org', { headers: _tok ? { Authorization: 'Bearer ' + _tok } : {} })
        .then(r => r.ok ? r.json() : null).catch(() => null),
      fetch(API_BASE + '/config/public').then(r => r.ok ? r.json() : null).catch(() => null),
    ]);
    if (subActive === null) return; // sesión expirada — ya se redirigió
"""
ESPERA_NUEVA = """    const [subActive, _org, _cfg] = _arranque ? [_arranque.sub, _arranque.org, _arranque.cfg]
      : await Promise.all([checkSubscriptionActive(profile), pedirOrg(), pedirConfig()]);
    if (subActive === null) return; // sesión expirada — ya se redirigió
    if (!_arranque) guardarArranque(profile.user.id, subActive, _org, _cfg);
"""

FETCH_VIEJO = """      return ORIG_FETCH(input, init);
    };
"""
FETCH_NUEVO = """      // Se guardó algo de la cuenta (nombre, país, plan, empresa): lo recordado ya no vale.
      const metodo = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
      if (metodo !== 'GET' && metodo !== 'HEAD' && /\\/rest\\/v1\\/usuarios|\\/org(\\/|$|\\?)|\\/organizacion|\\/subscription|\\/suscrip|\\/perfil|\\/cuenta/.test(String((input && input.url) || input))) {
        olvidarArranque();
        return ORIG_FETCH(input, init).finally(olvidarArranque);
      }
      return ORIG_FETCH(input, init);
    };
"""

BUSCADOR = """    // ── Buscador de toda la app (buscador-global.js): barra abajo a la izquierda, ⌘K o "/" ──
    if (!document.getElementById('bkb-js')) {
      const b = document.createElement('script');
      b.id = 'bkb-js'; b.src = 'buscador-global.js';
      b.onload = () => window.bkBuscador({ uid: profile.user.id, icono: svg,
        modulos: MODS.filter(visible).map(m => ({ key: m.key, href: m.href, label: m.label, icon: m.icon })) });
      document.head.appendChild(b);
    }

    """

# Prefetch only: prerendering would run the page (WhatsApp polling, notices).
PRECARGA = """
    // ── La siguiente pantalla se va bajando al pasar el cursor o tocar su liga ──
    if (!IS_IOS_NATIVE) {
      if (HTMLScriptElement.supports && HTMLScriptElement.supports('speculationrules')) {
        const s = document.createElement('script'); s.type = 'speculationrules';
        s.textContent = JSON.stringify({ prefetch: [{ where: { and: [{ href_matches: '/*.html*' }, { not: { selector_matches: '[download],[target=_blank]' } }] }, eagerness: 'moderate' }] });
        document.head.appendChild(s);
      } else {
        const ya = new Set([location.pathname]);
        const bajar = e => {
          const a = e.target.closest && e.target.closest('a[href]');
          if (!a || a.origin !== location.origin || !/\\.html$/.test(a.pathname) || ya.has(a.pathname)) return;
          ya.add(a.pathname); fetch(a.pathname, { priority: 'low' }).catch(() => {});
        };
        document.addEventListener('pointerover', bajar, { passive: true });
        document.addEventListener('touchstart', bajar, { passive: true });
      }
    }
    if (_arranque) revalidarArranque(profile).catch(() => {});
"""


OLAS = '<svg class="bk-shk-olas" viewBox="0 0 64 6" preserveAspectRatio="none" aria-hidden="true"><path d="M0 4q4-3 8 0t8 0 8 0 8 0 8 0 8 0 8 0 8 0"/></svg>'

# (file, old, new): every list photo goes through bkFoto; the sheet's big photo and the viewer keep the original.
FOTOS = (
    ('propiedades.html', '`<img src="${p.fotos[0]}" loading="lazy"', '`<img src="${bkFoto(p.fotos[0])}" loading="lazy"'),
    ('propiedades-ficha.js', '`<img src="${esc(fotos[0])}" alt="" loading="lazy" decoding="async"/>`', '`<img src="${esc(bkFoto(fotos[0]))}" alt="" decoding="async"/>`'),
    ('propiedades-ficha.js', '<img src="${esc(fotos[0])}" loading="lazy" decoding="async" alt=""/>', '<img src="${esc(fotos[0])}" decoding="async" fetchpriority="high" alt="" style="background:center/cover url(&quot;${esc(bkFoto(fotos[0]))}&quot;)"/>'),
    ('propiedades-ficha.js', '<img src="${esc(f)}" loading="lazy" decoding="async" alt=""/>', '<img src="${esc(bkFoto(f))}" loading="lazy" decoding="async" alt=""/>'),
    ('propiedades-editor.js', "'Content-Type':v.mime }, body:blob }", "'Content-Type':v.mime, 'cache-control':'max-age=31536000' }, body:blob }"),
    ('propiedades-plus.js', """'<img src="' + esc(p.fotos[0]) + '" alt=""/>'""", """'<img src="' + esc(bkFoto(p.fotos[0])) + '" alt=""/>'"""),
    ('ficha-requerimiento.js', """'<img src="' + esc(p.foto) + '" alt="" loading="lazy"/>'""", """'<img src="' + esc(bkFoto(p.foto)) + '" alt="" loading="lazy"/>'"""),
    ('bolsa.html', """'<img loading="lazy" src="' + esc(foto) + '" alt=""/>'""", """'<img loading="lazy" src="' + esc(bkFoto(foto)) + '" alt=""/>'"""),
    ('bolsa.html', """src="' + esc(p.fotos[0]) + '" alt=""/>'""", """src="' + esc(bkFoto(p.fotos[0])) + '" alt=""/>'"""),
    ('video.html', """'<img class="vid-op__img" src="' + esc(f) + '\"""", """'<img class="vid-op__img" src="' + esc(bkFoto(f)) + '\""""),
)

# (file, old, new): every search box looks for words, not for the exact phrase (owner, 2026-12-30).
_PROP = "((p.titulo||'') + ' ' + (p.colonia||'') + ' ' + (p.ciudad||'') + ' ' + (p.tipo||'')).toLowerCase().includes(q)"
_PROP_N = "bkCoincide(q, [p.titulo, p.colonia, p.ciudad, p.tipo, p.clave_interna])"
_CONT = "[c.nombre, c.telefono, c.email, c.empresa].some(v => (v||'').toLowerCase().includes(q))"
_CONT_N = "bkCoincide(q, [c.nombre, c.telefono, c.email, c.empresa])"
BUSQUEDAS = (
    ('propiedades.html', "if (q && !(p.titulo+p.colonia+p.ciudad+p.descripcion+'').toLowerCase().includes(q)) return false;",
     "if (q && !bkCoincide(q, [p.titulo, p.colonia, p.ciudad, p.descripcion, p.tipo, p.subtipo, p.calle, p.clave_interna, p.precio])) return false;"),
    ('contactos.html', _CONT, _CONT_N), ('contactos.html', _PROP, _PROP_N),
    ('clientes.html', _CONT, _CONT_N), ('clientes.html', _PROP, _PROP_N),
    ('ficha-comun.js', _PROP, _PROP_N),
    ('ficha-comun.js', "((c.nombre||'') + ' ' + (c.telefono||'') + ' ' + (c.email||'')).toLowerCase().includes(q)", "bkCoincide(q, [c.nombre, c.telefono, c.email])"),
    ('buscador.html', "(c.nombre || '').toLowerCase().includes(q)", "bkCoincide(q, [c.nombre])"),
    ('whatsapp.html', "[ct.nombre, ct.wa_id, c.preview_texto, ct.resumen].some(v => (v || '').toLowerCase().includes(q))", "bkCoincide(q, [ct.nombre, ct.wa_id, c.preview_texto, ct.resumen])"),
    ('tareas.html', "!(t.titulo || '').toLowerCase().includes(q) && !textoVinculos(t).includes(q)", "!bkCoincide(q, [t.titulo, textoVinculos(t)])"),
)

MIAS = "asignado_a === _uid || (!t.asignado_a && t.user_id === _uid)"


def tareas(text):
    text = _once(text, """'<option value="">Asignado: todos</option><option value="yo">Mis tareas</option>' +""",
                 """'<option value="yo">Mis tareas</option><option value="">De todo el equipo</option>' +""", 'the own-tasks filter')
    text = _once(text, "  selFiltro.hidden = !mostrar;\n  if (mostrar) {\n", "  const elegido = selFiltro.options.length > 1 ? selFiltro.value : 'yo';\n  selFiltro.hidden = !mostrar;\n  if (mostrar) {\n", 'the own-tasks default')
    text = _once(text, "  const opts = '<option value=\"\">Sin asignar</option>' +", "  if (mostrar) selFiltro.value = elegido;\n  const opts = '<option value=\"\">Sin asignar</option>' +", 'the own-tasks default')
    text = _once(text, 'if (c) return ` · ${esc(c.nombre)}`;', 'if (c) return ` · <b class="tk-persona">${esc(c.nombre)}</b>`;', 'the blue contact')
    # The related contact stands out, blue and bold, first in the line (owner, 2026-12-30).
    text = _once(text, '<span class="tk-link" title="Cliente de otro asesor del equipo">', '<span class="tk-link tk-persona" title="Cliente de otro asesor del equipo">', 'the blue contact')
    text = _once(text, '<a class="tk-link" href="contactos.html?id=', '<a class="tk-link${c ? \' tk-persona\' : \'\'}" href="contactos.html?id=', 'the blue contact')
    text = _once(text, "if (asignado === 'yo' && t.asignado_a !== _uid) return false;", "if (asignado === 'yo' && !tkEsMia(t)) return false;", 'the own-tasks filter')
    text = _once(text, "function tareasFiltradas() {\n", "const tkEsMia = t => t." + MIAS + ";\nconst tkSoloMias = () => !g('tk-filtro-asignado').hidden && g('tk-filtro-asignado').value === 'yo';\nfunction tareasFiltradas() {\n", 'the own-tasks filter')
    text = _once(text, "  const pendientes = tareas.filter(t => !t.completada).length;", "  const delFiltro = tkSoloMias() ? tareas.filter(tkEsMia) : tareas;\n  const pendientes = delFiltro.filter(t => !t.completada).length;", 'the own-tasks count')
    text = _once(text, "  const vencidas = tareas.filter(", "  const vencidas = delFiltro.filter(", 'the own-tasks count')
    return text


def calendario(text):
    """The contact in blue over the task (week and day); in the month, where it does not fit, on hover."""
    text = _once(text, "    return '<div class=\"tkc-ev' +", "    var persona = (typeof VINCULOS !== 'undefined' && VINCULOS.contactos[t.id] || []).map(function (id) { return (contactoIdx[String(id)] || {}).nombre || ''; }).filter(Boolean).join(', ');\n    if (persona) quien = ' · ' + persona + quien;\n    return '<div class=\"tkc-ev' +", 'the blue contact')
    return _once(text, "\"tkc-ev__t\">' + esc(t.titulo) + '</span></div>'", "\"tkc-ev__t\">' + esc(t.titulo) + '</span>' + (conHora && persona ? '<span class=\"tkc-ev__p tk-persona\">' + esc(persona) + '</span>' : '') + '</div>'", 'the blue contact')


def whatsapp(text):
    """Disconnecting takes seconds: the number leaves the list at once, also after a reload,
    and the question says that its conversations are erased (owner, 2026-12-30)."""
    text = _once(text, "async function w2DesconectarNumero(id, nombre){\n", """// Números que se están desconectando: el servidor tarda unos segundos en borrar
// sus conversaciones y, al recargar en medio, el número volvía a aparecer.
const W2_BAJAS = 'bk_wa_bajas';
function w2Bajas(){
  try{ const b = JSON.parse(localStorage.getItem(W2_BAJAS) || '{}');
    for(const k in b) if(Date.now() - b[k] > 120000) delete b[k];
    return b; }catch(_){ return {}; }
}
function w2MarcarBaja(id, si){
  const b = w2Bajas(); if(si) b[id] = Date.now(); else delete b[id];
  try{ localStorage.setItem(W2_BAJAS, JSON.stringify(b)); }catch(_){}
}

async function w2DesconectarNumero(id, nombre){
""", 'the WhatsApp disconnection')
    text = _once(text, "¿Desconectar ${nombre} de Cecil?\\n\\nDejará de recibir y responder mensajes por WhatsApp hasta que lo vuelvas a conectar desde cero.`)) return;\n  try{\n",
        "¿Estás seguro(a)? Tus chats se eliminarán de Cecil (seguirás viéndolos en WhatsApp)`)) return;\n"
        "  w2MarcarBaja(id, true);\n  W2_NUMEROS = W2_NUMEROS.filter(n => n.id !== id);\n  if(W2_NUMERO_ACTUAL === id) W2_NUMERO_ACTUAL = 'todos';\n"
        "  w2PintarSelectFiltro(); w2PintarSelectEntrenamiento(); w2PintarPanelNumeros();\n  toast('Desconectando ' + nombre + '…');\n  try{\n", 'the WhatsApp disconnection')
    text = _once(text, "    if(!r.ok){ toast('No se pudo desconectar. Intenta de nuevo.'); return; }\n    toast('Número desconectado.');",
        "    if(!r.ok && r.status !== 404){ w2MarcarBaja(id, false); await w2CargarNumeros(); toast('No se pudo desconectar. Intenta de nuevo.'); return; }\n    toast('Número desconectado.');", 'the WhatsApp disconnection')
    text = _once(text, "  }catch(e){ toast('No se pudo desconectar. Intenta de nuevo.'); }\n}\n\nasync function w2BroqPersonal", "  }catch(e){ w2MarcarBaja(id, false); await w2CargarNumeros(); toast('No se pudo desconectar. Intenta de nuevo.'); }\n}\n\nasync function w2BroqPersonal", 'the WhatsApp disconnection')
    text = _once(text, "    W2_NUMEROS = d.numeros || [];", "    const bajas = w2Bajas();\n    W2_NUMEROS = (d.numeros || []).filter(n => !bajas[n.id]);", 'the WhatsApp disconnection')
    return _once(text, "__dot ${n.ia_enabled!==false?'is-on':''}", "__dot ${n.ia_enabled!==false&&n.token_valido!==false?'is-on':''}", 'the WhatsApp status dot')


def shell(text):
    text, n = re.subn(r'(<div class="bk-shk-avatar">.*?</span>)(</div>)', lambda m: m[1] + OLAS + m[2], text)
    if n != 1: raise ValueError("Cecil design changed: cannot install Cecilia's fin")
    text = _once(text, "  function doLogout() {\n", MEMORIA + "  function doLogout() {\n", 'the boot memory')
    text = _once(text, ".filter(k => k.startsWith('brokr_contactos_cache') || k.startsWith('brokr_clientes_cache'))",
                 ".filter(k => k.startsWith('brokr_contactos_cache') || k.startsWith('brokr_clientes_cache') || k.startsWith('bk_arranque') || k.startsWith('bk_busca'))", 'the logout cleaning')
    text = _once(text, PERFIL_VIEJO, PERFIL_NUEVO, 'the remembered profile')
    text = _once(text, "(await sbFetch(`usuarios?id=eq.${user.id}&select=pais`).catch(() => []))[0]", 'paisFila', 'the remembered country')
    text = _once(text, ESPERA_VIEJA, ESPERA_NUEVA, 'the remembered plan')
    text = _once(text, FETCH_VIEJO, FETCH_NUEVO, 'forgetting the boot memory')
    text, n = re.subn(r"    // ── Paleta de comandos \(⌘K\).*?(?=    // ── Diagnóstico de cascada CSS)", lambda _m: BUSCADOR.rstrip(' '), text, flags=re.S)
    if n != 1: raise ValueError('Cecil design changed: cannot install the search bar')
    text, n = re.subn(r"\n\.bk-cmdk-bg \{.*?\n\.bk-cmdk__empty \{[^\n]*\n", '\n', text, flags=re.S)
    if n != 1: raise ValueError('Cecil design changed: cannot retire the old palette styles')
    listo = "    window.dispatchEvent(new CustomEvent('brokr-shell-ready', { detail: { profile, activeKey } }));\n"
    return _once(text, listo, listo + PRECARGA, 'loading the next page ahead')


DIRECTO = "<script>if(/[?&](id|propiedad|contacto)=[^&]/.test(location.search))document.documentElement.classList.add('bk-directo')</script>\n"


def apply(name, text):
    for archivo, viejo, nuevo in FOTOS:
        if name == archivo: text = _once(text, viejo, nuevo, 'the light photos in ' + name)
    for archivo, viejo, nuevo in BUSQUEDAS:
        if name == archivo: text = _once(text, viejo, nuevo, 'the word search in ' + name)
    if name == 'whatsapp.html': text = whatsapp(text)
    # "Crear cuenta gratis" opens the sign-up form, not the sign-in one (owner, 2026-12-30).
    # replace(): the browser's Back button returns to the landing instead of bouncing here.
    if name == 'registro.html':
        text = _once(text, "localStorage.getItem('sb_token'))){\n  window.location.href = 'login.html';\n}",
            "localStorage.getItem('sb_token'))){\n  const datos = new URLSearchParams(location.search); datos.set('crear', '1');\n  window.location.replace('login.html?' + datos);\n}", 'the sign-up button')
    if name == 'login.html':
        text = _once(text, "if(PROMO_TOKEN==='ampi'&&!INV_TOKEN){setTab('signup');}",
            "if((PROMO_TOKEN==='ampi'&&!INV_TOKEN)||new URLSearchParams(location.search).get('crear')==='1'){setTab('signup');}", 'the sign-up button')
    if name.endswith('.html') and '<script src="app-shell.js"' in text:
        text = text.replace('</head>', '<script src="fotos-ligeras.js"></script>\n</head>', 1)
    if name.endswith('.html') and ('<script src="app-shell.js"' in text or name in ('login.html', 'registro.html')):
        text = text.replace('</head>', '<script src="cecil-base.js"></script>\n</head>', 1)
    if name == 'index.html':
        text, n = re.subn(r'<button class="design-assistant".*?</button>\n?', '', text, flags=re.S)
        if n != 1: raise ValueError('Cecil design changed: cannot remove the assistant card')
    if name == 'landing.html':  # On phones the demo button does not fit in the menu: it goes under Cecilia's bar.
        text = _once(text, '    <div class="ln-hero__media">', '    <button class="b2-btn b2-btn--ghost b2-btn--sm ln-demo-cel" type="button" onclick="lnAbrirDemo()">Agendar demo</button>\n    <div class="ln-hero__media">', 'the phone demo button')
    if name == 'home-design.js':
        text = _once(text, "  document.getElementById('design-assistant').onclick = () => document.querySelector('.bk-shaark-fab')?.click();\n", '', 'the home without the assistant card')
        text = _once(text, "rest('tareas?select=id,", "rest('tareas?' + mias + 'select=id,", 'the own next task')
        text = _once(text, "      // Pending = not completed", "      // Only this person's tasks, as the Agenda opens.\n      const yo = JSON.parse(localStorage.getItem('sb_user') || sessionStorage.getItem('sb_user') || 'null')?.id;\n      const mias = yo ? `or=(asignado_a.eq.${yo},and(asignado_a.is.null,user_id.eq.${yo}))&` : '';\n      // Pending = not completed", 'the own next task')
    if name == 'app-shell.js':
        return shell(text)
    if name in FICHAS:
        text = _once(text, '</head>', DIRECTO + '</head>', 'the direct sheet')
        text = _once(text, '</body>', '<script src="ficha-directa.js" defer></script>\n</body>', 'the direct sheet')
        text = _once(text, 'if (openId && ', 'if (openId && !(window.bkFichaDirecta && bkFichaDirecta.atendida(openId)) && ', 'the direct sheet')
    if name == 'propiedades.html':
        text, n = re.subn(r"// Cada inmueble se abre en su propia pestaña.*?\nfunction abrirPropiedadEnPestana", lambda _m: '// La ficha se abre aquí mismo (ficha-directa.js reemplaza esta función).\nfunction abrirPropiedadEnPestana', text, flags=re.S)
        if n != 1: raise ValueError('Cecil design changed: cannot open the property in place')
    if name == 'tareas-calendario.js':
        text = calendario(text)
    if name == 'tareas.html':
        text = tareas(text)
        text = _once(text, "  const id = new URLSearchParams(location.search).get('id');\n",
                     "  const id = new URLSearchParams(location.search).get('id');\n  if (new URLSearchParams(location.search).get('nuevo')) { history.replaceState(null, '', 'tareas.html'); tknAbrir(); }\n", 'the new task link')
    return text
