'use strict';
// Opt in to a real startup and shutdown through the disposable Provider launcher.
const assert=require('node:assert/strict');
const {execFile}=require('node:child_process');
const path=require('node:path');
const {app}=require('electron');
const {PROJECT_ROOT}=require('../electron/src/shared/paths.cjs');

const origin='http://127.0.0.1:18767';
const stop=new AbortController();
let checked=false;
const watchdog=setTimeout(()=>{
  checked=false;
  stop.abort();
  console.error('Research Provider startup smoke timed out');
  app.quit();
},45000);

async function request(route, options) {
  const response=await fetch(origin+route,{...options,signal:stop.signal,redirect:'error'});
  assert.ok(response.ok,route+' returned HTTP '+response.status);
  return response;
}

function runStartupCase(access, workspace) {
  const python=path.join(PROJECT_ROOT,'.venv','bin','python');
  const driver=path.join(__dirname,'research_provider_acceptance.py');
  const args=[driver,'--case','startup','--mcp-url',access.url,'--workspace',workspace,'--timeout','15'];
  return new Promise((resolve,reject)=>{
    const child=execFile(python,args,{signal:stop.signal},(error,stdout,stderr)=>{
      if(error)reject(new Error(stderr.trim() || 'Research MCP startup command failed'));
      else resolve(stdout.trim());
    });
    child.stdin.once('error',reject);
    child.stdin.end(access.token+'\n');
  });
}

async function checkStartup(window) {
  assert.equal(window.webContents.getURL(),origin+'/');
  const health=await (await request('/api/electron/health')).json();
  assert.deepEqual(health,{runtime:'electron',connected:true});
  const {token:csrf_token}=await (await request('/api/business/bootstrap')).json();
  const state=await request('/api/ui/workspace');
  const context=state.headers.get('X-Allfold-State-Context');
  await state.body?.cancel();
  assert.ok(context,'Workspace state context is missing');
  const access=await (await request('/api/ui/mcp/access',{
    method:'POST',
    headers:{'Content-Type':'application/json','X-Allfold-State-Context':context},
    body:JSON.stringify({csrf_token,action:'enable'}),
  })).json();
  assert.ok(access.url===origin+'/mcp' && access.token,'Disposable Research MCP access is missing');
  console.log(await runStartupCase(access,workspace));
  checked=true;
}

app.once('browser-window-created',(_event,window)=>{
  window.webContents.once('did-finish-load',()=>{
    void checkStartup(window).catch(error=>console.error(error.message)).finally(()=>{
      if(!stop.signal.aborted)app.quit();
    });
  });
});

app.once('will-quit',event=>{
  clearTimeout(watchdog);
  if(!checked){
    event.preventDefault();
    app.exit(1);
    return;
  }
  console.log('RESEARCH PROVIDER STARTUP SMOKE PASS');
});

const {workspace}=require('./research-provider-app.cjs');
