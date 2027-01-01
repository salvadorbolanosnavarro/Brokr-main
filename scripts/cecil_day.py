"""Hook the same day views into Cecil and the isolated staging build."""
from pathlib import Path


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'Unexpected Cecil layout at {old[:60]}')
    return text.replace(old, new, 1)


def integrate(name, text, staging=False):
    if name.endswith('.html') and 'data-app=' in text and 'app-shell.js' in text:
        text = text.replace('</head>', '<link rel="stylesheet" href="cecil-day.css"><script defer src="cecil-day.js"></script>\n</head>', 1)
    if name == 'app-shell.js':
        if staging:
            marker = '    document.body.appendChild(designHeader);'
            return once(text, marker, marker + """
    if (window.CecilDay) {
      const bar = CecilDay.nav(activeKey, modulosOff);
      bar.setAttribute('aria-label','Navegación');
      document.body.appendChild(bar);
      document.body.classList.add('dy-staging');
      designHeader.querySelector('.bk-design-assistant').replaceChildren(CecilDay.word());
    }""")
        marker = "    const chatsBadge = designHeader.querySelector('#bk-design-chats-badge')"
        text = once(text, marker, '    window.CecilDay?.shell(tabbar,designHeader,activeKey,modulosOff);\n'+marker)
    if name == 'home-design.js':
        marker = "    const box = document.getElementById('design-next-task');"
        text = once(text, marker, marker+"""
    if (disabled.has('tareas')) {box.closest('.design-next').hidden=true;return;}
    if (window.CecilDay && await CecilDay.loadHome(box,disabled)) return;""")
    if name == 'tareas.html':
        marker = '  const filtradas = tareasFiltradas();'
        text = once(text, marker, marker+"""
  window.CecilDay?.agenda(() => tareasFiltradas().map(t => ({
    ...t, agent:tkEsEmpresa && t.asignado_a ? tkNombreAgente(t.asignado_a) : ''
  })), id=>tkAbrirEditar(id), ()=>VINCULOS);""")
        if staging:
            text = once(text, '<h1>Tu siguiente paso,<br>a tiempo.<span', '<h1>Agenda <span')
            marker = "const id = new URLSearchParams(location.search).get('id');"
            text = once(text, marker, marker[:-1]+" || new URLSearchParams(location.search).get('tarea');")
    if name == 'whatsapp.html':
        marker = "  box.addEventListener('scroll', () => {"
        text = once(text, marker, """  window.CecilDay?.conversation(box,W2_CONV_ACTUAL,w2AbrirModalCita).catch(()=>{});
"""+marker)
        text = once(text, 'onclick="w2GuardarCitaManual()">Guardar</button>',
                    'onclick="w2GuardarCitaManual()">Confirmar y agendar</button>')
        marker = "document.getElementById('w2-cita-notas').value = '';"
        text = once(text, marker, marker+"\n  window.CecilDay?.watchSlot();")
        marker = 'async function w2GuardarCitaManual(){'
        text = once(text, marker, """async function w2GuardarCitaManual(){
  const save = document.querySelector('#w2-modal-cita [onclick="w2GuardarCitaManual()"]');
  if (save?.disabled) return;
  if (save) save.disabled=true;
  try { await w2PersistirCita(); } finally { if (save) save.disabled=false; }
}
async function w2PersistirCita(){""")
    return text


def assets(output):
    for ext in ('js','css'):
        (output / ('cecil-day.' + ext)).write_bytes(Path(__file__).with_name('cecil_day.' + ext).read_bytes())
