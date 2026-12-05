'use strict';
const {app,BrowserWindow,ipcMain,dialog,shell} = require('electron');
const {spawn,spawnSync} = require('node:child_process');
const {randomBytes,createHash} = require('node:crypto');
const path = require('node:path');
const fs = require('node:fs');
const {BrowserRuntime} = require('./browser/browser-runtime.cjs');
const {installBrowserIPC}=require('./browser/browser-ipc.cjs');
const {installUIDiagnosticsIPC}=require('./shared/ui-diagnostics-ipc.cjs');
const {verifyLocalBodyAssociation,settleLocalBodyAssociation}=require('./workflows/recovery-authority.cjs');
const {invocationRecovery}=require('./shared/recovery-summary.cjs');
const {BrowserFailure,diagnosticFor}=require('./browser/browser-errors.cjs');
const {readerDiagnosticFields}=require('./browser/pdf-clues.cjs');
const {log,errorCode,initializeLogging,withLogContext,associationLogContext,diagnosticsReset,diagnosticsStatus,setLogLevel} = require('./shared/logging.cjs');
const {operationAssociation}=require('./browser/page-association.cjs');
const {prepareService,visitManualService,searchJournalCover}=require('./workflows/browser-operations.cjs');
const {executeBodyStream}=require('./workflows/body-stream.cjs');
const {executeBodyNative}=require('./workflows/body-native.cjs');
const {executeLocalBody}=require('./workflows/local-body.cjs');
const {trashPaperDirectory}=require('./workflows/paper-deletion.cjs');
const {wosQuery,wosExport}=require('./workflows/wos-operations.cjs');
const {readCASCredentials,casStatus,preflightCASCredentials,saveCASCredentials,clearCASCredentials,casErrorCode}=require('./auth/cas-credentials.cjs');
const {confirmConfigurationExit,confirmBlockedUnload}=require('./shared/configuration-exit.cjs');
const {ELECTRON_ROOT,PROJECT_ROOT:ROOT,PRELOAD_DIR}=require('./shared/paths.cjs');
const cdpStartedAt=Date.now();
// Finish the asynchronous port probe before Electron initializes its CDP server.
const cdpPort=spawnSync(process.execPath,[path.join(ELECTRON_ROOT,'scripts/select-cdp-port.cjs')],{
  env:{...process.env,ELECTRON_RUN_AS_NODE:'1'},encoding:'utf8',
});
app.commandLine.appendSwitch('remote-debugging-address','127.0.0.1');
if(cdpPort.status===0)app.commandLine.appendSwitch('remote-debugging-port',cdpPort.stdout.trim());
let python,window,browser,socket,base;
let exiting=false,readyToExit=false,bridgeReady=false;
let exitApproved=false,exitCheck=null;
const operations=new Map();
const token=randomBytes(32).toString('hex');
function trusted(event) {
  return window && event.sender === window.webContents && event.senderFrame === event.sender.mainFrame
    && new URL(event.senderFrame.url).origin === base;
}
function send(message) {
  if (socket?.readyState !== WebSocket.OPEN) throw Error('Electron bridge disconnected');
  socket.send(JSON.stringify(message));
}
let diagnosticStatusPending=false;
function publishDiagnosticStatus() {
  if(!bridgeReady || diagnosticStatusPending)return;
  diagnosticStatusPending=true;
  queueMicrotask(()=>{
    diagnosticStatusPending=false;
    if(bridgeReady)try {send({type:'diagnostics_status',status:diagnosticsStatus()});}catch(_) {}
  });
}
const {matchesXmuSchool}=require('./auth/xmu-auth.cjs');
const CONTROL_ACTIONS=new Set(['cas_credentials','diagnostics_reset','browser_session_reset','trash_paper_directory']);
const RESOURCE_ACTIONS=new Set(['invalidate_access','release_workflow_pages','pause_authentication','resume_authentication']);
const LOCAL_ACTIONS=new Set(['local_paper_body','choose_material_file']);
function pendingOperation(message) {
  const current=operations.get(message.id);
  return current?.action===message.action?current:null;
}
function stopOperations() {
  for(const current of operations.values())current.controller.abort();
}
function waitForOperations() {
  return Promise.allSettled([...operations.values()].map(current=>current.settlement));
}
let pythonShutdownReady=false,disconnectedDrain,disconnectedExit;
function drainDisconnectedPython() {
  // Socket loss may happen after an orderly quit has already sent shutdown.
  // A completed request may have left a workflow's results page on loan.
  if(disconnectedDrain)return disconnectedDrain;
  browser?.stopAdmission();
  dispatchCloudflare.stop();
  stopOperations();
  disconnectedDrain=waitForOperations().then(async()=>{
    try {await browser?.close();}
    catch(error) {
      log('error','native_drain_failed',{code:errorCode(error)});
      dialog.showErrorBox('Allfold','未能确认 Browser 资源已释放，退出未完成。');
      return false;
    }
    if(python && python.exitCode===null && python.signalCode===null)python.kill('SIGUSR1');
    return true;
  });
  return disconnectedDrain;
}
function exitDisconnectedPython() {
  disconnectedExit ??= drainDisconnectedPython().then(released=>{
    if(!released)return;
    if(python && python.exitCode===null && python.signalCode===null)python.kill('SIGTERM');
    else {readyToExit=true;app.quit();}
  });
  return disconnectedExit;
}
const {createCloudflareSolver}=require('./browser/cloudflare-dispatch.cjs');
const dispatchCloudflare=createCloudflareSolver({getBrowser:()=>browser,send,isBridgeReady:()=>bridgeReady});

function solveCloudflare(doc,options) {return dispatchCloudflare(doc,options);}
async function executeControl(message,signal) {
  const value=message.data;
  if(message.action==='diagnostics_reset')return diagnosticsReset(value);
  if(message.action==='trash_paper_directory')return trashPaperDirectory(value,{shell,signal});
  if(message.action==='cas_credentials') {
    const preflight=value?.validate_only===true,pausedByHost=value?.authentication_paused===true;
    if(Boolean(browser.authenticationPaused)!==pausedByHost || preflight && pausedByHost)
      return {ok:false,error:'cas_store_busy'};
    const ownsPause=!preflight && !pausedByHost;
    try {
      if(!value || !['save','clear'].includes(value.operation))throw Error('Invalid credential operation');
      if(value.operation==='save' && !matchesXmuSchool(value))return {ok:false,error:'cas_school_unsupported'};
      if(preflight) {
        await preflightCASCredentials(value);
        return {ok:true};
      }
      if(ownsPause)browser.authenticationPaused=true;
      const revoke=ownsPause?()=>browser.revokeAuthentication():undefined;
      return await (value.operation==='save'?saveCASCredentials(value,revoke):clearCASCredentials(value,revoke));
    }catch(error){return {ok:false,error:casErrorCode(error)};}
    finally {if(ownsPause)browser.authenticationPaused=false;}
  }
  if(message.action==='browser_session_reset') {
    browser.resetting=true;
    try {
      const active=[...operations.values()].filter(op=>op.id!==message.id
        && !LOCAL_ACTIONS.has(op.action) && !RESOURCE_ACTIONS.has(op.action));
      active.forEach(op=>op.controller.abort());
      await Promise.allSettled(active.map(op=>op.settlement));
      return await browser.resetSession();
    } catch(_) {
      return {ok:false,error:'browser_session_reset_failed'};
    } finally {
      browser.resetting=false;
    }
  }
  return {ok:false,error:'unsupported_operation'};
}
async function execute(message) {
  if(!CONTROL_ACTIONS.has(message.action) && !RESOURCE_ACTIONS.has(message.action) && !LOCAL_ACTIONS.has(message.action)
    && !['prepare_service','visit_manual_service','search_journal_cover','wos_query','wos_export','extract_paper_metadata','extract_paper_pdf_clues','stream_paper_body','native_paper_body'].includes(message.action)){
    send({type:'result',id:message.id,action:message.action,data:{diagnostic:{stage:'navigation',code:'unsupported_operation'}}});return;
  }
  const control=CONTROL_ACTIONS.has(message.action);
  if(disconnectedDrain || exiting && !RESOURCE_ACTIONS.has(message.action)) {
    // A request sent just before Python sees shutdown still needs a terminal response.
    const error=new BrowserFailure('navigation','canceled');
    const data=control?{ok:false,error:'canceled'}:{diagnostic:error.diagnostic};
    send({type:'result',id:message.id,action:message.action,data});
    return;
  }
  if(operations.has(message.id))throw Error('Duplicate native Request ID');
  if(message.action==='choose_material_file' && [...operations.values()].some(op=>op.action===message.action)) {
    send({type:'result',id:message.id,action:message.action,data:{outcome:'busy'}});
    return;
  }
  const activeControl=[...operations.values()].find(value=>CONTROL_ACTIONS.has(value.action));
  const requiresIdle=message.action==='diagnostics_reset' || message.action==='trash_paper_directory';
  if(control && activeControl || requiresIdle && operations.size
    || activeControl && activeControl.action!=='cas_credentials' && !RESOURCE_ACTIONS.has(message.action)) {
    send({type:'result',id:message.id,action:message.action,
      data:control?{ok:false,error:'busy'}:{diagnostic:{stage:'navigation',code:'canceled'}}});
    return;
  }
  const current={id:message.id,action:message.action,controller:new AbortController()};
  operations.set(current.id,current);
  current.settlement=Promise.resolve().then(async()=>{
    if(control) {
      const data=await executeControl(message,current.controller.signal);
      send({type:'result',id:message.id,action:message.action,data});
      return;
    }
    if(message.action==='choose_material_file') {
      let data;
      try {
        const result=await dialog.showOpenDialog(window,{properties:['openFile']});
        if(result.canceled || current.controller.signal.aborted) data={outcome:'cancelled'};
        else {
          const [selected]=result.filePaths;
          const info=await fs.promises.lstat(selected,{bigint:true});
          data=info.isFile()?{outcome:'selected',path:selected,identity:[String(info.dev),String(info.ino)]}:{outcome:'failed'};
        }
      }catch(_) {data={outcome:'failed'};}
      send({type:'result',id:message.id,action:message.action,data});
      return;
    }
    if(RESOURCE_ACTIONS.has(message.action)) {
      // Captured cleanup is idempotent and must finish even after the caller's cancellation.
      let data;
      try {
        if(message.action==='invalidate_access')data=await browser.invalidateAccess(message.data);
        else if(message.action==='release_workflow_pages')data=browser.releaseWorkflowPages(message.data);
        else if(message.action==='pause_authentication') {
          if(browser.authenticationPaused)throw new BrowserFailure('authentication','navigation_active');
          browser.authenticationPaused=true;
          try {await browser.revokeAuthentication();}
          catch(error){browser.authenticationPaused=false;throw error;}
          data={ok:true};
        } else {
          browser.authenticationPaused=false;
          data={ok:true};
        }
      }catch(error){data={ok:false,diagnostic:diagnosticFor(error,'navigation')};}
      send({type:'result',id:message.id,action:message.action,data});return;
    }
    let association;
    try {association=operationAssociation({...message.data,request_id:message.id});}catch(_){association=null;}
    setLogLevel(message.data?.log_level);
    return withLogContext({...associationLogContext(association),action:message.action},()=>executeOperation(message,current));
  });
  try {await current.settlement;}
  finally {
    operations.delete(current.id);
    if(!control)try{browser.publish();}catch(_){log('warn','task_cleanup_failed',{request_id:message.id,step:'release'});}
  }
}
async function executeOperation(message,current) {
  const {controller}=current;
  const started=Date.now(),context={request_id:message.id,action:message.action};
  log('debug','task_started',context);
  let stage='navigation';
  let data,resultPageId,streamTiming,readerNavigation;
  const recovery=invocationRecovery();
  try {
    if(message.action==='local_paper_body'){
      stage='attachment';
      data=await executeLocalBody(message.data,{signal:controller.signal,shell,
        verifyAuthority:options=>verifyLocalBodyAssociation(current,send,options)});
    }else data=await browser.runTask(controller.signal,{...message.data,request_id:message.id},async()=>{
      browser.operation.action=message.action;
      try {
        if(controller.signal.aborted)throw new BrowserFailure('navigation','canceled');
        let lastProgress,waiting=false;
        const progress=(data,progressStage=stage,diagnostic)=>{
          const signature=JSON.stringify([progressStage,data.message,data.waiting_for_user,data.recovery_action]);
          if(signature!==lastProgress) {
            lastProgress=signature;
            log('debug','task_progress',{...context,page_id:browser.taskTab?.id,stage:progressStage});
          }
          if(typeof data.waiting_for_user==='boolean' && data.waiting_for_user!==waiting) {
            waiting=data.waiting_for_user;
            log('info','manual_wait',{...diagnostic,...context,page_id:browser.taskTab?.id,waiting});
          }
          send({type:'progress',id:message.id,action:message.action,data:{...data,page_id:browser.taskTab?.id}});
        };
        const {page_id,source_page_id,generation,...associationContext}=associationLogContext(browser.operation.association);
        const recoveryContext={...associationContext,...context};
        let recoveryAction;
        const recordRecovery=(event,details)=>{
          recovery.record(event,{...details,...recoveryContext});
          const started=event==='recovery_scheduled' || event==='service_cooldown_started' && details.waiting===true;
          const ended=['recovery_succeeded','recovery_exhausted','service_cooldown_ended'].includes(event);
          if(!started && !(ended && recoveryAction===details.recovery_action))return;
          recoveryAction=started?details.recovery_action:undefined;
          try {progress({recovery_action:recoveryAction},details.stage);}
          catch (_) {}
        };
        browser.operation.recordRecovery=recordRecovery;
        if(message.action === 'native_paper_body') {
          return await executeBodyNative(browser,message.data,{signal:controller.signal,progress});
        } else if(message.action === 'stream_paper_body') {
          return await executeBodyStream(browser,message.data,{signal:controller.signal,progress,observe:value=>{streamTiming=value;}});
        } else if(message.action === 'prepare_service' || message.action === 'visit_manual_service') {
          stage='preparation';
          const prepare=message.action==='visit_manual_service'?visitManualService:prepareService;
          return await prepare(browser,message.data,{signal:controller.signal,progress});
        } else if(['extract_paper_metadata','extract_paper_pdf_clues'].includes(message.action)) {
          if(!Number.isSafeInteger(message.data?.deadline_ms))throw new BrowserFailure('navigation','document_operation_failed');
          return await browser[message.action==='extract_paper_metadata'?'extractPaperMetadata':'extractPaperPdfClues'](message.data,{signal:controller.signal,deadline:message.data.deadline_ms,
            onWaiting:diagnostic=>progress({waiting_for_user:true},'navigation',diagnostic),
            observeReaderNavigation:observed=>{readerNavigation=observed;}});
        } else if(message.action === 'search_journal_cover') {
          return await searchJournalCover(browser,message.data,{signal:controller.signal,progress});
        } else if(message.action === 'wos_query' || message.action === 'wos_export') {
          stage=message.action==='wos_query'?'wos_dom':'wos_download';
          return await (message.action==='wos_query'?wosQuery:wosExport)(browser,message.data,{signal:controller.signal,progress});
        } else throw Error('Unsupported Electron operation');
      } finally {
        resultPageId=browser.taskTab?.id;
      }
    });
  } catch (error) {
    data={diagnostic:diagnosticFor(error,stage),...(error.resource_closed===false?{resource_closed:false}:{})};
  }
  const diagnostic=data.diagnostic || {};
  const outcome=data.outcome || (data.filename?'downloaded':Number.isInteger(data.total)?'queried':data.source_url?'retrieved':'no_result');
  const completed=['stream_complete','native_complete','opened','locate_requested'].includes(outcome);
  const canceled=!completed && (controller.signal.aborted || diagnostic.code==='canceled');
  const failed=!!data.diagnostic || !!data.error || data.outcome==='Needs attention' || ['no_result','failed','local_failure','expired'].includes(outcome);
  const summary=recovery.summary();
  // Deliver the actual terminal before synchronous diagnostic file IO. Python
  // can settle its original Future/Paper without depending on that observation.
  send({type:'result',id:message.id,action:message.action,data:{...data,...(summary.length?{recovery:summary}:{}),diagnostics_status:diagnosticsStatus()}});
  try{log(canceled?'info':failed?'warn':'info','task_finished',{...context,page_id:resultPageId,
    duration_ms:Date.now()-started,...streamTiming,...readerDiagnosticFields(message.data?.reader,data,readerNavigation),
    outcome:canceled?'canceled':outcome,
    stage:diagnostic.stage || stage,
    step:diagnostic.step,code:diagnostic.code || data.reason,net_error:diagnostic.net_error,net_code:diagnostic.net_code,status:diagnostic.status,
    imperva_edet:diagnostic.imperva_edet,imperva_incident_id:diagnostic.imperva_incident_id});}catch(_){}
}
async function startPython(config,cdpURL,nativeStatePaths) {
  if(!fs.existsSync(path.join(ROOT,'.venv/bin/python'))) throw Error('Run uv sync --locked --group dev in the project copy first');
  python=spawn(path.join(ROOT,'.venv/bin/python'),['-u','-m','allfold.web.electron_server',config,...nativeStatePaths],{
    cwd:ROOT,stdio:['ignore','pipe','pipe'],env:{...process.env,ALLFOLD_ELECTRON_TOKEN:token,ALLFOLD_ELECTRON_CDP_URL:cdpURL},
  });
  let portUnavailable=false;
  python.stderr.on('data',bytes=>{
    if(bytes.toString().includes('Electron UI port 18767 is unavailable'))portUnavailable=true;
    process.stderr.write(bytes);
  });
  python.on('error',()=>{dialog.showErrorBox('Allfold','Python could not start');app.quit();});
  python.on('exit',(code,signal)=>{
    dispatchCloudflare.drained();
    stopOperations();
    if (!exiting) log('error','python_exited',{exit_code:code});
    if (!exiting && base) dialog.showErrorBox('Allfold','Python exited. Inspect the terminal output before restarting.');
    readyToExit=true;
    if(base || exiting)app.quit();
  });
  const {port,maxBytes,maxFiles}=await new Promise((resolve,reject)=>{
    let output='';
    const timer=setTimeout(()=>reject(Error('Python startup timed out')),30000);
    python.once('exit',()=>{clearTimeout(timer);reject(Error(portUnavailable
      ? 'Electron UI port 18767 is unavailable; close the other instance before restarting'
      : 'Python exited during startup'));});
    python.stdout.on('data',bytes=>{
      output+=bytes.toString('utf8');
      const match=output.match(/^ELECTRON_PORT=(\d+) DIAGNOSTICS=(\d+),(\d+)\n/);
      if(match){
        clearTimeout(timer);
        resolve({port:Number(match[1]),maxBytes:Number(match[2]),maxFiles:Number(match[3])});
        output=output.slice(match[0].length);
      }
      if(output.includes('ELECTRON_SOLVERS_DRAINED\n'))dispatchCloudflare.drained();
      if(output.length>128){clearTimeout(timer);reject(Error('Invalid Python bootstrap'));}
    });
  });
  base='http://127.0.0.1:'+port;
  for(let i=0;i<200;i++) {
    if(python.exitCode !== null) throw Error('Python exited during startup');
    try {if((await fetch(base+'/api/electron/health')).ok)return {maxBytes,maxFiles};} catch (_) {}
    await new Promise(resolve=>setTimeout(resolve,100));
  }
  throw Error('FastAPI did not become ready');
}
async function connect() {
  socket=new WebSocket(base.replace('http:','ws:')+'/api/electron/ws');
  await new Promise((resolve,reject)=>{
    socket.addEventListener('open',()=>send({type:'hello',token,diagnostics_status:diagnosticsStatus()}),{once:true});
    socket.addEventListener('error',()=>reject(Error('Electron bridge connection failed')),{once:true});
    socket.addEventListener('message',event=>{
      try {
        const message=JSON.parse(event.data);
        if(message.type === 'ready') {setLogLevel(message.log_level);if(message.page_limits)browser.updatePageLimits(message.page_limits);bridgeReady=true;resolve();}
        else if(message.type === 'page_limits')browser.updatePageLimits(message.page_limits);
        else if(message.type === 'cancel') {
          pendingOperation(message)?.controller.abort();
        }
        else if(['solve_cloudflare_result','cloudflare_progress'].includes(message.type))dispatchCloudflare.receive(message);
        else if(message.type === 'verify_recovery_authority_result')settleLocalBodyAssociation(pendingOperation(message),message);
        else if(message.type === 'shutdown_ready') {
          // Python has processed the final result and can now exit gracefully.
          pythonShutdownReady=true;
          socket.close();
        } else if(message.type === 'execute' && typeof message.id === 'string') {
          void execute(message).catch(()=>socket.close());
        } else socket.close();
      } catch (_) {socket.close();}
    });
    socket.addEventListener('close',()=>{
      bridgeReady=false;
      if(pythonShutdownReady)return;
      if(exiting){void exitDisconnectedPython();return;}
      if(disconnectedDrain)return;
      void drainDisconnectedPython();
      log('error','bridge_disconnected');
      dialog.showErrorBox('Allfold','Electron connection lost. 原生操作正在结算，请保存草稿后重启应用。');
      app.quit();
    });
  });
}
async function main() {
  const configFlag=process.argv.indexOf('--config');
  const config=path.resolve(configFlag>=0?process.argv[configFlag+1]:path.join(ROOT,'config.example.yaml'));
  const appLogs=app.getPath('logs'),sessionData=app.getPath('sessionData');
  const logRoot=path.resolve(process.env.ALLFOLD_DIAGNOSTICS_ROOT || path.join(appLogs,'diagnostics'));
  // Both producers share one startup identity and the canonical configuration scope.
  process.env.ALLFOLD_DIAGNOSTICS_ROOT=logRoot;
  process.env.ALLFOLD_RUNTIME_ID=randomBytes(16).toString('hex');
  let canonicalConfig;try {canonicalConfig=fs.realpathSync(config);}catch(_){canonicalConfig=config;}
  const diagnosticContext={runtimeId:process.env.ALLFOLD_RUNTIME_ID,
    scopeId:createHash('sha256').update(canonicalConfig).digest('hex'),onStatusChange:publishDiagnosticStatus};
  initializeLogging(diagnosticContext);
  let cdpURL='';
  const filename=path.join(sessionData,'DevToolsActivePort');
  // Chromium writes this file asynchronously; never reuse a previous run's endpoint.
  for(let i=0;cdpPort.status===0 && i<20;i++) {
    try {
      const stat=await fs.promises.stat(filename);
      if(stat.mtimeMs<cdpStartedAt)throw Error('Stale DevTools port');
      const [port,browserPath]=(await fs.promises.readFile(filename,'utf8')).trim().split(/\r?\n/);
      if(!/^\d+$/.test(port) || Number(port)<1 || Number(port)>65535
        || !/^\/devtools\/browser\/[a-f0-9-]+$/.test(browserPath))throw Error('Invalid DevTools port');
      cdpURL='ws://127.0.0.1:'+port+browserPath;
      break;
    } catch (_) {}
    await new Promise(resolve=>setTimeout(resolve,100));
  }
  // Protect the actual native state paths before the server accepts a Workspace.
  const limits=await startPython(config,cdpURL,[app.getPath('userData'),sessionData,appLogs,logRoot]);
  initializeLogging({...diagnosticContext,root:logRoot,...limits});
  log('info','app_started');
  if(!cdpURL)log('warn','cloudflare_solver_unavailable',{code:'cdp_unavailable'});
  window=new BrowserWindow({width:1440,height:920,title:'Allfold',
    webPreferences:{preload:path.join(PRELOAD_DIR,'preload.cjs'),sandbox:true,
      contextIsolation:true,nodeIntegration:false,webSecurity:true}});
  window.webContents.setWindowOpenHandler(({url})=>{
    // Explicit user links (including Manual Services) open in the same native Session.
    if(browser && new URL(window.webContents.getURL()).origin===base)
      void browser.openURL(url).catch(()=>{});
    return {action:'deny'};
  });
  window.webContents.on('will-navigate',(event,url)=>{if(new URL(url).origin !== base)event.preventDefault();});
  // Keep the window alive while native operations and Python Paper writes settle.
  window.on('close',event=>{if(!readyToExit){event.preventDefault();app.quit();}});
  window.webContents.on('will-prevent-unload',event=>{
    if(exitApproved || confirmBlockedUnload(window,dialog))event.preventDefault();
  });
  browser=new BrowserRuntime({hostWindow:window,solveCloudflare,isTaskRunning:()=>operations.size>0,readCASCredentials:async()=>{
    if(exiting)return null;
    const credentials=await readCASCredentials();
    return exiting?null:credentials;
  }});
  await browser.ready;
  browser.events.on('access-pages-closed',page_ids=>{if(socket?.readyState===WebSocket.OPEN)send({type:'access_pages_closed',page_ids});});
  const removeBrowserIPC=installBrowserIPC({ipcMain,hostWindow:window,origin:base,browser});
  window.once('closed',removeBrowserIPC);
  window.once('closed',installUIDiagnosticsIPC({ipcMain,hostWindow:window,origin:base}));
  window.webContents.on('did-finish-load',()=>browser.publish());
  // Credential mutations use the authenticated bridge after Python task admission.
  for(const [channel,handler] of Object.entries({'cas:status':casStatus})) {
    ipcMain.handle(channel,async(event,value)=>{
      if(!trusted(event))throw Error('Untrusted CAS sender');
      try {return await handler(value);}
      catch(error) {return {ok:false,error:casErrorCode(error)};}
    });
  }
  await Promise.all([connect(),window.loadURL(base+'/')]);
  log('info','app_ready',{port:18767});
}
const ownsProfile=app.requestSingleInstanceLock();
if(!ownsProfile)app.exit(0);
else app.whenReady().then(main).catch(error=>{
  log('error','startup_failed',{code:errorCode(error)});
  dialog.showErrorBox('Allfold',error.message);
  app.quit();
});
app.on('before-quit',event=>{
  if(!readyToExit && !exitApproved && window && !window.isDestroyed()) {
    event.preventDefault();
    if(!exitCheck)exitCheck=confirmConfigurationExit(window,dialog).then(approved=>{
      exitCheck=null;if(approved){exitApproved=true;app.quit();}
    }).catch(()=>{exitCheck=null;});
    return;
  }
  if(readyToExit && operations.size) {
    event.preventDefault();
    exiting=true;
    stopOperations();
    void waitForOperations().then(()=>app.quit());
    return;
  }
  if(readyToExit) {
    if(browser && !browser.closed){event.preventDefault();browser.close().then(()=>app.quit());}
    return;
  }
  event.preventDefault();
  if(exiting)return;
  exiting=true;
  log('info','app_exiting');
  if(bridgeReady) {
    browser?.stopAdmission();
    stopOperations();
    // Sent immediately: Python stops the next dispatch while this request settles.
    try {send({type:'shutdown'});}
    catch (_) {void exitDisconnectedPython();}
  } else void exitDisconnectedPython();
});
app.on('window-all-closed',()=>app.quit());
