import {RunVisual} from './run-visual.js';
import {resultHeadline,resultMessages} from './run-results.js';
const $=id=>document.getElementById(id),dialog=$('run-view');
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
const animationPreferenceKey='allfold.run-animation-disabled';
let animationDisabled=false;
try {animationDisabled=localStorage.getItem(animationPreferenceKey)==='true';} catch {}
const reduceRunMotion=()=>animationDisabled || reduced.matches;
const transition=new SurfaceTransition($('run-wash'),undefined,600,600);
let active=null,pending=null,starting=false,opening=false,clock=null;
let observedTask=null,settledTask=null,acknowledgedTask=null,startAttempt=null,context=0;
const inline=document.createElement('section');
inline.id='run-inline';inline.hidden=true;inline.setAttribute('aria-label','当前 Run');
const taskPageButton=document.createElement('button');
taskPageButton.type='button';taskPageButton.className='s-button run-task-page';taskPageButton.textContent='查看任务页面';taskPageButton.hidden=true;
dialog.querySelector('.run-status-area').append(taskPageButton);
taskPageButton.addEventListener('click',async()=>{
  if(!active)return;
  try {
    if(!await window.allfoldWorkbench?.showTaskPage({workflowId:active.taskID}))uiNext.notice('当前任务尚无可查看的页面。');
  }catch(error){uiNext.notice(error.message);}
});
function present(run) {
  if(run.inline){
    const host=$('s-run')?.querySelector('.s-run-body') || $('run-page');
    dialog.close();
    host.prepend(inline);inline.hidden=false;inline.append($('run-stage-layer'));
  }else {
    inline.hidden=true;dialog.append($('run-stage-layer'),$('run-wash'));
    dialog.show();
  }
}
function minimize() {
  if(!active || active.inline || active.ended)return;
  stopRunAnimation();
  active.inline=true;
  $('run-minimize').hidden=true;
  present(active);
  $('run-title').focus();
}
$('run-minimize').addEventListener('click',minimize);
function stopRunAnimation() {
  if(active) {active.reduced=true;active.visual?.stop();}
  transition.finish();
}
function setAnimationDisabled(disabled) {
  animationDisabled=disabled;
  if(reduceRunMotion())stopRunAnimation();
  localStorage.setItem(animationPreferenceKey,String(disabled));
}
const runEndpoint='/api/ui-next/run',business=window.businessState;
let connected=business.connected(),readError='';
function disableRunStart(disabled) {
  if(disabled){
    const button=document.querySelector('[data-run-start]');if(button)button.disabled=true;
  }
  else window.uiRunPage?.updateButtons();
}

function report(text,details=[]) {
  window.uiRunPage?.report(text,details,pending!==null);
}
function durationText(ms) {
  const seconds=Math.max(0,Math.floor(ms/1000)),minutes=Math.floor(seconds/60),hours=Math.floor(minutes/60);
  const pad=value=>String(value).padStart(2,'0');
  if(hours)return `${hours}h ${pad(minutes%60)}m`;
  return minutes?`${minutes}m ${pad(seconds%60)}s`:`${seconds}s`;
}
function renderClock() {
  if(!active)return;
  const {snapshot,progress}=active.state,now=Date.now();
  const started=Date.parse(snapshot.started_at),finished=Date.parse(snapshot.finished_at);
  if(Number.isFinite(started))$('run-elapsed').textContent=durationText((Number.isFinite(finished)?finished:active.endedAt ?? now)-started);
  const deadline=Date.parse(progress?.inactivity_deadline_at);
  const release=snapshot.status==='FINISHED' && !snapshot.resources_released;
  const message=[
    active.summary || progress?.announcement_message,
    !active.ended && Number.isFinite(deadline) && now>=deadline?'No recent activity.':'',
    release?'仍在等待 Run 资源释放。':'',
    connected?readError:'状态连接已断开，正在重连。',
  ].filter(Boolean).join(' ');
  const description=$('run-description');
  if(description.textContent!==message)description.textContent=message;
}
function stopClock() {clearInterval(clock);clock=null;}
function showState(run,data) {
  run.state=data;
  const {snapshot,progress}=data,running=!run.ended && snapshot.status==='RUNNING';
  $('run-title').textContent='Run';
  $('run-stage').textContent=run.ended?'RUN FINISHED':progress?.stage_label || snapshot.status;
  const inputs=snapshot.inputs;
  $('run-inputs').hidden=!inputs;
  $('run-inputs').textContent=inputs?`${inputs.enabled_providers.join(' / ')} · ${inputs.from_month}–${inputs.to_month} · ${inputs.keyword_expression}`:'';
  dialog.dataset.waitingForUser=String(!!snapshot.waiting_for_user);
  taskPageButton.hidden=!snapshot.browser_active || !running;
  $('run-cancel').hidden=!running;
  $('run-cancel').disabled=run.canceling || snapshot.cancel_requested;
  $('run-minimize').hidden=run.inline || !running;
  renderClock();
  if(running && clock===null)clock=setInterval(renderClock,1000);
  if(!running)stopClock();
}
async function finish(run,data) {
  if(active!==run || run.ended)return;
  run.ended=true;run.endedAt=Date.now();settledTask=run.taskID;run.visual?.stop();
  run.summary=data?resultHeadline(data.current_result):'当前 Run 已变化';
  showState(run,data || run.state);
  const details=data?resultMessages(data.current_result):[];
  try {await window.inboxRun.prepare(null,run.selection);if(active===run)pending=null;}
  catch(error){if(active===run){pending=run.selection;details.push(`Inbox 刷新失败：${error.message}`);}}
  if(active!==run)return;
  report(`Run · ${run.summary}`,details);
  if(!run.inline && !run.reduced && !reduceRunMotion()) {
    transition.show(false);
    await transition.animations[0]?.finished.catch(()=>{});
    if(active!==run)return;
    $('run-stage-layer').hidden=true;dialog.classList.add('returning');dialog.querySelector('.run-background').hidden=true;
    transition.hide(run.reduced || reduceRunMotion());
    await transition.animations[0]?.finished.catch(()=>{});
  }
  if(active!==run)return;
  dialog.close();inline.hidden=true;$('run-cancel').hidden=true;taskPageButton.hidden=true;
  if(!run.inline)window.uiRunPage.open();
  active=null;disableRunStart(false);
  const focus=run.trigger?.isConnected && !run.trigger.disabled?run.trigger:document.querySelector('[data-run-start]:not([hidden])');
  if(!run.inline)focus?.focus({preventScroll:true});
  reconcile(business.peek('run'));
}
function open(data,trigger=null) {
  if(opening || !window.uiWorkspace.ready() || window.workspaceArray?.workflowBusy())return;
  const useInline=window.allfoldUIPreferences?.fullscreenDisabled()===true;
  if(!useInline){
    opening=true;
    try {if(window.uiRunPage?.open()!==true)return;}finally{opening=false;}
  }
  const run=active={inline:useInline,selection:window.inboxRun.selection(),ended:false,reduced:reduceRunMotion(),taskID:data.snapshot.task_id,trigger};
  $('run-wash').hidden=true;$('run-stage-layer').hidden=false;$('run-elapsed').textContent='0s';
  dialog.classList.remove('returning');dialog.querySelector('.run-background').hidden=false;
  if(!run.inline)run.visual=new RunVisual(dialog,run.reduced);
  disableRunStart(true);
  present(run);showState(run,data);
  if(data.snapshot.status==='FINISHED')void finish(run,data);else void run.visual?.start();
}
function reconcile(data) {
  if(!data || opening)return;
  const {task_id:id,status}=data.snapshot;
  if(status==='RUNNING')observedTask=id;
  if(active){
    if(active.taskID!==id){if(!active.ended)void finish(active,null);return;}
    if(status==='FINISHED' && !active.ended)void finish(active,data);
    else if(active.state!==data)showState(active,data);
  }else if(id && id!==settledTask && (status==='RUNNING' || id===observedTask || id===acknowledgedTask)){
    open(data,startAttempt?.trigger);
  }
}
async function confirmRun() {
  await business.refresh('run').catch(()=>{});
}
async function start(trigger=null) {
  if(active || starting || window.workspaceArray?.workflowBusy() || !window.uiRunPage?.canRun() || !window.inboxRun?.available())return;
  const attempt=startAttempt={trigger},generation=context;
  let submitted=false;
  starting=true;disableRunStart(true);
  try {
    if(window.allfoldAutosave && !await window.allfoldAutosave.flush()){report('配置尚未落盘，请检查 Pending / Failed / Conflict 状态。');return;}
    if(generation!==context || active || !window.uiRunPage?.canRun())return;
    submitted=true;
    const receipt=await uiNext.request(runEndpoint,{enabled_providers:window.uiRunPage.selectedProviders()});
    if(generation===context)acknowledgedTask=receipt.snapshot?.task_id;
  }
  catch(error){
    const state=error.state;
    const details=state?.start_outcome==='START_FAILED'?resultMessages(state.current_result):[];
    report(submitted && !state?'Run 启动结果未确认':'Run 启动失败',details.length?details:[state?.next_run?.message || error.message]);
  }
  finally {
    if(submitted)await confirmRun();
    if(generation===context)reconcile(business.peek('run'));
    starting=false;
    if(startAttempt===attempt)startAttempt=null;
    if(!active)disableRunStart(false);
  }
}
$('run-cancel').addEventListener('click',async()=>{
  if(!active || active.canceling || active.state.snapshot.cancel_requested || active.ended)return;
  const operation=active;
  operation.canceling=true;$('run-cancel').disabled=true;
  try {await uiNext.request(runEndpoint+'/cancel',{task_id:operation.taskID});}
  catch(error){uiNext.notice(error.message);}
  finally {
    await confirmRun();
    if(active===operation){operation.canceling=false;showState(operation,operation.state);}
  }
});
dialog.addEventListener('cancel',event=>event.preventDefault());
reduced.addEventListener('change',()=>{if(reduceRunMotion())stopRunAnimation();});
async function retry() {
  if(!pending)return;
  const selection=pending,generation=context;
  $('s-run-retry').disabled=true;
  try{await window.inboxRun.prepare(null,selection);if(generation===context){pending=null;report('Inbox 已刷新。');}}
  catch(error){if(generation===context)report('Inbox 尚未准备完成',[error.message]);}
  finally{$('s-run-retry').disabled=false;}
}
window.uiRun={start,retry,active:()=>!!active || starting,
  animationDisabled:()=>animationDisabled,setAnimationDisabled};
window.addEventListener('settings-draft-changed',()=>{if(!active && !starting)disableRunStart(false);});
business.watch('run',(data,metadata)=>{
  readError=metadata?.error?.message || '';
  if(readError){renderClock();return;}
  if(data!==null){reconcile(data);return;}
  context++;observedTask=null;settledTask=null;acknowledgedTask=null;startAttempt=null;pending=null;
  if(!active)return;
  active.visual?.stop();active=null;stopClock();transition.dispose();inline.hidden=true;dialog.close();disableRunStart(false);
});
for(const event of ['inbox-ready','workspace-navigation-state','paper-reading-state'])
  window.addEventListener(event,()=>{if(!active)reconcile(business.peek('run'));});
window.addEventListener('business-connection',event=>{connected=event.detail.connected;renderClock();});
window.addEventListener('pagehide',()=>{stopClock();stopRunAnimation();});
window.addEventListener('pageshow',()=>{if(active)showState(active,active.state);});
