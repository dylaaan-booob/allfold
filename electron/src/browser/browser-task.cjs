'use strict';
const {setTimeout:delay}=require('node:timers/promises');
const {BrowserFailure}=require('./browser-errors.cjs');
const DEFAULT_BROWSER_TIMING=Object.freeze({
  task_ms:600000,page_load_ms:85000,short_query_ms:30000,cover_request_ms:20000,
  refresh_attempts:2,refresh_delay_ms:350,rate_limit_delay_ms:1000,
});
const {task_ms:TASK_DEADLINE_MS,page_load_ms:PAGE_LOAD_MS}=DEFAULT_BROWSER_TIMING;
const MAX_TIMER_DELAY_MS=2147483647;

function checkCanceled(signal) {
  if(signal?.aborted)throw signal.reason instanceof BrowserFailure?signal.reason:new BrowserFailure('navigation','canceled');
}
function timeoutFailure(stage,step) {
  const error=new BrowserFailure(stage,'timeout');error.diagnostic.step=step;return error;
}
function scheduleDeadline(deadline,expire,{unref=false}={}) {
  let timer;
  const arm=()=>{
    const remaining=deadline-Date.now();
    // Node turns delays above its timer range into a one-millisecond delay.
    timer=remaining>MAX_TIMER_DELAY_MS?setTimeout(arm,MAX_TIMER_DELAY_MS):setTimeout(expire,Math.max(0,remaining));
    if(unref)timer.unref?.();
  };
  if(Number.isFinite(deadline))arm();
  return ()=>clearTimeout(timer);
}
function browserTiming(value) {
  for(const key of Object.keys(DEFAULT_BROWSER_TIMING)) {
    const count=key==='refresh_attempts',setting=value?.[key];
    if(!Number.isSafeInteger(setting) || setting<(count?0:1) || !count && setting>MAX_TIMER_DELAY_MS)
      throw Error('Invalid Browser timing configuration');
  }
  return Object.freeze({...value});
}
async function pause(signal,milliseconds=350) {
  checkCanceled(signal);
  try {
    while(milliseconds>MAX_TIMER_DELAY_MS) {
      await delay(MAX_TIMER_DELAY_MS,undefined,{signal});
      milliseconds-=MAX_TIMER_DELAY_MS;
    }
    await delay(milliseconds,undefined,{signal});
  }catch(error){checkCanceled(signal);throw error;}
}
// Bound individual native calls as well as polling; a late result cannot dispatch the next action.
async function waitFor(run,signal,deadline=Infinity,stage='navigation',step='page_load') {
  checkCanceled(signal);
  if(Date.now()>=deadline)throw timeoutFailure(stage,step);
  let clearDeadline,abort;
  try {
    const stopped=new Promise((_,reject)=>{
      abort=()=>{try {checkCanceled(signal);}catch(error){reject(error);}};
      signal?.addEventListener('abort',abort,{once:true});
      clearDeadline=scheduleDeadline(deadline,()=>reject(timeoutFailure(stage,step)));
    });
    const result=await Promise.race([run(),stopped]);
    checkCanceled(signal);
    if(Date.now()>=deadline)throw timeoutFailure(stage,step);
    return result;
  } finally {clearDeadline?.();signal?.removeEventListener('abort',abort);}
}
async function withTaskDeadline(signal,stage,run,callerDeadline=Infinity,executionMs=TASK_DEADLINE_MS) {
  if(callerDeadline!==Infinity && !Number.isSafeInteger(callerDeadline))
    throw new BrowserFailure(stage,'document_operation_failed');
  const controller=new AbortController();
  const bounded=AbortSignal.any([controller.signal,...(signal?[signal]:[])]);
  let deadline=callerDeadline,clearDeadline,started=false,confirmed=false;
  const check=()=>{
    checkCanceled(bounded);
    if(!confirmed && Date.now()>=deadline)throw timeoutFailure(stage,'request');
  };
  const arm=()=>{
    clearDeadline?.();
    clearDeadline=scheduleDeadline(deadline,()=>controller.abort(timeoutFailure(stage,'request')));
  };
  const budget={signal:bounded,get deadline(){return deadline;},
    // Reserve or claim the first page before starting the default budget.
    startExecution(){
      check();
      if(!started){started=true;deadline=Math.min(deadline,Date.now()+executionMs);arm();}
      return deadline;
    },
    confirmResult(){
      check();
      confirmed=true;clearDeadline?.();
    }};
  try {
    check();arm();
    const result=await run(budget);
    check();
    return result;
  }
  finally {clearDeadline?.();controller.abort();}
}
async function waitForLoad(tab,signal,deadline=Infinity,checkState,loadMs=PAGE_LOAD_MS) {
  const limit=Math.min(deadline,Date.now()+loadMs);
  while(tab.view.webContents.isLoadingMainFrame()) {
    checkState?.();
    await waitFor(()=>pause(signal),signal,limit);
  }
  checkState?.();
}
module.exports={checkCanceled,timeoutFailure,pause,waitFor,withTaskDeadline,waitForLoad,scheduleDeadline,TASK_DEADLINE_MS,PAGE_LOAD_MS,DEFAULT_BROWSER_TIMING,browserTiming};
