// Comportamiento común de todas las páginas.
import { Favs, Compare } from './store.ts';

const body = document.body;
const lang = (body.dataset.lang || 'es') as 'es' | 'en';

// Cabecera sólida al desplazarse (solo con portada)
if (body.classList.contains('has-hero')) {
  const onScroll = () => body.classList.toggle('scrolled', window.scrollY > 40);
  onScroll(); window.addEventListener('scroll', onScroll, { passive: true });
}

// Menú móvil con foco atrapado y Escape
const drawer = document.getElementById('drawer');
const openBtn = document.querySelector<HTMLButtonElement>('[data-menu-open]');
const closeBtn = document.querySelector<HTMLButtonElement>('[data-menu-close]');
function setMenu(open: boolean) {
  if (!drawer || !openBtn) return;
  drawer.classList.toggle('open', open);
  openBtn.setAttribute('aria-expanded', String(open));
  document.documentElement.style.overflow = open ? 'hidden' : '';
  if (open) closeBtn?.focus(); else openBtn.focus();
}
openBtn?.addEventListener('click', () => setMenu(true));
closeBtn?.addEventListener('click', () => setMenu(false));
drawer?.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') setMenu(false);
  if (e.key === 'Tab') {
    const f = drawer.querySelectorAll<HTMLElement>('a,button');
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
});

// Cambio de idioma: conserva filtros (query) y ancla
document.querySelectorAll<HTMLAnchorElement>('[data-lang-switch]').forEach(a => {
  a.addEventListener('click', () => { a.href = a.href.split(/[?#]/)[0] + location.search + location.hash; });
});

// Favoritos
function paintFavs() {
  const ids = Favs.all();
  document.querySelectorAll<HTMLElement>('[data-fav-count]').forEach(el => { el.textContent = ids.length ? String(ids.length) : ''; });
  document.querySelectorAll<HTMLButtonElement>('[data-fav]').forEach(b => {
    const on = ids.includes(b.dataset.fav!);
    b.setAttribute('aria-pressed', String(on));
    const lbl = b.querySelector('[data-fav-label]');
    if (lbl) lbl.textContent = on ? (lang === 'es' ? 'Guardada' : 'Saved') : (lang === 'es' ? 'Guardar' : 'Save');
  });
  document.querySelectorAll<HTMLButtonElement>('[data-cmp]').forEach(b => b.setAttribute('aria-pressed', String(Compare.all().includes(b.dataset.cmp!))));
}
document.addEventListener('click', (e) => {
  const fav = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-fav]');
  if (fav) { e.preventDefault(); e.stopPropagation(); Favs.toggle(fav.dataset.fav!); paintFavs(); return; }
  const cmp = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-cmp]');
  if (cmp) {
    e.preventDefault(); e.stopPropagation();
    const r = Compare.toggle(cmp.dataset.cmp!);
    if (r === 'full') toast(lang === 'es' ? 'Puedes comparar hasta 4 inmuebles.' : 'You can compare up to 4 listings.');
    else toast(Compare.all().includes(cmp.dataset.cmp!) ? (lang === 'es' ? 'Agregado al comparador' : 'Added to compare') : (lang === 'es' ? 'Quitado del comparador' : 'Removed from compare'), lang === 'es' ? 'Ver comparador' : 'Open compare', (lang === 'es' ? '' : '/en') + '/comparar');
    paintFavs();
  }
});
window.addEventListener('storage', paintFavs);
window.addEventListener('navarro:favs', paintFavs);
paintFavs();

// Aviso breve accesible
let toastEl: HTMLDivElement | null = null;
export function toast(msg: string, action?: string, href?: string) {
  if (!toastEl) {
    toastEl = document.createElement('div');
    toastEl.setAttribute('role', 'status'); toastEl.className = 'toast';
    document.body.appendChild(toastEl);
  }
  toastEl.innerHTML = '';
  toastEl.append(msg);
  if (action && href) { const a = document.createElement('a'); a.href = href; a.textContent = action; toastEl.append(' ', a); }
  toastEl.classList.add('show');
  clearTimeout((toastEl as any)._t); (toastEl as any)._t = setTimeout(() => toastEl!.classList.remove('show'), 3800);
}
(window as any).navarroToast = toast;

// Aparición discreta
const io = 'IntersectionObserver' in window ? new IntersectionObserver((es) => es.forEach(en => { if (en.isIntersecting) { en.target.classList.add('in'); io!.unobserve(en.target); } }), { rootMargin: '0px 0px -8% 0px' }) : null;
document.querySelectorAll('.reveal').forEach(el => io ? io.observe(el) : el.classList.add('in'));

// Registro de clics anónimos de WhatsApp (clic ≠ contacto identificado)
document.addEventListener('click', (e) => {
  const a = (e.target as HTMLElement).closest<HTMLAnchorElement>('a[href*="wa.me/"]');
  if (!a) return;
  const data = JSON.stringify({ type: 'whatsapp_click', listing: a.dataset.listing || body.dataset.listing || null, route: body.dataset.route, lang });
  navigator.sendBeacon?.('/api/events', new Blob([data], { type: 'application/json' }));
});
