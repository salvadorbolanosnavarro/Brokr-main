"""Cecil-only changes over the pinned design snapshot (owner, 2026-12-23).

build_cecil_canary.py reads every page from DESIGN_REF; `apply` changes those
pages before the brand step. Texts are written with the snapshot's own names
(the brand step turns them into Cecil). Every replacement must match exactly
once: if the design changes, the build stops instead of publishing half a menu.

* Menu without categories, in the owner's order. Inmuebles, Contactos,
  Clientes, Buzón, Buscador and Estadísticas live inside one entry: CRM.
* Campañas and Video are hidden. Their pages still work by direct link.
* Firma electrónica is reached from Contratos; Ficha técnica from Inmuebles
  and Editor de imágenes.
* Phones: "Más" shows four modules and a button for the rest.
* What production already had and Cecil did not: subscription warning when
  deleting the account, wa.me links without a double 52, the list of changes
  the AI made to a contact and the Meta connection warnings.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The only list of modules: menu, "Más" sheet and Inicio follow this order.
# "impuestos" takes ISR's place in accounts outside Mexico (paises.js).
# Finanzas is not in the owner's list; it stays last so nobody loses it.
CRM = ('props', 'contactos', 'clientes', 'buzon', 'buscador', 'estadisticas')
MENU = ('whatsapp', 'opinion-valor', 'isr', 'impuestos', 'contratos', 'crm',
        'cumplimiento', 'mi-sitio', 'image-cleaner', 'finanzas')
MENU_MOVIL = ('opinion-valor', 'isr', 'impuestos', 'contratos', 'crm')
OCULTOS = ('video', 'firmas', 'ficha-manual')


def _once(text, old, new, what):
    if text.count(old) != 1:
        raise ValueError('Cecil design changed: cannot install ' + what)
    return text.replace(old, new, 1)


def _sub(text, pattern, new, what):
    text, n = re.subn(pattern, lambda _m: new, text, flags=re.S | re.M)
    if n != 1:
        raise ValueError('Cecil design changed: cannot install ' + what)
    return text


def _production(name, pattern, what):
    found = re.search(pattern, (ROOT/name).read_text(encoding='utf-8'), re.S | re.M)
    if not found:
        raise ValueError('Production ' + name + ' lost ' + what)
    return found.group(0)


def _js_list(keys):
    return '[' + ','.join("'" + k + "'" for k in keys) + ']'


MENU_JS = """  // Un solo menú, sin categorías y en orden de importancia. "crm" agrupa los
  // seis módulos de clientes e inventario (scripts/cecil_design.py).
  const MENU = %s;
  const MENU_CRM = %s;
  const MENU_MOVIL = %s;
  function menuHtml(visible) {
    const badge = m => ['buzon','clientes'].includes(m.key) ? `<i class="bk-badge" id="bk-design-${m.key}-badge"></i>` : '';
    const liga = (m, extra) => `<a href="${m.href}"${extra}>${svg(m.icon,16)}<span>${m.label}</span>${badge(m)}</a>`;
    const buscar = k => MODS.find(m => m.key === k && visible(m));
    return MENU.map(k => {
      const resto = MENU_MOVIL.includes(k) ? '' : ' data-resto';
      if (k !== 'crm') { const m = buscar(k); return m ? liga(m, resto) : ''; }
      const items = MENU_CRM.map(buscar).filter(Boolean);
      if (!items.length) return '';
      return `<div class="cp-crm"><button type="button" class="cp-crm__btn" aria-expanded="false" aria-controls="cp-crm-list">${svg('users',16)}<span>CRM</span></button>`
        + `<div class="cp-crm__list" id="cp-crm-list" hidden>${items.map(m => liga(m, '')).join('')}</div></div>`;
    }).join('') + '<button type="button" class="cp-menu-mas">Ver más módulos</button>';
  }
  function wireMenu(menu) {
    const lista = menu.querySelector('.bk-tools-menu__list');
    const crm = menu.querySelector('.cp-crm__btn');
    const abrirCrm = abierto => {
      if (!crm) return;
      crm.setAttribute('aria-expanded', String(abierto));
      menu.querySelector('.cp-crm__list').hidden = !abierto;
    };
    crm?.addEventListener('click', () => abrirCrm(crm.getAttribute('aria-expanded') !== 'true'));
    menu.querySelector('.cp-menu-mas').addEventListener('click', () => {
      lista.classList.add('is-todo');
      lista.querySelector('a')?.focus();
    });
    menu.addEventListener('toggle', () => {
      if (!menu.open) { lista.classList.remove('is-todo'); return; }
      abrirCrm(MENU_CRM.includes(navKey));
    });
  }
""" % (_js_list(MENU), _js_list(CRM), _js_list(MENU_MOVIL))


def _app_shell(text):
    for size in (18, 22):
        text = _once(text, "${svg('sparkAi',%s)}<span>Broq</span>" % size,
                     '<span class="cecil-word">Cecil<small>ia</small></span>', 'assistant wordmark')

    # Menu -----------------------------------------------------------------
    text = _sub(text, r"^  // Herramientas menu: grouped columns\..*?^  \];\n", MENU_JS, 'the menu order')
    text = _sub(text, r'^        <a href="facebook-ads\.html" [^\n]*>Campañas</a>\n', '', 'the menu without Campañas')
    text = _sub(text, r'\$\{TOOL_GROUPS\.map\(.*?\)\.join\(\'\'\)\}(?=<div class="cp-tools-foot">)', '${menuHtml(visible)}', 'the menu')
    menu = "    const toolsMenu = designHeader.querySelector('.bk-tools-menu');\n"
    text = _once(text, menu, menu + '    wireMenu(toolsMenu);\n', 'the menu actions')
    for key in OCULTOS:
        text = _sub(text, r"(?<=\{ key:')" + key + r"',", key + "', hidden:true,", 'the hidden module ' + key)
    text = _once(text, "label:'Cumplimiento', ", "label:'Cumplimiento PLD', ", 'the name Cumplimiento PLD')
    text = _once(text, "label:'Mi sitio', ", "label:'Sitio web', ", 'the name Sitio web')
    text = _once(text, "title:'Mi sitio', ", "title:'Sitio web', ", 'the title Sitio web')
    # Quick search (Ctrl/Cmd+K): the old categories are not shown there either.
    text = _once(text, "grp: grupoLabel(m.group), icon: m.icon", "grp: MENU_CRM.includes(m.key) ? 'CRM' : '', icon: m.icon", 'the quick search without categories')
    text = _once(text, "      const grupoLabel = k => (GRUPOS.find(g => g.key === k) || {}).label || '';\n", '', 'the quick search without categories')

    # Mi sitio: on phones it opened the public page, so it could not be edited
    # there (and showed an error when the site was off). Same screen everywhere:
    # the settings, which have the "Ver mi sitio" button.
    text = _sub(text, r"^  function setupMiSitio\(profile\) \{.*?^  \}$",
                "  function setupMiSitio(profile) { window.__brokrProfile = profile; }", 'Mi sitio on phones')
    text = _sub(text, r"^  window\.bkOpenMiSitio = async function \(\) \{.*?^  \};$",
                "  window.bkOpenMiSitio = function () { location.href = 'mi-sitio.html'; };", 'Mi sitio on phones')

    # Account deletion, from production -------------------------------------
    button = '                      <button class="bk-pd-btn bk-pd-btn-danger" id="pd-del-confirm-btn"'
    warning = _production('app-shell.js', r'<p id="pd-del-sub-aviso".*?</p>', 'the subscription warning')
    text = _once(text, button, '                      ' + warning + '\n' + button, 'the subscription warning')
    opened = "    if (!isOpen) item.classList.add('is-open');\n"
    text = _once(text, opened, opened + "    if (!isOpen && key === 'del') revisarSuscripcionAntesDeEliminar();\n", 'the subscription check')
    review = _production('app-shell.js', r'^  // Antes de confirmar, avisa si hay una suscripción activa.*?^  \}\n', 'the subscription check')
    text = _sub(text, r'^(?=  // Habilita el botón solo cuando el correo escrito)', review + '\n', 'the subscription check')
    pattern = r'^  async function ejecutarEliminarCuenta\(.*?^  \}$'
    return _sub(text, pattern, _production('app-shell.js', pattern, 'the account deletion'), 'the account deletion')


TARJETAS = {  # Inicio: page → (title, sentence); None keeps the snapshot's.
    'whatsapp.html': None, 'opinion-valor.html': None, 'isr.html': None, 'contratos.html': None, 'crm': None,
    'cumplimiento.html': ('Cumplimiento PLD', None), 'mi-sitio.html': ('Sitio web', None),
    'image-cleaner.html': None, 'finanzas.html': None,
}
PRINCIPALES = 6  # cards shown before "Explorar todas las herramientas"
CRM_LIGAS = (('propiedades.html', 'Inmuebles'), ('contactos.html', 'Contactos'), ('clientes.html', 'Clientes'),
             ('buzon.html', 'Buzón'), ('buscador.html', 'Buscador de propiedades'), ('estadisticas.html', 'Estadísticas'))


def _index(text):
    grid = re.search(r'(<div class="design-tool-grid">)(.*?)(</div><p id="design-tools-empty")', text, re.S)
    if not grid:
        raise ValueError('Cecil design changed: cannot install the Inicio grid')
    cards = {re.search(r'data-tool="([^"]+)"', c).group(1): c for c in re.findall(r'<article .*?</article>', grid.group(2), re.S)}
    icon = re.search(r'<svg.*?</svg>', cards['contactos.html'], re.S).group(0)
    cards['crm'] = ('<article class="design-tool design-tool--crm" data-tool="crm" data-extra="false">\n'
        ' <div class="design-tool-top">' + icon + '<button class="design-favorite" type="button" aria-label="Guardar CRM en favoritas" aria-pressed="false">☆</button></div>\n'
        ' <div class="design-crm"><h3>CRM</h3><nav aria-label="CRM">'
        + ''.join('<a href="' + href + '">' + label + '</a>' for href, label in CRM_LIGAS) + '</nav></div></article>')
    out = []
    for i, (name, words) in enumerate(TARJETAS.items()):
        card = cards[name]
        card = re.sub(r'class="design-tool design-tool--(?:dark|sky)"', 'class="design-tool "', card, count=1)
        card = re.sub(r'data-extra="\w+"', 'data-extra="' + ('false' if i < PRINCIPALES else 'true') + '"', card, count=1)
        if words:
            old = re.search(r'<h3>(.*?)</h3>', card).group(1)
            card = card.replace('<h3>' + old + '</h3>', '<h3>' + words[0] + '</h3>').replace('Guardar ' + old + ' en', 'Guardar ' + words[0] + ' en')
        out.append(card)
    return text[:grid.start(2)] + ''.join(out) + text[grid.end(2):]


def _home_design(text):
    text = _once(text, "document.getElementById('design-fav-count').textContent = favorites.size;",
        "document.getElementById('design-fav-count').textContent = cards.filter(c => favorites.has(c.dataset.tool)).length;", 'the favourites count')
    loop = "    cards.forEach(card => { card.dataset.disabled = String(disabled.has("
    return _once(text, loop, """    document.querySelectorAll('.design-crm a').forEach(a => {
      const page = a.getAttribute('href');
      a.hidden = disabled.has(keys[page] || page.replace('.html','')) || (page === 'clientes.html' && disabled.has('contactos'));
    });
    if (!document.querySelector('.design-crm a:not([hidden])')) disabled.add('crm');
""" + loop, 'the CRM card')


CSS = """
/* Menú sin categorías (scripts/cecil_design.py) */
.bk-tools-menu__list{grid-template-columns:minmax(248px,1fr);gap:2px;padding:12px;max-height:calc(100dvh - var(--cp-header) - 16px);overflow:auto}
html body .bk-tools-menu__list .cp-crm__btn{display:flex;align-items:center;justify-content:flex-start;gap:10px;width:100%;height:36px;min-height:36px;padding:7px 8px!important;border:0!important;border-radius:8px;background:none;box-shadow:none;color:var(--cp-ink)!important;font:inherit;font-weight:inherit!important;font-size:14px;text-align:left;cursor:pointer}
.cp-crm__btn:hover{background:var(--cp-soft)}
.cp-crm__btn svg{width:16px;height:16px;flex:none;color:var(--cp-muted)}
.cp-crm__btn::after{content:'';width:6px;height:6px;margin:0 4px 0 auto;border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;transform:translateY(-2px) rotate(45deg)}
.cp-crm__btn[aria-expanded=true]::after{transform:translateY(2px) rotate(-135deg)}
.cp-crm:has(.bk-badge.is-on) .cp-crm__btn[aria-expanded=false]>span::after{content:'';display:inline-block;width:7px;height:7px;margin-left:8px;border-radius:50%;background:var(--ui-action);vertical-align:middle}
.cp-crm__list{display:grid;gap:2px;margin:2px 0 4px 16px;padding-left:8px;border-left:1px solid var(--cp-line)}
.cp-crm__list[hidden]{display:none}
html body .bk-tools-menu__list>.cp-menu-mas{display:none}
@media(max-width:720px){
  .bk-tools-menu[open] .bk-tools-menu__list{grid-template-columns:minmax(0,1fr);gap:4px;overflow:auto}
  .bk-tools-menu__list a,html body .bk-tools-menu__list .cp-crm__btn{height:48px;min-height:48px;padding:7px 12px!important;font-size:16px}
  .bk-tools-menu__list a svg,.cp-crm__btn svg{width:20px;height:20px}
  .bk-tools-menu__list:not(.is-todo)>[data-resto],.bk-tools-menu__list:not(.is-todo)>.cp-tools-foot{display:none}
  html body .bk-tools-menu__list>.cp-menu-mas{display:block;width:100%;height:48px;min-height:48px;margin-top:4px;border:1px solid var(--cp-line);border-radius:12px;background:var(--ui-paper);color:var(--cp-ink);font:500 15px/1 var(--ui-font);cursor:pointer}
  html body .bk-tools-menu__list.is-todo>.cp-menu-mas{display:none}
  .cp-tools-foot a{height:36px;font-size:14px}
}
/* Inicio: tarjeta CRM con sus seis módulos */
body[data-app=home] .design-tool--crm{cursor:default}
.design-crm h3{margin:0 0 6px!important;font-size:14px!important;font-weight:600;line-height:1.35;color:var(--ui-ink)}
.design-crm nav{display:flex;flex-wrap:wrap;gap:2px 14px}
.design-crm a{color:var(--cp-muted);font-size:13px;line-height:1.9;text-decoration:none}
.design-crm a[hidden]{display:none}
.design-crm a:hover{color:var(--cp-ink);text-decoration:underline}
@media(max-width:720px){.design-crm nav{flex-direction:column}.design-crm a{display:block;padding:6px 0;font-size:14px;line-height:1.4}}
"""


FIN = '<img class="cecil-fin" src="brand/cecil-monogram.png" alt="Cecilia" width="14" height="14">'


def _bandeja(text):
    return _once(text, "'<b>Recepción</b>' : (m.sender === 'agent' ? '<b>Tú</b>'",
                 f"'{FIN}' : (m.sender === 'agent' ? '<span>Asesor</span>'", 'inbox signatures')


def _whatsapp(text):
    text = _once(text, "const firma = out ? (m.sender === 'ia' ? 'IA' : 'Tú') : '';",
        """const autor = out && m.sender !== 'ia' && window.w2AutorMensaje?.(m, W2_CONV_ACTUAL?.numero_id);
    const firma = !out ? '' : m.sender === 'ia' ? '""" + FIN + """' : w2Esc(autor?.nombre || 'Equipo');""", 'message author')
    text = _once(text, '${grupo ? \'w2-row--grupo\' : \'\'}">',
                 '${grupo ? \'w2-row--grupo\' : \'\'}" style="--autor:${autor?.color || "#dceaff"}">', 'message color')
    text = _once(text, "${firma ? w2Esc(firma) + ' ·' : ''} ", '', 'inline signature')
    text = _once(text, '${fallo} ${borrar}</div></div>',
                 """${fallo} ${borrar}</div></div>${firma ? `<div class="cecil-author" data-author="${w2Esc(m.autor_id || '')}">${firma}</div>` : ''}""", 'signature below message')

    lines = _production('whatsapp.html', r"^        \$\{n\.token_valido===false\?.*?\n        \$\{n\.coexistencia===true\?[^\n]*\n", 'the Meta connection warnings')
    after = re.search(r"^        \$\{n\.numero_personal \? `[^\n]*\n", text, re.M)
    if not after:
        raise ValueError('Cecil design changed: cannot install the Meta connection warnings')
    return _once(text, after.group(0), after.group(0) + lines, 'the Meta connection warnings')


def _wa_me(name, text):
    if name.endswith('-ficha.js'):
        return _once(text, "'https://wa.me/52' + String(wa || '').replace(/\\D/g, '')",
            "'https://wa.me/' + String(wa || '').replace(/\\D/g, '').replace(/^(\\d{10})$/, '52$1')", 'the WhatsApp link')
    return _once(text, "'https://wa.me/52' + digits", "'https://wa.me/' + digits.replace(/^(\\d{10})$/, '52$1')", 'the WhatsApp link')


def _contactos_ficha(text):
    end = "  document.getElementById('f-pane-info').innerHTML = html;\n}\n"
    block = _production('contactos-ficha.js', r'^/\* Cambios que hizo la IA de WhatsApp.*?^async function ctRevertirCambioIA\(.*?^\}\n', "the AI's changes")
    return _once(text, end, "  html += '<div id=\"f-cambios-ia\"></div>';\n" + end[:-2] + '  ctCargarCambiosIA(c.id);\n}\n\n' + block, "the AI's changes")


def _image_cleaner(text):
    for action in ('useInFacebookAds', 'useInVideo'):
        text = _sub(text, r'^            <button class="usar-item"[^\n]*onclick="' + action + r'\(\)">.*?</button>\n', '', action)
    return text


def _contratos(text):
    end = '  </div><!-- /brokr-section -->\n'
    return _once(text, end, '  <p style="margin:var(--sp-4) 0 0;text-align:center"><a class="bk-btn bk-btn--ghost bk-btn--sm" '
        'href="firmas.html">Ver contratos enviados a firma</a></p>\n' + end, 'the link to Firma electrónica')


def _guia(text):
    pattern = r'^async function confirmEliminarCuenta\(.*?^\}$'
    text = _sub(text, pattern, _production('guia-agente.html', pattern, 'the account deletion'), 'the account deletion')
    for page in ('facebook-ads', 'ficha-manual'):
        text = _sub(text, r'^      <a href="' + page + r'\.html" class="guide-mod">.*?</a>\n', '', 'Help without ' + page)
    text = _once(text, 'Ve a <strong>Inmuebles</strong> en Herramientas.', 'Abre <strong>CRM</strong> en Herramientas (en el celular, en <strong>Más</strong>) y entra a <strong>Inmuebles</strong>.', 'Help: Inmuebles')
    return _once(text, 'Ve a <strong>Firma electrónica</strong>, sube el PDF (o mándalo directo desde un contrato ya generado) y agrega',
        'En <strong>Contratos</strong> llena tu contrato, toca <strong>Mandar a firma electrónica</strong> y agrega', 'Help: Firma electrónica')


def _mi_sitio(text):
    # RLS only shows a person their own team, so a link taken by someone else
    # looked "Disponible" and then failed to save with a technical error.
    text = _once(text, "      const ocupado = Array.isArray(rows) && rows.length > 0;",
        "      const publicos = await sbFetch('usuarios_publicos?select=id&slug=eq.' + encodeURIComponent(limpio) + '&limit=1');\n"
        "      const ocupado = [rows, publicos].some(r => Array.isArray(r) && r.length > 0);", 'the link check')
    return _once(text, "    alert('No se pudo guardar.\\n\\n' + (e.message || e));\n  } finally {\n    btn.disabled = false;\n  }\n}\n\n/* ── Testimonios",
        "    const repetido = /23505|duplicate key|409/.test(String(e.message || e));\n"
        "    alert(repetido ? 'Ese link ya lo tiene otro agente. Elige otro.' : 'No se pudo guardar.\\n\\n' + (e.message || e));\n"
        "  } finally {\n    btn.disabled = false;\n  }\n}\n\n/* ── Testimonios", 'the repeated link message')


# Company invitations only create new accounts (owner, 2026-12-28): the texts and
# the behaviour come from production; the snapshot keeps its own design.
def _swap(name, text, patterns, what):
    for pattern in patterns:
        text = _sub(text, pattern, _production(name, pattern, what), what)
    return text


def _unirse(text):
    return _swap('unirse.html', text, [r'^    <!-- Estado: inválida o vencida -->.*?^</script>$'], 'the invitation page')


def _login(text):
    text = _sub(text, r"const _urlInv=.*?localStorage\.getItem\('inv_pendiente'\)\|\|'';", "INV_TOKEN=_q.get('inv')||'';", 'the invitation sign-up')
    text = _sub(text, r"^\(async\(\)=>\{if\(!INV_TOKEN\)return;[^\n]*\n", '', 'the invitation sign-up')
    text = _swap('login.html', text, [r'<p><strong id="inv-empresa">.*?</p>'], 'the invitation notice')
    return _once(text, '<script src="paises.js"></script>', '<script src="invitacion-registro.js"></script>\n<script src="paises.js"></script>', 'the invitation sign-up')


def _equipo(text):
    return _swap('equipo.html', text, [r'^      <div id="eq-modal-form">.*?^      </div>\n(?=\n      <div id="eq-modal-ok")',
        r'^          Listo\. Comparte este link.*?^        </p>', r'^      card\.className = \'bk-card bk-card--pad\';\n      card\.innerHTML = `\n        <div class="eq-inv">.*?^      card\.querySelector\(\'\[data-cancelar\]\'\)',
        r'^  function abrirModal\(\) \{.*?^  \}$', r"^          method: 'POST', body: \{ email, rol_org: 'agente'[^\n]*$"], 'the invitations')


def _soporte(text):
    return _swap('soporte.html', text, [r'^          Si [^\n]*a una empresa, ¿qué pasa con [^\n]*$'] + [
        r'(?<=<div class="faq-a">)' + inicio + r'[^\n]*(?=</div>$)' for inicio in (
            '(?:Sí, sin borrar ni recrear|No con esa misma cuenta)', '(?:Depende de cómo te invitaron|Nada cambia)',
            'Desde el módulo <strong>Equipo</strong> decides todo')], 'Help: companies')


def _legal(text):
    return _swap('legal.html', text, [r'^<p class="h2">3\.7\. (?=Inc).*?(?=^<p class="h2">3\.9\. Terminación)',
        r'^<p>En la modalidad "[^"]*", la información registrada bajo una organización[^\n]*$',
        r'<p class="doc-date">Fecha de última actualización[^\n]*$'], 'the company clauses')


PAGES = {
    'bandeja.html': _bandeja,
    'unirse.html': _unirse, 'login.html': _login, 'equipo.html': _equipo, 'soporte.html': _soporte, 'legal.html': _legal,
    'app-shell.js': _app_shell, 'index.html': _index, 'home-design.js': _home_design, 'whatsapp.html': _whatsapp,
    'image-cleaner.html': _image_cleaner, 'contratos.html': _contratos, 'guia-agente.html': _guia, 'mi-sitio.html': _mi_sitio,
    'ui/cecil-production.css': lambda text: text + CSS,
}


def apply(name, text):
    if name in ('contactos.html', 'clientes.html', 'contactos-ficha.js', 'clientes-ficha.js'):
        text = _wa_me(name, text)
    if name == 'contactos-ficha.js':
        text = _contactos_ficha(text)
    return PAGES[name](text) if name in PAGES else text
