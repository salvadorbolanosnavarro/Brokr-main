/* ui/cecil-rollout.js inside Cecil's iOS app (capacitor://localhost, Cecil build):
 * no badge, no eligibility request, no redirect. On any other Capacitor page
 * (no Cecil marker) the pilot still runs. No browser, no real services. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('ui/cecil-rollout.js','utf8');
async function run({protocol,cecilPage}){
  const calls={fetch:0,replace:[],assign:[],appended:0};
  const doc={
    querySelector:sel=>sel==='script[data-cecil-llegada]'&&cecilPage?{}:null,
    getElementById:()=>null,addEventListener(){},hidden:false,
    createElement:()=>({setAttribute(){},append(){},style:{}}),
    head:{append(){calls.appended++},appendChild(){calls.appended++}},body:{append(){calls.appended++}},
  };
  const location={protocol,hostname:'localhost',pathname:'/index.html',search:'',hash:'',origin:protocol+'//localhost',
    replace:u=>calls.replace.push(u),assign:u=>calls.assign.push(u)};
  const ctx={document:doc,location,window:{},URL,URLSearchParams,TextEncoder,btoa,AbortSignal,setInterval:()=>0,setTimeout:()=>0,clearTimeout(){},
    localStorage:{getItem:k=>k==='broquer-ui-cecil:owner'?'on':null,setItem(){},removeItem(){}},sessionStorage:{getItem:()=>null,removeItem(){}},
    fetch:async()=>{calls.fetch++;return {ok:true,status:200,json:async()=>({enabled:true,user_id:'owner'})};}};
  vm.runInNewContext(source,ctx);
  await ctx.window.bkCecilRollout({api:'https://api.broquer.app',getToken:()=>'token',userId:'owner'});
  return calls;
}
(async()=>{
  const nativa=await run({protocol:'capacitor:',cecilPage:true});
  assert.equal(nativa.fetch,0,'no eligibility request in the Cecil app');
  assert.deepEqual(nativa.replace,[],'no redirect in the Cecil app');
  assert.equal(nativa.appended,0,'no pilot badge in the Cecil app');
  // Same protocol without the Cecil marker (any other page): the pilot keeps working.
  const otra=await run({protocol:'capacitor:',cecilPage:false});
  assert.equal(otra.fetch,1,'pilot still checks eligibility outside the Cecil build');
  assert.deepEqual(otra.replace,['/cecil/index.html'],'pilot still honours the saved preference');
  console.log('cecil-rollout nativa: 2 casos OK');
})().catch(e=>{console.error(e);process.exit(1);});
