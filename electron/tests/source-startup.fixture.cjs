'use strict';
// Opt-in smoke of the actual Main entry, including its Python bootstrap and quit.
// Run only in a disposable source copy; profile/config must be explicitly supplied.
const {app,webContents}=require('electron');
const {execFileSync}=require('node:child_process');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),http=require('node:http');
const root=path.resolve(__dirname,'../..'),profile=fs.realpathSync(process.argv[2]);
const configFlag=process.argv.indexOf('--config'),config=process.argv[configFlag+1];
assert.ok(configFlag>2 && path.isAbsolute(config),'Pass an absolute --config');
assert.ok(fs.realpathSync(config).startsWith(root+path.sep),'Configuration must belong to this source copy');
assert.ok(profile.startsWith(root+path.sep),'Profile must belong to this source copy');
app.setPath('userData',profile);app.setPath('sessionData',profile);app.setAppLogsPath(path.join(profile,'logs'));
process.env.ALLFOLD_DIAGNOSTICS_ROOT=path.join(profile,'diagnostics');
const errors=[];
let checked=false,failed=false,server,serverClosed;
function closeServer() {
  serverClosed ??= server?new Promise(resolve=>server.close(resolve)):Promise.resolve();
  return serverClosed;
}
function fail(error) {
  if(failed)return;
  failed=true;console.error(error);clearTimeout(deadline);
  // Main must drain/receive Python's terminal before will-quit sets failure status.
  void closeServer().then(()=>app.quit());
}
const startupTimedOut=()=>fail(Error('SOURCE STARTUP TIMEOUT'));
const deadline=setTimeout(startupTimedOut,45000);
async function until(read,accept) {
  for(let i=0;i<200;i++) {
    const value=await read();if(accept(value))return value;
    await new Promise(resolve=>setTimeout(resolve,50));
  }
  throw Error('Startup observation did not settle');
}
async function checkResearchWorkspaces(evaluate, initial) {
  const workspaces='/api/research/workspaces', expected={csrf_token:initial.csrf_token,repository_id:null};
  const send=(endpoint,body)=>evaluate(`fetch(${JSON.stringify(endpoint)},{
    method:"POST",headers:{"Content-Type":"application/json"},body:${JSON.stringify(JSON.stringify(body))}
  }).then(async response=>{if(!response.ok)throw Error(await response.text());return response.json();})`);
  const first=await send(workspaces,{...expected,name:'Fixture A'});
  expected.repository_id=first.repository_id;
  const second=await send(workspaces,{...expected,name:'Fixture B'});
  assert.equal(second.repository_id,first.repository_id);
  const a=first.workspace.id,b=second.workspace.id;
  assert.notEqual(a,b);

  const ids=JSON.parse(execFileSync(path.join(root,'.venv','bin','python'),['-c',`
import json,sys
from pathlib import Path
from uuid import UUID
from allfold.config import load_config
from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.paper_repository import PaperRepository
config = load_config(Path(sys.argv[1]), read_only=True)
with PaperRepository.open(config.output_dir) as repository:
    def admit(workspace_id, doi, title):
        return repository.admit_paper(UUID(workspace_id), direct_ids=ExternalIds(doi=doi),
                                      metadata=PaperMetadata(title=title)).paper.id
    shared = admit(sys.argv[2], "10.5555/smoke-shared", "Shared Paper fixture")
    assert admit(sys.argv[3], "10.5555/smoke-shared", "Shared Paper fixture") == shared
    only_a = admit(sys.argv[2], "10.5555/smoke-a", "Paper from Fixture A")
    print(json.dumps([str(shared), str(only_a)]))
`,config,a,b],{cwd:root,encoding:'utf8'}));
  await evaluate('window.uiWorkspace.refresh()');
  const picker='#research-workspace-select', index='#list-index';
  const hasOption=id=>evaluate(`[...document.querySelector(${JSON.stringify(picker)}).options].some(o=>o.value===${JSON.stringify(id)})`);
  async function select(id) {
    await until(()=>hasOption(id),Boolean);
    await evaluate(`(()=>{const select=document.querySelector(${JSON.stringify(picker)});
      select.value=${JSON.stringify(id)};select.dispatchEvent(new Event("change",{bubbles:true}));})()`);
  }
  const indexText=()=>evaluate(`document.querySelector(${JSON.stringify(index)}).textContent`);
  await select(a);
  await until(indexText,text=>text.includes('Shared Paper fixture')&&text.includes('Paper from Fixture A'));
  await select(b);
  await until(indexText,text=>text.includes('Shared Paper fixture')&&!text.includes('Paper from Fixture A'));
  assert.ok(await evaluate(`Boolean(window.paperStore.get(${JSON.stringify(ids[1])}))`),
    'Membership filtering keeps the Paper in the shared Store');

  const deleted=await send(`${workspaces}/${b}/delete`,expected);
  assert.ok(deleted.workspace.deleted_at);
  await until(()=>hasOption(b),present=>!present);
  const restored=await send(`${workspaces}/${b}/restore`,expected);
  assert.equal(restored.workspace.id,b);
  await select(b);
  await until(indexText,text=>text.includes('Shared Paper fixture')&&!text.includes('Paper from Fixture A'));
}
app.on('web-contents-created',(_event,contents)=>{
  contents.on('console-message',details=>{if(details.level==='error')errors.push(details.message);});
});
app.on('browser-window-created',(_event,window)=>{
  window.webContents.once('did-finish-load',()=>{void (async()=>{
    assert.equal(window.webContents.getURL(),'http://127.0.0.1:18767/');
    const health=await (await fetch('http://127.0.0.1:18767/api/electron/health')).json();
    assert.deepEqual(health,{runtime:'electron',connected:true});
    // Fixture-only fault injection verifies both failure exits after Python starts.
    if(process.argv.includes('--fail-after-ready'))throw Error('Intentional WF11 startup failure');
    if(process.argv.includes('--timeout-after-ready')){
      clearTimeout(deadline);setTimeout(startupTimedOut,0);return;
    }
    const evaluate=source=>window.webContents.executeJavaScript(source);
    await until(()=>evaluate('Boolean(window.allfoldWorkbench && window.allfoldDesktop && document.querySelector("#list-index"))'),Boolean);
    await evaluate('document.fonts.ready.then(()=>true)');
    const workspace=await evaluate('fetch("/api/ui/workspace").then(r=>{if(!r.ok)throw Error(r.status);return r.json();})');
    assert.equal(workspace.initialized,false);
    assert.equal(workspace.repository_id,null);
    assert.deepEqual(workspace.papers,[]);
    assert.deepEqual(workspace.sources,[]);
    const library=await evaluate('fetch("/api/ui/library").then(r=>{if(!r.ok)throw Error(r.status);return r.json();})');
    assert.deepEqual(library.library.journals,[]);
    const state=await evaluate('window.allfoldDesktop.browserState()');
    assert.equal(state.tabs.length,0);
    server=http.createServer((_request,response)=>{response.writeHead(200,{'content-type':'text/html'});response.end('<!doctype html><title>WF11 isolated Browser</title><h1>Local page</h1>');});
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    const url='http://127.0.0.1:'+server.address().port+'/article';
    const created=await evaluate('window.allfoldDesktop.browserCommand({action:"new"})');
    assert.equal(created.tabs.length,1);
    const id=created.selected;
    await evaluate(`window.allfoldDesktop.browserCommand(${JSON.stringify({action:'navigate',id,url})})`);
    const page=webContents.getAllWebContents().find(contents=>contents.getURL()===url);
    assert.ok(page,'The real BrowserRuntime must navigate its native page');
    assert.equal(await page.executeJavaScript('document.querySelector("h1").textContent'),'Local page');
    await until(()=>evaluate('Boolean(window.uiWorkspace?.ready() && document.querySelector("#research-workspace-select"))'),Boolean);
    await checkResearchWorkspaces(evaluate,workspace);
    assert.ok((await evaluate('window.allfoldDesktop.browserState()')).tabs.some(tab=>tab.id===id));
    assert.equal(page.getURL(),url);
    await evaluate(`window.allfoldDesktop.browserCommand(${JSON.stringify({action:'close',id})})`);
    await until(()=>evaluate('window.allfoldDesktop.browserState()'),value=>value.tabs.length===0);
    assert.equal(page.isDestroyed(),true);
    assert.equal((await evaluate('fetch("/api/ui/workspace").then(r=>r.json())')).initialized,true);
    assert.deepEqual((await evaluate('fetch("/api/ui/library").then(r=>r.json())')).library,library.library);
    assert.deepEqual(errors,[]);
    fs.writeFileSync(path.join(profile,'main.png'),(await window.webContents.capturePage()).toPNG());
    await closeServer();
    checked=true;app.quit();
  })().catch(fail);});
});
app.on('will-quit',event=>{
  clearTimeout(deadline);
  if(failed || !checked){
    event.preventDefault();
    void closeServer().then(()=>app.exit(1));
    return;
  }
  assert.ok(!server.listening);
  console.log('SOURCE STARTUP PASS: Main → Python health → shared Papers and Research Workspace views → BrowserRuntime → normal quit');
});
require('../src/main.cjs');
