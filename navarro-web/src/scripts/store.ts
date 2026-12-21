// Favoritos, comparador y recientes locales (antes del registro). Se fusionan con la cuenta al ingresar.
const read = (k: string): string[] => { try { const v = JSON.parse(localStorage.getItem(k) || '[]'); return Array.isArray(v) ? v.filter(x => typeof x === 'string').slice(0, 200) : []; } catch { return []; } };
const write = (k: string, v: string[]) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* modo privado */ } window.dispatchEvent(new Event('navarro:favs')); };

export const Favs = {
  key: 'nv.favs',
  all: () => read(Favs.key),
  has: (id: string) => read(Favs.key).includes(id),
  toggle(id: string) { const a = read(Favs.key); const i = a.indexOf(id); if (i >= 0) a.splice(i, 1); else a.unshift(id); write(Favs.key, a); return i < 0; },
  set: (ids: string[]) => write(Favs.key, Array.from(new Set(ids))),
};
export const Compare = {
  key: 'nv.cmp', max: 4,
  all: () => read(Compare.key),
  toggle(id: string): 'added' | 'removed' | 'full' { const a = read(Compare.key); const i = a.indexOf(id); if (i >= 0) { a.splice(i, 1); write(Compare.key, a); return 'removed'; } if (a.length >= Compare.max) return 'full'; a.push(id); write(Compare.key, a); return 'added'; },
  set: (ids: string[]) => write(Compare.key, ids.slice(0, Compare.max)),
};
export const Recent = {
  key: 'nv.recent',
  all: () => read(Recent.key),
  push(id: string) { const a = read(Recent.key).filter(x => x !== id); a.unshift(id); write(Recent.key, a.slice(0, 30)); },
};
