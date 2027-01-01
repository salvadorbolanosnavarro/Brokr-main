"""Build a real-service Cecil alternative, never the staging/demo compilation.

Run from a full Git checkout after normal production asset preparation. The
pinned design commit must contain the production base; fail rather than silently
shipping outdated application behavior when production advances.
"""
import argparse
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cecil_design  # noqa: E402  Cecil's menu and small page changes
import cecil_experiencia  # noqa: E402  Instant boot, sheets in place, search bar
import cecil_pantallas  # noqa: E402  Approved screens (Inicio, Chats, Agenda, Inmuebles, Clientes)

ROOT = Path(__file__).resolve().parents[1]
# Production polish on branch cecil/produccion-pulido (built on design
# df49373 = 3776420 + ACM hidden, base 2a1f4f5): tokens, shared heading,
# mobile tab bar, transparent monogram and the Inicio/Agenda/Estadísticas/
# Inmuebles fixes, fixed bottom sheets on phones (cecil/movil-hojas) and the
# centered floating action (cecil/movil-fab) and the hola@cecilapp.co contact
# (cecil/correo-cecilapp), and Opinión de valor in the menu (cecil/opinion-valor,
# f6bb95f on f1fbffa, also on the Inicio grid) and the Inmuebles filters: exact
# date and several property types (cecil/filtros-inmuebles, 9a1f2b2 on f6bb95f).
# The fin icon replaces the C (cecil/icono-aleta, 4372a9b on 9a1f2b2).
# Facebook Ads: Comentarios tab and per-campaign ads for Meta App Review
# (cecil/facebook-comentarios, ae7e555 on 4372a9b) and the profile's Facebook
# section visible again to connect the Page (4a7586e on ae7e555); Chrome no
# longer autofills the email into the Inicio tool search (ee6b4e6 on 4a7586e);
# Facebook connect shows the real error (2ec1d12 on ee6b4e6).
# Visible property photo and icon-only buttons, Help without black boxes,
# warm avatars and the Estadísticas funnel in Cecil oranges
# (cecil/diseno-botones-fotos, c261ba6 on 2ec1d12) and Help
# instructions that match Cecil's menu (72c9c0f on c261ba6).
# Opinión de valor shows only the maintenance message when the reading service
# fails (cecil/opinion-mantenimiento, 27bf3f8 on 72c9c0f).
# Previous: 72c9c0f, 2ec1d12, ee6b4e6, 4a7586e, ae7e555, 4372a9b, 9a1f2b2, f6bb95f, 97763b9, eee3be9, f1fbffa, 524b87d, 2a8a51f, 60aa01e, df49373.
DESIGN_REF = '27bf3f84e9517868858dea5c72c383de8bca0e59'
BASE_REF = '2a1f4f58f9cfa6df772c8956a1dc09f5ab72c56d'
EXTENSIONS = {'.html', '.js', '.css', '.svg', '.png', '.jpg', '.jpeg', '.webp', '.ico', '.woff', '.woff2', '.ttf', '.gif', '.mp4', '.webm'}
FOLDERS = {'brand', 'fonts', 'ui', 'styles', 'vendor', 'videos'}


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def cecil_legal(text, brand):
    """Legal text for the Cecil build.

    * Clause 14.1 of the Terms and the Terms' update date come from production
      (ROOT/legal.html), so legal wording is never stale in the pilot.
    * On cecilapp.co the whole document, the Subscription Contract included,
      names the platform Cecil (owner's decision, 2026-12-01).
    """
    prod=(ROOT/'legal.html').read_text(encoding='utf-8')
    clause=re.search(r'<p>14\.1\..*?</p>', prod, re.S)
    if not clause:raise ValueError('Production legal.html lost clause 14.1')
    text,n=re.subn(r'<p>14\.1\..*?</p>', lambda _m: brand.brand_asset('legal-fragment', clause.group(0)), text, count=1, flags=re.S)
    if n!=1:raise ValueError('Cecil legal.html lost clause 14.1')
    fecha=re.search(r'<p class="doc-date">[^<]*</p>', prod)
    text=re.sub(r'<p class="doc-date">[^<]*</p>', lambda _m: fecha.group(0), text, count=1)
    if '<div id="panel-contrato"' not in text:raise ValueError('Cecil legal.html lost the Subscription Contract panel')
    return text


def cecil_production_css(text):
    """Visual fixes over the design snapshot's ui/cecil-production.css.

    * Contactos/Clientes counter: in '\\00a0contactos' the "c" is read as part
      of the hex escape (U+0A0C), so it showed "12਌ontactos". A space ends the
      escape: '\\00a0 contactos'.
    * WhatsApp search: ui/fields.css turns .w2-search into a flex field with
      no left padding, but whatsapp.html keeps its icon absolutely positioned,
      so the icon sat on top of "Buscar conversación". Put it back in the flow.
    """
    for word in ('contactos', 'clientes'):
        old = "content:'\\00a0" + word + "'"
        if old not in text: raise ValueError('Cecil ui/cecil-production.css lost the ' + word + ' counter')
        text = text.replace(old, "content:'\\00a0 " + word + "'")
    return (text + '\nhtml body .w2-search[data-ui-search=true] svg{position:static;transform:none;flex:none}\n'
            # Assigning a chat adds a button: on phones the actions wrap instead of being cut off.
            '@media (max-width:720px){html body .w2-thread__acts{flex-wrap:wrap}}\n'
            'html body .w2-asig__op{justify-content:flex-start!important}\n'
            # Contract amounts: ui/fields.css removed the room for the "$" and it sat on the first digit.
            'html body[data-app] .money-wrap>input[data-ui-field]{padding-left:32px!important}\n')


RECORRIDO = ('<div class="ln-frame" id="mv-frame">'
    '<video controls playsinline preload="none" poster="/brand/cecil-recorrido.webp"'
    ' aria-label="Cecil en acción" style="width:100%;height:100%;display:block;object-fit:cover">'
    # The video comes straight from GitHub Pages: the cecilapp.co Worker does
    # not forward Range requests, and Safari/iOS will not play an MP4 without them.
    '<source src="https://broquer.app/cecil/brand/cecil-recorrido.mp4" type="video/mp4"/></video></div>')


def cecil_landing_video(text):
    """The landing's tour plays Cecil's own video (owner, 2026-12-21), served
    from the build (cecil_api/marca/recorrido.mp4), instead of the design
    snapshot's YouTube embed. Without the poster button the YouTube script
    finds nothing to wire and stops."""
    text, n = re.subn(r'<div class="ln-frame" id="mv-frame"[^>]*>.*?</button>\s*</div>',
                      lambda _m: RECORRIDO, text, count=1, flags=re.S)
    if n != 1: raise ValueError('Cecil landing.html lost the tour video frame')
    return text


# Modules the design snapshot does not have (owner, 2026-12-23). They are read
# from production (ROOT) on every build, so main is their only source: editing
# them there changes Broquer and Cecil at once.
MODULOS_PRODUCCION = ('whatsapp-estados.js', 'whatsapp-adjuntos.js', 'whatsapp-plantillas.js',
    'whatsapp-asignacion.js', 'whatsapp-seguimiento.js', 'whatsapp-ia-propia.js', 'colegas-pendientes.js',
    'lista-por-partes.js', 'propiedades-comision.js', 'invitacion-registro.js', 'aviso-datos-empresa.js',
    'buscador-global.js', 'buscador-global.css', 'buscador-datos.js', 'ficha-directa.js', 'fotos-ligeras.js', 'cecil-base.js')

# Modules the design snapshot carries untouched from the production base: the
# current production file replaces them. If a new snapshot edits one, the build stops.
MODULOS_ACTUALIZADOS = ('tareas-calendario.js', 'tarea-nueva.js', 'estadisticas-plus.js',
    'impuestos-reglas.js', 'impuestos-avanzada.js', 'paises.js')

# Tax calculators: the yearly tables and the calculation always come from production;
# the page around them keeps the snapshot's design.
SCRIPT_PAGINA = r"<script>\ndocument\.addEventListener\('DOMContentLoaded'.*?</script>"
BLOQUES_IMPUESTOS = {'isr.html': (r'// Tarifa anual 2025 — art\. 152.*?(?=// AÑOS TRANSCURRIDOS)',
        r'  const factorTabla=await getFactorTablaSAT\([^\n]*\n'),
    'impuestos.html': (SCRIPT_PAGINA,), 'impuestos-avanzada.html': (SCRIPT_PAGINA,)}


def _replace_once(text, old, new, what):
    if text.count(old) != 1: raise ValueError('Cecil design changed: cannot install ' + what)
    return text.replace(old, new, 1)


def _production_block(name, pattern, what):
    found = re.search(pattern, (ROOT/name).read_text(encoding='utf-8'), re.S)
    if not found: raise ValueError('Production ' + name + ' lost ' + what)
    return found.group(0)


def _swap_blocks(name, text, patterns, what):
    """Replace each block with production's version of the same block."""
    for pattern in patterns:
        block = _production_block(name, pattern, what)
        text, n = re.subn(pattern, lambda _m: block, text, flags=re.S)
        if n != 1: raise ValueError('Cecil design changed: cannot install ' + what + ' (' + pattern[:60] + ')')
    return text


def _js_function(name):
    return r'(?:async )?function ' + name + r'\([^\n]*\) \{(?:[^\n]*\}\n|\n.*?\n\}\n)'


# Statistics computed by the server (owner, 2026-12-28): what reads the totals.
# The rest of the page keeps the snapshot's design.
ESTADISTICAS = ('kpi', 'activos', 'chBoard', 'calcLeads', 'conteo', 'calcFuentes', 'conversionPorFuente', 'calcEmbudoEtapas', 'calcProps',
    'interesPorProp', 'actPorProp', 'tareasPorProp', 'visitasPorProp', 'panelLeads', 'panelInmuebles', 'panelMarketing',
    'datosInmueble', 'panelInmueble', 'descargarReporte', 'panelActividad')
SIN_HORA_FICHA = r"      sin_hora: !!fecha && [^\n]*\n"


# Real names of everyone linked to a property, the owner first (owner, 2026-12-28).
FICHA_CONTACTOS = r"let _pdIntLigados = new Set.*?(?=function pdIniciales\()"
FICHA_CONTACTOS_ANTES = r"let _pdContactosMin = null;.*?(?=function pdIniciales\()"


def _snapshot_block(text, pattern):
    found = re.search(pattern, text, re.S)
    if not found: raise ValueError('Cecil design changed: ' + pattern[:50])
    return found.group(0)


def with_estadisticas(text):
    name, what = 'estadisticas.html', 'the server-side statistics'
    text = _replace_once(text, 'let contactos = [], props = [], interes = [], actividades = [], tareas = [];\n',
        _production_block(name, r'/\* R: totales que calcula.*?detalleInm = \{\};\n', what), what)
    text = _swap_blocks(name, text, [r'async function cargarTodo\(\) \{.*?\n\}\n', r'async function cargarWhatsApp\(\) \{.*?\n\}\n'], what)
    text = _swap_blocks(name, text, [_js_function(f) for f in ESTADISTICAS], what)
    for pattern, before in ((r'/\* Cada grupo trae el periodo.*?(?=function diasEntre\()', 'function diasEntre('),
            (r'/\* Al llegar WhatsApp.*?\n(?=\n)', '\n/* Arma las cuatro ventanas'),
            (r'/\* Comisión ganada: operaciones.*?(?=function interesPorProp\()', 'function interesPorProp('),
            (r'/\* Movimientos de un inmueble, por día.*?(?=function rankingInmuebles\()', 'function rankingInmuebles('),
            (r'/\* Bitácora y visitas de un inmueble.*?(?=function datosInmueble\()', 'function datosInmueble('),
            (r'function detalleHtml\(id\) \{.*?\n\}\n', '/* ═══════════════ AUDIT-EXEMPT: el reporte')):
        text = _replace_once(text, before, _production_block(name, pattern, what) + before, what)
    for old, new, veces in (("serieDe(contactos.filter(c => c.es_potencial), 'created_at', bb)", "serieContactos('leads', bb)", 1),
            ("tareas.filter(t => !t.completada && t.fecha_entrega && new Date(t.fecha_entrega) < new Date()).length", 'R.tareas.vencidas', 1),
            ("fmtMoneyShort(P.comisionGanada, '')", 'comisionGanada()', 1),
            ("serieDe(actividades.filter(a => String(a.propiedad_id) === x.id), 'created_at', bb)", 'serieInm(x.id, bb)', 1),
            ('nf(D.actsProp.length)', 'nf(D.acts)', 2), ('nf(D.tareasProp.length)', 'nf(D.tareas)', 1),
            ("serieDe(D.actsProp, 'created_at', bb)", 'serieInm(D.id, bb)', 1), ('D.actsProp', 'D.bitacora', 2),
            ("  if (!body) return;\n  const badge = g('count-badge');\n  const w = W();\n", '  if (!body || !R) return;\n', 1),
            ('  body.innerHTML = html;\n}\n', _production_block(name, r"  body\.innerHTML = html;\n  const det = .*?\n\}\n", what), 1)):
        if text.count(old) != veces: raise ValueError('Cecil design changed: cannot install ' + what + ' (' + old[:60] + ')')
        text = text.replace(old, new)
    # The header carries no totals; the KPI figures are orange and never cut (owner, 2026-12-28).
    for pattern, new in ((r"  if \(badge\) \{\n.*?\n  \}\n", ''), (r' <span class="es-hero__count[^\n]*?</span></span>(?=</div>)', ''),
            (r'\.es-kpi__n\.is-good \{[^\n]*\n\.es-kpi__n\.is-warn [^\n]*\n\.es-kpi__n\.is-bad [^\n]*\n',
             _production_block(name, r'/\* Las cifras son lo importante.*?es-kpi--larga [^\n]*\n', what))):
        text, n = re.subn(pattern, lambda _m: new, text, flags=re.S)
        if n != 1: raise ValueError('Cecil design changed: cannot install the KPI figures (' + pattern[:50] + ')')
    if re.search(r'\b(contactos|actividades|tareas|interes)\.(filter|forEach|length)', text): raise ValueError('Cecil estadisticas.html still reads row by row')
    return text


def with_sin_hora(name, text):
    linea = "      fecha_entrega: fecha ? new Date(fecha + 'T' + hora + ':00').toISOString() : null,\n"
    return _replace_once(text, linea, linea + _production_block(name, SIN_HORA_FICHA, 'the tasks without time'), 'the tasks without time')


def with_buzon(text):
    what = 'the Buzón total'
    pide = "    try {\n      var d = await api('/buzon?' + qs.toString());\n"
    for old, new in ((pide, _production_block('buzon.js', r"    var api = traerLista;[^\n]*\n", what) + pide),
            ('  function pintarLista() {', _production_block('buzon.js', r'  // Al refrescar se vuelve a pedir.*?(?=  function pintarLista\(\))', what) + '  function pintarLista() {'),
            ("chips + '</span></span></button>';\n    }).join('');\n", "chips + '</span></span></button>';\n    }).join('');\n    pintarTotal();\n")):
        text = _replace_once(text, old, new, what)
    return text


def with_home_design(text):
    """Next task on Inicio: a task without time is due that day, not at noon."""
    what = 'the tasks without time on Inicio'
    for old, new in (('select=id,titulo,fecha_entrega,contacto_id,propiedad_id,completada&', 'select=id,titulo,fecha_entrega,sin_hora,contacto_id,propiedad_id,completada&'),
            ('      const now = Date.now();\n', '      const now = Date.now(), today = new Date().setHours(0, 0, 0, 0);\n      const late = t => new Date(t.fecha_entrega).getTime() < (t.sin_hora ? today : now);\n'),
            ('t.fecha_entrega && new Date(t.fecha_entrega).getTime() < now)', 't.fecha_entrega && late(t))'),
            ('!t.fecha_entrega || new Date(t.fecha_entrega).getTime() >= now)', '!t.fecha_entrega || !late(t))'),
            ('dateTime.format(new Date(next.fecha_entrega))', "(next.sin_hora ? new Intl.DateTimeFormat('es-MX', { weekday:'short', day:'numeric', month:'short' }) : dateTime).format(new Date(next.fecha_entrega))")):
        text = _replace_once(text, old, new, what)
    return text


COPIA_LOCAL = 'try { localStorage.setItem(LS_CACHE, JSON.stringify(_contactosMem)); } catch'
PAGINAS_EN_FILA = """        const out = [];
        for (let offset = 0; offset < max; offset += pageSize) {
          params.set('limit', String(pageSize)); params.set('offset', String(offset));
          const page = await sbRest(path + '?' + params.toString().replace(/%2C/g, ',').replace(/%28/g, '(').replace(/%29/g, ')'));
          if (!Array.isArray(page)) return page;
          out.push(...page);
          if (page.length < pageSize) break;
        }
        return out;
"""
PAGINAS_EN_PARALELO = """        const ruta = offset => {
          params.set('limit', String(pageSize)); params.set('offset', String(offset));
          return path + '?' + params.toString().replace(/%2C/g, ',').replace(/%28/g, '(').replace(/%29/g, ')');
        };
        // The first page also says how many there are; the rest come five at a time.
        const r0 = await sbApi('rest/v1/' + ruta(0), { headers: { Prefer: 'count=exact' } });
        const primera = r0.ok ? await r0.json() : await sbRest(ruta(0));
        if (!Array.isArray(primera) || primera.length < pageSize) return primera;
        const total = Math.min(max, Number((r0.headers.get('content-range') || '').split('/')[1]) || 0);
        const paginas = [primera]; let sig = 1;
        const traer = async hasta => {
          while (sig < hasta) {
            const k = sig++; paginas[k] = await sbRest(ruta(k * pageSize));
            if (!Array.isArray(paginas[k])) throw new Error('Respuesta inesperada');
          }
        };
        const n = Math.ceil(total / pageSize);
        await Promise.all([1, 2, 3, 4, 5].map(() => traer(n)));
        // Rows added meanwhile, or no total: keep going until a short page.
        while (paginas[paginas.length - 1].length === pageSize && paginas.length * pageSize < max) await traer(sig + 1);
        return [].concat(...paginas);
"""


def with_production_modules(name, text):
    """Hook production's modules into the design snapshot's pages."""
    if name == 'whatsapp.html':
        # Loads the other five whatsapp-*.js; must run before the inbox script.
        shell = '<script src="app-shell.js" defer></script>'
        text = _replace_once(text, shell, shell + '\n<script src="whatsapp-estados.js"></script>', 'the WhatsApp modules')
        text, n = re.subn(r"const fallo = m\.entrega_error\s*\? `[^`]*` : '';", 'const fallo = w2EstadoMsg(m);', text)
        if n != 1: raise ValueError('Cecil design changed: cannot install the WhatsApp delivery status')
    elif name == 'propiedades.html':
        plus = '<script src="propiedades-plus.js" defer></script>'
        text = _replace_once(text, plus, plus + '\n<script src="colegas-pendientes.js" defer></script>', 'the colleagues\' properties')
        # The list keeps the filters, shows as it arrives and has a local copy.
        luz = '<div class="lightbox-overlay" id="lightbox-overlay"'
        text = _replace_once(text, luz, '<script src="lista-por-partes.js"></script>\n' + luz, 'the properties loader')
        carga = r"  grid\.innerHTML = '[^\n]*Cargando inmuebles[^\n]*\n"
        espera = re.search(carga, text)
        block = _production_block(name, r'// Copia de la visita anterior.*?\nasync function loadProps\(\) \{.*?\n\}\n', 'the properties loader')
        if not espera or len(re.findall(carga, block)) != 1: raise ValueError('Cecil design changed: cannot install the properties loader')
        block = re.sub(carga, lambda _m: espera.group(0), block)
        for pattern, nuevo in ((r'async function loadProps\(\) \{.*?\n\}\n', block),
                (r'async function cargarPermisoEliminar\(\) \{.*?\n\}\n', None)):
            nuevo = nuevo or _production_block(name, pattern, 'the properties loader')
            text, n = re.subn(pattern, lambda _m: nuevo, text, flags=re.S)
            if n != 1: raise ValueError('Cecil design changed: cannot install the properties loader')
        for pattern in (r"  if \(!props\.length\) \{\n    const aviso[^\n]*\n[^\n]*\n[^\n]*\n", r'function openPropForm\(id\) \{\n[^\n]*\n'):
            block = _production_block(name, pattern, 'the properties loading notice')
            primera = block.split('\n')[0] + '\n'
            text = _replace_once(text, primera, block, 'the properties loading notice')
        # Opens on "Activa"; archived ones are shown whatever their status.
        for old, new in (('<input type="checkbox" value="activa" onchange', '<input type="checkbox" value="activa" checked onchange'),
                ('<span id="props-filter-est-label">Todos los estatus</span>', '<span id="props-filter-est-label">Activa</span>')):
            text = _replace_once(text, old, new, 'the Activa filter')
        text = _swap_blocks(name, text, [_js_function('toggleArchivadas')], 'the Activa filter')
    elif name in ('contactos.html', 'clientes.html'):
        text = _swap_blocks(name, text, [_js_function('cargarPropsMin')], 'every property to link')
        # Contacts load in parallel, show as they arrive and keep a local copy.
        for pattern in (r'async function cargarRemoto\(\) \{.*?\n\}\n', r'\(async function init\(\) \{.*?\n\}\)\(\);\n'):
            block = _production_block(name, pattern, 'the contacts loader')
            text, n = re.subn(pattern, lambda _m: block, text, flags=re.S)
            if n != 1: raise ValueError('Cecil design changed: cannot install the contacts loader')
        formulario = _production_block(name, r'function abrirModal\(id = null\) \{\n[^\n]*\n', 'the edit form')
        text = _replace_once(text, formulario.split('\n')[0] + '\n', formulario, 'the edit form')
        text = text.replace(COPIA_LOCAL + ' {}', 'bkContactos.guardar(_contactosMem);')
        text, n = re.subn(r'const LS_CACHE = [^\n]*\n', '', text)
        if n != 1 or 'LS_CACHE' in text: raise ValueError('Cecil design changed: cannot install the contacts local copy')
        # Long lists are drawn in parts (thousands of contacts froze the page).
        plus = '<script src="crm-plus.js" defer></script>'
        text = _replace_once(text, plus, plus + '\n<script src="lista-por-partes.js"></script>', 'the lists drawn in parts')
        if name == 'contactos.html':
            vacia = '  if (!filtrados.length) {\n'
            block = _production_block(name, r"    const aviso = bkContactos\.aviso\('contactos'\);\n[^\n]*\n", 'the loading notice')
            text = _replace_once(text, vacia, vacia + block, 'the loading notice')
            text = _replace_once(text, "  lista.innerHTML = filtrados.map(c => {\n    const sub", "  bkPintarPorPartes(lista, filtrados, c => {\n    const sub", 'the contact list drawn in parts')
            text = _replace_once(text, "    </div>`;\n  }).join('');\n}\n\nfunction seleccionarContacto", "    </div>`;\n  });\n}\n\nfunction seleccionarContacto", 'the contact list drawn in parts')
        else:
            pipeline = r'function renderPipeline\(\) \{.*?\n\}\n'
            block = _production_block(name, pipeline, 'the pipeline')
            text, n = re.subn(pipeline, lambda _m: block, text, count=1, flags=re.S)
            if n != 1: raise ValueError('Cecil design changed: cannot install the pipeline drawn in parts')
    elif name == 'tareas.html':
        # Every pending task, not only the 500 oldest ones.
        carga = r'// Todas las pendientes \(de 1000.*?\nasync function cargarTodo\(\) \{\n'
        text = _replace_once(text, 'async function cargarTodo() {\n', _production_block(name, carga, 'the tasks loader'), 'the tasks loader')
        text = _replace_once(text, "      sbFetch('tareas?select=*&order=completada.asc,fecha_entrega.asc.nullslast,created_at.desc&limit=500'),\n", '      traerTareas(),\n', 'the tasks loader')
        # Tasks without time show only their date.
        que = 'the tasks without time'
        text = _replace_once(text, 'function fechaHora(iso) {', _production_block(name, r'function cuandoVence\(t\)[^\n]*\n', que) + 'function fechaHora(iso) {', que)
        text = _replace_once(text, '${fechaCorta(t.fecha_entrega)} · ${horaCorta(t.fecha_entrega)}', '${cuandoVence(t)}', que)
        for pattern in (r"    fecha_entrega: fecha \? new Date\(fecha \+ 'T12:00:00'\)[^\n]*\n    sin_hora[^\n]*\n",
                r"    fecha_entrega: fecha \? new Date\(fecha \+ 'T' \+ hora[^\n]*\n    sin_hora[^\n]*\n"):
            block = _production_block(name, pattern, que)
            text = _replace_once(text, block.split('\n')[0] + '\n', block, que)
        text = _replace_once(text, "g('tke-hora').value = pad(", "g('tke-hora').value = t.sin_hora ? '' : pad(", que)
    elif name == 'estadisticas.html':
        text = with_estadisticas(text)
    elif name == 'buzon.js':
        text = with_buzon(text)
    elif name == 'home-design.js':
        text = with_home_design(text)
    elif name == 'propiedades-ficha.js':
        text = with_sin_hora(name, text)
        text = _replace_once(text, _snapshot_block(text, FICHA_CONTACTOS_ANTES), _production_block(name, FICHA_CONTACTOS, 'the linked contacts'), 'the linked contacts')
    elif name == 'clientes-ficha.js':
        text = _swap_blocks(name, text, [_js_function('cargarVinculos')], 'the linked properties')
    elif name == 'image-cleaner.html':
        # Whose photos carry the agency's logo, and every way out of the editor.
        marca = r'const WATERMARK_LOGO_SRC = .*?(?=\n</script>)'
        block = _production_block(name, marca, 'the watermark')
        text, n = re.subn(marca, lambda _m: block, text, count=1, flags=re.S)
        if n != 1: raise ValueError('Cecil design changed: cannot install the watermark')
    elif name == 'contactos-ficha.js':
        text = _replace_once(text, COPIA_LOCAL + ' (_) {}', 'bkContactos.guardar(_contactosMem);', 'the contacts local copy')
        text = with_sin_hora(name, text)
        text = _swap_blocks(name, text, [_js_function('cargarVinculos')], 'the linked properties')
    elif name == 'app-shell.js':
        # Every long list (tasks, properties, statistics…): pages in parallel.
        text = _replace_once(text, PAGINAS_EN_FILA, PAGINAS_EN_PARALELO, 'the parallel pages')
        borra = "        .forEach(k => localStorage.removeItem(k));\n"
        text = _replace_once(text, borra, borra + "      indexedDB.deleteDatabase('bk-listas');\n", 'the local copy removal on sign-out')
    elif name == 'crm-plus.js':
        # "Más filtros" opens at once and loads its data in the background.
        filtros = r"  var EXTRA = \{.*?(?=  function rerender\(\))"
        block = _production_block(name, filtros, 'the advanced filters')
        text, n = re.subn(filtros, lambda _m: block, text, count=1, flags=re.S)
        if n != 1: raise ValueError('Cecil design changed: cannot install the advanced filters')
    elif name == 'equipo.html':
        block = _production_block(name, r"    \{ clave: 'ver_whatsapp_equipo',.*?\},\n", 'the team WhatsApp permission')
        after = "    { clave: 'ver_estadisticas_equipo',"
        text = _replace_once(text, after, block + after, 'the team WhatsApp permission')
    elif name == 'capacitor-bridge.js':
        # Tapping a "propiedad"/"colegas_pendientes" notification in the iOS app.
        block = _production_block(name, r"            \} else if \(d\.tipo === 'propiedad'\) \{.*?(?=            \} else if \(d\.tipo === 'supervision'\))", 'the property notifications')
        after = "            } else if (d.tipo === 'supervision') {"
        text = _replace_once(text, after, block + after, 'the property notifications')
    return text


LLEGADA_MARK ='<script data-cecil-llegada>'


def llegada_script():
    code = (ROOT/'ui/cecil-llegada.js').read_text(encoding='utf-8')
    if '</script' in code.lower(): raise ValueError('ui/cecil-llegada.js cannot be inlined')
    return LLEGADA_MARK + code + '</script>'


def with_llegada(text, llegada):
    """First thing in <head>: the session hand-off must run before any page script."""
    text, n = re.subn(r'<head\b[^>]*>', lambda m: m.group(0) + llegada, text, count=1, flags=re.I)
    if n != 1: raise ValueError('Cecil page without <head>: session hand-off cannot be installed')
    return text


def build(output):
    output = Path(output).resolve()
    if output == ROOT or output.name != 'cecil' or output.exists():
        raise ValueError('Use a new output directory named cecil; never overwrite an existing release.')
    if subprocess.run(['git','merge-base','--is-ancestor', BASE_REF, DESIGN_REF],cwd=ROOT).returncode:
        raise ValueError('Design does not include the production base.')
    # Root app changes beyond this pilot must be explicitly integrated first.
    for ref in [BASE_REF, DESIGN_REF]: git('rev-parse', '--verify', ref+'^{commit}')
    allowed_changes={'app-shell.js','main.py','core/config.py','routers/cecil_ui.py','ui/cecil-rollout.js','scripts/build_cecil_canary.py','scripts/cecil_mobile_fields.css','tests/test_cecil_ui.py','tests/check_cecil_rollout.cjs','CECIL_PILOT.md','tests/check_cecil_pilot_state.cjs','.github/workflows/quality.yml','tests/golden/http_contract_effective.json'}
    allowed_changes.update({'scripts/build_pages_pilot.py','.github/workflows/pages-pilot.yml','ui/cecil-error-probe.js','tests/check_cecil_error_probe.cjs'})
    # CI-only: the staging sync runs this builder's tests on the source tree (#228).
    allowed_changes.add('.github/workflows/sync-main-a-staging.yml')
    # iOS build settings (Codemagic): never part of the Cecil artifact.
    allowed_changes.add('codemagic.yaml')
    # Backend-only CORS list (cecilapp.co): never part of the Cecil artifact.
    allowed_changes.update({'core/cors.py','tests/test_cors_modes.py','cloudflare/cecil-app-worker.js'})
    # Server-side document branding (Cecil asks for brand=cecil): backend only.
    allowed_changes.update({'core/marca_documentos.py','core/marca_assets/cecil-wordmark.png','routers/ficha_pdf_renderer.py','routers/finanzas.py','tests/test_marca_documentos.py'})
    # Backend-only atomic self-delete fix + its test and SQL check: never part of the Cecil artifact.
    allowed_changes.update({'routers/account_delete.py','tests/test_main_self_account_delete_core_refactor.py','sql-manual/20261128-usuarios-huerfanos.sql'})
    # Billing-safe self-delete: backend module, plus production legal.html
    # (clause 14.1 is sourced from production by cecil_legal) and the
    # production-only delete prompt in guia-agente.html.
    # Approved by the owner (2026-11-28): size ceilings bumped for these changes.
    allowed_changes.update({'core/suscripcion_baja.py','legal.html','guia-agente.html','scripts/architecture_debt.py'})
    allowed_changes.update({'tests/test_cecil_api.py','tests/test_cecil_api_isr.py','tests/check_cecil_isr.cjs',
        'sql-manual/20261203-cecil-api.sql','cloudflare/cecil-api-worker.js','CECIL_API.md','scripts/run_quality.sh'})
    # Backend-only brand by origin (cecilapp.co → Cecil in documents, emails and links).
    allowed_changes.update({'admin_consola.py','contrato_pdf.py','core/redirects.py','routers/acm.py','routers/correo.py',
        'routers/cumplimiento.py','routers/facebook_audiences.py','routers/facebook_create_ad.py','routers/facebook_publish_property.py',
        'routers/firmas.py','routers/isr_pdf.py','routers/organizaciones.py','routers/subscription_checkout.py',
        'routers/subscription_enterprise.py','routers/whatsapp_time.py','tests/test_marca_origen.py'})
    # WhatsApp coexistence flag (wa2_numeros.coexistencia): backend + SQL never
    # ship in the Cecil artifact; whatsapp.html only gains an optional status
    # line, so Cecil's snapshot copy simply doesn't show it (no behavior break).
    allowed_changes.update({'routers/whatsapp_coexistence.py','routers/whatsapp_connect_api.py',
        'routers/whatsapp_connection.py','routers/whatsapp_webhook_ingest.py',
        'migracion-whatsapp-coexistencia-flag.sql','whatsapp.html'})
    # WhatsApp delivery status (sent/delivered/read/failed) + Meta connection
    # expiry watch: backend, SQL and tests never ship in the Cecil artifact.
    # whatsapp-estados.js is only loaded by production whatsapp.html; Cecil's
    # snapshot copy keeps its own inbox rendering (no behavior break).
    allowed_changes.update({'main.py','whatsapp.py','routers/whatsapp_send_errors.py','routers/whatsapp_token_watch.py',
        'routers/whatsapp_cloud_api.py','routers/whatsapp_cloud_runtime.py','routers/whatsapp_support_runtime.py',
        'routers/whatsapp_message_state.py','routers/whatsapp_messages.py','routers/whatsapp_delivery_status.py',
        'routers/whatsapp_inbox_read.py','routers/whatsapp_inbox_send.py','routers/whatsapp_inbox_write.py',
        'routers/whatsapp_template_api.py','routers/whatsapp_template_send.py','whatsapp-estados.js',
        'migracion-whatsapp-mensajes-no-entregados.sql','tests/test_whatsapp_send_errors.py',
        'tests/test_whatsapp_token_watch.py'})
    # WhatsApp contact identity (owner, 2026-12-03): one phone rule, the name
    # never taken from message text, colleagues/"no IA" handed to a human and
    # an undoable log of AI changes. Backend, SQL and tests are shared by
    # Cecil through the API; the CRM pages only fix wa.me links (no double 52)
    # and add the AI-change list, so Cecil's snapshot copies keep working.
    allowed_changes.update({'core/telefonos.py','routers/whatsapp_identidad.py','routers/whatsapp_cambios_ia.py',
        'routers/whatsapp_brain.py','routers/whatsapp_conversation_state.py','routers/whatsapp_crm_bridge.py',
        'routers/whatsapp_crm_sync.py','routers/whatsapp_prospect_brain.py','routers/whatsapp_utils.py',
        'tests/test_whatsapp_utils_extraction.py','tests/test_telefonos_mx.py','tests/test_whatsapp_nombre_contacto.py',
        'migracion-whatsapp-identidad-contactos.sql','reparacion-contacto-lorena-flores.sql',
        'contactos.html','contactos-ficha.js','clientes.html','clientes-ficha.js','routers/easybroker_contact_import.py',
        'tests/test_main_eb_contact_create_post_core_refactor.py'})
    # Inbox attachments and buttons (photos, video, voice notes, files): backend
    # shared through the API; whatsapp-adjuntos.js is only loaded by
    # whatsapp-estados.js, which only production whatsapp.html loads.
    allowed_changes.update({'routers/whatsapp_inbox_adjuntos.py','tests/test_whatsapp_inbox_adjuntos.py',
        'whatsapp-adjuntos.js','whatsapp-estados.js','whatsapp.py'})
    # Templates and flows with photo/video/PDF and real buttons: backend shared
    # through the API; whatsapp-plantillas.js is only loaded by
    # whatsapp-estados.js (production whatsapp.html).
    allowed_changes.update({'routers/whatsapp_plantillas_media.py','routers/whatsapp_template_api.py',
        'routers/whatsapp_template_schema.py','routers/whatsapp_campaign_runner.py','routers/whatsapp_flow_engine.py',
        'routers/whatsapp_automation_policy.py','routers/whatsapp_automation_schema.py',
        'routers/whatsapp_inbox_adjuntos.py','whatsapp.py','whatsapp-estados.js','whatsapp-plantillas.js',
        'migracion-whatsapp-plantillas-con-archivo.sql','tests/test_whatsapp_plantillas_flujos_media.py'})
    # Assign each chat to a team member: backend shared through the API;
    # whatsapp-asignacion.js is only loaded by whatsapp-estados.js.
    allowed_changes.update({'routers/whatsapp_asignacion.py','routers/whatsapp_inbox_read.py',
        'routers/whatsapp_background.py','whatsapp.py','whatsapp-estados.js','whatsapp-asignacion.js',
        'migracion-whatsapp-asignar-chats.sql','tests/test_whatsapp_asignacion.py'})
    # Automatic follow-ups: backend shared through the API; whatsapp-seguimiento.js
    # is only loaded by whatsapp-estados.js (production whatsapp.html).
    allowed_changes.update({'routers/whatsapp_seguimiento.py','whatsapp.py','whatsapp-estados.js',
        'whatsapp-seguimiento.js','migracion-whatsapp-seguimiento-automatico.sql',
        'tests/test_whatsapp_seguimiento.py','tests/golden/http_contract_effective.json'})
    # Own Claude/ChatGPT key for WhatsApp AI: backend shared through the API;
    # whatsapp-ia-propia.js is only loaded by whatsapp-estados.js.
    allowed_changes.update({'routers/whatsapp_ia_propia.py','routers/whatsapp_brain.py',
        'routers/whatsapp_prospect_brain.py','routers/whatsapp_seguimiento.py','whatsapp.py',
        'whatsapp-estados.js','whatsapp-seguimiento.js','whatsapp-ia-propia.js','migracion-ia-propia.sql',
        'tests/test_whatsapp_ia_propia.py','tests/test_whatsapp_seguimiento.py',
        'tests/test_whatsapp_nombre_contacto.py','tests/golden/http_contract_effective.json'})
    # Recepción reads context (quoted messages, ads, prior history, echoes): backend only.
    allowed_changes.update({'routers/whatsapp_contexto.py','routers/whatsapp_webhook_ingest.py',
        'routers/whatsapp_brain.py','routers/whatsapp_prospect_brain.py','whatsapp.py',
        'migracion-whatsapp-historial-previo.sql','tests/test_whatsapp_contexto.py'})
    # Replies to group messages go straight to the advisor (backend only).
    allowed_changes.update({'routers/whatsapp_background.py','tests/test_whatsapp_nombre_contacto.py'})
    # Recepción consults inventory and agenda with tools before answering (backend only).
    allowed_changes.update({'routers/whatsapp_herramientas.py','routers/whatsapp_ia_propia.py',
        'routers/whatsapp_brain.py','routers/whatsapp_prospect_brain.py','routers/whatsapp_test_property.py',
        'whatsapp.py','tests/test_whatsapp_herramientas.py'})
    # Recepción searches EasyBroker live when the organization connected it (backend only).
    allowed_changes.update({'routers/whatsapp_herramientas_eb.py','routers/whatsapp_brain.py','whatsapp.py',
        'tests/test_whatsapp_herramientas.py'})
    # Automatic listing of properties colleagues share by WhatsApp (per-account flag, backend + panel).
    allowed_changes.update({'routers/whatsapp_alta_colegas.py','routers/whatsapp_alta_colegas_api.py',
        'routers/whatsapp_background.py','routers/whatsapp_prospect_brain.py','routers/whatsapp_brain.py',
        'whatsapp.py','colegas-pendientes.js','propiedades-plus.js','capacitor-bridge.js',
        'migracion-whatsapp-alta-colegas.sql','reparacion-alta-colegas-2026-12-04.sql','migracion-whatsapp-alta-colegas-ciudad.sql',
        'tests/test_whatsapp_alta_colegas.py','tests/test_file_validation.py','tests/test_whatsapp_herramientas.py'})
    # What Cecilia says to colleagues (no "alta"/publishing words, filter before sending): backend only.
    allowed_changes.update({'routers/whatsapp_colegas_lenguaje.py','tests/test_whatsapp_colegas_lenguaje.py'})
    # Opinión de valor en vivo: backend shared through the API; its page and
    # menu entry are already in the design snapshot (cecil/opinion-valor).
    allowed_changes.update({'core/opinion_valor.py','core/opinion_valor_tarjetas.py','routers/opinion_valor.py',
        'routers/avm_websearch.py','main.py','opinion-valor.html','opinion-valor.js','app-shell.js',
        'scripts/architecture_debt.py','tests/test_opinion_valor.py','tests/golden/http_contract_effective.json',
        'index.html','tests/test_opinion_valor_mantenimiento.py','core/config.py'})
    # Inmuebles filters (exact date, several property types): the same change is
    # in the design snapshot (cecil/filtros-inmuebles).
    # Contactos/Clientes drawn in parts and instant "Más filtros"; Cecil gets them through with_production_modules.
    allowed_changes.update({'lista-por-partes.js','contactos-ficha.js','tests/check_carga_contactos.cjs','tests/test_copia_local_por_cuenta.py','crm-plus.js','contactos.html','clientes.html','tests/test_lista_por_partes.py'})
    allowed_changes.update({'filtro-fecha.js','propiedades.html','propiedades-plus.js','propiedades-plus.css','contactos.html',
        'clientes.html','scripts/e2e/e2e_propiedades.py','scripts/build_cecil_canary.py'})
    # Cecil launch (owner, 2026-12-10): CECIL_UI_TODOS/CECIL_MUDANZA flags and the
    # session hand-off broquer.app → cecilapp.co. ui/cecil-llegada.js is inlined
    # at the top of every Cecil page by this builder.
    allowed_changes.update({'ui/cecil-llegada.js','tests/check_cecil_mudanza.cjs','CECIL_LANZAMIENTO.md'})
    # iOS app becomes Cecil (same bundle com.broquer.app): ios-app/sync-web.sh
    # packages this build; the rollout stays out of the way inside the native app.
    allowed_changes.update({'ui/cecil-rollout.js','codemagic.yaml','tests/check_cecil_rollout_nativa.cjs','tests/test_ios_cecil.py',
        'ios-app/.gitignore','ios-app/capacitor.config.json','ios-app/gen-master-assets.py','ios-app/cecil-icon.png','ios-app/sync-web.sh',
        'ios-app/ios/App/App/Info.plist','ios-app/ios/App/App/MainViewController.swift','ios-app/ios/App/App/es.lproj/InfoPlist.strings'})
    # iOS 27 requires the UIScene lifecycle (2.4 crashed at launch): native-only
    # files that never ship in the web artifact.
    allowed_changes.update({'ios-app/ios/App/App/SceneDelegate.swift','ios-app/ios/App/App.xcodeproj/project.pbxproj'})
    # Agents can see every team number's WhatsApp chats (permission
    # ver_whatsapp_equipo): backend plus the toggle on the Equipo page.
    allowed_changes.update({'core/permissions.py','routers/whatsapp_access.py','whatsapp.py','equipo.html',
        'tests/test_whatsapp_ver_equipo.py'})
    # AMPI Morelia agreement (owner, 2026-12-14): partner sign-up page with free
    # Cecil Max. Already Cecil-branded; copied as-is into the build below.
    allowed_changes.update({'ampi-morelia.html','convenios/ampi-logo.svg','convenios/ampi-logo-blanco.svg',
        'convenios/cecil-wordmark.png','routers/convenios.py','tests/test_convenios.py'})
    # Facebook Ads for Meta App Review (owner, 2026-12-15): read, reply to and
    # hide Page comments, list and pause/activate single ads. The page script
    # is in the design snapshot (cecil/facebook-comentarios); backend is shared.
    allowed_changes.update({'routers/facebook_page_comments.py','routers/facebook_ads_manage.py','facebook-comentarios.js',
        'facebook-ads.html','app-shell.js','main.py','tests/test_facebook_comentarios.py','tests/golden/http_contract_effective.json'})
    # Contracts dictated to Cecilia over WhatsApp (advisor mode) and her voice-note
    # replies (owner, 2026-12-16): backend only, never part of the Cecil artifact.
    allowed_changes.update({'whatsapp.py','routers/whatsapp_advisor_brain.py','routers/whatsapp_advisor_contrato.py',
        'routers/whatsapp_voz_respuesta.py','tests/test_whatsapp_advisor_contrato.py','scripts/build_cecil_canary.py',
        'routers/agente.py','app-shell.js','tests/test_agente_contrato.py'})
    # Hourly EasyBroker check for the Buzón (owner, 2026-12-26): backend only,
    # never part of the Cecil artifact.
    allowed_changes.update({'routers/buzon_easybroker.py','tests/test_buzon_easybroker.py','main.py','core/config.py'})
    # Background tasks start only once (owner, 2026-12-27): backend only.
    allowed_changes.update({'core/arranque.py','tests/test_arranque_unico.py','main.py'})
    # Cecil-only changes over the snapshot (menu, Inicio, Mi sitio): used by this builder.
    allowed_changes.add('scripts/cecil_design.py')
    # Migración de cuentas de EasyBroker (owner, 2026-12-26): extractor por el
    # conector oficial, importador, deduplicación y su SQL. Es backend, scripts
    # y pruebas: nada de esto viaja en el artefacto de Cecil.
    allowed_changes.update({'core/eb_arranque.py','core/eb_extractor.py','core/eb_mcp_cliente.py',
        'core/fotos_ligeras.py','tests/test_file_validation.py','tests/test_ios_cecil.py','routers/fotos_ligeras.py','routers/bulk_delete.py','core/storage.py','fotos-ligeras.js','cecil-base.js','tests/check_cecil_base.cjs','cecil_api/marca/asistente.webp','tests/test_fotos_ligeras.py','tests/golden/http_contract_effective.json','ios-app/capacitor.config.json','codemagic.yaml',
        'core/fotos_nube.py','migracion-fotos-copia.sql','tests/test_fotos_nube.py','routers/easybroker_photo_status.py','core/eb_nube.py','routers/eb_extraccion.py','routers/reminders.py','migracion-easybroker-extraccion.sql','tests/test_eb_nube.py','tests/test_main_reminder_tasks_read_core_refactor.py',
        'core/eb_contactos.py','core/eb_migracion_job.py','core/eb_migracion_mapeo.py',
        'core/eb_migracion_reporte.py','core/easybroker_mapping.py','core/contactos_dedupe.py',
        'core/database.py','routers/easybroker_migration.py','routers/easybroker_import_stats.py',
        'scripts/extraer_easybroker.py','scripts/dedupe_contactos_cuenta.py',
        'migracion-easybroker-completa.sql','.gitignore',
        'tests/test_eb_arranque.py','tests/test_eb_extractor.py','tests/test_eb_subir_arranque.py',
        'tests/test_eb_contactos_mapeo.py','tests/test_eb_contact_import_guardar.py',
        'tests/test_eb_migracion_job.py','tests/test_eb_migracion_mapeo.py','tareas.html','tests/test_tareas_todas.py','image-cleaner.html','tests/test_image_cleaner_marca.py','core/contact_import.py',
        'migracion-miembros-correo-easybroker.sql','tests/test_correo_easybroker.py','tests/test_main_agent_map_reads_core_refactor.py',
        'tests/test_easybroker_lotes_llaves.py','tests/test_easybroker_mapping_core.py',
        'tests/test_contactos_dedupe_y_reporte.py','tests/test_migracion_easybroker_completa_sql.py',
        'tests/test_core_database_paginacion.py','tests/test_core_database_public_read.py',
        'tests/test_main_property_bulk_upsert_core_refactor.py',
        'tests/test_main_easybroker_contact_import_extraction.py',
        'tests/test_main_easybroker_migration_router_extraction.py',
        'tests/test_main_easybroker_migration_state_extraction.py',
        'tests/test_main_contacts_eb_existing_read_core_refactor.py',
        'tests/test_main_eb_contact_existing_patch_core_refactor.py'})
    # EasyBroker commission, sharing, address and original date (owner, 2026-12-27).
    # The pages reach Cecil through scripts/cecil_comisiones.patch; the rest is backend, SQL and tests.
    allowed_changes.update({'core/catalogo_inmuebles.py','core/easybroker_mapping.py','core/eb_comercial.py','core/eb_migracion_job.py',
        'core/eb_relleno.py','estadisticas.html','migracion-easybroker-comisiones.sql','propiedades-cierre.js',
        'propiedades-comision.js','propiedades-ficha.js','propiedades-plus.css','propiedades-plus.js',
        'propiedades.html','routers/cierres.py','routers/easybroker_migration.py','routers/sitios.py',
        'scripts/e2e/e2e_comisiones.py','scripts/e2e/harness.py','scripts/relleno_easybroker.py','tests/test_easybroker_comisiones.py',
        'tests/test_main_easybroker_existing_properties_read_core_refactor.py','scripts/cecil_comisiones.patch'})
    # Agenda without time, server-side statistics, Buzón total, Activa and the colleagues' tab,
    # and WhatsApp chats out of the pipeline until qualified (owner, 2026-12-28).
    allowed_changes.update({'migracion-agenda-estadisticas.sql','sidebar-unification.css','core/eb_contactos.py','clientes-ficha.js','clientes.html','core/eb_migracion_reporte.py',
        'reparacion-easybroker-nombres-propietarios.sql','tests/test_eb_contactos_mapeo.py','tareas-calendario.js','tarea-nueva.js','estadisticas-plus.js',
        'buzon.js','core/buzon.py','routers/buzon.py','core/whatsapp_calificacion.py','routers/whatsapp_agenda_api.py',
        'routers/whatsapp_appointments.py','routers/whatsapp_contact_settings.py','routers/whatsapp_contact_write.py',
        'routers/whatsapp_conversation_settings.py','routers/whatsapp_conversation_write.py','tests/test_buzon.py',
        'tests/test_agenda_estadisticas_calificacion.py','scripts/e2e/e2e_buzon.py','scripts/e2e/e2e_cierres.py',
        'scripts/e2e/e2e_tareas_calendario.py'})
    # Company invitations only for new accounts and one member's one-time choice
    # about their old data (owner, 2026-12-28). Pages reach Cecil through cecil_design.py.
    allowed_changes.update({'aviso-datos-empresa.js','invitacion-registro.js','unirse.html','login.html','soporte.html','legal.html',
        'core/alcance_datos.py','core/auth.py','routers/organizaciones.py','routers/bolsa.py','routers/admin_delete.py',
        'routers/whatsapp_alta_colegas.py','routers/whatsapp_identidad.py','routers/whatsapp_prospect_brain.py',
        'routers/whatsapp_seguimiento.py','routers/whatsapp_webhook_ingest.py','scripts/architecture_debt.py',
        'sql-manual/20261228-invitaciones-solo-cuentas-nuevas.sql','sql-manual/20261228-invitaciones-solo-cuentas-nuevas-REVERSA.sql',
        'tests/sql/empresas_base.sql','tests/test_alcance_datos.py','tests/test_invitaciones_y_eleccion_sql.py',
        'tests/test_organizaciones_invitaciones.py','scripts/e2e/e2e_invitaciones.py'})
    # Instant boot, sheets in place and the search bar (owner, 2026-12-28).
    allowed_changes.update({'buscador-global.js','buscador-global.css','buscador-datos.js','ficha-directa.js','lista-por-partes.js',
        'scripts/cecil_experiencia.py','sql-manual/20261228-busqueda-total.sql','sql-manual/20261228-busqueda-total-REVERSA.sql','tests/test_busqueda_total.py','tests/test_experiencia_cecil.py','tests/check_experiencia.cjs'})
    # Yearly tax values and rules (owner, 2026-12-29). They reach Cecil through
    # MODULOS_ACTUALIZADOS and BLOQUES_IMPUESTOS.
    allowed_changes.update({'PAISES.md','core/paises.py','isr.html','impuestos.html','impuestos-avanzada.html',
        'impuestos-reglas.js','impuestos-avanzada.js','paises.js','tests/test_paises.py','tests/test_impuestos_avanzada.py',
        'tests/test_cecil_api_isr.py','tests/check_cecil_isr.cjs'})
    # Approved screens (owner, 2027-01-01): used by this builder.
    allowed_changes.update({'scripts/cecil_pantallas.py','scripts/cecil_pantallas.js','scripts/cecil_pantallas.css',
        'tests/test_cecil_pantallas.py','tests/check_cecil_pantallas.cjs'})
    changed=set(git('diff','--name-only',BASE_REF,'HEAD').decode().splitlines())
    # Backend-only API, MCP and Zapier app of Cecil (cecil_api/, zapier/cecil/,
    # their tests, SQL and the api.cecilapp.co Worker): never part of the artifact.
    # The iOS app's generated icon and splash PNGs (ios-app/gen-master-assets.py) never ship in it either.
    changed={c for c in changed if not c.startswith(('landing-cecil/','cecil_api/','zapier/cecil/','ios-app/ios/App/App/Assets.xcassets/'))}
    if changed - allowed_changes:
        raise ValueError('Production advanced: integrate it into the design snapshot and update the pinned base before building.')
    llegada = llegada_script()
    archive = tarfile.open(fileobj=io.BytesIO(git('archive',DESIGN_REF)))
    with tempfile.TemporaryDirectory() as temp:
        source = Path(temp)
        for entry in archive:
            path=Path(entry.name)
            if not entry.isfile(): continue
            keep = (len(path.parts)==1 or path.parts[0] in FOLDERS) and (path.suffix.lower() in EXTENSIONS or str(path)=='manifest.json')
            if keep or str(path)=='scripts/staging_brand.py':
                target=source/path; target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(archive.extractfile(entry).read())
        # Commission form, sheet and statistics (owner, 2026-12-27). Strict: if a new
        # design snapshot no longer matches, the build stops instead of shipping without them.
        subprocess.run(['git','apply',str(ROOT/'scripts'/'cecil_comisiones.patch')],cwd=source,check=True,
            env={**os.environ,'GIT_CEILING_DIRECTORIES':str(source.parent)})
        # The fin icon is defined once (ios-app/gen-master-assets.py → cecil_api/marca):
        # tab/logo monogram and touch/manifest icon replace the design snapshot's.
        # Assistant lockup (owner, 2026-12-21): one word "Cecilia"; all orange, "ia" a bit smaller (owner, 2026-12-29).
        for name, src in (('cecil-icon.png','touch-icon.png'),('cecil-monogram.png','monograma.png'),('cecil-monogram.svg','monograma.svg'),
                          ('cecil-assistant.webp','asistente.webp'),
                          ('cecil-recorrido.mp4','recorrido.mp4'),('cecil-recorrido.webp','recorrido-portada.webp')):
            (source/'brand'/name).parent.mkdir(parents=True,exist_ok=True)
            (source/'brand'/name).write_bytes((ROOT/'cecil_api'/'marca'/src).read_bytes())
        for name in MODULOS_PRODUCCION:
            if (source/name).exists(): raise ValueError('Cecil design now ships '+name+': remove it from MODULOS_PRODUCCION')
            (source/name).write_bytes((ROOT/name).read_bytes())
        for name in MODULOS_ACTUALIZADOS:
            if (source/name).read_bytes() != git('show', BASE_REF+':'+name): raise ValueError('Cecil design now edits '+name+': remove it from MODULOS_ACTUALIZADOS')
            (source/name).write_bytes((ROOT/name).read_bytes())
        for name, patterns in BLOQUES_IMPUESTOS.items():
            text=(source/name).read_text(encoding='utf-8')
            base=git('show',BASE_REF+':'+name).decode('utf-8')
            if any(re.findall(p,text,re.S) != re.findall(p,base,re.S) for p in patterns):
                raise ValueError('Cecil design now edits the calculation in '+name+': integrate it first')
            (source/name).write_text(_swap_blocks(name,text,patterns,'the tax calculator'),encoding='utf-8')
        spec=importlib.util.spec_from_file_location('cecil_brand',source/'scripts/staging_brand.py')
        brand=importlib.util.module_from_spec(spec);spec.loader.exec_module(brand)
        try:
            output.mkdir(parents=True)
            pages=[]
            for path in source.rglob('*'):
                if not path.is_file() or path.parts[-2]=='scripts':continue
                relative=path.relative_to(source)
                # No demo runtime, test fixtures, API rewriting or staging guard.
                if path.name in {'demo-runtime.js','staging-auth-guard.js'}:continue
                target=output/relative;target.parent.mkdir(parents=True,exist_ok=True)
                if path.suffix in {'.html','.js','.css','.json','.svg'}:
                    text=cecil_design.apply(relative.as_posix(), path.read_text())
                    if path.suffix in {'.html','.js','.json','.svg'} and relative.parts[0]!='brand':text=brand.brand_asset(str(relative),text)
                    if relative==Path('app-shell.js'):
                        # Exact mobile fix approved in PR220: size before focus,
                        # retain native pinch, remove the legacy scale reset.
                        text, removed = re.subn(
                            r'/\* ── Guarda de escala en iOS .*?(?=/\* ── El teclado de iPhone)',
                            '/* Mobile fields prevent focus auto-zoom; native pinch zoom remains enabled. */\n\n',
                            text, count=1, flags=re.S)
                        if removed != 1:
                            raise ValueError('Missing legacy pinch-zoom guard: review the approved transformation')
                        marker='    if (!profile) return; // redirected to login/landing'
                        if marker not in text:raise ValueError('Missing shell authentication hook')
                        # Cecilia por voz: si pregunta algo, vuelve a escuchar
                        # (manos libres, p. ej. manejando) y el PDF que abre el servidor
                        # dice qué es (un contrato ya no se anuncia como "ficha").
                        for old_js,new_js in (("      window.speechSynthesis.speak(u);",
                                "      u.onend = () => { if (/\\?\\s*$/.test(text)) setTimeout(startScwVoice, 300); };\n      window.speechSynthesis.speak(u);"),
                                ("        'Tu ficha está lista: <a href=\"' + url",
                                "        (ac.etiqueta || 'Tu ficha está lista') + ': <a href=\"' + url")):
                            if text.count(old_js)!=1:raise ValueError('Cecil app-shell.js changed: review the assistant voice/PDF patch')
                            text=text.replace(old_js,new_js,1)
                        text=text.replace(marker,marker+"\n    const rollout=document.createElement('script');rollout.src='/ui/cecil-rollout.js';rollout.onload=()=>window.bkCecilRollout?.({api:API_BASE,getToken,userId:profile.user.id});document.head.appendChild(rollout);\n    const avisoDatos=document.createElement('script');avisoDatos.src='aviso-datos-empresa.js';avisoDatos.onload=()=>bkAvisoDatosEmpresa({api:API_BASE,getToken,userId:profile.user.id});document.head.appendChild(avisoDatos);",1)
                    text=with_production_modules(str(relative), text)
                    text=cecil_experiencia.apply(str(relative), text)
                    text=cecil_pantallas.apply(str(relative), text)
                    if relative==Path('legal.html'):
                        text=cecil_legal(text, brand)
                    if relative==Path('landing.html'):
                        text=cecil_landing_video(text)
                    if relative==Path('whatsapp.html'):
                        # Connecting a number must use production's Meta
                        # configuration (the one whose access never expires),
                        # never the design snapshot's 60-day one.
                        prod_cfg=re.search(r"const WA_CONFIG_ID = '(\d+)';", (ROOT/'whatsapp.html').read_text(encoding='utf-8'))
                        if not prod_cfg:raise ValueError('Production whatsapp.html lost WA_CONFIG_ID')
                        text,n=re.subn(r"const WA_CONFIG_ID = '\d+';", "const WA_CONFIG_ID = '"+prod_cfg.group(1)+"';", text, count=1)
                        if n!=1:raise ValueError('Cecil whatsapp.html lost WA_CONFIG_ID')
                    if relative==Path('whatsapp.html'):
                        # On phones "Escribe un mensaje" did not fit in the composer and was cut.
                        text=_replace_once(text,'placeholder="Escribe un mensaje"','placeholder="Mensaje"','the short composer hint')
                    if relative==Path('propiedades.html'):
                        # Approved modal footer is outside the form in this design.
                        text=text.replace("const btn = form.querySelector('.pf-save-btn');", "const btn = e.submitter || form.querySelector('.pf-save-btn') || document.querySelector('.pf-save-btn[form=\"prop-form\"]');")
                    if relative==Path('ui/cecil-production.css'):
                        text=cecil_production_css(text)
                    # Keep assets and relative navigation within the alternate build.
                    text=re.sub(r'(["\'])/(brand|ui|styles|fonts)/',r'\1/cecil/\2/',text)
                    text=text.replace("rollout.src='/cecil/ui/cecil-rollout.js'", "rollout.src='/ui/cecil-rollout.js'")
                    if path.suffix=='.html':
                        def mobile_meta(match):
                            def content(value):
                                parts = [part.strip() for part in value.group(2).split(',')
                                         if part.strip().split('=')[0].strip().lower()
                                         not in {'maximum-scale', 'minimum-scale', 'user-scalable'}]
                                return value.group(1) + ','.join(parts) + value.group(3)
                            return re.sub(r'(content=["\'])(.*?)(["\'])', content, match.group(0), flags=re.I)
                        text = re.sub(r'<meta\b[^>]*name=["\']viewport["\'][^>]*>', mobile_meta, text, flags=re.I)
                        text = text.replace('</head>', '<link rel="stylesheet" href="/cecil/mobile-fields.css"/>\n</head>', 1)
                        text = with_llegada(text, llegada)
                        pages.append(str(relative))
                    # The assistant's official name is "Cecilia" (owner, 2026-12-17):
                    # the design snapshot and its brand step still say "Cecil IA".
                    text=re.sub(r'(?<![\w-])(?:Cecil IA|CecilIA|CeciliA|CECILia)(?![\w-])','Cecilia',text)
                    text=re.sub(r'(?<![\w-])CECIL IA(?![\w-])','CECILIA',text)
                    if relative==Path('app-shell.js'):
                        # The chat header shows the assistant lockup.
                        text,n=re.subn(r'<div class="bk-shk-name">Cecilia</div>',
                            '<div class="bk-shk-name"><img class="cecil-assistant-logo" src="/cecil/brand/cecil-assistant.webp" alt="Cecilia"></div>',text)
                        if n!=1:raise ValueError('Cecil app-shell.js lost the chat header name')
                    target.write_text(text)
                else:target.write_bytes(path.read_bytes())
            brand.write_brand_artwork(source,output)
            cecil_pantallas.assets(output)
            (output/'mobile-fields.css').write_bytes((ROOT/'scripts/cecil_mobile_fields.css').read_bytes())
            # Partner sign-up pages (convenios): production files, already Cecil-branded.
            convenio=(ROOT/'ampi-morelia.html').read_text(encoding='utf-8')
            convenio=convenio.replace('</head>', '<link rel="stylesheet" href="/cecil/mobile-fields.css"/>\n</head>', 1)
            (output/'ampi-morelia.html').write_text(with_llegada(convenio, llegada));pages.append('ampi-morelia.html')
            (output/'convenios').mkdir(exist_ok=True)
            for asset in (ROOT/'convenios').iterdir():
                if asset.is_file():(output/'convenios'/asset.name).write_bytes(asset.read_bytes())
            # Landing (owner, 2026-12-30): written by hand in landing-cecil/ and copied as is.
            # It replaces the design snapshot's page; its media goes to /cecil/landing/.
            portada=(ROOT/'landing-cecil/landing.html').read_text(encoding='utf-8')
            portada=portada.replace('</head>', '<link rel="stylesheet" href="/cecil/mobile-fields.css"/>\n</head>', 1)
            (output/'landing.html').write_text(with_llegada(portada, llegada), encoding='utf-8')
            (output/'landing').mkdir()
            for asset in (ROOT/'landing-cecil/media').iterdir():
                if asset.is_file():(output/'landing'/asset.name).write_bytes(asset.read_bytes())
            (output/'release.json').write_text(json.dumps({'production_base':git('rev-parse',BASE_REF).decode().strip(),'design':git('rev-parse',DESIGN_REF).decode().strip(),'mode':'real-services','pages':pages},indent=2))
        except Exception:
            import shutil
            shutil.rmtree(output)
            raise
    print(f'Cecil pilot: {len(pages)} pages, production services retained, demo runtime excluded: {output}')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',default=str(ROOT/'dist/cecil'));build(parser.parse_args().output)
