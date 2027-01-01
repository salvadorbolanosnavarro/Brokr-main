/* Views shared by the canary and the staging review. No credentials or demo rows here. */
(() => {
  'use strict';
  const q = (s, root = document) => root.querySelector(s);
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };
  const action = (label, cls, onClick) => {
    const b = el('button', cls, label);
    b.type = 'button';
    b.addEventListener('click', onClick);
    return b;
  };
  const link = (href, cls, name) => {
    const a = el('a', cls, name);
    a.href = href;
    return a;
  };
  const icon = (name) => {
    const paths = {
      chat: 'M21 11a8 8 0 0 1-8 8H9l-6 3 1.6-5A9 9 0 1 1 21 11Z',
      map: 'M21 3 14 21l-3-8-8-3Z',
      arrow: 'M4 12h16m-6-6 6 6-6 6',
      left: 'm15 6-6 6 6 6', right: 'm9 6 6 6-6 6',
      home: 'M3 10 12 2l9 8v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z',
      people: 'M3 21a9 6 0 0 1 18 0ZM17 8a5 5 0 1 1-10 0 5 5 0 1 1 10 0Z',
      grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
      calendar: 'M3 5h18v16H3zM3 10h18M7 3v4m10-4v4',
      check: 'm4 12 5 5L20 6'
    };
    const n = el('span','dy-icon');
    n.setAttribute('aria-hidden','true');
    n.innerHTML = '<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="' + paths[name] + '"/></svg>';
    return n;
  };
  const fmt = (d, options) => d.toLocaleDateString('es-MX',options);
  const clock = d => d.toLocaleTimeString('es-MX',{hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
  const date = t => t.fecha_entrega ? new Date(t.fecha_entrega) : null;
  const same = (a,b) => a?.toDateString() === b.toDateString();
  const plus = (d,n) => {const x=new Date(d); x.setDate(x.getDate()+n);return x;};
  const label = (t,now) => {
    const d = date(t);
    if (!d) return 'Sin fecha';
    const day = same(d,now) ? 'Hoy' : same(d,plus(now,1)) ? 'Mañana' : fmt(d,{day:'numeric',month:'short'});
    return t.sin_hora ? day : day+' · '+clock(d);
  };
  const word = () => {
    const n=el('span','cecil-word','Cecil');
    n.append(el('small','','ia'));
    return n;
  };
  function photo(p,cls) {
    const f=p?.fotos?.[0], src=typeof f==='string'?f:f?.url;
    if (!src || !/^(https:\/\/|\/[^/]|\.\/)/i.test(src)) return null;
    const img=el('img',cls);
    img.alt='';img.decoding='async';
    img.onerror=()=>img.remove();
    img.src=window.bkFoto ? window.bkFoto(src) : src;
    return img;
  }
  const line = (...parts) => parts.filter(Boolean).join(' · ');
  const isVisit = t => /\b(visita|recorrido|mostrar|cita)\b/i.test(t.titulo || '');
  const href = t => 'tareas.html?tarea='+encodeURIComponent(t.id);
  function avatar(name) {
    const n=el('span','dy-avatar');
    if (name) n.textContent=name.trim().split(/\s+/).slice(0,2).map(x=>x[0]).join('').toUpperCase();
    else n.append(icon('calendar'));
    return n;
  }
  function taskRow(t,now) {
    const a=link(href(t),'dy-row'), info=el('div','dy-info');
    info.append(el('strong','',t.titulo || 'Tarea'),el('span','',line(t.person?.nombre,t.place?.colonia,label(t,now))));
    a.append(avatar(t.person?.nombre),info,icon('right'));
    return a;
  }
  function home(root, rows, now=new Date()) {
    const upcoming=rows.filter(t=>date(t) && (t.sin_hora ? same(date(t),now)||date(t)>now : date(t)>=now));
    const focus=upcoming[0] || rows.find(t=>!t.fecha_entrega) || rows.at(-1);
    const next=upcoming.slice(1).find(t=>!t.sin_hora && (isVisit(t)||/firma/i.test(t.titulo)));
    const rest=rows.filter(t=>t!==focus && t!==next);
    const shown=[...rest.filter(t=>!upcoming.includes(t) && t.fecha_entrega).reverse(),...rest.filter(t=>upcoming.includes(t)||!t.fecha_entrega)].slice(0,2);
    return { focus, next, shown, paint(){
      const wrap=el('section','dy-home'), title=el('header','dy-heading');
      title.append(el('h2','', 'Por decidir'),el('span','dy-count',String(shown.length+(focus?1:0))));
      wrap.append(title);
      if (focus) {
        const a=link(href(focus),'dy-focus'), img=photo(focus.place,'dy-cover');
        if (img) a.append(img);
        const cta=el('span','dy-go', isVisit(focus)?'Revisar visita':'Revisar tarea');
        cta.append(icon('arrow'));
        a.append(el('strong','',focus.titulo||'Tarea sin título'),el('span','dy-sub',line(focus.person?.nombre,label(focus,now))),cta);
        wrap.append(a);
        for (const t of shown) wrap.append(taskRow(t,now));
      } else {
        wrap.append(el('p','dy-clear','Estás al día. Tu próxima tarea aparecerá aquí.'));
      }
      if (next) {
        const a=link(href(next),'dy-upcoming'), info=el('div','dy-info');
        info.append(el('strong','',next.titulo),el('span','',line(next.person?.nombre,same(date(next),now)?'':fmt(date(next),{day:'numeric',month:'short'}))));
        a.append(el('time','',clock(date(next))),info);
        const img=photo(next.place,'dy-thumb');
        if (img) a.append(img);
        wrap.append(el('h2','dy-section','Próxima cita'),a);
      }
      const late=rows.filter(t=>date(t)&&!upcoming.includes(t)).length;
      const foot=el('div','dy-foot');
      foot.append(link('tareas.html','','Ver agenda completa'));
      if (late) foot.append(link('tareas.html?filtro=vencidas','dy-late',late+(late===1?' vencida':' vencidas')));
      wrap.append(foot);
      root.replaceChildren(wrap);
      root.closest('.design-next')?.classList.add('dy-ready');
    }};
  }

  // Fetch only links and thumbnails visible on this page. The session enforces RLS.
  const rest = path => window.brokrSb.rest(path);
  const safe = async path => { try {return await rest(path)||[];} catch {return [];} };
  const valid = id => /^[a-z0-9_-]+$/i.test(String(id||''));
  const ids = values => [...new Set(values.filter(valid))].join(',');
  const fields='id,titulo,precio,moneda,colonia,lat,lng,latitud,longitud,fotos';
  async function enrich(rows, disabled, links) {
    const list=ids(rows.map(t=>t.id));
    if (!list) return;
    const people=!disabled.has('contactos'), places=!disabled.has('props');
    const [cs,ps]=links?[[],[]]:await Promise.all(['contactos','propiedades'].map((table,i)=>
      (i?places:people)?safe('tareas_'+table+'?tarea_id=in.('+list+')&select=tarea_id,'+(i?'propiedad':'contacto')+'_id'):[]));
    for (const t of rows) {
      t.cid=t.contacto_id || links?.contactos[t.id]?.[0] || cs.find(x=>x.tarea_id===t.id)?.contacto_id;
      t.pid=t.propiedad_id || links?.propiedades[t.id]?.[0] || ps.find(x=>x.tarea_id===t.id)?.propiedad_id;
    }
    const a=ids(rows.map(t=>t.cid)), b=ids(rows.map(t=>t.pid));
    const [persons,props]=await Promise.all([
      people&&a?safe('contactos?id=in.('+a+')&select=id,nombre'+(links&&!disabled.has('whatsapp')?',wa,telefono':'')):[],
      places&&b?safe('propiedades?id=in.('+b+')&select='+fields):[]]);
    for (const t of rows) {
      t.person=persons.find(c=>c.id===t.cid);
      t.place=props.find(p=>p.id===t.pid);
    }
  }
  async function today(root,rows,disabled) {
    const view=home(root,rows.filter(t=>!t.completada).map(t=>({...t})));
    view.paint();
    await enrich([view.focus,view.next,...view.shown].filter(Boolean),disabled);
    view.paint();
  }

  function route(p) {
    const lat=p?.latitud??p?.lat, lng=p?.longitud??p?.lng;
    if (!lat || !lng || !Number.isFinite(+lat) || !Number.isFinite(+lng) || Math.abs(lat)>90 || Math.abs(lng)>180) return '';
    return 'https://www.google.com/maps/dir/?api=1&destination='+Number(lat)+','+Number(lng);
  }
  function appointment(t,open) {
    const row=el('article','dy-event'+(t.completada?' dy-done':''));
    const info=el('div','dy-event-info');
    const btn=action('','dy-event-btn',()=>open(t.id)), copy=el('div','dy-info');
    copy.append(el('strong','',t.titulo||'Tarea'));
    const more=line(t.person?.nombre,t.place?.colonia,t.agent);
    if (more) copy.append(el('span','',more));
    if (t.completada) copy.append(el('span','dy-status','Completada'));
    btn.append(copy);
    const img=photo(t.place,'dy-thumb');
    if (img) btn.append(img);
    info.append(btn);
    const actions=el('div','dy-actions');
    const phone=String(t.person?.wa||t.person?.telefono||'').replace(/\D/g,'');
    if (/^\d{10,15}$/.test(phone)) {
      const chat=link('whatsapp.html?tel='+phone+'#chats','','Chat');
      chat.prepend(icon('chat'));actions.append(chat);
    }
    const maps=route(t.place);
    if (maps) {
      const a=link(maps,'','Cómo llegar');
      a.target='_blank';a.rel='noopener noreferrer';a.prepend(icon('map'));actions.append(a);
    }
    if (actions.childElementCount) info.append(actions);
    row.append(el('time','',t.sin_hora?'Día':clock(date(t))),info);
    return row;
  }
  function timeline(root, getRows, open, hydrate, now=()=>new Date()) {
    let selected=now(), serial=0;
    const weekdays=['Lun','Mar','Mié','Jue','Vie','Sáb','Dom'];
    function draw(){
      const version=++serial, current=now(), start=plus(selected,-((selected.getDay()+6)%7));
      const rows=getRows().filter(t=>date(t)).sort((a,b)=>date(a)-date(b));
      const today=rows.filter(t=>same(date(t),selected)).map(t=>({...t}));
      const header=el('div','dy-date'), week=el('div','dy-week'), feed=el('div','dy-feed');
      const choose = d => {selected=d;draw();};
      const name=fmt(selected,{weekday:'long',day:'numeric',month:'long',...(selected.getFullYear()!==current.getFullYear()?{year:'numeric'}:{})});
      header.append(el('h2','',name[0].toUpperCase()+name.slice(1)));
      if (!same(selected,current)) header.append(action('Hoy','dy-today',()=>choose(now())));
      for (const n of [-1,1]){
        const b=action('','dy-step',()=>choose(plus(selected,7*n)));
        b.append(icon(n<0?'left':'right'));b.setAttribute('aria-label',n<0?'Semana anterior':'Semana siguiente');header.append(b);
      }
      for (let i=0;i<7;i++) {
        const d=plus(start,i), b=action('','dy-day',()=>choose(d));
        b.setAttribute('aria-pressed',String(same(d,selected)));
        b.setAttribute('aria-label',fmt(d,{dateStyle:'full'}));
        if (same(d,current)) b.setAttribute('aria-current','date');
        if (rows.some(t=>same(date(t),d))) b.classList.add('dy-has');
        b.append(el('span','',weekdays[i]),el('b','',d.getDate()));week.append(b);
      }
      const paint=()=>{
        const fragment=document.createDocumentFragment();
        let marked=false;
        function mark() {
          const n=el('div','dy-now');n.append(el('time','',clock(current)),el('span',''));
          fragment.append(n);marked=true;
        }
        for (const t of today) {
          if (!marked && same(current,selected) && !t.sin_hora && date(t)>current) mark();
          fragment.append(appointment(t,open));
        }
        if (!marked && same(current,selected) && today.length) mark();
        if (!today.length) fragment.append(el('p','dy-clear','Sin actividades para este día.'));
        feed.replaceChildren(fragment);
      };
      root.replaceChildren(header,week,feed);
      paint();
      if (today.length && hydrate) hydrate(today.slice(0,32)).then(()=>{
        if (version===serial && !feed.contains(document.activeElement)) paint();
      }).catch(()=>{});
    }
    draw();
    return draw;
  }
  let redraw, showDay=true, disabled=new Set();
  function agenda(getRows,open,links) {
    const list=q('#tk-lista');
    if (!list) return;
    if (!redraw) {
      const params=new URLSearchParams(location.search);
      showDay=!(params.has('filtro')||params.has('tarea'));
      const day=el('section','dy-timeline'), bar=el('div','dy-switch');
      const composer=q('.tk-composer');
      const setMode=(flag,refresh=true)=>{
        showDay=flag;
        list.hidden=flag;day.hidden=!flag;
        if (composer) composer.classList.toggle('dy-collapse',flag);
        bar.children[0].setAttribute('aria-pressed',String(flag));
        bar.children[1].setAttribute('aria-pressed',String(!flag));
        if (flag && refresh) redraw?.();
      };
      bar.append(action('Mi día','',()=>setMode(true)),action('Lista completa','',()=>setMode(false)));
      list.before(bar,day);
      if (composer) bar.after(composer);
      const initial=()=>getRows();
      redraw=timeline(day,initial,open,rows=>enrich(rows,disabled,links()));
      setMode(showDay,false);
      q('#tk-search')?.addEventListener('input',()=>setMode(false));
      q('.tk-toolbar')?.addEventListener('change',()=>setMode(false));
      setInterval(()=>{
        if (showDay && !document.hidden && day.offsetWidth && !day.contains(document.activeElement)) redraw();
      },60000);
    } else if (showDay) redraw();
  }
  function property(p) {
    const a=link('propiedades.html?id='+encodeURIComponent(p.id),'dy-place'),img=photo(p,'dy-thumb');
    if (img) a.append(img);
    const info=el('div','dy-info');
    info.append(el('strong','',p.titulo||'Ver inmueble'));
    const money=Number(p.precio)>0?Number(p.precio).toLocaleString('es-MX',{style:'currency',currency:/^[A-Z]{3}$/.test(p.moneda)?p.moneda:'MXN',maximumFractionDigits:0}):'';
    info.append(el('span','',line(money,p.colonia)));
    a.append(info,icon('right'));
    return a;
  }
  function schedule(title, onReview) {
    const card=el('aside','dy-schedule');
    const b=action('Revisar horario','dy-schedule-action',onReview);
    b.append(icon('right'));card.append(word(),el('strong','',title),b);
    return card;
  }
  async function conversation(root,conv,review) {
    const crm=conv.wa2_contactos?.contacto_crm_id;
    const panel=el('div','dy-context');
    root.before(panel);
    if (!disabled.has('tareas')) {
      const prompt=schedule('Agendar visita',review);
      root.after(prompt);
    }
    if (!valid(crm)||disabled.has('props')||disabled.has('contactos')) return;
    const rows=await safe('contactos_propiedades?select=propiedades('+fields+')&contacto_id=eq.'+encodeURIComponent(crm)+'&order=created_at.desc&limit=2');
    if (panel.isConnected && rows.length===1 && rows[0].propiedades?.id) panel.append(property(rows[0].propiedades));
  }
  function nav(active,off,existing) {
    const n=existing||el('nav','cp-tabbar');
    const chat=q('#cp-tab-chats-badge',n);
    const items=[['home','index','Inicio','grid'],['whatsapp','whatsapp','Chats','chat'],['tareas','tareas','Agenda','calendar'],['props','propiedades','Inmuebles','home'],['clientes','clientes','Clientes','people']];
    const links=[];
    for (const [key,page,name,symbol] of items) {
      if (off.has(key)||(key==='clientes' && off.has('contactos'))) continue;
      const a=link(page+'.html'+(key==='whatsapp'?'#chats':''),'dy-tab');
      if (key===active) a.setAttribute('aria-current','page');
      a.append(icon(symbol),el('span','',name));
      if (key==='whatsapp' && chat) a.append(chat);
      links.push(a);
    }
    n.classList.add('dy-nav');
    n.replaceChildren(...links);
    n.style.setProperty('--tabs',links.length);
    return n;
  }
  function shell(n,header,active,off) {
    disabled=off;
    const more=q('.cp-tab-more',n), account=q('.bk-design-account',header);
    if (!more||!account) return;
    more.setAttribute('aria-label','Más herramientas');
    account.before(more);
    nav(active,off,n);
  }
  function watchSlot() {
    const day=q('#w2-cita-fecha'),hour=q('#w2-cita-hora'),modal=q('#w2-modal-cita');
    if (!day || !hour || !modal || disabled.has('tareas')) return;
    let status=q('.dy-slot',modal);
    if (status) {status.textContent='';return;}
    status=el('p','dy-slot');
    status.setAttribute('role','status');
    (hour.closest('.bk-field')?.parentElement || hour).after(status);
    let sequence=0;
    async function check() {
      const stamp=++sequence, chosen=day.value+'T'+hour.value;
      status.textContent='';
      if (!day.value || !hour.value) return;
      const d=new Date(chosen);
      if (!Number.isFinite(d.getTime())) return;
      status.dataset.state='';
      try {
        const id=JSON.parse(localStorage.getItem('sb_user')||sessionStorage.getItem('sb_user')||'null')?.id;
        if (!valid(id)) return;
        const when=x=>encodeURIComponent(new Date(d.getTime()+x*60000).toISOString());
        const rows=await rest('tareas?select=id&or=(asignado_a.eq.'+id+',and(asignado_a.is.null,user_id.eq.'+id+'))&completada=not.is.true&fecha_entrega=gte.'+when(-29)+'&fecha_entrega=lt.'+when(30)+'&limit=1');
        if (stamp!==sequence || chosen!==day.value+'T'+hour.value || !Array.isArray(rows)) return;
        status.dataset.state=rows.length?'near':'ok';
        status.textContent=rows.length?'Otra tarea empieza a menos de 30 minutos de esta hora. Puedes cambiar el horario.':'Sin otras tareas que empiecen a menos de 30 minutos.';
      } catch { if (stamp===sequence && chosen===day.value+'T'+hour.value) status.textContent='No se pudo revisar tu agenda.'; }
    }
    day.addEventListener('change',check);
    hour.addEventListener('change',check);
  }
  async function loadHome(box,off) {
    try {
      const uid=JSON.parse(localStorage.getItem('sb_user') || sessionStorage.getItem('sb_user') || 'null')?.id;
      if (!valid(uid)) return false;
      const query='tareas?or=(asignado_a.eq.'+uid+',and(asignado_a.is.null,user_id.eq.'+uid+'))&select=id,titulo,fecha_entrega,sin_hora,contacto_id,propiedad_id,completada&completada=not.is.true&order=fecha_entrega.asc.nullslast&limit=1000';
      let rows;
      try { rows=await rest(query); } catch {rows=await rest(query.replace('sin_hora,',''));}
      if (!Array.isArray(rows)) return false;
      await today(box,rows,off);
      box.closest('.design-next')?.removeAttribute('aria-busy');
      return true;
    } catch {return false;}
  }
  window.addEventListener('brokr-shell-ready',e=>{
    disabled=new Set(e.detail?.profile?.profile?.modulos_desactivados||[]);
  });
  window.CecilDay={watchSlot,loadHome,home,today,timeline,agenda,shell,nav,property,conversation,schedule,word,safe};
})();
