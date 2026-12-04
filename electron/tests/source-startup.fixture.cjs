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
async function checkResearchWorkspaces(evaluate, capture) {
  const dialog='#research-workspace-dialog', picker='#research-workspace-select', index='#list-index';
  const options=()=>evaluate(`Array.from(document.querySelector(${JSON.stringify(picker)}).options,
    ({text,value})=>({text,value}))`);
  const hasOption=id=>options().then(rows=>rows.some(row=>row.value===id));
  async function select(id) {
    await until(()=>hasOption(id),Boolean);
    await evaluate(`(()=>{const select=document.querySelector(${JSON.stringify(picker)});
      select.value=${JSON.stringify(id)};select.dispatchEvent(new Event("change",{bubbles:true}));})()`);
  }
  async function submit(kind, name) {
    const button=`#research-workspace-${kind}`;
    await until(()=>evaluate(`document.querySelector(${JSON.stringify(button)}).disabled`),disabled=>!disabled);
    await evaluate(`document.querySelector(${JSON.stringify(button)}).click()`);
    await until(()=>evaluate(`document.querySelector(${JSON.stringify(dialog)}).open`),Boolean);
    if(name!==undefined)await evaluate(`document.querySelector("#research-workspace-name").value=${JSON.stringify(name)}`);
    await evaluate('document.querySelector("#research-workspace-form").requestSubmit()');
    await until(()=>evaluate(`document.querySelector(${JSON.stringify(dialog)}).open`),open=>!open);
  }
  const find=label=>until(()=>options().then(rows=>rows.find(row=>row.text===label)),Boolean);
  await submit('create','Fixture A');
  const a=(await find('Fixture A')).value;
  await submit('create','Fixture B');
  const b=(await find('Fixture B')).value;
  assert.notEqual(a,b);
  await select(a);
  await submit('rename','Renamed Fixture A');
  assert.equal((await find('Renamed Fixture A')).value,a);

  const ids=JSON.parse(execFileSync(path.join(root,'.venv','bin','python'),['-c',`
import json,sys
from pathlib import Path
from uuid import UUID
from allfold.config import load_config
from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.paper_repository import PaperRepository
config = load_config(Path(sys.argv[1]), read_only=True)
assert config.output_dir.is_relative_to(Path(sys.argv[1]).parent)
with PaperRepository.open(config.output_dir) as repository:
    def admit(workspace_id, doi, title):
        return repository.admit_paper(UUID(workspace_id), direct_ids=ExternalIds(doi=doi),
                                      metadata=PaperMetadata(title=title)).paper.id
    shared = admit(sys.argv[2], "10.5555/smoke-shared", "Shared Paper fixture")
    assert admit(sys.argv[3], "10.5555/smoke-shared", "Shared Paper fixture") == shared
    only_a = admit(sys.argv[2], "10.5555/smoke-a", "Paper from Fixture A")
    documents = config.output_dir / "Documents"
    for paper in (shared, only_a):
        directory = documents / str(paper)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "smoke-remnant.txt").write_text("Synthetic managed content")
    print(json.dumps([str(shared), str(only_a), str(documents)]))
`,config,a,b],{cwd:root,encoding:'utf8'}));
  await evaluate('window.uiWorkspace.refresh()');
  const indexText=()=>evaluate(`document.querySelector(${JSON.stringify(index)}).textContent`);
  await evaluate('window.workspaceNavigation.go("library",{section:"papers",instant:true})');
  await until(indexText,text=>text.includes('Shared Paper fixture')&&text.includes('Paper from Fixture A'));
  assert.equal(await evaluate('document.querySelector("#research-workspace-select").value'),a);
  assert.equal(await evaluate('document.querySelectorAll("#list-view").length'),1);
  await evaluate('window.workspaceNavigation.go("workspace",{instant:true})');
  await select(a);
  await until(indexText,text=>text.includes('Shared Paper fixture')&&text.includes('Paper from Fixture A'));
  await select(b);
  await until(indexText,text=>text.includes('Shared Paper fixture')&&!text.includes('Paper from Fixture A'));
  assert.ok(await evaluate(`Boolean(window.paperStore.get(${JSON.stringify(ids[1])}))`),
    'Membership filtering keeps the Paper in the shared Store');

  await submit('remove');
  await until(()=>hasOption(b),present=>!present);
  const restore='button[aria-label="Restore Fixture B"]';
  await until(()=>evaluate(`Boolean(document.querySelector(${JSON.stringify(restore)}))`),Boolean);
  await evaluate(`document.querySelector(${JSON.stringify(restore)}).click()`);
  await select(b);
  await until(indexText,text=>text.includes('Shared Paper fixture')&&!text.includes('Paper from Fixture A'));
  await evaluate(`document.querySelector(${JSON.stringify(`#list-index [data-index-id="${ids[0]}"]`)}).click()`);
  await until(()=>evaluate('document.querySelector("#view-paper-title").textContent'),title=>title==='Shared Paper fixture');

  await select(a);
  await submit('remove');
  await until(()=>hasOption(a),present=>!present);
  await evaluate('document.querySelector(\'button[aria-label="Delete Renamed Fixture A"]\').click()');
  await until(()=>evaluate('document.querySelector("#paper-deletion-summary").textContent'),text=>(text.includes('Renamed Fixture A') && text.includes('1 Paper')));
  assert.ok(await evaluate('document.querySelector("#paper-deletion-trash").checked'));
  await capture('delete-workspace');
  await evaluate(`document.querySelector('input[value="permanent"]').click();document.querySelector('#paper-deletion-submit').click()`);
  await until(()=>evaluate('document.querySelector("#paper-deletion-dialog").open'),open=>!open);
  assert.ok(!fs.existsSync(path.join(ids[2],ids[1])));
  assert.ok(fs.existsSync(path.join(ids[2],ids[0],'smoke-remnant.txt')));
  await until(()=>evaluate(`!window.paperStore.get(${JSON.stringify(ids[1])})`),Boolean);
  await evaluate('window.workspaceNavigation.go("settings",{section:"data",instant:true})');
  await evaluate('document.querySelector("#delete-unreferenced-papers").click()');
  await until(()=>evaluate('document.querySelector("#paper-deletion-summary").textContent'),text=>text.includes('no unreferenced Papers'));
  await evaluate('document.querySelector("#paper-deletion-close").click()');
  await evaluate('window.workspaceNavigation.go("workspace",{instant:true})');
  await select(b);
  return b;
}
async function checkLibrarySources(evaluate, capture) {
  await evaluate('window.workspaceNavigation.go("library",{section:"sources",instant:true})');
  await until(()=>evaluate('document.querySelector("#array").checkVisibility() && document.querySelector("#library-array-status").dataset.state?.includes(":ready:")'),Boolean);
  assert.ok(await evaluate(`(()=>{
    const name=document.querySelector('#s-entities [data-entity="all"] .rhine-index-name');
    return name.clientWidth>=name.scrollWidth;
  })()`));
  await capture('sources-array');
  await evaluate('document.querySelector(\'[data-layout="grid"]\').click()');
  const card='[data-journal="platform:arxiv"]';
  await until(()=>evaluate(`document.querySelector(${JSON.stringify(card)})?.checkVisibility()`),Boolean);
  await evaluate(`document.querySelector(${JSON.stringify(card)}).click()`);
  await evaluate('document.querySelector(\'[data-sidebar-trigger="file"]\').click()');
  await until(()=>evaluate('document.querySelector("#s-source-file")?.dataset.sourceKey'),key=>key==='platform:arxiv');
  assert.ok(await evaluate('document.querySelector("#s-source-categories").checkVisibility()'));
  await capture('sources-grid');
}
async function checkResearchLiterature(evaluate, workspace, capture) {
  const click=selector=>evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
  const text=selector=>evaluate(`document.querySelector(${JSON.stringify(selector)}).textContent`);
  const initialContext={topic:'MCP fixture topic',questions:['First line\ncontinued question','Second question'],
    concepts:[{name:'Concept',terms:['multiline\r\nterm','single term'],
      database_identifiers:[{database:'Fixture: vocabulary',term_id:'T:1'}]}]};
  await evaluate('window.workspaceNavigation.go("settings",{section:"application",instant:true})');
  await until(()=>evaluate('!document.querySelector("#research-mcp-toggle").disabled'),Boolean);
  assert.equal(await text('#research-mcp-status'),'Disabled');
  await click('#research-mcp-toggle');
  await until(()=>text('#research-mcp-status'),value=>value.includes('Enabled'));
  const token=await evaluate('window.allfoldUI.request("/api/ui/mcp/access",{action:"reveal"}).then(state=>state.token)');
  assert.ok(token);
  await evaluate('window.workspaceNavigation.go("workspace",{instant:true})');
  await click('[data-research-tab="context"]');
  await until(()=>evaluate('Boolean(document.querySelector(".research-context"))'),Boolean);

  execFileSync(path.join(root,'.venv','bin','python'),['-c',`
import asyncio, json, os, sys
from pathlib import Path
from uuid import UUID
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from allfold.config import load_config
from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperMetadata, SearchCandidate
from allfold.persistence.paper_repository import PaperRepository

workspace = UUID(sys.argv[2])
config = load_config(Path(sys.argv[1]), read_only=True)
with PaperRepository.open(config.output_dir) as repository:
    target = dict(repository_id=str(repository.repository_id), workspace_id=str(workspace))
    search = repository.start_search(workspace, dict(query_type="keyword", provider="openalex",
        expression="Fixture query", issns=["0006-341X"], corpus="core", limit=None))
    row = SearchCandidate(ExternalIds(doi="10.5555/smoke-stage"), PaperMetadata(title="Staging fixture"))
    repository.save_search_batch(workspace, search, (row,), retrieved_count=1, matched_count=1)
    repository.finish_search(workspace, search, reason="exhausted")

async def context():
    headers = {"Authorization": "Bearer " + os.environ["ALLFOLD_SMOKE_MCP_TOKEN"]}
    async with httpx.AsyncClient(headers=headers, trust_env=False) as http:
        async with streamable_http_client("http://127.0.0.1:18767/mcp", http_client=http) as (rx, tx, _):
            async with ClientSession(rx, tx) as session:
                await session.initialize()
                saved = await session.call_tool("research_read", {"request": {"scope": "context", **target}})
                assert not saved.isError
                changed = await session.call_tool("research_update_context", {"target": target,
                    "update": {"revision": saved.structuredContent["revision"], "context": json.loads(sys.argv[3])}})
                assert not changed.isError
asyncio.run(context())
`,config,workspace,JSON.stringify(initialContext)],{cwd:root,stdio:'pipe',env:{...process.env,ALLFOLD_SMOKE_MCP_TOKEN:token}});
  await until(()=>text('.research-context'),value=>value.includes(initialContext.topic) && value.includes('T:1'));
  assert.equal(await evaluate('document.querySelectorAll(".research-context :is(input,textarea,[contenteditable])").length'),0);
  await capture('research-context');
  await click('[data-research-tab="literature"]');
  await click('[data-research-view="staging"]');
  await until(()=>text('#research-content'),value=>value.includes('Staging fixture'));
  await capture('research-staging');
  await click('[data-research-tab="history"]');
  await until(()=>text('#research-content'),value=>value.includes('Fixture query'));
  await click('#research-content .research-list button');
  await until(()=>text('#research-content'),value=>value.includes('Staging fixture') && value.includes('Current Results'));
  await capture('research-history');
  await click('[data-research-tab="literature"]');
  await click('[data-research-view="staging"]');
  await until(()=>text('#research-content'),value=>value.includes('Staging fixture'));
  await evaluate(`(()=>{
    const confirm=window.confirm;
    try {
      window.confirm=message=>message==='Clear Staging for this Workspace?';
      [...document.querySelectorAll('#research-content button')].find(button=>button.textContent==='Reset Staging').click();
    } finally {window.confirm=confirm;}
  })()`);
  await until(()=>text('#research-content'),value=>value.includes('No records in this view.'));
  await click('[data-research-view="reader"]');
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
    await evaluate('document.querySelector("#startup-intro button")?.click()');
    await evaluate('window.allfoldAppearance.setPreference("motion","reduce")');
    await evaluate('window.workspaceNavigation.go("workspace",{instant:true})');
    const capture=async name=>{
      fs.writeFileSync(path.join(profile,name+'.png'),(await window.webContents.capturePage()).toPNG());
    };
    const workspaceId=await checkResearchWorkspaces(evaluate,capture);
    await checkResearchLiterature(evaluate,workspaceId,capture);
    await checkLibrarySources(evaluate,capture);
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
  console.log('SOURCE STARTUP PASS: Main → Python health → shared Papers, Research views and local MCP Context → BrowserRuntime → normal quit');
});
require('../src/main.cjs');
