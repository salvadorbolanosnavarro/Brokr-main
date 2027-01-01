"""Cecil's approved screens (owner, 2027-01-01), over the pinned design snapshot.

build_cecil_canary.py calls `apply` on every file after cecil_design and
cecil_experiencia, and `assets` once. Every replacement must match exactly once:
if the design changes, the build stops instead of publishing half a screen.

* Phones: Inicio, Chats, Agenda, Inmuebles and Clientes in the bottom bar.
  Cecilia, the search and the rest of the modules are in the header.
* Inicio opens with what to decide today and the next appointment.
* Agenda opens with the day as a timeline; the list and calendar stay.
* Chats: one line of header, the property of the client, and the appointment
  that was just agreed in the conversation, ready to review and save.
* Inmuebles and Clientes are compact lists; the sheet keeps every action.
Looks live in cecil_pantallas.css and behaviour in cecil_pantallas.js.
"""
import re
from pathlib import Path

AQUI = Path(__file__).resolve().parent
ESTILO = '<link rel="stylesheet" href="/cecil/cecil-pantallas.css"/>\n'
GUION = '<script defer src="/cecil/cecil-pantallas.js"></script>\n'


def _once(text, old, new, what):
    if text.count(old) != 1:
        raise ValueError('Cecil design changed: cannot install ' + what)
    return text.replace(old, new, 1)


def _sub(text, pattern, new, what):
    text, n = re.subn(pattern, lambda _m: new, text, flags=re.S)
    if n != 1:
        raise ValueError('Cecil design changed: cannot install ' + what)
    return text


BARRA = """tabbar.innerHTML = [['home','index.html','Inicio','gridMore','home'],['whatsapp','whatsapp.html#chats','Chats','chat','whatsapp'],['tareas','tareas.html','Agenda','calendarDays','tareas'],['props','propiedades.html','Inmuebles','home','props'],['contactos','contactos.html','Clientes','user','contactos']]
      .filter(t => !modulosOff.has(t[4]))
      .map(([k, href, nombre, icono]) => `<a href="${href}" ${activeKey === k || (k === 'contactos' && activeKey === 'clientes') ? 'aria-current="page"' : ''}>${CX_ICONOS[icono] || svg(icono,22)}<span>${nombre}</span>${k === 'whatsapp' ? '<i class="bk-badge" id="cp-tab-chats-badge"></i>' : ''}</a>`).join('');
    tabbar.style.setProperty('--cx-tabs', tabbar.children.length);
    const cxArriba = document.createElement('div');
    cxArriba.className = 'cx-arriba';
    cxArriba.innerHTML = `<button type="button" data-ui-kind="cx" class="cp-tab-ai" aria-haspopup="dialog" aria-label="Abrir Cecilia"><span class="cecil-word">Cecil<small>ia</small></span></button>`
      + `<button type="button" data-ui-kind="cx" class="cx-lupa" aria-label="Buscar en todo">${CX_ICONOS.lupa}</button>`
      + `<button type="button" data-ui-kind="cx" class="cp-tab-more" aria-haspopup="menu" aria-label="Todas las herramientas">${CX_ICONOS.menu}</button>`;
    designHeader.querySelector('.bk-design-account').before(cxArriba);
    cxArriba.querySelector('.cx-lupa').addEventListener('click', () => document.querySelector('.bkb-pill')?.click());
"""

ICONOS = """    const cxIcono = d => `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
    const CX_ICONOS = {
      gridMore: cxIcono('M4 4h6.5v6.5H4zM13.5 4H20v6.5h-6.5zM4 13.5h6.5V20H4zM13.5 13.5H20V20h-6.5z'),
      chat: cxIcono('M20.5 11.6a8 8 0 0 1-8.3 7.8c-1.2 0-2.4-.2-3.4-.7L4 20l1.4-4a7.6 7.6 0 0 1-1.5-4.4 8 8 0 0 1 8.3-7.8 8 8 0 0 1 8.3 7.8Z'),
      calendarDays: cxIcono('M4.5 5.5h15v14h-15zM4.5 10h15M8.5 3.5v4M15.5 3.5v4'),
      home: cxIcono('M3.5 11 12 4l8.5 7M5.5 9.5V20h13V9.5M10 20v-5.5h4V20'),
      user: cxIcono('M12 11.5a3.7 3.7 0 1 0 0-7.4 3.7 3.7 0 0 0 0 7.4ZM4.8 20c.4-3.6 3.2-5.4 7.2-5.4s6.8 1.8 7.2 5.4'),
      lupa: cxIcono('M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM20 20l-4-4'),
      menu: cxIcono('M4 7h16M4 12h16M4 17h16')
    };
"""


def _app_shell(text):
    creada = "    tabbar.className = 'cp-tabbar';\n"
    text = _once(text, creada, ICONOS + creada, 'the tab icons')
    text = _sub(text, r'tabbar\.innerHTML = `<a href="index\.html".*?<span>Más</span></button>`;\n', BARRA, 'the bottom bar')
    for clase in ('.cp-tab-ai', '.cp-tab-more'):
        text = _once(text, "tabbar.querySelector('" + clase + "').addEventListener", "cxArriba.querySelector('" + clase + "').addEventListener", 'the header buttons')
    text, n = re.subn(r"('whatsapp':\s*\{ title:')[^']*'", r"\1Chats'", text)
    if n != 1:
        raise ValueError('Cecil design changed: cannot install the title Chats')
    return text


HOY = ('<section class="cx-hoy" id="cx-hoy" aria-label="Por decidir" aria-busy="true"><div class="cx-hoy__cab"><h2>Por decidir</h2></div>'
       '<div class="cx-foco cx-foco--carga"><span class="cp-skel-block"></span><span class="cp-skel-block"></span></div></section>')


def _index(text):
    text = _sub(text, r'<section class="design-next" aria-busy="true">.*?</section>\n?', '', 'the day on the home page')
    text = _once(text, '<div class="design-home-layout"><section>', '<div class="design-home-layout"><section class="cx-principal">' + HOY, 'the day on the home page')
    return _once(text, '<p>Todo listo para tu siguiente paso.</p>', '<p id="cx-cecilia" hidden></p>', 'the greeting')


def _home_design(text):
    return _sub(text, r"    const box = document\.getElementById\('design-next-task'\);.*?    section\?\.removeAttribute\('aria-busy'\);\n",
                "    window.CecilVistas?.inicio(document.getElementById('cx-hoy'), disabled);\n", 'the day on the home page')


def _tareas(text):
    marca = '  const filtradas = tareasFiltradas();\n'
    text = _once(text, marca, marca + "  window.CecilVistas?.agenda({ filas: () => tareas.filter(t => !tkSoloMias() || tkEsMia(t)), abrir: id => tkAbrirEditar(String(id)),\n"
                 "    hecha: id => toggleTarea(String(id)), vinculos: () => VINCULOS, agente: t => tkEsEmpresa && !tkSoloMias() && t.asignado_a ? tkNombreAgente(t.asignado_a) : '' });\n", 'the day in the Agenda')
    text = _once(text, '<button class="tk-tab active" id="tk-tab-tareas" onclick="setTab(\'tareas\')">Tareas</button>',
                 '<button class="tk-tab" id="tk-tab-dia" type="button" onclick="CecilVistas.verDia(true)">Mi día</button>\n    '
                 '<button class="tk-tab active" id="tk-tab-tareas" onclick="window.CecilVistas?.verDia(false)">Lista</button>', 'the day tab')
    return _once(text, '    <div id="tk-lista"></div>', '    <div id="cx-dia" hidden></div>\n    <div id="tk-lista"></div>', 'the day pane')


def _whatsapp(text):
    # Header: back, who, appointment and one "more" button; the rest opens below it.
    cab = '      <div class="w2-thread__acts">\n'
    text = _once(text, cab, '      <button class="w2-iconbtn cx-solo-cel" type="button" data-ui-kind="cx" title="Agendar una cita" aria-label="Agendar una cita" onclick="CecilVistas.agendar()">'
                 '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 5.5h15v14h-15zM4.5 10h15M8.5 3.5v4M15.5 3.5v4M12 12.5v4.5M9.8 14.7h4.400"/></svg></button>\n'
                 '      <button class="w2-iconbtn cx-solo-cel" type="button" data-ui-kind="cx" title="Más opciones" aria-label="Más opciones" aria-expanded="false" onclick="CecilVistas.opciones(this)">'
                 '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/></svg></button>\n' + cab, 'the chat header')
    caja = '    <div class="w2-msgs" id="w2-thread-msgs"></div>\n'
    text = _once(text, caja, '    <div class="cx-inmueble" id="cx-inmueble" hidden></div>\n' + caja + '    <div id="cx-cita" hidden></div>\n', 'the property of the chat')
    fin = '  w2PintarMensajes();\n  w2PintarEtiquetas();\n'
    text = _once(text, fin, fin + '  window.CecilVistas?.chat(W2_CONV_ACTUAL);\n', 'the property of the chat')
    # Time and "Eliminar" beside the bubble, not inside it.
    text = _once(text, '<div class="w2-bubble ${m._pendiente', '<div class="cx-linea"><div class="w2-bubble ${m._pendiente', 'the message time')
    text = _once(text, '${w2Esc(m.body)}<div class="w2-bubble__meta">', '${w2Esc(m.body)}</div><div class="w2-bubble__meta">', 'the message time')
    pinta = "  box.innerHTML = html;\n}\n"
    text = _once(text, pinta, "  box.innerHTML = html;\n  window.CecilVistas?.cita(W2_CONV_ACTUAL, W2_MSGS);\n}\n", 'the agreed appointment')
    # The appointment keeps the property and can not be saved twice.
    text = _once(text, "    conversacion_id: W2_CONV_ACTUAL?.id || null,\n    titulo:", "    conversacion_id: W2_CONV_ACTUAL?.id || null,\n    inmueble_id: window.CecilVistas?.inmuebleDeCita(W2_CONV_ACTUAL?.id) || null,\n    titulo:", 'the property of the appointment')
    text = _once(text, 'onclick="w2GuardarCitaManual()">Guardar</button>', 'onclick="CecilVistas.unaVez(this, w2GuardarCitaManual)">Confirmar y agendar</button>', 'the appointment button')
    text = _once(text, "toast('Listo — la cita ya está en tu módulo de Tareas.');", "toast('Listo: la cita ya está en tu Agenda.'); window.CecilVistas?.citaGuardada(W2_CONV_ACTUAL?.id);", 'the saved appointment')
    return _once(text, 'Se crea como tarea en tu módulo de Tareas, y si esto viene de una conversación con un prospecto, se le manda la invitación por WhatsApp.',
                 'Queda en tu Agenda y al cliente le llega la invitación por WhatsApp.', 'the appointment text')


def _contactos(text):
    text = _once(text, "  const filtrados = contactosFiltrados();\n  cPintarConteo(filtrados.length, cargar().length);\n  cPintarTabs();",
                 "  const filtrados = window.CecilVistas ? CecilVistas.directorio(contactosFiltrados(), !!gv('search-input')) : contactosFiltrados();\n  cPintarConteo(filtrados.length, cargar().length);\n  cPintarTabs();", 'the directory')
    return _once(text, 'return `<div class="contact-card${pickerCls}${selCls}" data-id=', 'return `${c._cxLetra ? `<div class="cx-letra">${esc(c._cxLetra)}</div>` : \'\'}<div class="contact-card${pickerCls}${selCls}" data-id=', 'the directory letters')


PAGINAS = {'app-shell.js': _app_shell, 'index.html': _index, 'home-design.js': _home_design, 'tareas.html': _tareas,
           'whatsapp.html': _whatsapp, 'contactos.html': _contactos}


def apply(name, text):
    if name in PAGINAS:
        text = PAGINAS[name](text)
    if name == 'guia-agente.html':  # "Más" is now the menu button in the header.
        viejo = '(en el celular, en <strong>Más</strong>)'
        if text.count(viejo) != 2:
            raise ValueError('Cecil design changed: cannot install Help: the menu')
        text = text.replace(viejo, '(en el celular, el menú de arriba a la derecha)')
    if name == 'crm-plus.js':  # One module for the person: "Clientes", as a list or a pipeline.
        text = _once(text, "h1.textContent = VISTA === 'lista' ? 'Contactos' : 'Clientes';", "h1.textContent = 'Clientes';", 'the title Clientes')
        text = _once(text, "s.textContent = 'Contactos'; });", "s.textContent = 'Clientes'; });", 'the title Clientes')
    if name.endswith('.html') and '<script src="app-shell.js"' in text:
        # Before mobile-fields.css: the first cascade layer wins among !important rules.
        text = text.replace('</head>', ESTILO + GUION + '</head>', 1)
    return text


def assets(output):
    for ext in ('js', 'css'):
        (output/('cecil-pantallas.' + ext)).write_bytes((AQUI/('cecil_pantallas.' + ext)).read_bytes())
