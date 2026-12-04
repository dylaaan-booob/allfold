'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {AsyncLocalStorage}=require('node:async_hooks');
const {randomBytes}=require('node:crypto');
const {BrowserFailure,diagnosticFor}=require('../src/browser/browser-errors.cjs');
const {readerDiagnosticFields}=require('../src/browser/pdf-clues.cjs');
const source=fs.readFileSync(path.join(__dirname,'../src/main.cjs'),'utf8');
const execute=source.slice(source.indexOf('const CONTROL_ACTIONS='),source.indexOf('async function startPython('));
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};};
function fixture(){
 const messages=[],logs=[],calls={end:0,save:0};
 const taskContext=new AsyncLocalStorage();let pageId=0;
 const context=vm.createContext({operations:new Map(),exiting:false,bridgeReady:true,randomBytes,setTimeout,clearTimeout,
  ...require('../src/shared/logging.cjs'),...require('../src/shared/recovery-summary.cjs'),...require('../src/workflows/recovery-authority.cjs'),
  require:require('node:module').createRequire(require.resolve('../src/main.cjs')),
  matchesXmuSchool:require('../src/auth/xmu-auth.cjs').matchesXmuSchool,
  operationAssociation:require('../src/browser/page-association.cjs').operationAssociation,
  log:(level,event,details)=>logs.push({level,event,...details}),AbortController,BrowserFailure,diagnosticFor,readerDiagnosticFields,
  send:message=>{messages.push(JSON.parse(JSON.stringify(message)));context.onSend?.(message);},
  browser:{tabs:new Map(),documentCurrent:()=>true,publish(){},async revokeAuthentication(){},stopAdmission(){},async close(){},
   get operation(){return taskContext.getStore();},get taskTab(){return this.operation?.taskTab;},
   async runTask(signal,association,run){try{return await taskContext.run({signal,association,taskTab:{id:++pageId}},run);}finally{calls.end++;}},
   async navigate(){return {pageId:this.taskTab.id,url:'https://example.test/preparation'};}},
  prepareService:async browser=>browser.navigate('https://example.test/preparation'),
 });
 vm.runInContext(execute,context);
 return {context,messages,logs,calls,run:(id='current')=>context.execute({id,action:'prepare_service',data:{workflow_id:'fixture'}})};
}
test('a stale cancel cannot abort another request or action', () => {
  const start = source.indexOf("else if(message.type === 'cancel') {") + "else if(message.type === 'cancel') {".length;
  const end = source.indexOf("else if(['solve_cloudflare_result'", start);
  assert.ok(start>0 && end>start,'cancel branch boundaries must exist');
  const body = source.slice(start, end).replace(/}\s*$/, '');
  const controller=new AbortController(),other=new AbortController();
  const {context}=fixture();
  context.operations.set('current',{id:'current',action:'prepare_service',controller});
  context.operations.set('other',{id:'other',action:'prepare_service',controller:other});
  for (const message of [{id: 'old', action: 'prepare_service'}, {id: 'current', action: 'other'}]) {
    context.message = message;vm.runInContext(body, context);assert.equal(controller.signal.aborted, false);
  }
  context.message = {id: 'current', action: 'prepare_service'};vm.runInContext(body, context);
  assert.equal(controller.signal.aborted,true);assert.equal(other.signal.aborted,false);
});

test('native diagnostics reset bypasses browser task and document authority and refuses active work',async()=>{
  const f=fixture();let data;
  f.context.browser.runTask=()=>{throw Error('must not begin browser work');};
  f.context.diagnosticsReset=value=>{data=value;return {available:true,scope_id:value.scope_id,token:'preview'};};
  await f.context.execute({id:'reset_preview',action:'diagnostics_reset',data:{operation:'preview',scope_id:'a'.repeat(64)}});
  assert.equal(data.operation,'preview');assert.equal(f.calls.end,0);assert.equal(f.calls.save,0);assert.equal(f.logs.length,0);
  assert.equal(f.messages[0].data.token,'preview');
  f.context.operations.set('browser',{action:'prepare_service'});
  await f.context.execute({id:'reset_busy',action:'diagnostics_reset',data:{operation:'preview'}});
  assert.equal(f.messages.at(-1).data.error,'busy');
});

test('only the native chooser supplies a local import path and inode',async()=>{
  const f=fixture(),selection=deferred();
  const selected='/Users/fixture/paper.pdf';
  f.context.window={};
  f.context.browser.runTask=()=>{throw Error('Import chooser should not dispatch Browser work');};
  f.context.dialog={showOpenDialog:()=>selection.promise};
  f.context.fs={promises:{lstat:async filename=>{
    assert.equal(filename,selected);
    return {dev:7n,ino:9007199254740993n,isFile:()=>true};
  }}};
  const asking=f.context.execute({id:'file-chooser',action:'choose_material_file',data:{path:'/forged/path'}});
  await f.context.execute({id:'duplicate-chooser',action:'choose_material_file',data:{}});
  assert.equal(f.messages.at(-1).data.outcome,'busy');
  selection.resolve({canceled:false,filePaths:[selected]});
  await asking;
  assert.deepEqual(f.messages.at(-1).data,{outcome:'selected',path:selected,identity:['7','9007199254740993']});
  assert.equal(f.context.operations.size,0);
  assert.equal(f.logs.length,0);
});

test('normal exit still settles captured resource cleanup without starting business work',{timeout:2000},async()=>{
  const f=fixture(),entered=deferred(),settled=deferred();
  f.context.exiting=true;
  f.context.browser.runTask=()=>{throw Error('exit must not create business work');};
  f.context.browser.invalidateAccess=async data=>{assert.equal(data.scope_id,'captured');entered.resolve();await settled.promise;return {closed:1};};
  const pending=f.context.execute({id:'cleanup',action:'invalidate_access',data:{scope_id:'captured'}});
  await entered.promise;
  assert.equal(f.messages.length,0);assert.equal(f.context.operations.size,1);
  await f.run('late-work');
  assert.equal(f.messages[0].data.diagnostic.code,'canceled');
  settled.resolve();await pending;
  assert.equal(f.messages[1].data.closed,1);assert.equal(f.context.operations.size,0);
  f.context.browser.releaseWorkflowPages=data=>({released:data.workflow_id==='old'});
  await f.context.execute({id:'release',action:'release_workflow_pages',data:{workflow_id:'old',task_id:'old'}});
  assert.equal(f.messages[2].data.released,true);
});

test('explicit credential writes settle through bridge ownership without browser dispatch or diagnostic payloads',{timeout:5000},async()=>{
  const f=fixture(),started=deferred(),settled=deferred();
  f.context.saveCASCredentials=async value=>{assert.equal(value.expected_revision,'missing');started.resolve();return settled.promise;};
  f.context.casErrorCode=error=>error.code;
  const pending=f.context.execute({id:'credentials',action:'cas_credentials',data:{operation:'save',expected_revision:'missing',institution_name:'厦门大学'}});
  await started.promise;
  assert.equal(f.context.operations.size,1);
  await f.run();
  assert.equal(f.context.operations.get('credentials').controller.signal.aborted,false);
  settled.resolve({ok:true,revision:'new'});await pending;
  assert.equal(f.context.operations.size,0);assert.equal(f.calls.end,1);
  assert.equal(f.messages.at(-1).data.revision,'new');
});

test('quit confirmation occurs before aborting an active task and cancelling leaves the task running',async()=>{
  const f=fixture(),confirmation=deferred();let quitHandler,quitCalls=0;
  const controller=new AbortController();
  f.context.operations.set('active',{controller});
  Object.assign(f.context,{readyToExit:false,exitApproved:false,exitCheck:null,
    window:{isDestroyed:()=>false},dialog:{},confirmConfigurationExit:()=>confirmation.promise,
    app:{on(_event,handler){quitHandler=handler;},quit(){quitCalls++;}}});
  vm.runInContext(source.slice(source.indexOf("app.on('before-quit',event=>{"),source.indexOf("app.on('window-all-closed'")),f.context);
  let prevented=false;quitHandler({preventDefault(){prevented=true;}});
  assert.equal(prevented,true);assert.equal(controller.signal.aborted,false);
  confirmation.resolve(false);await Promise.resolve();
  assert.equal(controller.signal.aborted,false);assert.equal(quitCalls,0);
});

test('Main routes tab challenges without pending operations and preserves them across navigation',{timeout:5000},async()=>{
  const {EventEmitter}=require('node:events');
  const f=fixture(),sent=deferred(),results=new Map(),progress=[];
  class Socket extends EventEmitter {
    constructor(){super();Socket.instance=this;}
    addEventListener(...args){this.on(...args);}
    close(){throw Error('unexpected bridge close');}
  }
  let count=0;
  f.context.onSend=message=>{if(message.type==='solve_cloudflare' && ++count===2)sent.resolve();};
  Object.assign(f.context,{WebSocket:Socket,bridgeReady:false,base:'http://127.0.0.1:18767',token:'fixture'});
  vm.runInContext(source.slice(source.indexOf('async function connect('),source.indexOf('async function main(')),f.context);
  const connected=f.context.connect();
  const reply=message=>Socket.instance.emit('message',{data:JSON.stringify(message)});
  reply({type:'ready',log_level:'warn'});await connected;
  const browser=f.context.browser;browser.partition={};
  const controllers=[new AbortController(),new AbortController()];
  const work=[1,2].map(pageId=>{
    const contents=new EventEmitter();
    Object.assign(contents,{session:browser.partition,isDestroyed:()=>false,isCrashed:()=>false,
      getURL:()=> 'https://same.example/page',getOrCreateDevToolsTargetId:()=>String(pageId).repeat(32)});
    const tab={id:pageId,view:{webContents:contents}};browser.tabs.set(pageId,tab);
    return f.context.solveCloudflare(tab,{signal:controllers[pageId-1].signal,onProgress:data=>progress.push([pageId,data])})
      .then(result=>results.set(pageId,result));
  });
  await sent.promise;assert.equal(f.context.operations.size,0);
  const [a,b]=f.messages.filter(message=>message.type==='solve_cloudflare');
  assert.notEqual(a.target_id,b.target_id);
  const response=message=>({...message,type:'solve_cloudflare_result',data:{outcome:'not_executed',reason:'canceled'}});
  reply(response({...b,page_id:a.page_id}));
  reply(response({...a,challenge_id:'f'.repeat(32)}));
  await Promise.resolve();assert.equal(results.size,0);
  const wc=browser.tabs.get(1).view.webContents;
  wc.emit('did-start-navigation',{isMainFrame:true,isSameDocument:false});
  wc.emit('did-start-navigation',{isMainFrame:true,isSameDocument:true});
  assert.equal(f.messages.filter(item=>item.type==='cancel_cloudflare').length,0);
  reply({...b,type:'cloudflare_progress',data:{outcome:'clicked',reason:'checkbox_clicked'}});
  assert.deepEqual(progress,[[2,{outcome:'clicked',reason:'checkbox_clicked'}]]);
  controllers[0].abort();await Promise.resolve();assert.equal(results.size,0,'cancel waits for worker terminal');
  reply(response(a));reply(response(b));await Promise.all(work);
  assert.equal(results.size,2);
  assert.deepEqual(f.messages.filter(item=>item.type==='cancel_cloudflare').map(item=>item.page_id),[1]);
});

test('retired Paper Import Enrich and Local API actions cannot enter native Browser work',async()=>{
 const f=fixture();
 for(const action of ['import_paper','enrich_paper','zotero_local'])await f.context.execute({id:action,action,data:{}});
 assert.equal(f.calls.end,0);assert.equal(f.context.operations.size,0);
 assert.deepEqual(f.messages.map(item=>item.data.diagnostic.code),['unsupported_operation','unsupported_operation','unsupported_operation']);
});
test('shutdown revokes native operations and drains their real settlement before stopping Python',async()=>{
 const f=fixture(),started=deferred(),settled=deferred();let quitHandler,quitCalls=0;
 f.context.prepareService=async()=>{started.resolve();return settled.promise;};
 const pending=f.run();await started.promise;
 Object.assign(f.context,{readyToExit:false,exitApproved:false,exitCheck:null,window:null,bridgeReady:false,python:null,
  app:{on(_name,handler){quitHandler=handler;},quit(){quitCalls++;}}});
 vm.runInContext(source.slice(source.indexOf("app.on('before-quit',event=>{"),source.indexOf("app.on('window-all-closed'")),f.context);
 quitHandler({preventDefault(){}});
 assert.equal(f.context.operations.get('current').controller.signal.aborted,true);assert.equal(quitCalls,0);
 await f.run('late');assert.equal(f.messages.find(item=>item.id==='late').data.diagnostic.code,'canceled');
 settled.resolve({outcome:'Opened'});await pending;await f.context.exitDisconnectedPython();
 assert.equal(f.context.operations.size,0);assert.equal(quitCalls,1);
});

test('disconnect confirms native drain only after closing pages retained between requests',async()=>{
  const f=fixture(),closing=deferred(),releasePage=deferred(),signals=[];
  f.context.python={exitCode:null,signalCode:null,kill:signal=>signals.push(signal)};
  f.context.browser.close=async()=>{closing.resolve();await releasePage.promise;};
  const drain=f.context.drainDisconnectedPython();
  await closing.promise;
  assert.equal(f.context.operations.size,0);
  assert.deepEqual(signals,[]);
  assert.equal(f.context.drainDisconnectedPython(),drain);
  releasePage.resolve();
  await drain;
  assert.deepEqual(signals,['SIGUSR1']);
});

test('a disconnected Bridge settles once while the operator keeps editing, then exits on approval',async()=>{
  const {EventEmitter}=require('node:events');
  const f=fixture(),running=deferred(),settle=deferred(),closing=deferred(),release=deferred();
  const signals=[],alerts=[];
  let approved=false,quitHandler,confirmations=0,stops=0,closes=0;
  class Socket extends EventEmitter {
    constructor(){super();Socket.active=this;}
    addEventListener(...args){this.on(...args);}
  }
  Object.assign(f.context,{WebSocket:Socket,base:'http://127.0.0.1:18767',token:'fixture',
    readyToExit:false,exitApproved:false,exitCheck:null,window:{isDestroyed:()=>false,
      webContents:{executeJavaScript:async()=>true}},
    python:{exitCode:null,signalCode:null,kill:signal=>signals.push(signal)},
    dialog:{showErrorBox:(_title,message)=>alerts.push(message),showMessageBox:async()=>{
      confirmations++;return {response:approved?1:0};}},
    confirmConfigurationExit:require('../src/shared/configuration-exit.cjs').confirmConfigurationExit,
    app:{on(_name,handler){quitHandler=handler;},quit(){quitHandler({preventDefault(){}});}}});
  Object.assign(f.context.browser,{stopChallenges(){},stopAdmission(){stops++;},
    async close(){closes++;closing.resolve();await release.promise;this.closed=true;}});
  vm.runInContext(source.slice(source.indexOf("app.on('before-quit',event=>{"),source.indexOf("app.on('window-all-closed'")),f.context);
  vm.runInContext(source.slice(source.indexOf('async function connect('),source.indexOf('async function main(')),f.context);
  const connected=f.context.connect();
  Socket.active.emit('message',{data:JSON.stringify({type:'ready',log_level:'info'})});await connected;
  f.context.prepareService=async()=>{running.resolve();return settle.promise;};
  const operation=f.run();await running.promise;
  Socket.active.emit('close');Socket.active.emit('close');
  await new Promise(setImmediate);
  assert.equal(confirmations,1);assert.equal(alerts.length,1);
  assert.equal(f.context.exiting,false);assert.equal(stops,1);
  assert.equal(f.context.operations.get('current').controller.signal.aborted,true);
  assert.equal(closes,0);assert.deepEqual(signals,[]);
  await f.run('late');
  assert.equal(f.messages.at(-1).data.diagnostic.code,'canceled');
  settle.resolve({outcome:'Opened'});await operation;await closing.promise;
  assert.deepEqual(signals,[]);
  release.resolve();await f.context.drainDisconnectedPython();
  assert.deepEqual(signals,['SIGUSR1']);
  assert.equal(f.context.readyToExit,false);assert.equal(f.context.exiting,false);
  approved=true;f.context.app.quit();await new Promise(setImmediate);
  assert.equal(confirmations,2);assert.equal(closes,1);assert.equal(stops,1);
  assert.deepEqual(signals,['SIGUSR1','SIGTERM']);
});

test('disconnect reports unconfirmed browser close without acknowledging native drain',async()=>{
  const f=fixture(),alerts=[],signals=[];
  f.context.python={exitCode:null,signalCode:null,kill:signal=>signals.push(signal)};
  f.context.dialog={showErrorBox:(_title,message)=>alerts.push(message)};
  f.context.browser.close=async()=>{throw Error('fixture page remains active');};
  assert.equal(await f.context.drainDisconnectedPython(),false);
  assert.deepEqual(signals,[]);
  assert.equal(alerts.length,1);
});

test('scoped access cleanup and old workflow release dispatch without creating a Browser task',async()=>{
  const f=fixture(),calls=[];
  f.context.browser.invalidateAccess=async data=>{calls.push(['invalidate',data.scope_id]);return {closed:1};};
  f.context.browser.releaseWorkflowPages=data=>{calls.push(['release',data.workflow_id,data.task_id]);return {released:false};};
  await f.context.execute({id:'invalidate',action:'invalidate_access',data:{scope_id:'a'.repeat(64),service_ids:['svc_'+'b'.repeat(32)]}});
  await f.context.execute({id:'release',action:'release_workflow_pages',data:{workflow_id:'old',task_id:'old'}});
  assert.deepEqual(calls,[['invalidate','a'.repeat(64)],['release','old','old']]);assert.equal(f.calls.end,0);
  assert.equal(f.messages[0].data.closed,1);assert.equal(f.messages[1].data.released,false);
});


test('credential replacement waits for in-flight school actions before writing',async()=>{
  const f=fixture(),cleaned=deferred();let started=false;
  f.context.saveCASCredentials=async(_value,beforeWrite)=>{await beforeWrite();return {ok:true,revision:'new'};};
  f.context.browser.revokeAuthentication=()=>{started=true;return cleaned.promise;};
  const result=f.context.execute({id:'credentials',action:'cas_credentials',data:{operation:'save',institution_name:'厦门大学'}});
  await new Promise(setImmediate);assert.equal(started,true);assert.equal(f.messages.length,0);assert.equal(f.context.operations.size,1);
  cleaned.resolve();await result;assert.equal(f.messages[0].data.ok,true);assert.equal(f.context.operations.size,0);
});

test('credential preflight leaves school actions alone and an approved write retains the existing pause',async()=>{
  const f=fixture(),browser=f.context.browser,seen=[];
  f.context.preflightCASCredentials=async value=>{seen.push(value.expected_revision);};
  f.context.saveCASCredentials=async(_value,beforeWrite)=>{
    assert.equal(browser.authenticationPaused,true);
    assert.equal(beforeWrite,undefined);
    return {ok:true,revision:'new'};
  };
  f.context.casErrorCode=error=>error.code;
  browser.revokeAuthentication=async()=>{seen.push('revoked');};
  const send=(id,data)=>f.context.execute({id,action:'cas_credentials',data:
    {operation:'save',institution_name:'厦门大学',expected_revision:'old',...data}});
  await send('preflight',{validate_only:true});
  assert.deepEqual(f.messages.at(-1).data,{ok:true});
  assert.equal(Boolean(browser.authenticationPaused),false);
  await send('unpaused',{authentication_paused:true});
  assert.equal(f.messages.at(-1).data.error,'cas_store_busy');
  await f.context.execute({id:'pause',action:'pause_authentication',data:{}});
  await send('save',{authentication_paused:true});
  assert.equal(f.messages.at(-1).data.revision,'new');
  assert.equal(browser.authenticationPaused,true);
  await f.context.execute({id:'resume',action:'resume_authentication',data:{}});
  assert.equal(browser.authenticationPaused,false);
  assert.deepEqual(seen,['old','revoked']);
});

test('fixed extraction returns legal empty success without asking Python to reauthorize Browser work',async()=>{
  const f=fixture();
  f.context.browser.extractPaperMetadata=async(data,options)=>{
    assert.equal(data.wantAbstract,false);assert.ok(options.deadline>Date.now());
    return {outcome:'retrieved',metadata:{dates:[],abstract:null},extraction_diagnostics:[]};
  };
  await f.context.execute({id:'extract-empty',action:'extract_paper_metadata',data:{wantAbstract:false,deadline_ms:Date.now()+2000}});
  assert.deepEqual(f.messages.map(({type})=>type),['result']);assert.equal(f.calls.end,1);
  assert.deepEqual(f.messages.at(-1).data.metadata,{dates:[],abstract:null});
  assert.equal(f.logs.find(event=>event.event==='task_finished').level,'info');
  assert.equal(f.logs.find(event=>event.event==='task_finished').outcome,'retrieved');
});

test('local body association verification can arrive after five seconds within the same operation',async t=>{
  const {verifyLocalBodyAssociation,settleLocalBodyAssociation}=require('../src/workflows/recovery-authority.cjs');
  t.mock.timers.enable({apis:['Date','setTimeout'],now:1000});
  const current={id:'fixture',action:'local_paper_body',controller:new AbortController()};
  let request;
  const result=verifyLocalBodyAssociation(current,value=>{request=value;});
  t.mock.timers.tick(5100);
  settleLocalBodyAssociation(current,{check_id:request.check_id,data:{allowed:true}});
  await result;
  assert.equal(current.authority,null);
});

test('local body operations bypass Browser and remain Main-owned through actual shell settlement',async()=>{
  const f=fixture(),started=deferred(),settled=deferred();
  f.context.shell={};
  f.context.browser.runTask=()=>{throw Error('local body must not acquire a Browser/Session task');};
  f.context.executeLocalBody=async(data,options)=>{
    assert.equal(data.action,'open');assert.equal(typeof options.verifyAuthority,'function');
    started.resolve();await settled.promise;return {outcome:'opened',resource_closed:true};
  };
  const pending=f.context.execute({id:'local-body',action:'local_paper_body',data:{action:'open',task_id:'local'}});
  await started.promise;
  assert.equal(f.context.operations.size,1);assert.equal(f.messages.length,0);assert.equal(f.calls.end,0);
  settled.resolve();await pending;
  assert.equal(f.context.operations.size,0);assert.equal(f.messages[0].data.outcome,'opened');
});
