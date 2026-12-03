"""Páginas HTML mínimas de la API de Cecil: administrar llaves y autorizar
conectores (Claude, Zapier). Sin dependencias externas salvo la tipografía."""
from __future__ import annotations

import html
import json

from core.config import settings

from cecil_api.catalogo import MODULOS

CABECERAS = {
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": ("default-src 'none'; style-src 'unsafe-inline' https://fonts.googleapis.com; "
                                "font-src https://fonts.gstatic.com; img-src 'self' data:; script-src 'unsafe-inline'; "
                                "connect-src 'self' {supabase}; form-action 'self' https:; base-uri 'none'; frame-ancestors 'none'"),
}


def cabeceras() -> dict[str, str]:
    salida = dict(CABECERAS)
    salida["Content-Security-Policy"] = salida["Content-Security-Policy"].format(supabase=settings.supabase_url or "")
    return salida


_ESTILO = """
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;800&display=swap" rel="stylesheet">
<style>
:root{--naranja:#F26A1B;--naranja-2:#D9550A;--tinta:#191C1F;--gris:#5F6670;--linea:#E7E2DC;--fondo:#FFF8F3;--blanco:#fff;--error:#B42318}
@media (prefers-color-scheme:dark){:root{--tinta:#F4F1ED;--gris:#A9B0B8;--linea:#33383E;--fondo:#16181B;--blanco:#1F2226}}
*{box-sizing:border-box}body{margin:0;background:var(--fondo);color:var(--tinta);font:15px/1.5 Manrope,system-ui,sans-serif}
main{max-width:640px;margin:0 auto;padding:40px 16px}h1{font-size:28px;margin:0 0 4px;font-weight:800}
.marca{color:var(--naranja);font-weight:800;letter-spacing:-.02em}p.sub{color:var(--gris);margin:0 0 24px}
.tarjeta{background:var(--blanco);border:1px solid var(--linea);border-radius:16px;padding:20px;margin:0 0 16px}
label{display:block;font-weight:600;margin:12px 0 4px}input[type=text],input[type=email],input[type=password],input[type=number]{width:100%;padding:11px 12px;border:1px solid var(--linea);border-radius:10px;font:inherit;background:var(--blanco);color:var(--tinta)}
button{background:var(--naranja);color:#fff;border:0;border-radius:999px;padding:11px 20px;font:inherit;font-weight:700;cursor:pointer;margin-top:16px}
button:hover{background:var(--naranja-2)}button.sec{background:transparent;color:var(--tinta);border:1px solid var(--linea)}
.check{display:flex;gap:8px;align-items:flex-start;margin:10px 0;font-weight:500}.check input{margin-top:4px}
.error{color:var(--error);font-weight:600}.nota{color:var(--gris);font-size:13px}
code,.llave{font-family:ui-monospace,Menlo,monospace;font-size:13px;word-break:break-all}
.llave{background:var(--fondo);border:1px dashed var(--naranja);border-radius:10px;padding:12px;display:block;margin:8px 0}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{text-align:left;padding:8px 4px;border-top:1px solid var(--linea);vertical-align:top}
.oculto{display:none}
</style>"""


def _pagina(titulo: str, cuerpo: str) -> str:
    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
            f'<link rel="icon" href="/favicon.ico" sizes="any"><link rel="icon" type="image/png" sizes="512x512" href="/icon.png">'
            f'<link rel="icon" type="image/svg+xml" href="/icon.svg"><link rel="apple-touch-icon" href="/icon.png">'
            f"<title>{html.escape(titulo)}</title>{_ESTILO}</head><body><main>{cuerpo}</main></body></html>")


def autorizar(*, cliente: str, campos_ocultos: dict[str, str], error: str = "", escribir: bool = True) -> str:
    from urllib.parse import urlsplit
    destino = urlsplit(campos_ocultos.get("redirect_uri") or "").hostname or ""
    ocultos = "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v or "")}">'
                      for k, v in campos_ocultos.items())
    aviso = f'<p class="error">{html.escape(error)}</p>' if error else ""
    marcado = " checked" if escribir else ""
    cuerpo = f"""
<h1><span class="marca">Cecil</span></h1>
<p class="sub"><strong>{html.escape(cliente)}</strong> quiere conectarse a tu cuenta de Cecil.<br>Al permitir, te regresará a <strong>{html.escape(destino)}</strong>. Si no reconoces ese sitio, no continúes.</p>
<form method="post" class="tarjeta">{ocultos}{aviso}
<p>Podrá <strong>leer</strong> lo que tú ves en Cecil: inmuebles, contactos, tareas, WhatsApp, finanzas, estadísticas, campañas y ACM. Nunca verá más que tú.</p>
<label class="check"><input type="checkbox" name="escribir" value="1"{marcado}> <span>También puede <strong>crear y editar</strong> (contactos, tareas, inmuebles, notas, movimientos, mensajes de WhatsApp).</span></label>
<label for="email">Correo de Cecil</label><input id="email" type="email" name="email" autocomplete="username">
<label for="pass">Contraseña</label><input id="pass" type="password" name="password" autocomplete="current-password">
<p class="nota">¿Entras a Cecil con Google o Apple? Crea una llave en <a href="{html.escape(settings.cecil_api_url)}/llaves">la página de llaves</a> y pégala aquí:</p>
<label for="llave">Llave de Cecil (opcional)</label><input id="llave" type="password" name="llave" placeholder="cecil_sk_…" autocomplete="off">
<button type="submit">Permitir</button>
<p class="nota">Puedes desconectarlo cuando quieras revocando su llave en la página de llaves.</p>
</form>"""
    return _pagina("Conectar con Cecil", cuerpo)


def llaves() -> str:
    config = json.dumps({"supabase": settings.supabase_url, "anon": settings.supabase_anon_key,
                         "modulos": MODULOS})
    cuerpo = """
<h1><span class="marca">Cecil</span> · llaves de la API</h1>
<p class="sub">Para conectar Cecil con Zapier, Claude u otros sistemas. Cada llave ve y hace lo mismo que tú en Cecil, recortado por los permisos que le des.</p>
<section id="entrar" class="tarjeta">
  <form id="f-entrar"><label for="email">Correo de Cecil</label><input id="email" type="email" required autocomplete="username">
  <label for="pass">Contraseña</label><input id="pass" type="password" required autocomplete="current-password">
  <p id="e-entrar" class="error"></p><button type="submit">Entrar</button>
  <p class="nota">¿Entras con Google? Usa “¿Olvidaste tu contraseña?” en Cecil para ponerle una contraseña a tu cuenta.</p></form>
</section>
<section id="panel" class="oculto">
  <div class="tarjeta"><h2>Nueva llave</h2>
    <form id="f-crear"><label for="nombre">Nombre</label><input id="nombre" type="text" placeholder="Zapier, reporte semanal…" maxlength="80">
    <label class="check"><input type="radio" name="nivel" value="leer" checked> <span>Solo lectura de todo</span></label>
    <label class="check"><input type="radio" name="nivel" value="todo"> <span>Leer y escribir todo</span></label>
    <label class="check"><input type="radio" name="nivel" value="modulos"> <span>Elegir módulos</span></label>
    <div id="modulos" class="oculto"></div>
    <label for="dias">Vence en (días, vacío = no vence)</label><input id="dias" type="number" min="1" max="3650">
    <p id="e-crear" class="error"></p><button type="submit">Crear llave</button></form>
    <div id="nueva" class="oculto"><p><strong>Copia tu llave ahora.</strong> No se vuelve a mostrar.</p><code id="nueva-llave" class="llave"></code></div>
  </div>
  <div class="tarjeta"><h2>Tus llaves</h2><table><thead><tr><th>Nombre</th><th>Permisos</th><th>Último uso</th><th></th></tr></thead><tbody id="lista"></tbody></table></div>
</section>
<script>
const C = __CONFIG__; let token = null;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(ruta, op) {
  op = op || {}; op.headers = Object.assign({'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}, op.headers || {});
  const r = await fetch('v1/' + ruta, op); let d = null; try { d = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error((d && d.error) || ('Error ' + r.status)); return d;
}
$('modulos').innerHTML = Object.entries(C.modulos).map(([m, d]) =>
  `<label class="check"><input type="checkbox" value="leer:${m}"> <span>Leer · ${esc(d)}</span></label>` +
  `<label class="check"><input type="checkbox" value="escribir:${m}"> <span>Escribir · ${esc(d)}</span></label>`).join('');
document.querySelectorAll('input[name=nivel]').forEach((r) => r.addEventListener('change', () => {
  $('modulos').classList.toggle('oculto', document.querySelector('input[name=nivel]:checked').value !== 'modulos'); }));
$('f-entrar').addEventListener('submit', async (ev) => {
  ev.preventDefault(); $('e-entrar').textContent = '';
  try {
    const r = await fetch(C.supabase + '/auth/v1/token?grant_type=password', {method: 'POST',
      headers: {'apikey': C.anon, 'Content-Type': 'application/json'},
      body: JSON.stringify({email: $('email').value.trim(), password: $('pass').value})});
    const d = await r.json(); if (!r.ok || !d.access_token) throw new Error('Correo o contraseña incorrectos.');
    token = d.access_token; await cargar(); $('entrar').classList.add('oculto'); $('panel').classList.remove('oculto');
  } catch (e) { token = null; $('e-entrar').textContent = e.message; }
});
async function cargar() {
  const d = await api('llaves');
  $('lista').innerHTML = d.llaves.map((l) => `<tr><td>${esc(l.nombre)}<br><code>${esc(l.prefijo)}…</code></td>` +
    `<td>${esc((l.permisos || []).join(', '))}</td><td>${esc(l.revocada_en ? 'Revocada' : (l.ultimo_uso_en || 'Nunca').slice(0, 16).replace('T', ' '))}</td>` +
    `<td>${l.revocada_en ? '' : `<button class="sec" data-id="${esc(l.id)}">Revocar</button>`}</td></tr>`).join('') || '<tr><td colspan="4">Aún no tienes llaves.</td></tr>';
  document.querySelectorAll('#lista button[data-id]').forEach((b) => b.addEventListener('click', async () => {
    if (!confirm('¿Revocar esta llave? Lo que la use dejará de funcionar.')) return;
    try { await api('llaves/' + b.dataset.id, {method: 'DELETE'}); await cargar(); } catch (e) { alert(e.message); } }));
}
$('f-crear').addEventListener('submit', async (ev) => {
  ev.preventDefault(); $('e-crear').textContent = '';
  const nivel = document.querySelector('input[name=nivel]:checked').value;
  const permisos = nivel === 'leer' ? ['leer:*'] : nivel === 'todo' ? ['leer:*', 'escribir:*'] :
    [...document.querySelectorAll('#modulos input:checked')].map((i) => i.value);
  try {
    const d = await api('llaves', {method: 'POST', body: JSON.stringify({nombre: $('nombre').value, permisos,
      expira_dias: $('dias').value ? Number($('dias').value) : null})});
    $('nueva-llave').textContent = d.llave; $('nueva').classList.remove('oculto'); await cargar();
  } catch (e) { $('e-crear').textContent = e.message; }
});
</script>""".replace("__CONFIG__", config.replace("</", "<\\/"))
    return _pagina("Llaves de Cecil", cuerpo)


def portada() -> str:
    base = html.escape(settings.cecil_api_url)
    return _pagina("Cecil · API y MCP", (
        f'<img src="/icon.svg" alt="" width="56" height="56">'
        f"<h1>API de Cecil</h1>"
        f"<p>Conecta Cecil con Claude, Zapier o tus propios sistemas.</p>"
        f"<ul><li>MCP para Claude: <code>{base}/mcp</code></li>"
        f'<li>API: <a href="/v1/openapi.json">{base}/v1</a></li>'
        f'<li>Tus llaves: <a href="/llaves">{base}/llaves</a></li></ul>'))
