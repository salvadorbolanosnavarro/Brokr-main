/* Cecil's approved screens (scripts/cecil_pantallas.py). Uses the person's own
   session, so the database decides what each one can see. No sample data here. */
(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };
  const liga = (href, cls, text) => { const a = el('a', cls, text); a.href = href; return a; };
  const boton = (cls, text, alTocar) => { const b = el('button', cls, text); b.type = 'button'; b.dataset.uiKind = 'cx'; b.addEventListener('click', alTocar); return b; };
  const TRAZOS = {
    flecha: 'M5 12h14m-5-5 5 5-5 5', der: 'm9.5 6 6 6-6 6', izq: 'm14.5 6-6 6 6 6', listo: 'm5 12.5 4.5 4.5L19 7.5',
    chat: 'M20.5 11.6a8 8 0 0 1-8.3 7.8c-1.2 0-2.4-.2-3.4-.7L4 20l1.4-4a7.6 7.6 0 0 1-1.5-4.4 8 8 0 0 1 8.3-7.8 8 8 0 0 1 8.3 7.8Z',
    mapa: 'M20.5 3.5 3.5 10.5l7 3 3 7z', lista: 'M9 6.5h11M9 12h11M9 17.5h11M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01', alerta: 'M12 8v5m0 3.5v.01M12 3.5 2.8 19.5h18.4z'
  };
  const icono = (k, t = 20) => {
    const s = el('span', 'cx-ic'); s.setAttribute('aria-hidden', 'true');
    s.innerHTML = `<svg width="${t}" height="${t}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${TRAZOS[k]}"/></svg>`;
    return s;
  };
  const palabra = () => { const n = el('span', 'cecil-word', 'Cecil'); n.append(el('small', '', 'ia')); return n; };

  /* ── Fechas ── */
  const fecha = t => { const d = t.fecha_entrega ? new Date(t.fecha_entrega) : null; return d && !isNaN(d) ? d : null; };
  const inicio = d => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };
  const mas = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
  const mismo = (a, b) => !!a && !!b && a.toDateString() === b.toDateString();
  const hora = d => d.toLocaleTimeString('es-MX', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  const dia = (d, ahora) => mismo(d, ahora) ? 'Hoy' : mismo(d, mas(ahora, 1)) ? 'Mañana' : d.toLocaleDateString('es-MX', { weekday: 'short', day: 'numeric', month: 'short' });
  const cuando = (t, ahora) => { const d = fecha(t); return !d ? 'Sin fecha' : t.sin_hora ? dia(d, ahora) : dia(d, ahora) + ', ' + hora(d); };
  const junto = (...p) => p.filter(Boolean).join(' · ');

  /* ── Datos ── */
  const pedir = async ruta => { try { const r = await window.brokrSb.rest(ruta); return Array.isArray(r) ? r : []; } catch (_) { return []; } };
  const esId = v => /^[a-z0-9_-]+$/i.test(String(v || ''));
  const lista = v => [...new Set(v.filter(esId))].join(',');
  const quienSoy = () => { try { return JSON.parse(localStorage.getItem('sb_user') || sessionStorage.getItem('sb_user') || 'null')?.id; } catch (_) { return null; } };
  const INMUEBLE = 'id,titulo,precio,moneda,colonia,lat,lng,latitud,longitud,fotos';
  const nombrePropio = n => { const s = String(n || '').trim(); return window.cpProperName && s && s === s.toLocaleUpperCase('es') ? window.cpProperName(s) : s; };
  const pesos = p => Number(p?.precio) > 0 ? Number(p.precio).toLocaleString('es-MX', { style: 'currency', currency: /^[A-Z]{3}$/.test(p.moneda) ? p.moneda : 'MXN', maximumFractionDigits: 0 }) : '';
  const foto = (p, cls) => {
    const f = p?.fotos?.[0], src = typeof f === 'string' ? f : f?.url;
    if (!src || !/^(https:\/\/|\/[^/]|\.\/)/i.test(src)) return null;
    const i = el('img', cls); i.alt = ''; i.decoding = 'async'; i.onerror = () => i.remove();
    i.src = window.bkFoto ? window.bkFoto(src) : src;
    return i;
  };
  /* Cliente e inmueble de cada tarea: columna propia o tablas de vínculos. */
  async function completar(tareas, apagados, vinculos) {
    const ids = lista(tareas.map(t => t.id));
    if (!ids) return;
    const verC = !apagados.has('contactos'), verP = !apagados.has('props');
    const [tc, tp] = vinculos ? [[], []] : await Promise.all([
      verC ? pedir(`tareas_contactos?tarea_id=in.(${ids})&select=tarea_id,contacto_id`) : [],
      verP ? pedir(`tareas_propiedades?tarea_id=in.(${ids})&select=tarea_id,propiedad_id`) : []]);
    const de = t => ({
      c: t.contacto_id || vinculos?.contactos[t.id]?.[0] || tc.find(x => x.tarea_id === t.id)?.contacto_id,
      p: t.propiedad_id || vinculos?.propiedades[t.id]?.[0] || tp.find(x => x.tarea_id === t.id)?.propiedad_id });
    const c = lista(tareas.map(t => de(t).c)), p = lista(tareas.map(t => de(t).p));
    const [cs, ps] = await Promise.all([
      verC && c ? pedir(`contactos?id=in.(${c})&select=id,nombre,wa,telefono`) : [],
      verP && p ? pedir(`propiedades?id=in.(${p})&select=${INMUEBLE}`) : []]);
    for (const t of tareas) { const v = de(t); t.persona = cs.find(x => x.id === v.c); t.lugar = ps.find(x => x.id === v.p); }
  }

  const PASTEL = ['#FFE3D3|#8A3A0B', '#DCEBFF|#1F4E8C', '#E6DEFB|#52398F', '#D8F0DF|#1E6138', '#FDE0E4|#8D2B3B', '#FFF0CC|#735207'];
  function inicial(nombre) {
    const n = nombrePropio(nombre), s = el('span', 'cx-av', (n.match(/\p{L}+/gu) || ['•']).slice(0, 2).map(x => x[0]).join('').toUpperCase());
    const [f, t] = PASTEL[[...n].reduce((a, x) => a + x.charCodeAt(0), 0) % PASTEL.length].split('|');
    s.style.background = f; s.style.color = t;
    return s;
  }

  /* ══ Inicio ══ */
  const esVisita = t => /\b(visita|recorrido|mostrar)\b/i.test(t.titulo || '');
  const irA = t => 'tareas.html?tarea=' + encodeURIComponent(t.id);
  /* Qué va primero: la próxima cita de hoy o mañana; luego lo de hoy; las
     atrasadas de días anteriores nunca desplazan a lo de hoy. */
  function repartir(filas, ahora = new Date()) {
    const hoy = inicio(ahora), manana = mas(hoy, 1);
    const abiertas = filas.filter(t => !t.completada);
    const vencidas = abiertas.filter(t => fecha(t) && fecha(t) < hoy);
    const citas = abiertas.filter(t => fecha(t) && !t.sin_hora && fecha(t) >= new Date(ahora.getTime() - 30 * 60000)).sort((a, b) => fecha(a) - fecha(b));
    const deHoy = abiertas.filter(t => mismo(fecha(t), ahora) && !citas.includes(t)).sort((a, b) => fecha(a) - fecha(b));
    const cerca = citas.filter(t => fecha(t) < mas(manana, 1));
    const foco = cerca[0] || deHoy[0] || citas[0] || null;
    const sigue = citas.find(t => t !== foco) || null;
    const otras = deHoy.concat(abiertas.filter(t => !fecha(t))).filter(t => t !== foco && t !== sigue);
    return { foco, sigue, otras: otras.slice(0, 3), total: (foco ? 1 : 0) + deHoy.filter(t => t !== foco).length, vencidas: vencidas.length };
  }
  function pintarInicio(caja, v, ahora) {
    const cab = el('div', 'cx-hoy__cab'); cab.append(el('h2', '', 'Por decidir'));
    if (v.total) cab.append(el('span', 'cx-cuenta', String(v.total)));
    const todo = [cab];
    if (v.foco) {
      const a = liga(irA(v.foco), 'cx-foco'), f = foto(v.foco.lugar, 'cx-foco__foto'), txt = el('span', 'cx-foco__txt'), b = el('span', 'cx-boton', esVisita(v.foco) ? 'Revisar visita' : 'Revisar tarea');
      if (f) a.append(f); else a.classList.add('cx-foco--sola');
      b.append(icono('flecha'));
      txt.append(el('strong', '', v.foco.titulo || 'Tarea'), el('span', '', junto(nombrePropio(v.foco.persona?.nombre), v.foco.lugar?.colonia, cuando(v.foco, ahora))));
      a.append(txt, b); todo.push(a);
    } else {
      const vacio = el('div', 'cx-vacio'); vacio.append(el('strong', '', 'Nada urgente para hoy'), el('span', '', 'Lo que agendes aparecerá aquí.'));
      todo.push(vacio);
    }
    for (const t of v.otras) {
      const a = liga(irA(t), 'cx-fila'), i = el('span', 'cx-fila__txt');
      i.append(el('strong', '', t.titulo || 'Tarea'), el('span', '', junto(nombrePropio(t.persona?.nombre), cuando(t, ahora))));
      const sin = el('span', 'cx-av cx-av--sin'); sin.append(icono('lista', 17));
      a.append(t.persona?.nombre ? inicial(t.persona.nombre) : sin, i, icono('der', 18)); todo.push(a);
    }
    if (v.vencidas) {
      const a = liga('tareas.html?filtro=vencidas', 'cx-fila cx-fila--atraso'), i = el('span', 'cx-fila__txt'), m = el('span', 'cx-av'); m.append(icono('alerta', 18));
      i.append(el('strong', '', v.vencidas === 1 ? '1 tarea de días anteriores' : v.vencidas.toLocaleString('es-MX') + ' tareas de días anteriores'), el('span', '', 'Ciérralas o cámbiales la fecha'));
      a.append(m, i, icono('der', 18)); todo.push(a);
    }
    if (v.sigue) {
      const s = el('section', 'cx-sigue'), a = liga(irA(v.sigue), 'cx-cita'), d = fecha(v.sigue), h = el('time', '', hora(d)), i = el('span', 'cx-fila__txt');
      if (!mismo(d, ahora)) h.append(el('small', '', dia(d, ahora)));
      i.append(el('strong', '', v.sigue.titulo), el('span', '', junto(nombrePropio(v.sigue.persona?.nombre), v.sigue.lugar?.colonia)));
      a.append(h, i); const f = foto(v.sigue.lugar, 'cx-mini'); if (f) a.append(f);
      s.append(el('h2', '', 'Próxima cita'), a); todo.push(s);
    }
    caja.replaceChildren(...todo);
    caja.removeAttribute('aria-busy');
  }
  async function verInicio(caja, apagados) {
    if (!caja) return;
    if (apagados.has('tareas')) { caja.hidden = true; } else {
      const yo = quienSoy();
      try {
        const mias = esId(yo) ? `or=(asignado_a.eq.${yo},and(asignado_a.is.null,user_id.eq.${yo}))&` : '', desde = encodeURIComponent(inicio(new Date()).toISOString());
        const campos = 'select=id,titulo,fecha_entrega,sin_hora,contacto_id,propiedad_id,completada&completada=not.is.true';
        // De hoy en adelante primero: con cientos de vencidas, las de hoy no cabían en la consulta.
        const [proximas, sinFecha, viejas] = await Promise.all([
          window.brokrSb.rest(`tareas?${mias}${campos}&fecha_entrega=gte.${desde}&order=fecha_entrega.asc&limit=200`),
          pedir(`tareas?${mias}${campos}&fecha_entrega=is.null&order=created_at.desc&limit=5`),
          pedir(`tareas?${mias}select=id,fecha_entrega,completada&completada=not.is.true&fecha_entrega=lt.${desde}&limit=1000`)]);
        const ahora = new Date(), vistas = new Set(), filas = [].concat(proximas || [], sinFecha, viejas).filter(t => !vistas.has(t.id) && vistas.add(t.id)).map(t => ({ ...t }));
        const v = repartir(filas, ahora);
        if (v.vencidas >= 1000) v.vencidas = 1000;
        pintarInicio(caja, v, ahora);
        await completar([v.foco, v.sigue, ...v.otras].filter(Boolean), apagados);
        pintarInicio(caja, v, ahora);
      } catch (_) {
        const n = el('div', 'cx-vacio'); n.append(el('strong', '', 'No se pudo consultar tu agenda'), liga('tareas.html', '', 'Abrir Agenda'));
        caja.replaceChildren(n); caja.removeAttribute('aria-busy');
      }
    }
    if (!apagados.has('whatsapp')) ceciliaHoy();
  }
  /* Chats de hoy cuyo último mensaje es de Cecilia. Sin dato, no se dice nada. */
  async function ceciliaHoy() {
    const p = document.getElementById('cx-cecilia');
    if (!p) return;
    try {
      const tok = await window.brokrSb.ensureToken();
      const r = await fetch((window.API_BASE || 'https://api.broquer.app') + '/whatsapp2/conversaciones', { headers: { Authorization: 'Bearer ' + tok } });
      const hoy = new Date(), n = ((await r.json()).conversaciones || []).filter(c => c.preview_sender === 'ia' && mismo(new Date(c.last_message_at), hoy)).length;
      if (!r.ok || !n) return;
      p.replaceChildren(palabra(), document.createTextNode(n === 1 ? ' contestó 1 chat hoy' : ` contestó ${n} chats hoy`)); p.hidden = false;
    } catch (_) {}
  }

  /* ══ Agenda ══ */
  const DIAS = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'];
  let ag = null, elegido = null, enDia = true, apagadosAg = new Set(), turno = 0;
  const ruta = p => {
    const la = Number(p?.latitud ?? p?.lat), ln = Number(p?.longitud ?? p?.lng);
    return la && ln && Math.abs(la) <= 90 && Math.abs(ln) <= 180 ? `https://www.google.com/maps/dir/?api=1&destination=${la},${ln}` : '';
  };
  function evento(t, ahora, sigue) {
    const d = fecha(t), fila = el('article', 'cx-ev' + (t.completada ? ' es-hecha' : '') + (!t.sin_hora && d < ahora && !sigue ? ' ya-paso' : '') + (sigue ? ' es-sigue' : ''));
    const cuerpo = el('div', 'cx-ev__cuerpo'), b = boton('cx-ev__abrir', null, () => ag.abrir(t.id)), txt = el('span', 'cx-fila__txt');
    txt.append(el('strong', '', t.titulo || 'Tarea'));
    const quien = junto(nombrePropio(t.persona?.nombre), t.lugar?.colonia, ag.agente(t));
    if (quien) txt.append(el('span', '', quien));
    b.append(txt); const f = foto(t.lugar, 'cx-mini'); if (f) b.append(f);
    cuerpo.append(b);
    const acc = el('div', 'cx-ev__acc'), tel = String(t.persona?.wa || t.persona?.telefono || '').replace(/\D/g, '');
    if (!t.completada && /^\d{10,15}$/.test(tel) && !apagadosAg.has('whatsapp')) { const a = liga(`whatsapp.html?tel=${tel}#chats`, '', 'Chat'); a.prepend(icono('chat', 17)); acc.append(a); }
    const m = !t.completada && ruta(t.lugar);
    if (m) { const a = liga(m, '', 'Cómo llegar'); a.target = '_blank'; a.rel = 'noopener noreferrer'; a.prepend(icono('mapa', 17)); acc.append(a); }
    const h = boton('cx-ev__hecha', t.completada ? 'Completada' : 'Hecha', () => ag.hecha(t.id)); h.prepend(icono('listo', 17)); h.setAttribute('aria-pressed', String(!!t.completada)); h.title = t.completada ? 'Reabrir' : 'Marcar como hecha'; acc.append(h);
    cuerpo.append(acc);
    fila.append(el('time', '', t.sin_hora ? 'Todo el día' : hora(d)), cuerpo);
    return fila;
  }
  function pintarDia() {
    const caja = document.getElementById('cx-dia');
    if (!caja || !ag) return;
    const mio = ++turno, ahora = new Date(); elegido = elegido || ahora;
    const filas = ag.filas().filter(fecha), lunes = mas(elegido, -((elegido.getDay() + 6) % 7));
    const delDia = filas.filter(t => mismo(fecha(t), elegido)).sort((a, b) => (b.sin_hora ? 1 : 0) - (a.sin_hora ? 1 : 0) || fecha(a) - fecha(b)).map(t => ({ ...t }));
    const cab = el('div', 'cx-dia__cab'), nom = elegido.toLocaleDateString('es-MX', { weekday: 'long', day: 'numeric', month: 'long', ...(elegido.getFullYear() !== ahora.getFullYear() ? { year: 'numeric' } : {}) });
    const ir = d => { elegido = d; pintarDia(); };
    cab.append(el('h2', '', nom[0].toUpperCase() + nom.slice(1)));
    if (!mismo(elegido, ahora)) cab.append(boton('cx-hoy-btn', 'Hoy', () => ir(new Date())));
    for (const n of [-7, 7]) { const b = boton('cx-paso', null, () => ir(mas(elegido, n))); b.append(icono(n < 0 ? 'izq' : 'der')); b.setAttribute('aria-label', n < 0 ? 'Semana anterior' : 'Semana siguiente'); cab.append(b); }
    const sem = el('div', 'cx-semana');
    for (let i = 0; i < 7; i++) {
      const d = mas(lunes, i), b = boton('cx-sem', null, () => ir(d));
      b.setAttribute('aria-pressed', String(mismo(d, elegido))); b.setAttribute('aria-label', d.toLocaleDateString('es-MX', { dateStyle: 'full' }));
      if (mismo(d, ahora)) b.setAttribute('aria-current', 'date');
      if (filas.some(t => !t.completada && mismo(fecha(t), d))) b.classList.add('con-algo');
      b.append(el('span', '', DIAS[i]), el('b', '', d.getDate())); sem.append(b);
    }
    const cinta = el('div', 'cx-cinta');
    const pintar = () => {
      const esHoy = mismo(elegido, ahora), sigue = esHoy && delDia.find(t => !t.completada && !t.sin_hora && fecha(t) >= ahora), n = []; let puesta = !esHoy || !delDia.length;
      const raya = () => { const r = el('div', 'cx-ahora'); r.append(el('time', '', hora(ahora)), el('i')); n.push(r); puesta = true; };
      for (const t of delDia) { if (!puesta && !t.sin_hora && fecha(t) > ahora) raya(); n.push(evento(t, ahora, t === sigue)); }
      if (!puesta) raya();
      if (!delDia.length) { const v = el('div', 'cx-vacio'); v.append(el('strong', '', esHoy ? 'Día libre' : 'Sin actividades'), boton('cx-liga', 'Agendar algo', () => document.querySelector('.btn-new-tarea')?.click())); n.push(v); }
      cinta.replaceChildren(...n);
    };
    pintar();
    const atras = ag.filas().filter(t => !t.completada && fecha(t) && fecha(t) < inicio(ahora)).length, pie = [];
    if (atras) { const b = boton('cx-atraso', null, () => { const s = document.getElementById('tk-filtro-estado'); s.value = 'vencidas'; verDia(false); window.renderTareas?.(); }); b.append(el('span', '', `${atras.toLocaleString('es-MX')} ${atras === 1 ? 'tarea' : 'tareas'} de días anteriores`), icono('der', 18)); pie.push(b); }
    // En computadora, lo que sigue después del día elegido ocupa la columna derecha.
    const luego = filas.filter(t => !t.completada && fecha(t) >= mas(inicio(elegido < ahora ? ahora : elegido), 1)).sort((a, b) => fecha(a) - fecha(b)).slice(0, 7), lado = el('aside', 'cx-luego');
    lado.append(el('h2', '', 'Próximos días'));
    if (!luego.length) lado.append(el('p', '', 'Sin más actividades agendadas.'));
    for (const t of luego) { const b = boton('cx-luego__f', null, () => ag.abrir(t.id)); b.append(el('span', '', cuando(t, ahora)), el('strong', '', t.titulo || 'Tarea')); lado.append(b); }
    const principal = el('div', 'cx-dia__p'); principal.append(cab, sem, cinta, ...pie);
    caja.replaceChildren(principal, lado);
    if (delDia.length) completar(delDia.slice(0, 40), apagadosAg, ag.vinculos()).then(() => { if (mio === turno && !cinta.contains(document.activeElement)) pintar(); }).catch(() => {});
  }
  function pestanas() {
    const v = enDia && document.getElementById('pane-tareas')?.style.display !== 'none';
    document.getElementById('tk-tab-dia')?.classList.toggle('active', v);
    if (v) document.getElementById('tk-tab-tareas')?.classList.remove('active');
  }
  function verDia(si) {
    enDia = si;
    window.setTab?.('tareas');
    document.body.classList.toggle('cx-en-dia', si);
    const d = document.getElementById('cx-dia'), l = document.getElementById('tk-lista'), c = $('.tk-composer');
    if (d) d.hidden = !si; if (l) l.hidden = si; if (c) c.hidden = si;
    pestanas();
    if (si) pintarDia();
  }
  function agenda(fuente) {
    const primera = !ag; ag = fuente;
    if (primera) {
      const q = new URLSearchParams(location.search), otra = window.setTab;
      window.setTab = function (t) { document.body.classList.toggle('cx-en-dia', t === 'tareas' && enDia); const r = otra.apply(this, arguments); pestanas(); return r; };
      if (q.get('vista') === 'calendario') { enDia = true; const d = document.getElementById('cx-dia'); d.hidden = false; document.getElementById('tk-lista').hidden = true; $('.tk-composer').hidden = true; pintarDia(); }
      else verDia(!q.has('filtro'));
      setInterval(() => { const d = document.getElementById('cx-dia'); if (enDia && !document.hidden && d?.offsetWidth && !d.contains(document.activeElement)) pintarDia(); }, 60000);
    } else if (enDia) pintarDia();
  }

  /* ══ Chats ══ */
  const inmuebles = {}, citasHechas = new Set(), descartadas = new Set();
  let citaLista = null, apagadosChat = new Set();
  async function chat(conv) {
    const caja = document.getElementById('cx-inmueble'), crm = conv?.wa2_contactos?.contacto_crm_id;
    if (!caja || !esId(crm) || apagadosChat.has('props')) return;
    if (!(conv.id in inmuebles)) {
      const r = await pedir(`contactos_propiedades?select=propiedades(${INMUEBLE})&contacto_id=eq.${encodeURIComponent(crm)}&limit=3`);
      inmuebles[conv.id] = r.map(x => x.propiedades).filter(p => p?.id);
    }
    const ps = inmuebles[conv.id];
    if (!caja.isConnected || !ps.length) return;
    const p = ps[0], a = liga('propiedades.html?id=' + encodeURIComponent(p.id), 'cx-inmueble__a'), t = el('span', 'cx-fila__txt'), f = foto(p, 'cx-mini');
    if (f) a.append(f);
    t.append(el('strong', '', p.titulo || 'Inmueble'), el('span', '', junto(pesos(p), p.colonia, ps.length > 1 ? `y ${ps.length > 2 ? 'otros' : 'otro'} más` : '')));
    a.append(t, icono('der', 18)); caja.replaceChildren(a); caja.hidden = false;
  }
  const inmuebleDeCita = id => { const p = inmuebles[id]; return p && p.length === 1 ? p[0].id : null; };

  /* ¿Quedaron en algo? Busca la hora en los últimos mensajes y el día en ese
     mismo o en los anteriores. Solo propone: la persona revisa y guarda. */
  const SEM = ['domingo', 'lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado'];
  const MES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
  const llano = s => String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  function horaEn(s) {
    const m = /\ba las? (\d{1,2})(?:[:.](\d{2}))?\s*(?:hrs?|horas)?\s*(a\.?\s?m|p\.?\s?m|de la (?:manana|tarde|noche))?/.exec(s) || /\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?\s?m|p\.?\s?m)\b/.exec(s);
    if (!m) return null;
    let h = +m[1]; const min = +(m[2] || 0), q = m[3] || '';
    if (h > 23 || min > 59) return null;
    if (/^p|tarde|noche/.test(q)) { if (h < 12) h += 12; } else if (!q && h >= 1 && h <= 7) h += 12; else if (/^a/.test(q) && h === 12) h = 0;
    return [h, min];
  }
  function diaEn(s, base) {
    const sin = s.replace(/(?:de|por|en) la manana/g, ' ');
    if (/\bpasado manana\b/.test(sin)) return mas(base, 2);
    if (/\bhoy\b/.test(sin)) return base;
    if (/\bmanana\b/.test(sin)) return mas(base, 1);
    const f = new RegExp('\\b(\\d{1,2}) de (' + MES.join('|') + ')\\b').exec(sin);
    if (f) { const d = new Date(base.getFullYear(), MES.indexOf(f[2]), +f[1]); if (d < inicio(base)) d.setFullYear(d.getFullYear() + 1); return d; }
    const w = new RegExp('\\b(' + SEM.join('|') + ')\\b').exec(sin);
    return w ? mas(base, ((SEM.indexOf(w[1]) - base.getDay() + 7) % 7) || 7) : null;
  }
  function citaDe(msgs, ahora = new Date()) {
    const u = msgs.filter(m => m.sender !== 'sistema' && m.body).slice(-10);
    for (let i = u.length - 1; i >= 0; i--) {
      const s = llano(u[i].body);
      if (/\b(no puedo|no podre|no podria|cancel\w*|ya no|imposible|otro dia)\b/.test(s)) return null;
      const h = horaEn(s);
      if (!h) continue;
      // Propuesta nuestra sin respuesta del cliente todavía no es un acuerdo.
      if (u[i].direction === 'out' && !u.slice(i + 1).some(m => m.direction === 'in')) return null;
      for (let j = i; j >= Math.max(0, i - 4); j--) {
        const d = diaEn(llano(u[j].body), new Date(u[j].created_at));
        if (!d) continue;
        const c = new Date(d); c.setHours(h[0], h[1], 0, 0);
        return c > ahora && c < mas(ahora, 60) ? c : null;
      }
      return null;
    }
    return null;
  }
  async function cita(conv, msgs) {
    const caja = document.getElementById('cx-cita');
    if (!caja) return;
    const c = conv && !apagadosChat.has('tareas') && !(typeof W2_VENTANA_CERRADA !== 'undefined' && W2_VENTANA_CERRADA) ? citaDe(msgs) : null, llave = c && conv.id + c.getTime();
    if (!c || citasHechas.has(conv.id) || descartadas.has(llave)) { caja.hidden = true; caja.replaceChildren(); citaLista = null; return; }
    if (citaLista === llave && caja.childElementCount) return;
    citaLista = llave;
    const yo = quienSoy(), de = n => encodeURIComponent(new Date(c.getTime() + n * 60000).toISOString());
    let cerca = null;
    try { cerca = esId(yo) ? await window.brokrSb.rest(`tareas?select=titulo,contacto_id,sin_hora,fecha_entrega&or=(asignado_a.eq.${yo},and(asignado_a.is.null,user_id.eq.${yo}))&completada=not.is.true&fecha_entrega=gt.${de(-45)}&fecha_entrega=lt.${de(45)}&limit=10`) : null; } catch (_) {}
    if (citaLista !== llave || !caja.isConnected) return;
    const crm = conv.wa2_contactos?.contacto_crm_id, otras = Array.isArray(cerca) ? cerca.filter(t => !t.sin_hora) : null;
    if (crm && otras?.some(t => t.contacto_id === crm)) { caja.hidden = true; caja.replaceChildren(); return; } // ya está agendada
    const ahora = new Date(), t = el('div', 'cx-prop'), fila = el('div', 'cx-prop__acc');
    fila.append(boton('cx-boton', 'Agendar visita', () => agendar(c)), boton('cx-liga', 'Ahora no', () => { descartadas.add(llave); caja.hidden = true; caja.replaceChildren(); }));
    t.append(palabra(), el('strong', '', `${dia(c, ahora)[0].toUpperCase() + dia(c, ahora).slice(1)} a las ${hora(c)}`),
      el('span', '', !otras ? 'Revisa tu agenda antes de confirmar' : otras.length ? `Cerca de esa hora tienes: ${otras[0].titulo} (${hora(new Date(otras[0].fecha_entrega))})` : 'Sin conflictos en tu agenda'), fila);
    caja.replaceChildren(t); caja.hidden = false;
    const m = document.getElementById('w2-thread-msgs'); if (m) m.scrollTop = m.scrollHeight;
  }
  function agendar(c) {
    window.w2AbrirModalCita();
    if (!(c instanceof Date)) return;
    const dos = n => String(n).padStart(2, '0'), pon = (id, v) => { const i = document.getElementById(id); i.value = v; i.dispatchEvent(new Event('change', { bubbles: true })); };
    pon('w2-cita-fecha', `${c.getFullYear()}-${dos(c.getMonth() + 1)}-${dos(c.getDate())}`); pon('w2-cita-hora', `${dos(c.getHours())}:${dos(c.getMinutes())}`);
  }
  function citaGuardada(id) { if (!id) return; citasHechas.add(id); const c = document.getElementById('cx-cita'); if (c) { c.hidden = true; c.replaceChildren(); } }
  async function unaVez(b, f) { if (b.disabled) return; b.disabled = true; try { await f(); } finally { b.disabled = false; } }
  function opciones(b) { const c = b.closest('.w2-thread__head'), si = c.classList.toggle('cx-abierto'); b.setAttribute('aria-expanded', String(si)); }

  /* ══ Clientes: directorio alfabético con letras ══ */
  const orden = typeof Intl !== 'undefined' ? new Intl.Collator('es', { sensitivity: 'base', numeric: true }) : null;
  // Nombres que empiezan con número, signo o emoji van juntos al final.
  const letra = n => { const c = llano(n).trim()[0] || ''; return /[a-z]/.test(c) ? c.toUpperCase() : '#'; };
  function directorio(filas, buscando) {
    filas.forEach(c => { delete c._cxLetra; });
    if (buscando) return filas;
    const con = filas.map(c => ({ c, l: letra(c.nombre) })).sort((a, b) => (a.l === '#') - (b.l === '#') || orden.compare(a.c.nombre || '', b.c.nombre || ''));
    let previa = '';
    return con.map(({ c, l }) => { const r = l === previa ? c : Object.assign(Object.create(c), { _cxLetra: l }); previa = l; return r; });
  }

  /* ══ Encabezado en el celular: la acción principal y un solo «⋯» ══ */
  const CABEZAS = [
    ['.props-head__actions', '.btn-import-eb'], ['.bk-ph__actions', '.w2-topbar,#fin-btn-ticket,#fin-btn-reporte,#fin-btn-cuentas'],
    ['.page-head__row > div', '.import-btn']];
  function recoger() {
    for (const [donde, que] of CABEZAS) {
      const caja = $(donde), piezas = caja ? [...caja.querySelectorAll(que)].filter(n => n.parentElement === caja) : [];
      if (!piezas.length || $('.cx-mas', caja)) continue;
      const m = el('div', 'cx-mas'), pan = el('div', 'cx-mas__lista');
      const b = boton('cx-mas__btn', null, e => { e.stopPropagation(); const si = m.classList.toggle('es-abierto'); b.setAttribute('aria-expanded', String(si)); });
      b.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/></svg>';
      b.setAttribute('aria-label', 'Más opciones'); b.setAttribute('aria-expanded', 'false');
      piezas[0].before(m); pan.append(...piezas); m.append(b, pan);
      if ($('.page-head__row') && caja.matches('.page-head__row > div')) { const g = document.querySelectorAll('#crm-vistas .crm-gear'); pan.append(...g); }
      pan.addEventListener('click', e => { if (e.target.closest('button,a')) { m.classList.remove('es-abierto'); b.setAttribute('aria-expanded', 'false'); } });
      document.addEventListener('click', e => { if (!m.contains(e.target)) { m.classList.remove('es-abierto'); b.setAttribute('aria-expanded', 'false'); } });
    }
  }
  /* Inmuebles: Todos / Venta / Renta a la vista; es el mismo filtro de siempre. */
  function operaciones() {
    const s = document.getElementById('props-filter-op'), barra = $('.props-toolbar');
    if (!s || !barra || $('.cx-pildoras')) return;
    const g = el('div', 'cx-pildoras'); g.setAttribute('role', 'group'); g.setAttribute('aria-label', 'Operación');
    const marcar = () => [...g.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === s.value)));
    for (const [v, n] of [['', 'Todos'], ['venta', 'Venta'], ['renta', 'Renta']]) {
      const b = boton('', n, () => { s.value = v; s.dispatchEvent(new Event('change', { bubbles: true })); marcar(); }); b.dataset.v = v; g.append(b);
    }
    s.addEventListener('change', marcar); barra.after(g); marcar();
  }
  /* En pantallas táctiles, «Eliminar» aparece al tocar el mensaje. */
  document.addEventListener('click', e => {
    const b = e.target.closest?.('.w2-bubble');
    document.querySelectorAll('.cx-linea.es-tocada').forEach(x => { if (x !== b?.parentElement) x.classList.remove('es-tocada'); });
    if (b && !e.target.closest('a,button,img,audio,video')) b.parentElement.classList.toggle('es-tocada');
  });
  window.addEventListener('brokr-shell-ready', e => {
    apagadosAg = apagadosChat = new Set(e.detail?.profile?.profile?.modulos_desactivados || []);
    recoger(); operaciones();
    setTimeout(recoger, 400);
  });
  window.CecilVistas = { inicio: verInicio, repartir, agenda, verDia, chat, cita, citaDe, citaGuardada, inmuebleDeCita, agendar, unaVez, opciones, directorio };
})();
