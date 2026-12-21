// Envío de formularios con clave de idempotencia (un reintento no duplica la solicitud).
const lang = (document.body.dataset.lang || 'es') as 'es' | 'en';
const es = lang === 'es';
const UTM = ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term'];
try {
  const sp = new URLSearchParams(location.search);
  const u: Record<string, string> = {};
  UTM.forEach(k => { const v = sp.get(k); if (v) u[k] = v.slice(0, 80); });
  if (Object.keys(u).length) sessionStorage.setItem('nv.utm', JSON.stringify(u));
} catch { /* */ }

document.querySelectorAll<HTMLFormElement>('[data-lead-form]').forEach(form => {
  if (form.dataset.bound) return; form.dataset.bound = '1';
  const idem = form.querySelector<HTMLInputElement>('[data-idem]')!;
  idem.value = crypto.randomUUID?.() || String(Date.now()) + Math.random();
  form.querySelector<HTMLInputElement>('[data-t0]')!.value = String(Date.now());
  try { form.querySelector<HTMLInputElement>('[data-utm]')!.value = sessionStorage.getItem('nv.utm') || ''; } catch { /* */ }
  form.querySelectorAll<HTMLInputElement>('[data-mindate]').forEach(d => { const t = new Date(Date.now() + 864e5); d.min = t.toISOString().slice(0, 10); });
  const status = form.querySelector<HTMLElement>('[data-status]')!;
  const btn = form.querySelector<HTMLButtonElement>('button[type=submit]')!;

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    // Validación accesible
    let firstBad: HTMLElement | null = null;
    form.querySelectorAll<HTMLInputElement>('input[required],select[required],textarea[required]').forEach(el => {
      const f = el.closest('.field'); f?.querySelector('.msg')?.remove(); f?.classList.remove('err'); el.removeAttribute('aria-invalid');
      const bad = el.type === 'checkbox' ? !el.checked : !el.checkValidity() || !el.value.trim();
      if (bad) {
        el.setAttribute('aria-invalid', 'true');
        if (f) { f.classList.add('err'); const m = document.createElement('p'); m.className = 'msg'; m.id = el.id + '-err'; m.textContent = msgFor(el); f.append(m); el.setAttribute('aria-describedby', m.id); }
        firstBad ||= el;
      }
    });
    if (firstBad) {
      status.className = 'form-status bad';
      status.textContent = (firstBad as HTMLInputElement).type === 'checkbox' ? (es ? 'Necesitamos tu consentimiento para responderte.' : 'We need your consent to reply.') : (es ? 'Revisa los campos marcados.' : 'Please check the highlighted fields.');
      (firstBad as HTMLElement).focus(); return;
    }
    btn.disabled = true; const label = btn.textContent; btn.textContent = es ? 'Enviando…' : 'Sending…';
    status.className = 'form-status'; status.textContent = '';
    const data = Object.fromEntries(new FormData(form).entries());
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const r = await fetch('/api/leads', { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': idem.value }, body: JSON.stringify(data) });
        const j = await r.json().catch(() => ({}));
        if (r.ok) { location.href = String(data.next) + '&ref=' + encodeURIComponent(j.ref || ''); return; }
        if (r.status === 429) { status.className = 'form-status bad'; status.textContent = es ? 'Recibimos muchas solicitudes desde tu conexión. Intenta en unos minutos o escríbenos por WhatsApp.' : 'Too many requests. Try again in a few minutes or message us on WhatsApp.'; break; }
        if (r.status >= 400 && r.status < 500) { status.className = 'form-status bad'; status.textContent = j.error || (es ? 'Revisa los datos e intenta de nuevo.' : 'Please check your details and try again.'); break; }
        throw new Error('server');
      } catch {
        if (attempt === 2) { status.className = 'form-status bad'; status.innerHTML = es ? 'No pudimos enviar tu solicitud. Intenta de nuevo o <a href="https://wa.me/524434101638" target="_blank" rel="noopener">escríbenos por WhatsApp</a>.' : 'We could not send your request. Try again or <a href="https://wa.me/524434101638" target="_blank" rel="noopener">message us on WhatsApp</a>.'; }
        else await new Promise(r => setTimeout(r, 800 * (attempt + 1)));
      }
    }
    btn.disabled = false; btn.textContent = label;
  });
});
function msgFor(el: HTMLInputElement) {
  if (el.type === 'checkbox') return es ? 'Marca esta casilla para continuar.' : 'Tick this box to continue.';
  if (el.name === 'phone') return es ? 'Escribe un número de 10 dígitos.' : 'Enter a 10-digit number.';
  if (el.name === 'email') return es ? 'Escribe un correo válido.' : 'Enter a valid email.';
  return es ? 'Este campo es obligatorio.' : 'This field is required.';
}
