'use strict';
// The shipped, built index + controllers, isolated API responses and production native Browser.
const {app,BrowserWindow,ipcMain}=require('electron'),http=require('node:http'),fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {BrowserRuntime}=require('../src/browser/browser-runtime.cjs'),{installBrowserIPC}=require('../src/browser/browser-ipc.cjs');
const {once}=require('node:events');
const {fixtureDiagnostics}=require('./browser-dom-diagnostics.cjs');
const {attachBusinessSocket}=require('./business-socket.fixture.cjs');
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'allfold-browser-workspaces-'));
app.setPath('userData',temp);app.setPath('sessionData',temp);app.commandLine.appendSwitch('disable-background-networking');app.commandLine.appendSwitch('force-prefers-reduced-motion','reduce');
app.on('window-all-closed',()=>{}); // Cleanup owns the explicit success/failure exit code.
const ui=path.resolve(__dirname,'../../src/allfold/web/static/ui'),serviceId='svc_'+'a'.repeat(32),scope={scope_id:'a'.repeat(64),config_revision:'b'.repeat(64),user_state_revision:'c'.repeat(64)};
const services=[{id:serviceId,name:'Synthetic Service A',access_method:'carsi',access_url:''}];
const journals=[{name:'Synthetic Journal',issn:'0000-0001',access_service_id:serviceId}];
const sourceKey='issn:0000-0001';
const sourceDirectory={items:[{
  key:sourceKey,name:journals[0].name,source_type:'journal',identity:{kind:'serial',issn:journals[0].issn},
  identifiers:[journals[0].issn],configured:true,service_id:serviceId,journal_key:journals[0].issn,paper_count:2,
}],services,revision:scope.user_state_revision,repository_id:'fixture-library',retired_access:[]};
const cover_search={phase:'Idle',busy:false,supported:false};
const settings={config_path:'/fixture/monitor.yaml',csrf_token:'fixture',issues:[],saved_workspace:'/fixture/workspace',values:{
  name:'Synthetic Monitor',output_dir:'workspace',log_level:'INFO',
  monitor_revision_exists:'1',monitor_revision_digest:'b'.repeat(64),library_revision_exists:'1',library_revision_digest:'c'.repeat(64),
  institution_name:'',institution_idp_entity_id:'',
  zotero_target:{server_id:'SyntheticServer',library_type:'user',library_id:'0',collection_key:null},
  provider_aliases:{},provider_order:['pubmed','openalex','europe_pmc','crossref','arxiv','biorxiv','medrxiv','wos'],
  library:{journals,access_services:services,sources:[],preprint_categories:{}},
}};
const paper={id:'paper-1',revision:0,observation:0,admission:{repository:true,native:true},source_key:sourceKey,source_name:'Synthetic Journal',title:'Synthetic downloaded paper',repository_id:'fixture-library',external_ids:{doi:'10.5555/presentation'},
  occupancy:{download:false,local:null},download:{status:'completed',active:false},
  body_present:true,body_generation:2,publication_date:'2026-10-01',body_acquired:true,identities:[],ordinary_dates:[],preprints:[],abstract:'Synthetic fixture only',authors:[]};
const editablePaper={...paper,id:'paper-fields',title:'Paper with editable abstract',external_ids:{doi:'10.5555/fields'},
  download:{status:'not_started',active:false},
  body_present:false,body_generation:null,body_acquired:false,abstract:null,abstract_revision:'fixture-abstract'};
const libraryOnlyPaper={...paper,id:'paper-library',title:'Paper outside this Workspace',external_ids:{doi:'10.5555/library'},source_key:'other-source'};
const workspace={repository_id:'fixture-library',revision:0,observation:0,initialized:true,csrf_token:'fixture',
  sources:[{key:sourceKey,name:journals[0].name}],papers:[paper,editablePaper,libraryOnlyPaper]};
const topic={id:'fixture-topic',name:'Synthetic research topic'};
const library={csrf_token:'fixture',issues:[],covers:{},journal_metadata:{},
  library:settings.values.library,library_revision_exists:'1',library_revision_digest:settings.values.library_revision_digest};
let loginState={active:false,phase:'idle',resources_released:true,cancel_requested:false,finished_at:null,scope,services:services.map(service=>({...service,preparation:{status:'Not prepared'}}))};
const requests=[],workspaceReads={started:0,inFlight:0,lastPaperIds:[]};
const challenge=`<!doctype html><html><head><meta charset="utf-8"><style>*{box-sizing:border-box}body{margin:0;padding:10px;font:16px/1.4 sans-serif;background:#f2f5fb;color:#192942}h1{font-size:18px;margin:0 0 8px}.box{border:2px solid #4a68a0;background:white;padding:8px}label{display:block;margin:4px 0}input,button{font:inherit;min-height:30px;max-width:100%}#result{font-weight:bold}#long{height:700px;background:linear-gradient(#edf2fa,#c5d3e8)}</style></head><body><h1>Local synthetic challenge</h1><form class="box"><label><input id="human" type="checkbox"> Check square</label><label>Code <input id="code" size="5"></label><button id="verify">Verify code</button><output id="result">Waiting</output></form><div id="long">Scroll to final control</div><button id="bottom">Final control</button><p id="bottom-result"></p><script>window.fixtureLoad=crypto.randomUUID();document.cookie='synthetic_session=preserved; SameSite=Lax';document.querySelector('form').onsubmit=event=>{event.preventDefault();result.textContent=human.checked&&code.value==='42'?'Synthetic challenge complete':'Try code 42'};bottom.onclick=()=>document.getElementById('bottom-result').textContent='Clicked';</script></body></html>`;
const mimes={'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json','.woff2':'font/woff2','.ttf':'font/ttf','.otf':'font/otf','.png':'image/png','.mp4':'video/mp4'};
const server=http.createServer(async(req,res)=>{
  const url=new URL(req.url,'http://fixture'),route=url.pathname;
  if(route==='/fixture-pending'){
    res.writeHead(200,{'Content-Type':'text/plain'});res.write('Fixture response still in flight');
    return;
  }
  if(route==='/api/business/bootstrap'){businessSocket.bootstrap(res);return;}
  if(route==='/challenge'){res.writeHead(200,{'Content-Type':'text/html'});res.end(challenge);return;}
  if(route==='/background-layout'){res.writeHead(200,{'Content-Type':'text/html'});res.end('<iframe style="width:100%;border:0" src="/checkbox-frame"></iframe>');return;}
  if(route==='/checkbox-frame'){res.writeHead(200,{'Content-Type':'text/html'});res.end('<input type="checkbox">');return;}
  if(route.startsWith('/api/')){
    let body='';for await(const chunk of req)body+=chunk;
    const submitted=body?JSON.parse(body):null;requests.push({route,body:submitted});
    if(route==='/api/login/start'){
      const workflow_id='login-a', selected=new Set(submitted.service_ids);
      loginState={...loginState,phase:'completed',workflow_id,
        services:loginState.services.map(service=>selected.has(service.id)
          ? {...service,preparation:{status:'Needs attention',workflow_id,reason:'first_service_incomplete'}}
          : service)};
      businessSocket.change('login');
    }
    if(route==='/api/ui/settings/autosave'){
      Object.assign(settings.values,submitted.changes);
      settings.values.monitor_revision_digest='d'.repeat(64);
      businessSocket.change('settings');
      res.writeHead(200,{'Content-Type':'application/json'});
      res.end(JSON.stringify({...settings,saved:true,outcome:'SAVED'}));return;
    }
    const data=route.startsWith('/api/login/')?loginState:route==='/api/ui/workspace'?workspace:route==='/api/ui/settings'?settings:route==='/api/ui/library'?library:route==='/api/ui/library/sources'?sourceDirectory:
      route==='/api/ui/browser-services'?{scope,services}:route==='/api/ui/library/covers/search'?cover_search:
      route==='/api/research/workspaces'?{repository_id:workspace.repository_id,revision:0,workspaces:[topic]}:
      route==='/api/research/workspaces/'+topic.id?{repository_id:workspace.repository_id,revision:0,workspace:topic,paper_ids:[paper.id,editablePaper.id]}:
      route.includes('/history')?{records:[]}:route.includes('/institutions')?{institutions:[]}:{};
    if(route==='/api/ui/workspace'){workspaceReads.started++;workspaceReads.inFlight++;workspaceReads.lastPaperIds=workspace.papers.map(paper=>paper.id);res.once('finish',()=>{workspaceReads.inFlight--;});}
    res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(data));return;
  }
  const relative=route==='/'?'index.html':decodeURIComponent(route.replace(/^\/static\/ui\//,'')),file=path.resolve(ui,relative);
  if(!file.startsWith(ui+path.sep)||!fs.existsSync(file)){res.writeHead(404);res.end();return;}
  res.writeHead(200,{'Content-Type':mimes[path.extname(file)]||'application/octet-stream'});fs.createReadStream(file).pipe(res);
});
const businessSocket=attachBusinessSocket(server);
let win,browser,disposeIPC,origin,tab,pendingResponse,failed=false;const measurements=[],nativeUpdates=[];
function holdFixtureResponse() {
  return new Promise((resolve,reject)=>{
    const request=http.get(origin+'/fixture-pending',{agent:false},response=>{
      const closed=new Promise(settle=>response.once('close',settle));
      response.on('error',()=>{});response.resume();
      resolve({response,closed});
    });
    request.once('error',reject);
  });
}
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms)),assert=(ok,message)=>{if(!ok)throw Error(message);};
async function evaluate(contents,code){const result=await contents.executeJavaScript(`(async()=>{try{return {ok:true,value:await (${code})}}catch(error){return {ok:false,error:String(error.stack||error)}}})()`);if(!result.ok)throw Error(result.error);return result.value;}
const host=code=>evaluate(win.webContents,code),page=code=>evaluate(tab.view.webContents,code);
const diagnostics=()=>fixtureDiagnostics(win,browser,{workspaceReads,requests});
async function ready(check,label){for(let i=0;i<240;i++){if(await check())return;await wait(25);}throw Error('Timed out '+label+'; '+JSON.stringify(await diagnostics()));}
async function click(contents,selector){app.focus({steal:true});win.focus();await ready(()=>Promise.resolve(win.isFocused()),'native input focus');await evaluate(contents,'new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');const point=await evaluate(contents,`(()=>{const element=document.querySelector(${JSON.stringify(selector)});element.scrollIntoView({block:'nearest',inline:'nearest'});const r=element.getBoundingClientRect();return {x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)}})()`),zoom=contents.getZoomFactor();contents.sendInputEvent({type:'mouseMove',x:Math.round(point.x*zoom),y:Math.round(point.y*zoom)});for(const type of ['mouseDown','mouseUp'])contents.sendInputEvent({type,button:'left',clickCount:1,x:Math.round(point.x*zoom),y:Math.round(point.y*zoom)});await wait(55);}
async function key(contents,keyCode,modifiers=[]){contents.sendInputEvent({type:'keyDown',keyCode,modifiers});if(keyCode==='Enter')contents.sendInputEvent({type:'char',keyCode:'\r',modifiers});contents.sendInputEvent({type:'keyUp',keyCode,modifiers});await wait(25);}
async function measured(label){await host('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');await ready(async()=>{const r=await host("document.getElementById('browser-body').getBoundingClientRect().toJSON()"),reported=browser.presentation.bounds;return browser.presentation.mounted&&reported&&['x','y','width','height'].every(name=>Math.abs(r[name]-reported[name])<1);},label);const value={label,window:win.getBounds(),content:win.getContentSize(),zoom:win.webContents.getZoomFactor(),viewport:tab.view.getBounds()};measurements.push(value);return value.viewport;}
async function size(width,height){win.setSize(width,height);await ready(async()=>{const actual=await host('({width:innerWidth,height:innerHeight})'),zoom=win.webContents.getZoomFactor(),content=win.getContentSize();return Math.abs(actual.width*zoom-content[0])<2&&Math.abs(actual.height*zoom-content[1])<2;},'resize');}
async function capture(name){const directory=process.env.ALLFOLD_BROWSER_WORKSPACES_SCREENSHOTS;if(!directory)return;fs.mkdirSync(directory,{recursive:true});fs.writeFileSync(path.join(directory,name+'.png'),(await win.webContents.capturePage()).toPNG());if(browser.presentation.mounted)fs.writeFileSync(path.join(directory,name+'-page.png'),(await tab.view.webContents.capturePage()).toPNG());}
async function checkDialogFocus(search){
  const contents=win.webContents;
  async function focused(selector){
    const result=await host(`(()=>{
      const element=document.activeElement, style=getComputedStyle(element);
      const dialog=element.closest('dialog');
      return {matches:element.matches(${JSON.stringify(selector)}),visible:element.matches(':focus-visible'),
        name:element.id || element.textContent,outline:style.outlineStyle,width:parseFloat(style.outlineWidth),
        ink:style.outlineColor,foreground:dialog && getComputedStyle(dialog).color,
        background:dialog && getComputedStyle(dialog).backgroundColor};
    })()`);
    assert(result.matches && result.visible && result.outline==='solid' && result.width>=2 &&
      result.ink===result.foreground && result.ink!==result.background,
      'Keyboard focus '+selector+': '+JSON.stringify(result));
  }
  await search('>');
  await key(contents,'Tab');
  for(const [palette,mode] of [['classic','light'],['classic','dark'],['flare','light']]){
    await host(`(allfoldAppearance.setPreference('palette','${palette}'),allfoldAppearance.setPreference('mode','${mode}'))`);
    await focused('#search-close');
    assert(await host(`(()=>{
      const search=document.getElementById('s-search'),option=document.getElementById(search.getAttribute('aria-activedescendant'));
      return option?.getAttribute('aria-selected')==='true' &&
        getComputedStyle(option).backgroundColor===getComputedStyle(search.closest('dialog')).color;
    })()`),'Tab changed Quick Open result selection');
    await capture('quick-open-focus-'+palette+'-'+mode);
  }
  await host("allfoldAppearance.setPreference('palette','classic')");
  await key(contents,'Tab',['shift']);
  await focused('#s-search');
  await key(contents,'Tab');
  await key(contents,'Escape');
  assert(await host("document.activeElement.id==='search-open'"),'Quick Open Escape lost its trigger');

  await click(contents,'#settings-open');
  await click(contents,'[data-sidebar-trigger="system"]');
  await click(contents,'#settings-diagnostics > summary');
  await click(contents,'#task-history-open');
  await ready(()=>host("!document.getElementById('history-refresh').disabled"),'History actions');
  await key(contents,'Tab');
  await focused('#history-refresh');
  await key(contents,'Tab');
  await focused('#history-close');
  await key(contents,'Escape');
  assert(await host("document.activeElement.id==='task-history-open'"),'Task History Escape lost its trigger');

  await click(contents,'#library-open');
  await click(contents,'#library-sources-tab');
  await click(contents,'#s-add-journal');
  await ready(()=>host("document.getElementById('s-dialog').open"),'Add Source dialog');
  await host("document.querySelector('#s-source-search button').focus()");
  await key(contents,'Tab');
  await focused('#s-dialog-actions button:first-child');
  await click(contents,'#s-dialog-actions button:first-child');
  assert(await host("document.activeElement.id==='s-add-journal'"),'Settings dialog Cancel lost its trigger');

  await click(contents,'#workspace-open');
  assert(await host("document.getElementById('paper-abstract-input').hidden"),'A Paper with acquired PDF exposed an editable abstract');
  await host("window.workspaceList.openPaper('paper-fields')");
  await ready(()=>host("document.getElementById('paper-abstract-input').checkVisibility()&&!document.getElementById('paper-abstract-input').disabled"),'missing abstract action');
  await click(contents,'#paper-abstract-input');
  await contents.insertText('Fixture draft');
  await key(contents,'Tab');
  await focused('#paper-dialog-cancel');
  await key(contents,'Tab');
  await focused('#paper-dialog-save');
  await key(contents,'Tab',['shift']);
  await focused('#paper-dialog-cancel');
  await key(contents,'Escape');
  assert(await host("!document.getElementById('paper-abstract-dialog').open"),'Abstract dialog Escape');
  await host("window.workspaceList.openPaper('paper-1')");
}
async function completeChallenge(){await page('scrollTo(0,0)');const checked=await page('human.checked');await click(tab.view.webContents,'#human');if(checked)await key(tab.view.webContents,'Space');await key(tab.view.webContents,'Tab');await key(tab.view.webContents,'Tab',['shift']);assert(await page("document.activeElement.id==='human'"),'Shift+Tab focus');await key(tab.view.webContents,'Tab');await tab.view.webContents.insertText('42');await key(tab.view.webContents,'Tab');await key(tab.view.webContents,'Enter');assert(await page("result.textContent==='Synthetic challenge complete'"),'constrained challenge did not complete');}
app.whenReady().then(async()=>{
  try{
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));origin=`http://127.0.0.1:${server.address().port}`;
    services[0].access_url=origin;
    win=new BrowserWindow({width:1200,height:800,show:false,webPreferences:{sandbox:true,contextIsolation:true,backgroundThrottling:false,partition:'browser-workspaces-host',preload:path.join(__dirname,'../src/preload/preload.cjs')}});
    browser=new BrowserRuntime({hostWindow:win,isTaskRunning:()=>loginState.active});await browser.ready;const update=browser.setPresentation.bind(browser);browser.setPresentation=value=>{nativeUpdates.push({...value});return update(value)};
    win.webContents.session.webRequest.onBeforeRequest({urls:['http://*/*','https://*/*']},(details,callback)=>callback({cancel:new URL(details.url).origin!==origin}));
    browser.sessionEvents.subscribe('beforeRequest',details=>{const url=new URL(details.url);return {cancel:['http:','https:'].includes(url.protocol)&&url.origin!==origin};});
    ipcMain.handle('cas:status',()=>({available:false,configured:false,revision:'fixture'}));disposeIPC=installBrowserIPC({ipcMain,hostWindow:win,origin,browser});await win.loadURL(origin+'/');win.show();app.focus({steal:true});win.focus();await ready(()=>Promise.resolve(win.isFocused()),'fixture Window focus');
    const windowSize=win.getSize();
    await ready(()=>host("window.uiWorkspace?.ready()&&!document.getElementById('settings-open').disabled&&!document.getElementById('library-open').disabled"),'shipped UI ready');
    assert(await host("Array.from(document.querySelectorAll('.view-nav > button .nav-label'),node=>node.textContent).join('|')==='WORKSPACE|LIBRARY|BROWSER|SETTINGS'"),'four top-level destinations');
    await ready(()=>host("document.querySelector('#research-workspace-select option[value=fixture-topic]')!==null"),'research topics loaded');
    await host("Object.assign(document.getElementById('research-workspace-select'),{value:'fixture-topic'}).dispatchEvent(new Event('change'))");
    await ready(()=>host("document.querySelector('#list-index [data-index-id=paper-1]') && !document.querySelector('#list-index [data-index-id=paper-library]')"),'workspace Paper membership loaded');
    await host("window.workspaceList.openPaper('paper-1')");
    const type=async value=>host(`Object.assign(document.getElementById('s-search'),{value:${JSON.stringify(value)}}).dispatchEvent(new Event('input'))`);
    const search=async value=>{await click(win.webContents,'#search-open');await ready(()=>host("document.activeElement.id==='s-search'"),'Quick Open focus');await type(value);};
    await click(win.webContents,'#settings-open');
    await search('Synthetic');
    for(const kind of ['Paper','Source','Service']){
      await ready(()=>host(`Array.from(document.querySelectorAll('#workspace-search-results [role=option] small')).some(node=>node.textContent.startsWith('${kind}'))`),kind+' in global Search');
    }
    await type('> Task History');
    assert(await host("document.querySelectorAll('#workspace-search-results [role=option]').length===1"),'command search mixed in other results');
    await key(win.webContents,'Enter');
    await ready(()=>host("document.getElementById('history-dialog').open"),'Search runs a registered command');
    // The first response changes the centered dialog's height and Close position.
    await ready(()=>host("!document.getElementById('history-refresh').disabled"),'History response rendered before native input');
    await click(win.webContents,'#history-close');
    await ready(()=>host("!document.getElementById('history-dialog').open"),'History closed');
    await search('Synthetic Journal 0000-0001');
    await ready(()=>host("document.querySelector('#workspace-search-results [aria-selected=true] strong')?.textContent==='Synthetic Journal'"),'matching Journal result');
    await key(win.webContents,'Enter');
    await ready(()=>host("workspaceNavigation.current()==='library' && !document.getElementById('journal-sidebar').hidden && document.getElementById('s-source-file').dataset.sourceKey==='issn:0000-0001'"),'Source search selects in the shared Source File');
    await click(win.webContents,'#s-source-papers-toggle');
    await ready(()=>host("document.querySelector('#library-papers-view #list-view') && document.getElementById('list-index').textContent.includes('Synthetic downloaded paper') && !document.getElementById('list-index').textContent.includes('Paper outside this Workspace')"),'Source File opens the canonical Paper scope');
    await click(win.webContents,'#library-papers-tab');
    await ready(()=>host("document.getElementById('list-index').textContent.includes('Paper outside this Workspace')"),'the Papers tab opens the full shared collection');
    await host("window.addEventListener('access-service-selected',event=>window.selectedService=event.detail.serviceId)");
    await search('Synthetic Service A');await key(win.webContents,'Enter');
    await ready(()=>host(`workspaceNavigation.current()==='settings'&&document.getElementById('login-main').checkVisibility()&&window.selectedService===${JSON.stringify(serviceId)}`),'service search opens Settings Access');
    await ready(()=>host(`document.activeElement.dataset.serviceId===${JSON.stringify(serviceId)}`),'Service result focuses its Login row');
    await click(win.webContents,'#login-start');
    await ready(()=>host("document.getElementById('login-services').textContent.includes('Needs attention')"),'Login presents the Service result');
    assert(await host("!!document.querySelector('#login-services input[type=checkbox]')"),'Login exposes selection for Prepare');
    assert(requests.filter(request=>request.route==='/api/login/start').length===1,'Login did not submit one explicit task');
    await search('Synthetic downloaded paper');await key(win.webContents,'Enter');
    await ready(()=>host("workspaceNavigation.current()==='workspace'&&document.getElementById('view-paper-title').textContent==='Synthetic downloaded paper'"),'paper search opens Reader');
    await search('Paper outside this Workspace');await key(win.webContents,'Enter');
    await ready(()=>host("workspaceNavigation.current()==='library' && document.querySelector('#library-papers-view #list-view') && document.getElementById('view-paper-title').textContent==='Paper outside this Workspace'"),'Quick Open locates a Library Paper through the same Reader');
    assert(await host("document.querySelectorAll('#list-view').length===1 && document.getElementById('research-workspace-select').value==='fixture-topic'"),'Library retained the active Workspace and the common LIST');
    await click(win.webContents,'#workspace-open');
    await ready(()=>host("document.querySelector('#selected-view #list-view') && document.getElementById('view-paper-title').textContent==='Synthetic downloaded paper'"),'Workspace restores its Paper scope');
    await checkDialogFocus(search);
    const {renderer}=await diagnostics();
    assert(renderer.paperIds?.includes(paper.id),'Diagnostics did not see the loaded Paper: '+JSON.stringify(renderer));
    const background=browser.createTab({present:false});await background.view.webContents.loadURL(origin+'/background-layout');
    assert(await background.view.webContents.executeJavaScript('(()=>{const frame=document.querySelector("iframe"),box=frame.contentDocument.querySelector("input"),rect=box.getBoundingClientRect();return innerWidth>0&&innerHeight>0&&frame.contentDocument.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2)===box;})()'),'background responsive checkbox has no usable viewport');
    assert(browser.selected===null&&!browser.presentation.mounted,'background layout selected or presented a Page');await browser.command({action:'close',id:background.id});
    tab=browser.createTab({present:false});await tab.view.webContents.loadURL(origin+'/challenge');const id=tab.id,session=tab.view.webContents.session,load=await page('fixtureLoad');
    const sameSite=browser.createTab({present:false});await sameSite.view.webContents.loadURL(origin+'/challenge');
    await sameSite.view.webContents.executeJavaScript("document.title='Unassigned Local Page'");
    await browser.runTask(new AbortController().signal,{workflow_id:'login-a',task_id:'prepare-a',request_id:'request-login',service_id:serviceId,service_scope:scope},
      ()=>browser.associatePage(tab,{role:'service-target'}));
    const portal=browser.createTab({present:false});
    await browser.runTask(new AbortController().signal,{workflow_id:'login-a',task_id:'carsi-a',request_id:'request-carsi'},
      ()=>browser.associatePage(portal,{role:'carsi-portal'}));
    await page("document.title='Synthetic Service Page'");
    await search('Synthetic Service Page');await key(win.webContents,'Enter');
    let rect=await measured('shipped wide Focus');
    const focusedBody=await host("document.getElementById('browser-body').getBoundingClientRect().toJSON()");
    assert(browser.selected===tab && browser.presentation.mounted===tab && rect.x===Math.ceil(focusedBody.left) && rect.y===Math.ceil(focusedBody.top) &&
      rect.x+rect.width===win.getContentSize()[0] && rect.y+rect.height===Math.floor(focusedBody.bottom),'Search did not mount the selected tab in the measured Focus viewport');
    await completeChallenge();await capture('shipped-wide-focus');
    assert(await host("!document.getElementById('browser-tabs-sidebar').hidden && document.getElementById('browser-pane').dataset.sidebarMode==='docked'"),'Browser Tabs did not open Docked by default');
    assert(browser.presentation.mounted===tab,'Docked Tabs suspended the Page');
    const groups=await host("Array.from(document.querySelectorAll('#browser-tabs details > summary'),node=>node.textContent)");
    assert(groups.join('|')==='CARSI|Synthetic Service A|Other','Tabs did not group by saved identity and role: '+groups.join('|'));
    assert(await host(`document.querySelector('#browser-tabs [data-group-key="other"] [data-page-id="${sameSite.id}"]')!==null`),'ordinary tab was classified by its URL');
    const selectedGroup=`#browser-tabs [data-service-id="${serviceId}"]`;
    await click(win.webContents,selectedGroup+' > summary');
    assert(await host(`!document.querySelector('${selectedGroup}').open`),'Service group did not collapse');
    const moving=browser.createTab({present:false,user:true},portal);
    await ready(()=>host(`document.querySelector('#browser-tabs [data-group-key="carsi"] [data-page-id="${moving.id}"] button')!==null`),'CARSI popup row');
    await host(`document.querySelector('#browser-tabs [data-page-id="${moving.id}"] button').focus()`);
    await moving.view.webContents.loadURL(origin+'/background-layout');
    await ready(()=>host(`document.activeElement===document.querySelector('${selectedGroup} > summary') && !document.querySelector('${selectedGroup}').open && document.querySelector('${selectedGroup} [data-page-id="${moving.id}"]')!==null`),'focused row enters collapsed Service group');
    assert(browser.pageAssociation(moving.id).service_id===null && browser.selected===tab,'display grouping changed native association or selection');
    await browser.command({action:'close',id:moving.id});
    await key(win.webContents,'Escape');
    assert(await host("!document.getElementById('browser-tabs-sidebar').hidden"),'Escape closed Docked Tabs');
    await click(win.webContents,'#browser-tabs-toggle');
    const closed=await measured('shipped Tabs folded');
    assert(closed.x<rect.x && closed.width>rect.width,'Docked Tabs did not resize the native View');
    await click(win.webContents,'#browser-tabs-toggle');
    await measured('shipped Docked Tabs');
    await host("document.getElementById('s-developer-mode').click()");
    await click(win.webContents,'#developer-inspector-open');
    await ready(()=>Promise.resolve(browser.presentation.suspended&&!browser.presentation.mounted),'Browser Inspector suspends native presentation');
    await host(`(()=>{
      const control=document.querySelector('[data-visual-value="workbench.sidebarMode"]');
      if(control.value!=='docked' || !control.checkVisibility() || control.disabled)throw Error('Browser cannot edit resolved Sidebar mode');
      control.value='overlay';control.dispatchEvent(new Event('change',{bubbles:true}));
    })()`);
    await ready(()=>host("!document.getElementById('developer-inspector').hidden && document.getElementById('developer-inspector-context').textContent==='Browser' && document.querySelector('[data-visual-group=array]').hidden && document.querySelector('[data-visual-group=reader]').hidden"),'Browser Inspector active context');
    assert(await host("!document.getElementById('browser-tabs-sidebar').hidden"),'Changing mode closed Browser Tabs');
    await ready(()=>Promise.resolve(browser.presentation.suspended && browser.presentation.bounds.x===closed.x),'Overlay releases Docked width while covered');
    const overlayBounds={...browser.presentation.bounds};
    assert(overlayBounds.width===closed.width,'Overlay compressed Browser content');
    await capture('shipped-overlay-inspector');
    await click(win.webContents,'#developer-inspector-close');
    await ready(()=>host("document.getElementById('developer-inspector').hidden"),'Browser Inspector closed');
    assert(browser.presentation.suspended&&!browser.presentation.mounted,'Closing Inspector resumed while Tabs still covered the Page');
    await host("document.getElementById('browser-tabs-toggle').focus()");
    await key(win.webContents,'Escape');
    const overlayClosed=await measured('shipped Overlay dismissed');
    assert(JSON.stringify(overlayClosed)===JSON.stringify(overlayBounds),'Overlay changed the central Browser rectangle');
    assert(await host("document.activeElement.id==='browser-tabs-toggle'"),'Overlay Escape did not restore trigger focus');
    await host("document.getElementById('s-developer-mode').click()");
    await click(win.webContents,'#browser-tabs-toggle');
    await measured('shipped Docked Tabs restored');
    await click(win.webContents,'#search-open');await ready(()=>Promise.resolve(browser.presentation.suspended&&!browser.presentation.mounted),'Search suspends native Page');
    await capture('shipped-quick-open');await key(win.webContents,'Escape');await ready(()=>Promise.resolve(!!browser.presentation.mounted),'Search restores native Page');
    await search('>Task History');await key(win.webContents,'Enter');
    await ready(async()=>await host("document.getElementById('history-dialog').open") && browser.presentation.suspended && !browser.presentation.mounted,'Task History suspends native Page');
    await click(win.webContents,'#history-close');await ready(()=>Promise.resolve(!!browser.presentation.mounted),'History restores native Page');
    win.webContents.setZoomFactor(1.25);await size(windowSize[0]-60,windowSize[1]-20);rect=await measured('shipped resized Docked Tabs at zoom 1.25');
    const box=await host("document.getElementById('browser-body').getBoundingClientRect().toJSON()");
    assert(rect.x===Math.ceil(box.x*1.25) && rect.y===Math.ceil(box.y*1.25),'Host zoom incorrectly mapped native View origin');
    await page("code.value='' ");await completeChallenge();await page('scrollTo(0,0)');await capture('shipped-docked-tabs-zoom125');
    await click(win.webContents,'#browser-return');await ready(()=>host("workspaceNavigation.current()==='workspace'&&document.getElementById('view-paper-title').textContent==='Synthetic downloaded paper'"),'Browser returns to the same Paper');
    win.webContents.setZoomFactor(1);await size(...windowSize);
    await search('Synthetic Journal 0000-0001');await key(win.webContents,'Enter');
    await ready(()=>host("!document.getElementById('journal-sidebar').hidden && document.getElementById('s-source-name').textContent==='Synthetic Journal'"),'Source File before opening Browser');
    await click(win.webContents,'#browser-open');await measured('Browser from Source File');
    await host("(businessState.onChange('library',()=>{window.sourceChangeReceived=true;}),true)");
    const sourceReads=()=>requests.filter(request=>request.route==='/api/ui/library/sources').length;
    const beforeSourceChange=sourceReads();
    sourceDirectory.items[0].name='Updated Synthetic Journal';
    businessSocket.change('library');
    await ready(()=>host('window.sourceChangeReceived===true'),'Library invalidation received while covered by Browser');
    assert(sourceReads()===beforeSourceChange,'A hidden Library Sources surface started a new read');
    await click(win.webContents,'#browser-return');
    await ready(()=>host("workspaceNavigation.current()==='library' && !document.getElementById('journal-sidebar').hidden && document.getElementById('s-source-file').dataset.sourceKey==='issn:0000-0001' && document.getElementById('s-source-name').textContent==='Updated Synthetic Journal'"),'Browser return refreshes the selected Source File');

    await click(win.webContents,'#settings-open');
    await click(win.webContents,'[data-settings-open="appearance"]');
    win.webContents.focus();
    await ready(()=>host('document.hasFocus()'),'Appearance keyboard focus belongs to the host');
    await host("document.querySelector('[data-case-id=blackout]').focus()");

    await ready(()=>host("document.querySelector('#style-preview-case img').dataset.caseImage==='blackout'"),'Appearance case keyboard preview');
    assert(await host("allfoldAppearance.preference('caseId')==='white' && document.querySelector('#style-preview-presets img').dataset.caseImage==='white'"),'Case preview applied or affected the Presets preview');
    await host("document.activeElement.blur()");
    await host("document.getElementById('style-title-display').scrollIntoView({block:'start'}),window.appearanceScroll=document.querySelector('.s-settings-main').scrollTop");
    await click(win.webContents,'#browser-open');await measured('Browser from Appearance');
    assert(await host("workspaceNavigation.current()==='browser' && document.getElementById('browser-open').getAttribute('aria-current')==='page'"),'Browser owns the active navigation entry');
    await click(win.webContents,'#browser-return');
    assert(await host("workspaceNavigation.current()==='settings' && document.getElementById('settings-appearance').checkVisibility() && document.querySelector('.s-settings-main').scrollTop===appearanceScroll && document.activeElement.id==='browser-open'"),'Browser returns to the same Appearance position and focus');
    await search('>Login');await key(win.webContents,'Enter');
    await ready(()=>host("workspaceNavigation.current()==='settings' && document.activeElement.id==='login-heading'"),'Quick Open Login section');
    assert(await host("document.querySelector('#s-settings #login-main').checkVisibility() && !document.querySelector('#workflow-nav,#workflows-page,#style-view,#s-run,#run-view')"),'Login is mounted in Settings Access');
    await click(win.webContents,'#browser-open');await measured('shipped Login Focus');
    await click(win.webContents,'#browser-return');assert(await host("workspaceNavigation.current()==='settings'&&document.getElementById('login-main').checkVisibility()&&document.activeElement.id==='browser-open'"),'Login return focus');
    assert(!requests.some(request=>request.route.includes('kept-workflow')||request.route.includes('enrichment')),'Retired workflow initialized polling');
    await browser.runTask(new AbortController().signal,
      {workflow_id:'fixture-wos',task_id:'query-wos',request_id:'request-wos'}, async()=>{
        browser.associatePage(tab,{role:'wos-query'});browser.bindTaskPage(tab);
        assert(await host("allfoldWorkbench.showTaskPage({workflowId:'fixture-wos'})"),'WoS task page unavailable');
        await measured('shipped WoS task handoff');
        assert(browser.selected===tab,'WoS handoff retargeted an unrelated page');
        await click(win.webContents,'#browser-return');
        assert(await host("workspaceNavigation.current()==='settings'&&document.getElementById('login-main').checkVisibility()"),'WoS handoff did not return to Login');
        assert(tab.id===id&&tab.view.webContents.session===session&&await page('fixtureLoad')===load,'Browser handoff recreated Page/Session');
        assert((await session.cookies.get({url:origin})).some(cookie=>cookie.name==='synthetic_session'),'Browser handoff lost Cookie');
    });
    assert(!requests.some(request=>request.route.startsWith('/api/ui/run')),'Renderer contacted retired Monitor routes');
    if(process.env.ALLFOLD_BROWSER_WORKSPACES_SCREENSHOTS)fs.writeFileSync(path.join(process.env.ALLFOLD_BROWSER_WORKSPACES_SCREENSHOTS,'measurements.json'),JSON.stringify(measurements,null,2)+'\n');
    console.log(JSON.stringify(measurements));
    // Keep a fixture-owned response open across teardown even after the renderer exits.
    pendingResponse=await holdFixtureResponse();
    assert(!pendingResponse.response.complete,'Cleanup regression requires an unfinished HTTP response');
  }catch(error){failed=true;console.error(error.stack);console.error('RECENT NATIVE UPDATES',JSON.stringify(nativeUpdates.slice(-12)));console.error('FIXTURE DIAGNOSTICS',JSON.stringify(await diagnostics()));await capture('shipped-failure');}
  finally{
    try {
      ipcMain.removeHandler('cas:status');disposeIPC?.();
      console.log('BROWSER WORKSPACES CLOSING RUNTIME');
      await browser?.close();
      win?.destroy();
      console.log('BROWSER WORKSPACES CLOSING SOCKETS');
      businessSocket.disconnect();
      const closed=once(server,'close');
      server.close();
      // BrowserRuntime and the renderer have released their resources.
      // The fixture still owns the HTTP response deliberately held open above.
      server.closeAllConnections();
      await closed;
      await pendingResponse?.closed;
      console.log('BROWSER WORKSPACES SOCKETS CLOSED');
      fs.rmSync(temp,{recursive:true,force:true});
      if(!failed)console.log('BROWSER WORKSPACES DOM PASS');
    } catch(error) {
      failed=true;console.error(error.stack);
    }
    app.exit(failed?1:0);
  }
});
