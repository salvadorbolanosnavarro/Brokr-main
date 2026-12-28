/* Mudanza broquer.app → cecilapp.co, in a real browser with both real host names
 * intercepted locally. No real services, accounts or writes. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),assert=require('node:assert/strict');
const rollout=fs.readFileSync('ui/cecil-rollout.js','utf8');
const llegada=fs.readFileSync('ui/cecil-llegada.js','utf8');
const b64=o=>Buffer.from(JSON.stringify(o)).toString('base64url');
const jwt=sub=>b64({alg:'HS256'})+'.'+b64({sub,exp:9999999999})+'.firma';
const T1=jwt('owner');
let state={enabled:true,user_id:'owner',mudanza:true},apiCalls=0;
// Broquer page: same shell hook as production app-shell.js.
const broquer=()=>'<!doctype html><html><head><title>Broquer</title></head><body><form id="f"><input id="nombre"><button type="submit">Guardar</button></form>'+
 '<script>document.getElementById("f").addEventListener("submit",e=>e.preventDefault());</script>'+
 '<script src="/ui/cecil-rollout.js"></script><script>bkCecilRollout({api:"https://api.broquer.app",getToken:()=>localStorage.getItem("sb_token"),userId:"owner"})</script></body></html>';
// Cecil page as the builder emits it: hand-off inlined first, then a page
// script that reads the session the way app-shell.js does.
const cecil=()=>'<!doctype html><html><head><script data-cecil-llegada>'+llegada+'</script>'+
 '<script>window.__seen={token:localStorage.getItem("sb_token"),hash:location.hash,href:location.href};</script><title>Cecil</title></head><body>Cecil</body></html>';
async function routes(ctx){
 await ctx.route('**/*',route=>{
  const u=new URL(route.request().url());
  if(u.hostname==='api.broquer.app'&&u.pathname==='/ui/cecil'){apiCalls++;
   const ok=(route.request().headers().authorization||'')==='Bearer '+T1;
   return route.fulfill({status:ok?200:401,contentType:'application/json',headers:{'access-control-allow-origin':'*'},body:JSON.stringify(ok?state:{detail:'expired'})});}
  if(u.pathname==='/ui/cecil-rollout.js')return route.fulfill({contentType:'text/javascript',body:rollout});
  if(u.hostname==='broquer.app'||u.hostname==='staging.broquer.app')return route.fulfill({contentType:'text/html',body:broquer()});
  if(u.hostname==='cecilapp.co')return route.fulfill({contentType:'text/html',body:cecil()});
  return route.abort();
 });
}
async function seed(p,extra){await p.evaluate(([t,extra])=>{localStorage.clear();sessionStorage.clear();
 localStorage.setItem('sb_token',t);localStorage.setItem('sb_refresh','refresh-1');localStorage.setItem('sb_user',JSON.stringify({id:'owner',email:'o@example.com',nombre:'Dueño ñ'}));
 localStorage.setItem('sesion_activa','true');sessionStorage.setItem('sb_token',t);if(extra)localStorage.setItem('otra','1');},[T1,extra]);}
const stored=p=>p.evaluate(()=>({t:localStorage.getItem('sb_token'),r:localStorage.getItem('sb_refresh'),u:localStorage.getItem('sb_user'),s:sessionStorage.getItem('sb_token'),a:localStorage.getItem('sesion_activa')}));
(async()=>{
 const b=await chromium.launch({executablePath:process.env.BROQUER_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});let cases=0;
 try{
  const ctx=await b.newContext();await routes(ctx);const p=await ctx.newPage();

  // 1) Flag on: same page, query and hash on cecilapp.co, already signed in.
  await p.goto('https://broquer.app/propiedades.html');await seed(p);
  await p.goto('https://broquer.app/propiedades.html?id=7#ficha');
  await p.waitForURL('https://cecilapp.co/propiedades.html?id=7#ficha');
  const seen=await p.evaluate(()=>window.__seen);
  assert.equal(seen.token,T1,'session ready before page scripts');assert.equal(seen.hash,'#ficha');
  assert.ok(!seen.href.includes('cecil-sesion'),'fragment erased before page scripts');
  const c=await stored(p);assert.equal(c.t,T1);assert.equal(c.r,'refresh-1');assert.equal(c.s,T1);assert.equal(c.a,'true');
  assert.equal(JSON.parse(c.u).nombre,'Dueño ñ','UTF-8 kept');cases++;
  // Broquer forgot its copy (never reuses the refresh token Cecil will rotate).
  await ctx.route('https://broquer.app/vacio',r=>r.fulfill({contentType:'text/html',body:'<!doctype html><title>x</title>'}));
  await p.goto('https://broquer.app/vacio');const old=await stored(p);
  assert.deepEqual([old.t,old.r,old.u,old.s,old.a],[null,null,null,null,null]);cases++;
  // Back button never re-exposes the session.
  await p.goBack();assert.ok(!p.url().includes('cecil-sesion'));cases++;

  // 2) The pilot path /cecil/x.html also lands on the root page.
  await p.goto('https://broquer.app/x');await seed(p);
  await p.goto('https://broquer.app/cecil/tareas.html');await p.waitForURL('https://cecilapp.co/tareas.html');cases++;

  // 3) Flag off or not eligible: nobody moves.
  for(const s of [{enabled:true,user_id:'owner',mudanza:false},{enabled:true,user_id:'owner'},{enabled:false,user_id:'owner',mudanza:false}]){
   state=s;await p.goto('https://broquer.app/x');await seed(p);await p.goto('https://broquer.app/index.html');await p.waitForTimeout(700);
   assert.equal(new URL(p.url()).hostname,'broquer.app',JSON.stringify(s));assert.equal((await stored(p)).r,'refresh-1');cases++;}
  // Other hosts (staging, iOS app, tests) never move even with the flag on.
  state={enabled:true,user_id:'owner',mudanza:true};
  await p.goto('https://staging.broquer.app/x');await seed(p);await p.goto('https://staging.broquer.app/index.html');await p.waitForTimeout(700);
  assert.equal(new URL(p.url()).hostname,'staging.broquer.app');cases++;

  // 4) Flag turned on while a form has unsaved changes: wait until saved.
  state={enabled:true,user_id:'owner',mudanza:false};
  await p.goto('https://broquer.app/x');await seed(p);await p.goto('https://broquer.app/contactos.html');await p.waitForTimeout(500);
  await p.fill('#nombre','sin guardar');state.mudanza=true;
  const tick=()=>p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await tick();await p.waitForTimeout(600);assert.equal(new URL(p.url()).hostname,'broquer.app','unsaved changes stay');
  await p.click('button[type=submit]');await p.waitForTimeout(2800);await tick();
  await p.waitForURL('https://cecilapp.co/contactos.html');cases++;

  // 5) The receiver rejects anything that does not check out, and always erases it.
  const bad=[
   {v:1,t:T1,r:'refresh-1',u:{id:'owner'},h:'',x:Date.now()-1000},            // expired
   {v:1,t:jwt('otra-cuenta'),r:'refresh-1',u:{id:'owner'},h:'',x:Date.now()+60000}, // token of another account
   {v:2,t:T1,r:'refresh-1',u:{id:'owner'},h:'',x:Date.now()+60000},           // unknown version
   {v:1,t:'no-es-jwt',r:'refresh-1',u:{id:'owner'},h:'',x:Date.now()+60000},
   {v:1,t:T1,r:'con espacio',u:{id:'owner'},h:'',x:Date.now()+60000},
  ];
  for(const d of bad){
   await p.goto('https://cecilapp.co/x');await p.evaluate(()=>{localStorage.clear();sessionStorage.clear();});
   await p.goto('https://cecilapp.co/index.html#cecil-sesion='+b64(d));
   assert.equal(await p.evaluate(()=>localStorage.getItem('sb_token')),null,JSON.stringify(d));
   assert.equal(p.url(),'https://cecilapp.co/index.html');cases++;}
  await p.goto('https://cecilapp.co/x');await p.goto('https://cecilapp.co/index.html#cecil-sesion=%%%basura');assert.equal(p.url(),'https://cecilapp.co/index.html');cases++;
  // Another account's cached lists are dropped when a different account arrives.
  await p.goto('https://cecilapp.co/x');
  await p.evaluate(()=>{localStorage.setItem('sb_user',JSON.stringify({id:'otra'}));localStorage.setItem('brokr_contactos_cache_x','[1]');localStorage.setItem('mic_granted','1');});
  await p.goto('https://cecilapp.co/index.html#cecil-sesion='+b64({v:1,t:T1,r:'refresh-1',u:{id:'owner'},h:'',x:Date.now()+60000}));
  assert.equal(await p.evaluate(()=>localStorage.getItem('brokr_contactos_cache_x')),null);
  assert.equal(await p.evaluate(()=>localStorage.getItem('mic_granted')),'1');
  assert.equal(await p.evaluate(()=>JSON.parse(localStorage.getItem('sb_user')).id),'owner');cases++;
  await ctx.close();
 }finally{await b.close();}
 console.log(JSON.stringify({passed:true,cases,scope:'Mudanza broquer.app → cecilapp.co: hand-off, guards and receiver validation'}));
})().catch(e=>{console.error(e);process.exit(1);});
