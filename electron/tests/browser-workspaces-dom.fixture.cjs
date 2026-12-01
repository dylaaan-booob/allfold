'use strict';
// The shipped, built index + controllers, isolated API responses and production native Browser.
const {app,BrowserWindow,ipcMain}=require('electron'),http=require('node:http'),fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {BrowserRuntime}=require('../src/browser/browser-runtime.cjs'),{installBrowserIPC}=require('../src/browser/browser-ipc.cjs');
const {fixtureDiagnostics}=require('./browser-dom-diagnostics.cjs');
const {attachBusinessSocket}=require('./business-socket.fixture.cjs');
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'allfold-browser-workspaces-'));
app.setPath('userData',temp);app.setPath('sessionData',temp);app.commandLine.appendSwitch('disable-background-networking');app.commandLine.appendSwitch('force-prefers-reduced-motion','reduce');
app.on('window-all-closed',()=>{}); // Cleanup owns the explicit success/failure exit code.
const ui=path.resolve(__dirname,'../../src/allfold/web/static/ui'),serviceId='svc_'+'a'.repeat(32),scope={scope_id:'a'.repeat(64),config_revision:'b'.repeat(64),user_state_revision:'c'.repeat(64)};
const services=[{id:serviceId,name:'Synthetic Service A',access_method:'carsi',access_url:''}];
const journals=[{name:'Synthetic Journal',issn:'0000-0001',group:'Synthetic Group',labels:'',access_service_id:serviceId}];
const cover_search={phase:'Idle',busy:false,supported:false};
const settings={config_path:'/fixture/monitor.yaml',csrf_token:'fixture',issues:[],saved_workspace:'/fixture/workspace',values:{
  name:'Synthetic Monitor',keyword_expression:'causal',from_month:'2026-01',to_month:'2026-01',output_dir:'workspace',log_level:'INFO',
  monitor_revision_exists:'1',monitor_revision_digest:'b'.repeat(64),library_revision_exists:'1',library_revision_digest:'c'.repeat(64),
  institution_name:'',institution_idp_entity_id:'',
  zotero_target:{server_id:'SyntheticServer',library_type:'user',library_id:'0',collection_key:null},
  provider_aliases:{},provider_order:['pubmed','openalex','europe_pmc','crossref','arxiv','biorxiv','medrxiv','wos'],enabled_providers:['pubmed','openalex'],
  library:{groups:['Synthetic Group'],custom_labels:[],journals,access_services:services},
}};
const paper={id:'paper-1',revision:0,observation:0,admission:{workspace:true,native:true},journal_key:'0000-0001',title:'Synthetic downloaded paper',workspace_id:'fixture-library',external_ids:{doi:'10.5555/presentation'},
  occupancy:{collection:false,download:false,local:null},collection:{status:'completed',active:false},
  download:{status:'completed',active:false,qualification:{metadata_generation:1,operation_generation:1,body_generation:2}},
  body_present:true,publication_date:'2026-10-01',status:'downloaded',metadata_present:true,excluded:false,identities:[],ordinary_dates:[],preprints:[],abstract:'Synthetic fixture only',authors:[]};
const workspace={workspace_id:'fixture-library',revision:0,observation:0,initialized:true,csrf_token:'fixture',
  sources:[{key:'0000-0001',name:journals[0].name}],papers:[paper],counts:{candidates:0,downloaded:1,trash:0}};
const library={csrf_token:'fixture',issues:[],covers:{},journal_metadata:{},
  library:settings.values.library,library_revision_exists:'1',library_revision_digest:settings.values.library_revision_digest};
let loginState={active:false,phase:'idle',resources_released:true,cancel_requested:false,finished_at:null,scope,services:services.map(service=>({...service,preparation:{status:'Not prepared'}}))};
let runActive=false;
const runInputs={keyword_expression:'causal',enabled_providers:['pubmed','wos'],from_month:'2026-01',to_month:'2026-01',journal_count:1};
const runData=()=>({snapshot:{status:runActive?'RUNNING':'FINISHED',task_id:'run-a',inputs:runInputs,
  browser_active:runActive,waiting_for_user:runActive,cancel_requested:false,resources_released:!runActive},
  progress:{stage_label:'Waiting for synthetic challenge',announcement_message:'Local fixture only'},
  current_result:null,latest_result:{availability:'not_found'},
  next_run:{available:!runActive,message:null,inputs:{...runInputs,keyword_expression:settings.values.keyword_expression}}});
const requests=[],workspaceReads={started:0,inFlight:0,lastPaperIds:[]};
const challenge=`<!doctype html><html><head><meta charset="utf-8"><style>*{box-sizing:border-box}body{margin:0;padding:10px;font:16px/1.4 sans-serif;background:#f2f5fb;color:#192942}h1{font-size:18px;margin:0 0 8px}.box{border:2px solid #4a68a0;background:white;padding:8px}label{display:block;margin:4px 0}input,button{font:inherit;min-height:30px;max-width:100%}#result{font-weight:bold}#long{height:700px;background:linear-gradient(#edf2fa,#c5d3e8)}</style></head><body><h1>Local synthetic challenge</h1><form class="box"><label><input id="human" type="checkbox"> Check square</label><label>Code <input id="code" size="5"></label><button id="verify">Verify code</button><output id="result">Waiting</output></form><div id="long">Scroll to final control</div><button id="bottom">Final control</button><p id="bottom-result"></p><script>window.fixtureLoad=crypto.randomUUID();document.cookie='synthetic_session=preserved; SameSite=Lax';document.querySelector('form').onsubmit=event=>{event.preventDefault();result.textContent=human.checked&&code.value==='42'?'Synthetic challenge complete':'Try code 42'};bottom.onclick=()=>document.getElementById('bottom-result').textContent='Clicked';</script></body></html>`;
const mimes={'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json','.woff2':'font/woff2','.ttf':'font/ttf','.otf':'font/otf','.png':'image/png','.mp4':'video/mp4'};
const server=http.createServer(async(req,res)=>{
  const url=new URL(req.url,'http://fixture'),route=url.pathname;
  if(route==='/api/business/bootstrap'){businessSocket.bootstrap(res);return;}
  if(route==='/challenge'){res.writeHead(200,{'Content-Type':'text/html'});res.end(challenge);return;}
  if(route==='/background-layout'){res.writeHead(200,{'Content-Type':'text/html'});res.end('<iframe style="width:100%;border:0" src="/checkbox-frame"></iframe>');return;}
  if(route==='/checkbox-frame'){res.writeHead(200,{'Content-Type':'text/html'});res.end('<input type="checkbox">');return;}
  if(route.startsWith('/api/')){
    let body='';for await(const chunk of req)body+=chunk;
    const submitted=body?JSON.parse(body):null;requests.push({route,body:submitted});
    if(route==='/api/login/start'){
      const workflow_id='login-a', selected=new Set(submitted.service_ids || [submitted.service_id]);
      loginState={...loginState,phase:'completed',workflow_id,
        services:loginState.services.map(service=>selected.has(service.id)
          ? {...service,preparation:{status:'Needs attention',workflow_id,reason:'first_service_incomplete'}}
          : service)};
      businessSocket.change('login','run');
    }
    if(route==='/api/ui/settings/autosave'){
      Object.assign(settings.values,submitted.changes);
      settings.values.monitor_revision_digest='d'.repeat(64);
      businessSocket.change('settings','run');
      res.writeHead(200,{'Content-Type':'application/json'});
      res.end(JSON.stringify({...settings,saved:true,outcome:'SAVED'}));return;
    }
    const data=route.startsWith('/api/login/')?loginState:route==='/api/ui/workspace'?workspace:route==='/api/ui/settings'?settings:route==='/api/ui/library'?library:
      route==='/api/ui/browser-services'?{scope,services}:route.startsWith('/api/ui/run')&&!route.endsWith('expression')?runData():
      route==='/api/ui/run-expression'?{error:null,expressions:Object.fromEntries(['pubmed','openalex','wos'].map(id=>[id,{expression:'causal',error:null}]))}:
      route==='/api/ui/library/covers/search'?cover_search:
      route.includes('/history')?{records:[]}:route.includes('/institutions')?{institutions:[]}:{};
    if(route==='/api/ui/workspace'){workspaceReads.started++;workspaceReads.inFlight++;workspaceReads.lastPaperIds=workspace.papers.map(paper=>paper.id);res.once('finish',()=>{workspaceReads.inFlight--;});}
    res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(data));return;
  }
  const relative=route==='/'?'index.html':decodeURIComponent(route.replace(/^\/static\/ui\//,'')),file=path.resolve(ui,relative);
  if(!file.startsWith(ui+path.sep)||!fs.existsSync(file)){res.writeHead(404);res.end();return;}
  res.writeHead(200,{'Content-Type':mimes[path.extname(file)]||'application/octet-stream'});fs.createReadStream(file).pipe(res);
});
const businessSocket=attachBusinessSocket(server);
let win,browser,disposeIPC,origin,tab,failed=false;const measurements=[],nativeUpdates=[];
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

  await click(contents,'#history-open');
  await ready(()=>host("!document.getElementById('history-refresh').disabled"),'History actions');
  await key(contents,'Tab');
  await focused('#history-refresh');
  await key(contents,'Tab');
  await focused('#history-close');
  await key(contents,'Escape');
  assert(await host("document.activeElement.id==='history-open'"),'History Escape lost its trigger');

  await click(contents,'#library-open');
  await click(contents,'#s-add-journal');
  await key(contents,'Tab');
  await focused('#s-dialog-actions button:first-child');
  await click(contents,'#s-dialog-actions button:first-child');
  assert(await host("document.activeElement.id==='s-add-journal'"),'Settings dialog Cancel lost its trigger');

  await click(contents,'#workspace-open');
  await host("document.getElementById('s-developer-mode').click()");
  await ready(()=>host("!document.getElementById('paper-abstract-input').disabled"),'Paper Tools action');
  await click(contents,'#paper-abstract-input');
  await contents.insertText('Fixture draft');
  await key(contents,'Tab');
  await focused('#paper-dialog-cancel');
  await key(contents,'Tab');
  await focused('#paper-dialog-save');
  await key(contents,'Tab',['shift']);
  await focused('#paper-dialog-cancel');
  await key(contents,'Escape');
  assert(await host("!document.getElementById('paper-tools-dialog').open"),'Paper Tools Escape');
  await host("document.getElementById('s-developer-mode').click()");
}
async function completeChallenge(){await page('scrollTo(0,0)');const checked=await page('human.checked');await click(tab.view.webContents,'#human');if(checked)await key(tab.view.webContents,'Space');await key(tab.view.webContents,'Tab');await key(tab.view.webContents,'Tab',['shift']);assert(await page("document.activeElement.id==='human'"),'Shift+Tab focus');await key(tab.view.webContents,'Tab');await tab.view.webContents.insertText('42');await key(tab.view.webContents,'Tab');await key(tab.view.webContents,'Enter');assert(await page("result.textContent==='Synthetic challenge complete'"),'constrained challenge did not complete');}
app.whenReady().then(async()=>{
  try{
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));origin=`http://127.0.0.1:${server.address().port}`;
    services[0].access_url=origin;
    win=new BrowserWindow({width:1200,height:800,show:false,webPreferences:{sandbox:true,contextIsolation:true,backgroundThrottling:false,partition:'browser-workspaces-host',preload:path.join(__dirname,'../src/preload/preload.cjs')}});
    browser=new BrowserRuntime({hostWindow:win,isTaskRunning:()=>loginState.active||runActive});await browser.ready;const update=browser.setPresentation.bind(browser);browser.setPresentation=value=>{nativeUpdates.push({...value});return update(value)};
    win.webContents.session.webRequest.onBeforeRequest({urls:['http://*/*','https://*/*']},(details,callback)=>callback({cancel:new URL(details.url).origin!==origin}));
    browser.sessionEvents.subscribe('beforeRequest',details=>{const url=new URL(details.url);return {cancel:['http:','https:'].includes(url.protocol)&&url.origin!==origin};});
    ipcMain.handle('cas:status',()=>({available:false,configured:false,revision:'fixture'}));disposeIPC=installBrowserIPC({ipcMain,hostWindow:win,origin,browser});await win.loadURL(origin+'/');win.show();app.focus({steal:true});win.focus();await ready(()=>Promise.resolve(win.isFocused()),'fixture Window focus');
    const windowSize=win.getSize();
    await ready(()=>host("window.uiWorkspace?.ready()&&!document.getElementById('settings-open').disabled&&!document.getElementById('library-open').disabled"),'shipped UI ready');
    assert(await host("Array.from(document.querySelectorAll('.view-nav > button .nav-label'),node=>node.textContent).join('|')==='WORKSPACE|WORKFLOWS|LIBRARY|STYLE|SETTINGS'"),'top-level navigation');
    const type=async value=>host(`Object.assign(document.getElementById('s-search'),{value:${JSON.stringify(value)}}).dispatchEvent(new Event('input'))`);
    const search=async value=>{await click(win.webContents,'#search-open');await ready(()=>host("document.activeElement.id==='s-search'"),'Quick Open focus');await type(value);};
    await click(win.webContents,'#settings-open');
    await search('Synthetic');
    for(const kind of ['Paper','Journal','Service']){
      await ready(()=>host(`Array.from(document.querySelectorAll('#workspace-search-results [role=option] small')).some(node=>node.textContent.startsWith('${kind}'))`),kind+' in global Search');
    }
    await type('> History');
    assert(await host("document.querySelectorAll('#workspace-search-results [role=option]').length===1"),'command search mixed in other results');
    await key(win.webContents,'Enter');
    await ready(()=>host("document.getElementById('history-dialog').open"),'Search runs a registered command');
    // The first response changes the centered dialog's height and Close position.
    await ready(()=>host("!document.getElementById('history-refresh').disabled"),'History response rendered before native input');
    await click(win.webContents,'#history-close');
    await ready(()=>host("!document.getElementById('history-dialog').open"),'History closed');
    await search('Synthetic Journal 0000-0001');await key(win.webContents,'Enter');
    await ready(()=>host("workspaceNavigation.current()==='library' && document.getElementById('journal-sidebar').hidden && document.getElementById('s-journal-file').dataset.journalKey==='0000-0001'"),'Journal search selects without opening Journal File');
    await host("window.addEventListener('workflow-service-selected',event=>window.selectedService=event.detail.serviceId)");
    await search('Synthetic Service A');await key(win.webContents,'Enter');
    await ready(()=>host(`workspaceNavigation.current()==='workflows'&&window.selectedService===${JSON.stringify(serviceId)}`),'service search opens Login');
    await ready(()=>host(`document.activeElement.dataset.serviceId===${JSON.stringify(serviceId)}`),'Service result focuses its Login row');
    await click(win.webContents,'#login-start');
    await ready(()=>host("document.getElementById('login-services').textContent.includes('Needs attention')"),'Login presents the Service result');
    assert(await host("!!document.querySelector('#login-services input[type=checkbox]')"),'Login exposes selection for Prepare');
    assert(requests.filter(request=>request.route==='/api/login/start').length===1,'Login did not submit one explicit task');
    await search('Synthetic downloaded paper');await key(win.webContents,'Enter');
    await ready(()=>host("workspaceNavigation.current()==='workspace'&&document.getElementById('view-paper-title').textContent==='Synthetic downloaded paper'"),'paper search opens Reader');
    await checkDialogFocus(search);
    const {renderer}=await diagnostics();
    assert(renderer.paperIds?.downloaded.includes(paper.id),'Diagnostics did not see the loaded Downloaded Paper: '+JSON.stringify(renderer));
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
    await ready(()=>host("!document.getElementById('developer-inspector').hidden && document.getElementById('developer-inspector-context').textContent==='Browser' && document.querySelector('[data-visual-group=array]').hidden"),'Browser Inspector active context');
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
    await click(win.webContents,'#history-open');await ready(()=>Promise.resolve(browser.presentation.suspended&&!browser.presentation.mounted),'History suspends native Page');
    await click(win.webContents,'#history-close');await ready(()=>Promise.resolve(!!browser.presentation.mounted),'History restores native Page');
    win.webContents.setZoomFactor(1.25);await size(windowSize[0]-60,windowSize[1]-20);rect=await measured('shipped resized Docked Tabs at zoom 1.25');
    const box=await host("document.getElementById('browser-body').getBoundingClientRect().toJSON()");
    assert(rect.x===Math.ceil(box.x*1.25) && rect.y===Math.ceil(box.y*1.25),'Host zoom incorrectly mapped native View origin');
    await page("code.value='' ");await completeChallenge();await page('scrollTo(0,0)');await capture('shipped-docked-tabs-zoom125');
    await click(win.webContents,'#browser-return');await ready(()=>host("workspaceNavigation.current()==='workspace'&&document.getElementById('view-paper-title').textContent==='Synthetic downloaded paper'"),'Browser returns to the same Paper');
    win.webContents.setZoomFactor(1);await size(...windowSize);
    await click(win.webContents,'#style-open');
    win.webContents.focus();
    await ready(()=>host('document.hasFocus()'),'Style keyboard focus belongs to the host');
    await host("document.querySelector('[data-case-id=blackout]').focus()");

    await ready(()=>host("document.querySelector('#style-preview-case img').dataset.caseImage==='blackout'"),'Style case keyboard preview');
    assert(await host("allfoldAppearance.preference('caseId')==='white' && document.querySelector('#style-preview-presets img').dataset.caseImage==='white'"),'Case preview applied or affected the Presets preview');
    await host("document.activeElement.blur()");
    await host("document.getElementById('style-title-display').scrollIntoView({block:'start'}),window.styleScroll=document.getElementById('style-content').scrollTop");
    await click(win.webContents,'#browser-open');await measured('shipped Style Focus');
    await click(win.webContents,'#browser-return');
    assert(await host("workspaceNavigation.current()==='style' && document.getElementById('style-content').scrollTop===styleScroll && document.activeElement.id==='browser-open'"),'Browser returns to the same Style position and focus');
    await search('>Discover');await key(win.webContents,'Enter');
    await ready(()=>host("workspaceNavigation.current()==='workflows' && document.activeElement.id==='discover-heading'"),'Quick Open Discover section');
    await search('>Login');await key(win.webContents,'Enter');
    await ready(()=>host("workspaceNavigation.current()==='workflows' && document.activeElement.id==='login-heading'"),'Quick Open Login section');
    assert(await host("!document.querySelector('#workflow-nav,#workflows-page [data-sidebar]') && document.getElementById('s-run').checkVisibility()"),'Workflows still changes between hidden subpages');
    await click(win.webContents,'#browser-open');await measured('shipped Login Focus');
    await click(win.webContents,'#browser-return');assert(await host("workspaceNavigation.current()==='workflows'&&document.activeElement.id==='browser-open'"),'Login page return focus');
    assert(!requests.some(request=>request.route.includes('kept-workflow')||request.route.includes('enrichment')),'Retired workflow initialized polling');
    runActive=true;
    await browser.runTask(new AbortController().signal,{workflow_id:'run-a',task_id:'query-wos',request_id:'request-run'},async()=>{
      browser.associatePage(tab,{role:'wos-query'});browser.bindTaskPage(tab);await win.reload();
      await ready(()=>host("document.getElementById('run-view').open&&!document.querySelector('.run-task-page').hidden"),'actual restored Run fullscreen');assert(await host("workspaceNavigation.current()==='workflows'"),'restored Run fullscreen did not enter Run workspace');await click(win.webContents,'.run-task-page');await measured('shipped Run fullscreen handoff');
      assert(await host("!document.getElementById('browser-pane').hidden"),'actual Run handoff did not request Run Focus host');assert(browser.selected===tab,'Run retargeted unrelated task page');await capture('shipped-run-fullscreen-handoff');
      await click(win.webContents,'#browser-return');assert(await host("document.getElementById('run-view').open&&getComputedStyle(document.getElementById('run-view')).visibility==='visible'&&document.activeElement.classList.contains('run-task-page')&&!document.getElementById('run-cancel').disabled"),'Run fullscreen return rights/focus');
      assert(tab.id===id&&tab.view.webContents.session===session&&await page('fixtureLoad')===load,'actual workspace presentation recreated native Page/Session');assert((await session.cookies.get({url:origin})).some(cookie=>cookie.name==='synthetic_session'),'actual workspace presentation lost Cookie');
      await host("allfoldAppearance.setPreference('mode','dark')");
      assert(await host(`(() => {
        const title=getComputedStyle(document.getElementById('run-title'));
        const palette=getComputedStyle(document.getElementById('run-view'));
        return title.backgroundColor===palette.backgroundColor && title.color===palette.color;
      })()`),'Fullscreen Run title must carry the palette background over its fixed artwork');
      const runUsesReadingFont="['run-title','run-stage','run-description'].every(id=>getComputedStyle(document.getElementById(id)).fontFamily===getComputedStyle(document.getElementById('paper-abstract')).fontFamily)";
      assert(await host(runUsesReadingFont),'Fullscreen Run text lost the reading font');
      await click(win.webContents,'#run-minimize');
      await ready(()=>host("uiRun.active()&&!document.getElementById('run-view').open&&!document.getElementById('run-inline').hidden"),'Run moves inline before completion');
      assert(await host(runUsesReadingFont),'Inline Run text lost the reading font');
      await click(win.webContents,'[data-monitor=expression]');
      await win.webContents.insertText(' model');
      await ready(()=>settings.values.keyword_expression.includes('model')&&
        host("uiRun.active()&&allfoldAutosave.status==='Saved'"),'Settings save while Run is active');
      assert(settings.values.keyword_expression.includes('model'),'Active Run blocked saving the new expression');
      assert(await host("document.getElementById('run-inputs').textContent.endsWith('causal')"),'Saved next inputs changed current Run display');
      assert(!requests.some(request=>request.route==='/api/ui/run/cancel'),'Minimizing sent Run cancellation');
      // Lose only the business subscription, then let the reconnect discover terminal state.
      await ready(()=>Promise.resolve(workspaceReads.inFlight===0),'Workspace reads before reconnect');
      const reads=workspaceReads.started;
      const connections=businessSocket.connections();
      businessSocket.disconnect();
      await ready(()=>host("!businessState.connected()&&uiRun.active()"),'disconnected business state with active Run');
      runActive=false;
      await ready(()=>host('businessState.connected()&&!uiRun.active()'),'Run terminal state after reconnect');
      assert(businessSocket.connections()===connections+1,'The business page opened multiple sockets while recovering');
      assert(!requests.some(request=>request.route==='/api/ui/run'&&request.body),'Reconnect replayed Start');
      businessSocket.change('run');
      await host("businessState.refresh('run')");
      assert(workspaceReads.started===reads+1,'Run termination and reconnect produced duplicate Workspace reads');
    });
    if(process.env.ALLFOLD_BROWSER_WORKSPACES_SCREENSHOTS)fs.writeFileSync(path.join(process.env.ALLFOLD_BROWSER_WORKSPACES_SCREENSHOTS,'measurements.json'),JSON.stringify(measurements,null,2)+'\n');console.log(JSON.stringify(measurements));console.log('BROWSER WORKSPACES DOM PASS');
  }catch(error){failed=true;console.error(error.stack);console.error('RECENT NATIVE UPDATES',JSON.stringify(nativeUpdates.slice(-12)));console.error('FIXTURE DIAGNOSTICS',JSON.stringify(await diagnostics()));await capture('shipped-failure');}
  finally{ipcMain.removeHandler('cas:status');disposeIPC?.();await browser?.close();win?.destroy();businessSocket.disconnect();await new Promise(resolve=>server.close(resolve));fs.rmSync(temp,{recursive:true,force:true});app.exit(failed?1:0);}
});
