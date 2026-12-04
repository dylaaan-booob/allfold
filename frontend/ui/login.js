import {recoveryLabel} from './business-results.js';
const $=id=>document.getElementById(id);
const business=window.businessState;
const excludedServices=new Set();
let state=null,busy=false,recovering=false,context=0,selectedService=null,readError='';

function unavailable() {
  return busy || recovering || !state || state.active || state.supported===false || state.admission_open===false;
}

function button(label,action,disabled=false) {
  const node=document.createElement('button');
  node.type='button';node.className='s-button';node.textContent=label;node.disabled=disabled;
  node.addEventListener('click',action);return node;
}
function row(name,preparation,{id,manual=false,accessURL=null}={}) {
  const item=document.createElement('section'),title=document.createElement('strong'),status=document.createElement('span');
  item.className='login-service-row';
  item.dataset.loginKey=id;item.tabIndex=-1;
  if(id)item.dataset.serviceId=id;
  title.textContent=name;
  status.textContent=preparation?.waiting_for_user
    ? '请在 Browser 的对应分组完成验证'
    : recoveryLabel(preparation?.recovery_action) || preparation?.status || 'Not prepared';
  if(manual)item.append(title);
  else {
    const label=document.createElement('label'),check=document.createElement('input');
    label.className='s-check';
    check.type='checkbox';check.checked=!excludedServices.has(id);
    check.disabled=unavailable() || preparation?.status==='Unavailable';
    check.addEventListener('change',()=>{
      if(check.checked)excludedServices.delete(id);else excludedServices.add(id);
      $('login-start').disabled=unavailable() || !selection().length;
    });
    label.append(check,title);item.append(label);
  }
  item.append(status);
  if(manual && accessURL){
    const visit=button('Visit',()=>mutate('start',{service_id:id}),unavailable());
    visit.dataset.loginAction='visit';item.append(visit);
  }
  const diagnostic=preparation?.diagnostic;
  if(preparation?.reason || diagnostic || preparation?.task_id){
    const details=document.createElement('details'),summary=document.createElement('summary'),text=document.createElement('p');
    summary.textContent='详情';
    text.textContent=[preparation.reason,diagnostic?.stage,diagnostic?.step,diagnostic?.code,preparation.task_id]
      .filter(Boolean).join(' · ');
    details.append(summary,text);item.append(details);
  }
  return item;
}
function selection() {
  return (state?.services || []).filter(service=>service.access_method==='carsi'
    && service.preparation?.status!=='Unavailable' && !excludedServices.has(service.id)).map(service=>service.id);
}
function render() {
  $('login-start').disabled=!selection().length || unavailable();
  $('login-cancel').hidden=!state?.active || Boolean(state.finished_at);
  $('login-cancel').disabled=busy || Boolean(state?.cancel_requested);
  if(!state){$('login-status').textContent=readError || '正在读取已保存的 Services…';$('login-services').replaceChildren();return;}
  const phase=state.finished_at && !state.resources_released?'Login 已结束，等待资源释放':
    state.active && state.cancel_requested?'正在取消':({preparing:'正在准备 Services',completed:'准备结束',failed:'Login 失败',
   interrupted:'Browser 连接已中断',canceled:'Login 已取消'})[state.phase] || '';
  const availability=state.supported===false?'Browser 连接暂不可用':state.admission_open===false?'维护期间暂停准备 Services':'';
  const batch=state.workflow_id?state.services.filter(service=>service.preparation?.workflow_id===state.workflow_id):[];
  const opened=batch.filter(service=>service.preparation.status==='Opened').length;
  $('login-status').textContent=readError || (state.services.length?[phase,batch.length && `${opened} / ${batch.length} Services opened`,availability].filter(Boolean).join(' · '):
    '请先在 Library 的 Service 目录中保存 Service。');
  const focused=document.activeElement,action=focused?.dataset.loginAction;
  const focusedKey=focused?.closest('[data-login-key]')?.dataset.loginKey;
  const expanded=new Set([...$('login-main').querySelectorAll('.login-service-row details[open]')]
    .map(details=>details.closest('[data-login-key]').dataset.loginKey));
  const rows=state.services.map(service=>row(service.name,service.preparation,
    {id:service.id,manual:service.access_method==='manual',accessURL:service.access_url}));
  for(const entry of rows)if(entry && expanded.has(entry.dataset.loginKey)){
    const details=entry.querySelector('details');if(details)details.open=true;
  }
  $('login-services').replaceChildren(...rows);
  if(selectedService){
    const match=rows.find(node=>node.dataset.serviceId===selectedService);
    if(match){match.scrollIntoView({block:'nearest'});match.focus({preventScroll:true});selectedService=null;}
  }else if(focusedKey){
    const entry=rows.find(node=>node?.dataset.loginKey===focusedKey);
    (action?entry?.querySelector(`[data-login-action="${action}"]:not(:disabled)`):entry)?.focus({preventScroll:true});
  }
}
async function refresh() {
  try {await business.refresh('login');}
  catch(error){if(!error.stale){readError=error.message;render();}}
}
async function mutate(action,body) {
  if(busy || recovering || (action==='start' && unavailable()) || (action==='cancel' && state?.cancel_requested))return;
  const generation=context;
  let submitted=false;
  busy=true;render();
  try {
    if(action==='start' && window.allfoldAutosave && !await window.allfoldAutosave.flush()){
      allfoldUI.notice('配置尚未保存，请处理保存状态后重试。');return;
    }
    if(generation!==context || (action==='start' && state?.active))return;
    submitted=true;await allfoldUI.request('/api/login/'+action,body);
  }catch(error){if(generation===context)recovering=true;allfoldUI.notice(error.message);}
  finally{
    if(submitted)await refresh();
    busy=false;render();
  }
}
$('login-start').addEventListener('click',()=>mutate('start',{service_ids:selection()}));
$('login-cancel').addEventListener('click',()=>{if(state?.workflow_id)void mutate('cancel',{workflow_id:state.workflow_id});});
const accessVisible=()=>window.workspaceNavigation.current()==='settings' && !$('login-main').hidden;
let accessActive=false;
window.addEventListener('workspace-navigation-state',()=>{
  const active=accessVisible();
  if(active && !accessActive){
    if(recovering)void refresh();else business.activate('login');
  }
  accessActive=active;
});
window.addEventListener('access-service-selected',event=>{selectedService=event.detail.serviceId;render();});
business.watch('login',(next,metadata)=>{
  readError=metadata?.error?.message || '';
  if(readError){render();return;}
  if(next===null){context++;excludedServices.clear();selectedService=null;}
  recovering=false;state=next;render();
},{active:accessVisible});
