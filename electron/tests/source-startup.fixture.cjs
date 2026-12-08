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
                                      metadata=PaperMetadata(title=title, abstract="\\n\\n".join(
                                          f"Paragraph {i}. Scientific evidence requires a clear distinction between identification and estimation."
                                          for i in range(36)))).paper.id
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
  return {workspace:b,sharedPaper:ids[0],deletedPaper:ids[1]};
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
async function checkResearchLiterature(evaluate, {workspace,sharedPaper,deletedPaper}, capture, externalURL, insertText) {
  const click=selector=>evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
  const text=selector=>evaluate(`document.querySelector(${JSON.stringify(selector)}).textContent`);
  const initialNote = [
    '# Identification strategy', '',
    'Compare identification assumptions before choosing an estimator.', '',
    '## Treatment assignment', '',
    'The propensity score is $e(x) = P(A=1 \\mid X=x)$.', '',
    '$$', '\\tau = \\mathbb{E}[Y(1)-Y(0)]', '$$', '',
    '- Assess overlap in the target population.',
    '- Record how each Paper defines the estimand.', '',
    `[Shared Paper](paper:${sharedPaper}) · [Removed Paper](paper:${deletedPaper}) · [Local reference](${externalURL})`
  ].join('\r\n').replace('## Treatment assignment\r\n\r\n', '## Treatment assignment\r\n\r');
  await evaluate('window.workspaceNavigation.go("settings",{section:"application",instant:true})');
  await until(()=>evaluate('!document.querySelector("#research-mcp-toggle").disabled'),Boolean);
  assert.equal(await text('#research-mcp-status'),'Disabled');
  await click('#research-mcp-toggle');
  await until(()=>text('#research-mcp-status'),value=>value.includes('Enabled'));
  const token=await evaluate('window.allfoldUI.request("/api/ui/mcp/access",{action:"reveal"}).then(state=>state.token)');
  assert.ok(token);
  const repository_id=await evaluate('allfoldUI.repositoryId');
  const mcpNote=(target,markdown='',operation='save')=>execFileSync(path.join(root,'.venv','bin','python'),['-c',`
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

target = json.loads(sys.argv[2])
if sys.argv[4] == "seed":
    workspace = UUID(target["workspace_id"])
    config = load_config(Path(sys.argv[1]), read_only=True)
    with PaperRepository.open(config.output_dir) as repository:
        search = repository.start_search(workspace, dict(query_type="keyword", provider="openalex",
            expression="Fixture query", issns=["0006-341X"], corpus="core", limit=None))
        row = SearchCandidate(ExternalIds(doi="10.5555/smoke-stage"), PaperMetadata(title="Staging fixture"))
        repository.save_search_batch(workspace, search, (row,), retrieved_count=1, matched_count=1)
        repository.finish_search(workspace, search, reason="exhausted")

async def save_note():
    headers = {"Authorization": "Bearer " + os.environ["ALLFOLD_SMOKE_MCP_TOKEN"]}
    async with httpx.AsyncClient(headers=headers, trust_env=False) as http:
        async with streamable_http_client("http://127.0.0.1:18767/mcp", http_client=http) as (rx, tx, _):
            async with ClientSession(rx, tx) as session:
                await session.initialize()
                if sys.argv[4] == "remove_membership":
                    paper_id = target.pop("paper_id")
                    retained = await session.call_tool("research_create_workspace", {
                        "repository_id": target["repository_id"], "name": "Shared Note fixture"})
                    assert not retained.isError, retained.content
                    request = {"records": [{"paper_id": paper_id}]}
                    second = {**target, "workspace_id": retained.structuredContent["workspace"]["id"]}
                    added = await session.call_tool("research_screen", {"target": second,
                        "request": {**request, "action": "select"}})
                    assert not added.isError and added.structuredContent["items"][0]["status"] == "selected", added.content
                    removed = await session.call_tool("research_screen", {"target": target,
                        "request": {**request, "action": "exclude"}})
                    assert not removed.isError and removed.structuredContent["items"][0]["status"] == "excluded", removed.content
                    return
                scope = "workspace_note" if "workspace_id" in target else "paper_notes"
                saved = await session.call_tool("research_read", {"request": {"scope": scope, **target}})
                assert not saved.isError, saved.content
                data = saved.structuredContent
                note = data["note"] if scope == "workspace_note" else data["items"][0]["note"]
                if sys.argv[4] == "read":
                    print(json.dumps(note["markdown"]))
                    return
                changed = await session.call_tool("research_save_note", {"target": target,
                    "update": {"revision": note["revision"], "markdown": sys.argv[3]}})
                assert not changed.isError and changed.structuredContent["outcome"] == "saved", changed.content
asyncio.run(save_note())
`,config,JSON.stringify({repository_id,...target}),markdown,operation],
  {cwd:root,stdio:'pipe',encoding:'utf8',env:{...process.env,ALLFOLD_SMOKE_MCP_TOKEN:token}});

  const tab='[data-research-tab="workspace_note"]', note='#workspace-note', article=note+' .note-reading';
  await click('#message-close');
  const editor=note+' textarea', message=note+' .note-status';
  await evaluate('window.workspaceNavigation.go("workspace",{instant:true})');
  await click(tab);
  await until(()=>text(article),value=>value==='No note yet.');
  mcpNote({workspace_id:workspace},initialNote,'seed');
  await until(()=>evaluate(`document.querySelectorAll('${article} .katex').length`),n=>n===2);
  assert.ok(await evaluate(`Boolean(document.querySelector('${article} .katex-display'))`));
  await evaluate('document.fonts.ready.then(()=>true)');
  assert.ok(await evaluate('Array.from(document.fonts).some(font=>font.family.startsWith("KaTeX") && font.status==="loaded")'));
  await capture('workspace-note');

  await click(article+' [data-paper-reference="'+deletedPaper+'"]');
  assert.equal(await text(message),'This Paper reference is unavailable.');
  assert.equal(await evaluate('document.querySelector("#research-workspace-select").value'),workspace);
  await click(note+' [data-note-edit]');
  const normalized=markdown=>markdown.replace(/\r\n?/g,'\n');
  const previous='Assess overlap in the target population.', replacement='Compare weighted estimators.';
  const offset=normalized(initialNote).indexOf(previous);
  const draft=initialNote.replace(previous,replacement);
  await evaluate(`(()=>{const field=document.querySelector(${JSON.stringify(editor)});
    field.focus();field.setSelectionRange(${offset},${offset+previous.length});})()`);
  await insertText(replacement);
  const parallelNote=initialNote.replace('Identification strategy','Identification assumptions');
  mcpNote({workspace_id:workspace},parallelNote);
  await until(()=>text(message),value=>value.includes('changed in another editor'));
  assert.deepEqual(await evaluate(`(()=>{const field=document.querySelector(${JSON.stringify(editor)});
    return [field.value,field.selectionStart,field.selectionEnd];})()`),
  [normalized(draft),offset+replacement.length,offset+replacement.length]);
  await click(note+' [data-note-save]');
  const mergeMessage=await until(()=>text(message),value=>value.includes('Review the merged Markdown')||value.includes('Resolve the conflict'));
  assert.equal(mergeMessage,'Review the merged Markdown before saving.');
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(editor)}).value`),
    normalized(draft.replace('Identification strategy','Identification assumptions')));
  assert.ok(await evaluate(`(()=>{const button=document.querySelector('${note} [data-note-save]');
    const style=getComputedStyle(button);
    return button.checkVisibility() && button.textContent==='Save' && style.color!==style.backgroundColor;
  })()`));
  await capture('workspace-note-merge');
  await click(note+' [data-note-save]');
  await until(()=>text(article),value=>value.includes('Identification assumptions')&&value.includes('Compare weighted estimators.'));
  assert.equal(JSON.parse(mcpNote({workspace_id:workspace},'','read')),
    parallelNote.replace(previous,replacement));

  await click(article+' [data-paper-reference="'+sharedPaper+'"]');
  await until(()=>text('#view-paper-title'),value=>value==='Shared Paper fixture');
  const readerTop=await evaluate(`(()=>{const reader=document.querySelector('#paper-detail');reader.scrollTop=260;return reader.scrollTop;})()`);
  assert.ok(readerTop>0);
  assert.ok(await evaluate(`(()=>{const box=document.querySelector('#paper-note-open').getBoundingClientRect();
    return document.elementFromPoint(box.x+box.width/2,box.y+box.height/2)?.id==='paper-note-open';
  })()`));
  const paperDialog='#paper-note-dialog', paperArticle=paperDialog+' .note-reading';
  await click('#paper-note-open');
  await until(()=>text(paperArticle),value=>value==='No note yet.');
  const paperNote='# Evidence from the shared Paper\n\nThe preprint records $n=120$ units.\n\n- Compare exclusion criteria.';
  mcpNote({paper_id:sharedPaper},paperNote);
  await until(()=>text(paperArticle),value=>value.includes('Evidence from the shared Paper'));
  await capture('paper-note');
  await click(paperDialog+' [data-note-edit]');
  await evaluate(`(()=>{const field=document.querySelector('${paperDialog} textarea');
    field.value += '\\n\\nCheck the formal version.';field.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  await click(paperDialog+' [data-note-save]');
  await until(()=>text(paperArticle),value=>value.includes('Check the formal version.'));
  await click(paperDialog+' [data-note-close]');
  assert.equal(await evaluate('document.querySelector("#paper-detail").scrollTop'),readerTop);
  assert.equal(await text('#view-paper-title'),'Shared Paper fixture');

  await click('#paper-note-open');
  await until(()=>text(paperArticle),value=>value.includes('Check the formal version.'));
  mcpNote({workspace_id:workspace,paper_id:sharedPaper},'','remove_membership');
  await until(()=>evaluate('document.querySelector("#paper-detail").dataset.paperId ?? null'),id=>id===null);
  assert.ok(await evaluate(`document.querySelector('${paperDialog}').open`));
  mcpNote({paper_id:sharedPaper},paperNote+'\n\nIndependent update after the Reader closed.');
  await until(()=>text(paperArticle),value=>value.includes('Independent update after the Reader closed.'));
  await capture('paper-note-detached-reader');
  await click(paperDialog+' [data-note-close]');

  await click(tab);
  const blocked=['<img src="' + externalURL + '/raw">','![Remote image](' + externalURL + '/implicit)',
    '[Unsafe](javascript:void%280%29)'].join('\n\n');
  mcpNote({workspace_id:workspace},initialNote+'\n\n'+blocked);
  await until(()=>text(article),value=>value.includes('Remote image'));
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('${article} img, ${article} a[href^="javascript:"]')].length`),0);
  await click(article+' a[target="_blank"]');
  await until(()=>Promise.resolve(webContents.getAllWebContents().some(contents=>contents.getURL()===externalURL)),Boolean);
  const browser=await evaluate('window.allfoldDesktop.browserState()');
  await evaluate(`window.allfoldDesktop.browserCommand(${JSON.stringify({action:'close',id:browser.selected})})`);
  await evaluate('window.workspaceNavigation.go("workspace",{instant:true})');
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
      const directory=name.includes('note') && process.env.ALLFOLD_NOTE_SCREENSHOTS || profile;
      fs.writeFileSync(path.join(directory,name+'.png'),(await window.webContents.capturePage()).toPNG());
    };
    const research=await checkResearchWorkspaces(evaluate,capture);
    await checkResearchLiterature(evaluate,research,capture,url+'-note',text=>window.webContents.insertText(text));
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
  console.log('SOURCE STARTUP PASS: Main → Python health → shared Papers, Research views and Notes → BrowserRuntime → normal quit');
});
require('../src/main.cjs');
