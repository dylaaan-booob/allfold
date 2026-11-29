import {RunVisual} from './run-visual.js';
import {resultHeadline,resultMessages} from './run-results.js';
const $=id=>document.getElementById(id),dialog=$('run-view');
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
const animationPreferenceKey='allfold.run-animation-disabled';
let animationDisabled=false;
try {animationDisabled=localStorage.getItem(animationPreferenceKey)==='true';} catch {}
const reduceRunMotion=()=>animationDisabled || reduced.matches;
const transition=new SurfaceTransition($('run-wash'),undefined,600,600);
let active=null,pending=null,starting=false;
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
const runEndpoint='/api/ui-next/run';
function disableRunStart(disabled) {
  if(disabled){
    const button=document.querySelector('[data-run-start]');if(button)button.disabled=true;
  }
  else window.uiRunPage?.updateButtons();
}

function report(text,details=[]) {
  window.uiRunPage?.report(text,details,pending!==null);
}
function showState(data) {
  const {snapshot,progress}=data;
  $('run-title').textContent='Run';
  window.dispatchEvent(new CustomEvent('run-state',{detail:data}));
  $('run-elapsed').textContent=progress.elapsed_text || '0s';
  $('run-stage').textContent=progress.stage_label || snapshot.status;
  $('run-description').textContent=progress.announcement_message;
  const inputs=snapshot.inputs;
  $('run-inputs').hidden=!inputs;
  $('run-inputs').textContent=inputs?`${inputs.enabled_providers.join(' / ')} · ${inputs.from_month}–${inputs.to_month} · ${inputs.keyword_expression}`:'';
  dialog.dataset.waitingForUser=String(!!snapshot.waiting_for_user);
  taskPageButton.hidden=!snapshot.browser_active || snapshot.status!=='RUNNING';
  $('run-cancel').hidden=snapshot.status!=='RUNNING';
  $('run-cancel').disabled=snapshot.cancel_requested;
  $('run-minimize').hidden=active?.inline || snapshot.status!=='RUNNING';
}
async function finish(run,data,{changed=false}={}) {
  if(active!==run || run.ended)return;
  run.ended=true;clearTimeout(run.timer);run.visual?.stop();
  if(!changed)showState(data);
  const summary=changed?'当前 Run 已变化':resultHeadline(data.current_result);
  $('run-stage').textContent='RUN FINISHED';$('run-description').textContent=summary;
  const details=changed?[]:resultMessages(data.current_result);
  if(!changed && !data.snapshot.resources_released)details.push('仍在等待 Run 资源释放。');
  try {await window.inboxRun.prepare(null,run.selection);pending=null;}
  catch(error){pending=run.selection;details.push(`Inbox 刷新失败：${error.message}`);}
  report(`Run · ${summary}`,details);
  try {
    if(!run.inline && !run.reduced && !reduceRunMotion()) {
      await new Promise(resolve=>{transition.show(false);const animation=transition.animations[0];if(animation)void animation.finished.then(resolve,resolve);else resolve();});
      $('run-stage-layer').hidden=true;dialog.classList.add('returning');dialog.querySelector('.run-background').hidden=true;
      await new Promise(resolve=>transition.hide(run.reduced || reduceRunMotion(),resolve));
    }
  }
  finally {
    dialog.close();run.visual?.stop();active=null;$('run-cancel').hidden=true;taskPageButton.hidden=true;
    if(!run.inline)window.uiRunPage.open();
    try {await window.uiRunPage.refresh();} finally {disableRunStart(false);}
  }
  const focus=run.trigger?.isConnected && !run.trigger.disabled?run.trigger:document.querySelector('[data-run-start]:not([hidden])');if(!run.inline)focus?.focus({preventScroll:true});
  if(changed)void restore();
}
async function poll(run) {
  if(active!==run || run.ended)return;
  try {
    const data=await uiNext.request(runEndpoint);
    if(active!==run || run.ended)return;
    if(data.snapshot.task_id!==run.taskID){await finish(run,data,{changed:true});return;}
    if(data.snapshot.status!=='RUNNING'){await finish(run,data);return;}
    showState(data);
  }catch(error){$('run-description').textContent=`连接中断：${error.message}；正在等待状态恢复。`;}
  if(active===run && !run.ended)run.timer=setTimeout(()=>void poll(run),750);
}
function open(data,trigger=null) {
  if(active)return;
  const useInline=window.allfoldUIPreferences?.fullscreenDisabled()===true;
  // Startup recovery can precede the Workspace controller's readiness. The
  // existing availability poll will restore this same task once entry succeeds.
  if(!useInline && window.uiRunPage?.open()!==true)return;
  const run=active={inline:useInline,selection:window.inboxRun.selection(),ended:false,reduced:reduceRunMotion(),taskID:data.snapshot.task_id,trigger};
  $('run-wash').hidden=true;$('run-stage-layer').hidden=false;
  dialog.classList.remove('returning');dialog.querySelector('.run-background').hidden=false;
  if(!run.inline)run.visual=new RunVisual(dialog,run.reduced);
  $('run-cancel').hidden=false;$('run-cancel').disabled=false;
  disableRunStart(true);
  present(run);showState(data);void run.visual?.start();
  if(data.snapshot.status==='FINISHED')void finish(run,data);else void poll(run);
}
async function start(trigger=null) {
  if(active || starting || window.workspaceArray?.workflowBusy() || !window.uiRunPage?.canRun() || !window.inboxRun?.available())return;
  starting=true;disableRunStart(true);
  try {
    if(window.allfoldAutosave && !await window.allfoldAutosave.flush()){report('配置尚未落盘，请检查 Pending / Failed / Conflict 状态。');return;}
    if(!window.uiRunPage?.canRun())return;
    open(await uiNext.request(runEndpoint,{enabled_providers:window.uiRunPage.selectedProviders()}),trigger);
  }
  catch(error){
    const state=error.state;
    const details=state?.start_outcome==='START_FAILED'?resultMessages(state.current_result):[];
    report('Run 启动失败',details.length?details:[state?.next_run?.message || error.message]);
  }
  finally {starting=false;if(!active){try{await window.uiRunPage.refresh();}finally{disableRunStart(false);}}}
}
$('run-cancel').addEventListener('click',async()=>{
  if(!active)return;
  const operation=active;
  $('run-cancel').disabled=true;
  try {await uiNext.request(runEndpoint+'/cancel',{task_id:operation.taskID});}
  catch(error){if(active!==operation)return;$('run-description').textContent=error.message;$('run-cancel').disabled=false;}
});
dialog.addEventListener('cancel',event=>event.preventDefault());
reduced.addEventListener('change',()=>{if(reduceRunMotion())stopRunAnimation();});
async function retry() {
  $('s-run-retry').disabled=true;
  try{await window.inboxRun.prepare(null,pending);pending=null;report('Inbox 已刷新。');}
  catch(error){report('Inbox 尚未准备完成',[error.message]);}
  finally{$('s-run-retry').disabled=false;}
}
async function restore() {
  if(active || starting || window.workspaceArray?.workflowBusy())return;
  try {
    const data=await uiNext.request(runEndpoint);
    window.dispatchEvent(new CustomEvent('run-state',{detail:data}));
    if(data.snapshot.status==='RUNNING')open(data);
  }catch(error){window.uiRunPage?.report(error.message);}
}
window.uiRun={start,retry,active:()=>!!active || starting,
  animationDisabled:()=>animationDisabled,setAnimationDisabled};
window.addEventListener('settings-draft-changed',()=>{if(!active && !starting)disableRunStart(false);});
const availabilityTimer=setInterval(()=>{if(!active && !starting)void restore();},5000);
if(window.uiWorkspace.ready())void restore();else window.addEventListener('inbox-ready',()=>void restore(),{once:true});
window.addEventListener('pagehide',()=>{clearInterval(availabilityTimer);if(active){clearTimeout(active.timer);active.visual?.stop();}});
