import { Recent } from './store.ts';
const lang = (document.body.dataset.lang || 'es') as 'es' | 'en';
const es = lang === 'es';
const ficha = document.querySelector<HTMLElement>('[data-ficha]');
if (ficha) {
  Recent.push(ficha.dataset.ficha!);
  const track = ficha.querySelector<HTMLElement>('[data-track]')!;
  const count = ficha.querySelector<HTMLElement>('[data-count]')!;
  const n = track.children.length;
  const idx = () => Math.round(track.scrollLeft / track.clientWidth);
  track.addEventListener('scroll', () => { count.textContent = `${idx() + 1} / ${n}`; }, { passive: true });
  const go = (d: number) => track.scrollTo({ left: Math.max(0, Math.min(n - 1, idx() + d)) * track.clientWidth, behavior: 'smooth' });
  ficha.querySelector('[data-prev]')?.addEventListener('click', () => go(-1));
  ficha.querySelector('[data-next]')?.addEventListener('click', () => go(1));
  track.addEventListener('keydown', (e) => { if (e.key === 'ArrowRight') { e.preventDefault(); go(1); } if (e.key === 'ArrowLeft') { e.preventDefault(); go(-1); } });

  // Galería ampliada
  const lb = ficha.querySelector<HTMLDialogElement>('[data-lightbox]')!;
  const lbTrack = lb.querySelector<HTMLElement>('[data-lb-track]')!;
  const lbCount = lb.querySelector<HTMLElement>('[data-lb-count]')!;
  const open = (i: number) => {
    lbTrack.querySelectorAll<HTMLImageElement>('img[data-src]').forEach(img => { img.src = img.dataset.src!; img.removeAttribute('data-src'); img.loading = 'lazy'; });
    lb.showModal();
    requestAnimationFrame(() => { lbTrack.scrollLeft = i * lbTrack.clientWidth; lbTrack.focus(); });
  };
  lbTrack.addEventListener('scroll', () => { lbCount.textContent = `${Math.round(lbTrack.scrollLeft / lbTrack.clientWidth) + 1} / ${n}`; }, { passive: true });
  lbTrack.addEventListener('keydown', (e) => { const d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0; if (d) { e.preventDefault(); lbTrack.scrollBy({ left: d * lbTrack.clientWidth, behavior: 'smooth' }); } });
  ficha.querySelector('[data-open-lightbox]')?.addEventListener('click', () => open(idx()));
  track.addEventListener('click', (e) => { if ((e.target as HTMLElement).tagName === 'IMG' && matchMedia('(min-width: 901px)').matches) open(idx()); });
  lb.querySelector('[data-lb-close]')!.addEventListener('click', () => lb.close());

  // Compartir
  ficha.querySelector<HTMLButtonElement>('[data-share]')?.addEventListener('click', async (e) => {
    const b = e.currentTarget as HTMLButtonElement;
    const data = { title: b.dataset.title, url: b.dataset.url };
    try { if (navigator.share) await navigator.share(data); else { await navigator.clipboard.writeText(data.url!); (window as any).navarroToast?.(es ? 'Enlace copiado' : 'Link copied'); } } catch { /* cancelado */ }
  });
  ficha.querySelector('[data-print]')?.addEventListener('click', () => window.print());

  // Descripción larga
  const desc = ficha.querySelector<HTMLElement>('[data-desc]');
  const moreDesc = ficha.querySelector<HTMLButtonElement>('[data-more-desc]');
  if (desc && moreDesc) {
    desc.classList.add('clamp');
    moreDesc.addEventListener('click', () => { const c = desc.classList.toggle('clamp'); moreDesc.setAttribute('aria-expanded', String(!c)); moreDesc.firstChild!.textContent = c ? (es ? 'Leer completa ' : 'Read more ') : (es ? 'Mostrar menos ' : 'Show less '); });
  }

  // Mapa de ubicación aproximada (círculo amplio centrado en la celda pública, nunca en el punto real)
  const fm = document.getElementById('fmap');
  if (fm) {
    const io = new IntersectionObserver(async (en) => {
      if (!en.some(x => x.isIntersecting)) return; io.disconnect();
      const mod: any = await import('leaflet'); await import('leaflet/dist/leaflet.css');
      const L = mod.default || mod;
      const c = JSON.parse(fm.dataset.cell!);
      const m = L.map(fm, { scrollWheelZoom: false, dragging: !matchMedia('(pointer: coarse)').matches, zoomControl: true }).setView(c, 14);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 15, className: 'nv-tiles', attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }).addTo(m);
      m.setMaxZoom(15);
      L.circle(c, { radius: 1300, color: '#007F64', weight: 1.5, fillColor: '#009E7B', fillOpacity: .14 }).addTo(m);
    });
    io.observe(fm);
  }
}
