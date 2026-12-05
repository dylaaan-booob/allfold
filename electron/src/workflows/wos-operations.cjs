'use strict';
const fs=require('node:fs');
const path=require('node:path');
const {randomBytes}=require('node:crypto');
const {pageStep,SELECTORS}=require('./page-actions.cjs');
const {newTaskPage,isFederatedPage,isCarsiSelection}=require('./browser-operations.cjs');
const {reusableNavigationURL}=require('../browser/browser-recovery.cjs');
const {pause,checkCanceled,waitFor,withTaskDeadline,timeoutFailure,PAGE_LOAD_MS}=require('../browser/browser-task.cjs');
const {BrowserFailure}=require('../browser/browser-errors.cjs');

const ADVANCED_SEARCH='https://www.webofscience.com/wos/woscc/advanced-search';
function taskPage(browser,data,signal) {
  const tab=browser.serviceContext(data)?.tab;
  const association=tab && browser.pageAssociation(tab.id);
  if(!tab || tab.id!==data.page_id || !association || association.service_id!==data.service_id
    || association.service_scope?.scope_id!==data.service_scope?.scope_id)
    throw new BrowserFailure('navigation','document_changed');
  browser.associatePage(tab,{role:'wos-export'});
  browser.bindTaskPage(tab,signal);
  return tab;
}

function resultsRoute(value) {
  const url=new URL(value);
  if(url.origin!=='https://www.webofscience.com' || !url.pathname.startsWith('/wos/woscc/summary/'))return null;
  const pathname=url.pathname.replace(/\(overlay:export\/exp\)$/,'');
  if(pathname.includes('('))return null;
  return pathname+url.search+url.hash;
}
function sameResultsDocument(before,after) {
  return typeof before?.documentId==='string' && ['pageId','processId','frameToken','documentId'].every(key=>before[key]===after?.[key])
    && resultsRoute(before.url)!==null && resultsRoute(before.url)===resultsRoute(after.url);
}
async function refreshResultsBinding(browser,tab,doc,{signal,deadline,observed}={}) {
  const current=observed || await browser.documentBinding(tab,{signal,deadline});
  if(!browser.documentCurrent(current) || !sameResultsDocument(doc,current)
    || tab.wosDocument && !sameResultsDocument(tab.wosDocument,current))
    throw new BrowserFailure('navigation','document_changed');
  // Only WoS's supported export overlay can change URL facts within the same native Document.
  if(tab.wosDocument && !browser.documentCurrent(tab.wosDocument))tab.wosDocument=current;
  return current;
}
async function page(browser,doc,op,args,signal,deadline=Infinity) {
  const tab=browser.tabs.get(doc.pageId);
  if(!browser.documentCurrent(doc))doc=await refreshResultsBinding(browser,tab,doc,{signal,deadline});
  const frame=browser.documentFrame(doc);
  if(!frame)throw new BrowserFailure('navigation','document_changed');
  const code='('+pageStep.toString()+')(...'+JSON.stringify([op,args,SELECTORS,Math.min(deadline,Date.now()+3000)])+')';
  // Execute against the captured native frame, never a replacement WebContents document.
  const result=await waitFor(()=>frame.executeJavaScript(code),signal,deadline,'wos_dom',op);
  if(op!=='search' && !browser.documentCurrent(doc))
    await refreshResultsBinding(browser,tab,doc,{signal,deadline});
  if(result.error==='server_unexpected_error')
    throw new BrowserFailure('wos_dom','server_unexpected_error');
  return result;
}
async function step(browser,tab,op,args,signal,progress,timeout=10000,requestDeadline=Date.now()+600000,authentication) {
  let remaining=timeout;
  while(true) {
    checkCanceled(signal);
    const started=Date.now(),deadline=Math.min(requestDeadline,started+remaining);
    if(started>=requestDeadline)throw timeoutFailure('wos_dom',op);
    const observed=await browser.inspectPage(tab,{signal,deadline:requestDeadline,automaticDeadline:deadline,
      stage:'wos_dom',step:op,extraWaiting:doc=>authentication?.extraWaiting(doc)
        || op==='verification' && !new URL(doc.url).pathname.startsWith('/wos/')});
    if(observed.loading) {
      await waitFor(()=>pause(signal),signal,deadline,'wos_dom',op);
      remaining-=Date.now()-started;continue;
    }
    const doc=observed.doc,url=new URL(doc.url);
    if(observed.waiting && authentication)authentication.onWaiting(observed.diagnostic,doc);
    if(tab.wosDocument)await refreshResultsBinding(browser,tab,tab.wosDocument,{signal,deadline,observed:doc});
    checkCanceled(signal);
    if(tab.wosDocument && (url.origin!=='https://www.webofscience.com'
      || !url.pathname.startsWith('/wos/woscc/summary/')))
      throw new BrowserFailure('navigation','unverified_results_page');
    let waiting=observed.waiting;
    if(!waiting && url.origin==='https://www.webofscience.com' && !tab.view.webContents.isLoadingMainFrame()) {
      const value=await page(browser,doc,op,args,signal,deadline);
      checkCanceled(signal);
      if(tab.wosDocument && !browser.documentCurrent(tab.wosDocument))
        await refreshResultsBinding(browser,tab,tab.wosDocument,{signal,deadline});
      if(value.error==='verification_required' || (op==='verification' && value.ready===false))waiting=true;
      else if(value.error) {
        const codes=new Set(['control_not_unique','control_disabled','input_value_mismatch',
          'core_collection_unverified','stale_search_results','export_range_unverified',
          'download_observer_busy','action_expired','export_content_unverified','unknown_dom_step','dom_step_failed']);
        const error=new BrowserFailure('wos_dom',codes.has(value.error)?value.error:'dom_step_failed');
        error.diagnostic.step=op;
        throw error;
      }
      else if(value.ready!==false)return value;
    } else if(!waiting && url.origin!=='https://www.webofscience.com')waiting=true;
    if(waiting) {
      progress({waiting_for_user:true});
      await waitFor(()=>pause(signal),signal,requestDeadline,'wos_dom',op);
    } else {
      progress({waiting_for_user:false});
      await waitFor(()=>pause(signal),signal,deadline,'wos_dom',op);
      remaining-=Date.now()-started;
    }
  }
}
async function configureCustom(run) {
  const open=async()=>{
    await run('openContent');
    await run('contentReady');
    await run('selectContent');
    await run('customReady');
  };
  await open();
  await run('configureCustom');
  await run('saveCustom');
  await run('dialog');
  // Read back a new editor instance: neither the displayed count nor the
  // just-clicked inputs establish that the saved selection retained the fields.
  await open();
  const verified=await run('verifyCustom');
  if(verified.verified!==true || !Array.isArray(verified.fields)
    || verified.fields.length!==SELECTORS.customFields.length
    || new Set(verified.fields).size!==verified.fields.length
    || !SELECTORS.customFields.every(name=>verified.fields.includes(name))) {
    const error=new BrowserFailure('wos_dom','export_content_unverified');
    error.diagnostic.step='verifyCustom';throw error;
  }
  await run('saveCustom');
  return run('dialog');
}
async function wosQuery(browser,data,{signal,progress}) {
  return withTaskDeadline(signal,'wos_dom',budget=>wosQueryWithinBudget(browser,data,budget,progress),data.deadline_ms,browser.workflowTiming?.task_ms);
}
async function wosQueryWithinBudget(browser,data,budget,progress) {
  const {signal}=budget;
  const tab=await browser.resumeServiceStep(data,{signal,get deadline(){return budget.deadline;},closeBlockedPage:true,
    onWaiting:()=>progress({waiting_for_user:true})},async()=>{
    let page=browser.serviceContext(data)?.tab;
    if(page)browser.associatePage(page,{role:'wos-query'});
    else await browser.reserveTaskPages(3,budget);
    const deadline=budget.startExecution();
    const onWaiting=()=>progress({waiting_for_user:true});
    if(page) {
      browser.beginPageLoad(page,signal,deadline);
      await browser.waitForServiceTarget(data,{tab:page,signal,deadline,onWaiting});
    } else {
      page=await newTaskPage(browser,signal,{role:'wos-query',managed:true,deadline});
      if(!data.service_entry && data.access_url)
        await browser.navigate(data.access_url,{tab:page,signal,deadline,onWaiting});
    }
    if(page.view.webContents.getURL()!==ADVANCED_SEARCH)
      await browser.navigateServiceTarget(data,ADVANCED_SEARCH,{tab:page,signal,deadline,onWaiting});
    browser.finishPageLoad(page);
    page.wosDocument=null;
    const run=querySteps(browser,data,page,{signal,deadline,progress});
    const checkSearchPage=async()=>{
      await run('verification',{},browser.workflowTiming?.page_load_ms ?? PAGE_LOAD_MS);
      return run('ready',{},browser.workflowTiming?.page_load_ms ?? PAGE_LOAD_MS);
    };
    if((await checkSearchPage()).emptyResult) {
      await browser.navigateServiceTarget(data,ADVANCED_SEARCH,{tab:page,signal,deadline,onWaiting});
      browser.finishPageLoad(page);
      await checkSearchPage();
    }
    return page;
  });
  const {deadline}=budget;
  tab.wosWorkflowId=browser.operation?.association.workflow_id;
  progress({waiting_for_user:false});
  const run=querySteps(browser,data,tab,{signal,deadline,progress});
  browser.enterBusiness();
  await run('search',{query:data.query});
  const result=await run('result',{},browser.workflowTiming?.page_load_ms ?? PAGE_LOAD_MS);
  if(!Number.isSafeInteger(result.total) || result.total<0)throw Error('invalid_result_count');
  let batchLimit=0;
  if(result.total) {
    await run('controlReady',{control:'exportMenu'});
    await run('exportMenu');
    await run('controlReady',{control:'plainText'});
    await run('plainText');
    await run('dialog');
    batchLimit=(await configureCustom(run)).limit;
  }
  tab.wosDocument=await waitFor(()=>browser.documentBinding(tab,{signal,deadline}),signal,deadline,'wos_dom','result');
  if(!browser.documentCurrent(tab.wosDocument) || result.total && !resultsRoute(tab.wosDocument.url))
    throw new BrowserFailure('navigation','document_changed');
  tab.wosResultTotal=result.total;
  if(tab.resourceOwner?.kind!=='access')browser.retainAccessPage(tab,data);
  browser.loanWorkflowPage(tab,tab.wosDocument);
  return {total:result.total,batch_limit:batchLimit,page_id:tab.id};
}
function querySteps(browser,data,tab,{signal,deadline,progress}) {
  return (op,args={},timeout=10000)=>{
    if(!data.service_entry)return step(browser,tab,op,args,signal,progress,timeout,deadline);
    const target=tab.view.webContents.getURL();
    return browser.observeServiceTarget(data,target,{tab,signal,deadline},options=>
      step(browser,tab,op,args,options.signal,progress,timeout,deadline,options));
  };
}

async function recoverExportResults(browser,data,tab,{signal,deadline,progress},initialFailure) {
  const entry=data.service_entry,doc=tab.wosDocument;
  if(!entry || initialFailure.diagnostic?.code!=='document_changed' || !doc
    || !reusableNavigationURL(doc.url) || !resultsRoute(doc.url))throw initialFailure;
  const target='https://www.webofscience.com'+resultsRoute(doc.url),total=tab.wosResultTotal;
  const owner=browser.operation,association=owner.association;
  const onWaiting=()=>progress({waiting_for_user:true});
  let reopen=false;
  return browser.resumeServiceStep(data,{signal,deadline,onWaiting,closeBlockedPage:true},async()=>{
    try {
      let current;
      if(reopen) {
        tab=browser.serviceContext(data)?.tab;
        if(!tab)throw initialFailure;
        browser.associatePage(tab,{role:'wos-export'});
      } else {
        // Only an observed login or verification can replace this workflow's
        // results Document. An unrelated navigation remains a terminal conflict.
        current=await browser.observeServiceTarget(data,target,{tab,signal,deadline,onWaiting},async options=>{
          const inspect=()=>browser.inspectPage(tab,options);
          let observed=await inspect();
          while(observed.loading) {
            await waitFor(()=>pause(options.signal),options.signal,deadline,'wos_dom','verification');
            observed=await inspect();
          }
          const page=observed.doc;
          if(!observed.waiting || !(page.markers.login || page.markers.mfa || observed.diagnostic?.code==='verification_page'
            || isFederatedPage(entry,page.url) || isCarsiSelection(page.url)))throw initialFailure;
          options.onWaiting(observed.diagnostic,page);
          return browser.waitForPage(tab,{...options,onWaiting:(waiting,diagnostic,binding)=>{
            if(waiting)options.onWaiting(diagnostic,binding);
          }});
        });
      }
      if(!current || resultsRoute(current.url)!==resultsRoute(doc.url))
        current=await browser.navigateServiceTarget(data,target,{tab,signal,deadline,onWaiting});
      if(!browser.documentCurrent(current) || resultsRoute(current.url)!==resultsRoute(doc.url)
        || !Number.isSafeInteger(total))throw initialFailure;
      tab.wosDocument=current;
      const readback=await step(browser,tab,'result',{},signal,progress,10000,deadline);
      if(readback.total!==total)throw new BrowserFailure('navigation','unverified_results_page');
      tab.wosWorkflowId=association.workflow_id;
      tab.wosResultTotal=total;
      browser.loanWorkflowPage(tab,tab.wosDocument);
      progress({waiting_for_user:false});
      return tab;
    } catch(error) {
      if(!reopen && error.diagnostic?.code==='service_authentication_required') {
        browser.releaseWorkflowPages(association);
        reopen=true;
      }
      throw error;
    }
  });
}
async function wosExport(browser,data,{signal,progress}) {
  return withTaskDeadline(signal,'wos_download',budget=>wosExportWithinBudget(browser,data,budget,progress),data.deadline_ms,browser.workflowTiming?.task_ms);
}
async function wosExportWithinBudget(browser,data,budget,progress) {
  const {signal}=budget;
  let tab=taskPage(browser,data,signal);
  if(browser.sessionEvents.downloadSourceUnsafe(tab.view.webContents))throw new BrowserFailure('wos_download','download_not_attributable');
  let doc=tab.wosDocument;
  if(tab.wosWorkflowId!==browser.operation?.association.workflow_id
    || !doc || doc.pageId!==data.page_id)
    throw new BrowserFailure('navigation','document_changed');
  if(!Number.isSafeInteger(data.first) || !Number.isSafeInteger(data.last) || data.first<1
    || data.last<data.first)throw Error('invalid_export_range');
  const root=path.resolve(data.download_root),filename=path.resolve(data.filename);
  const relative=path.relative(root,filename);
  if(path.isAbsolute(relative) || relative.startsWith('..') || !/^allfold-wos\/[a-f0-9]+\/[a-f0-9]+\.txt$/.test(relative))
    throw Error('invalid_export_path');
  for(let current=path.dirname(filename);;current=path.dirname(current)) {
    const info=fs.lstatSync(current);if(!info.isDirectory() || info.isSymbolicLink())throw Error('unsafe_export_path');
    if(current===root)break;
  }
  if(fs.existsSync(filename))throw Error('export_already_exists');
  const deadline=budget.startExecution();
  const prepareExport=async()=>{
    while(tab.view.webContents.isLoadingMainFrame())await waitFor(()=>pause(signal),signal,deadline);
    checkCanceled(signal);
    const run=(op,args={})=>step(browser,tab,op,args,signal,progress,10000,deadline);
    if(!browser.documentCurrent(doc))doc=await refreshResultsBinding(browser,tab,doc,{signal,deadline});
    const dialog=await page(browser,doc,'dialog',{},signal,deadline);
    if(!dialog.ready) {
      await run('controlReady',{control:'exportMenu'});
      await run('exportMenu');
      await run('controlReady',{control:'plainText'});
      await run('plainText');
      await run('dialog');
    }
    const custom=await configureCustom(run);
    if(!Number.isSafeInteger(custom.limit) || custom.limit<=0
      || data.last-data.first+1>custom.limit)throw Error('export_range_exceeds_limit');
    await run('configure',{first:data.first,last:data.last});
  };
  try {await prepareExport();}
  catch(error) {
    tab=await recoverExportResults(browser,data,tab,{signal,progress,deadline},error);
    doc=tab.wosDocument;
    if(browser.sessionEvents.downloadSourceUnsafe(tab.view.webContents))throw new BrowserFailure('wos_download','download_not_attributable');
    await prepareExport();
  }
  browser.enterBusiness();
  const token=randomBytes(16).toString('hex');
  await step(browser,tab,'arm',{token},signal,progress,10000,deadline);
  doc=tab.wosDocument;
  let item=null,terminal=null,ambiguous=false,finished=false,dispatched=false,routingFailure=false,downloadObservation;
  const done=new Promise(resolve=>terminal=resolve);
  const owner=browser.operation;
  const registration=browser.sessionEvents.registerDownload({owner,attemptId:token,
    contents:tab.view.webContents,frame:doc,document:doc,filename,signal,deadline,
    validate:()=>{
      const current={...doc,url:tab.view.webContents.getURL(),navigationGeneration:tab.documentGeneration ?? doc.navigationGeneration};
      return tab.wosWorkflowId===owner?.association.workflow_id && !tab.pageAttempt?.retired
        && sameResultsDocument(doc,current) && browser.documentCurrent(current);
    },
    onAmbiguous:()=>{ambiguous=true;},
    onRejected:download=>{routingFailure=download.reason || 'document_changed';item=download.item;download.terminal.then(state=>{finished=true;terminal(state);});},
    onItem:download=>{item=download.item;downloadObservation=download.observation;download.terminal.then(state=>{finished=true;terminal(state);});}});
  const cancel=()=>item?.cancel();
  signal.addEventListener('abort',cancel,{once:true});
  let timer;
  try {
    dispatched=true;
    try {await step(browser,tab,'export',{first:data.first,last:data.last,customVerified:true},signal,progress,10000,deadline);}
    catch(error) {
      // A verified pre-click DOM refusal cannot issue a late download. Other
      // failures make this physical source unsafe until operation cleanup closes it.
      if(error.diagnostic?.stage==='wos_dom' && !['timeout','canceled'].includes(error.diagnostic.code))dispatched=false;
      throw error;
    }
    doc=tab.wosDocument;
    let state,waiting=false;
    while(true) {
      // Without a DownloadItem, cancellation ends the wait immediately.
      if(!item)checkCanceled(signal);
      if(!signal.aborted)await waitFor(()=>browser.checkAuthentication(tab),signal,deadline,'wos_download','verification');
      state=await Promise.race([done,new Promise(resolve=>{timer=setTimeout(()=>resolve('poll'),500);})]);
      clearTimeout(timer);
      if(state!=='poll')break;
      let needsHuman=false;
      if(!signal.aborted && !tab.view.webContents.isLoadingMainFrame()) {
        if(!browser.documentCurrent(doc))doc=await refreshResultsBinding(browser,tab,doc,{signal,deadline});
        const observed=await browser.inspectPage(tab,{signal,deadline,stage:'wos_download'});
        needsHuman=observed.waiting;
        if(!needsHuman && !tab.view.webContents.isLoadingMainFrame())
          needsHuman=(await page(browser,doc,'verification',{},signal,deadline)).ready===false;
      }
      if(needsHuman!==waiting){waiting=needsHuman;progress({waiting_for_user:waiting});}
    }
    checkCanceled(signal);
    if(routingFailure)throw new BrowserFailure('navigation',routingFailure);
    if(downloadObservation?.interrupted)throw new BrowserFailure('wos_download','download_interrupted');
    if(state!=='completed') {
      const code={interrupted:'download_interrupted',cancelled:'download_cancelled'}[state] || 'download_failed';
      throw new BrowserFailure('wos_download',code);
    }
    if(ambiguous)throw new BrowserFailure('wos_download','download_ambiguous');
    if(!browser.documentCurrent(doc))doc=await refreshResultsBinding(browser,tab,doc,{signal,deadline});
    const observed=await step(browser,tab,'links',{token},signal,progress,10000,deadline);
    if(!item.getURLChain().some(url=>observed.urls.includes(url)))throw new BrowserFailure('wos_download','download_not_attributable');
    budget.confirmResult();
    return {filename,page_id:tab.id};
  } finally {
    clearTimeout(timer);signal.removeEventListener('abort',cancel);
    if(item && !finished){item.cancel();await done;}
    registration.dispose({dispatched});
    await browser.sessionEvents.waitForDownloads(tab.view.webContents);
    // Cleanup is scoped to the same document; never mutate a replacement page.
    const cleanupDocument=tab.wosDocument;
    if(sameResultsDocument(doc,cleanupDocument) && browser.documentCurrent(cleanupDocument) && !tab.view.webContents.isLoadingMainFrame())
      await page(browser,cleanupDocument,'cleanup',{token},undefined,Date.now()+3000).catch(()=>{});
  }
}
module.exports={wosQuery,wosExport};
