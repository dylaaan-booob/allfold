import {renderHistoryRecord,filterHistoryRecords,historyIntegrityMessage,requestDiagnosticBundle} from './history-view.js';
const $=id=>document.getElementById(id),dialog=$('history-dialog');
const business=window.businessState;
let focus,state;
async function csrfToken() {
  if(allfoldUI.csrf_token)return allfoldUI.csrf_token;
  const {token}=await allfoldUI.request('/api/business/bootstrap');
  return token;
}
async function exportTask(taskId=null) {
  const blob=await requestDiagnosticBundle(taskId,await csrfToken());
  const url=URL.createObjectURL(blob),link=document.createElement('a');
  link.href=url;link.download='allfold-diagnostics.zip';document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function render() {
  const records=$('history-records'),select=$('history-service-filter'),selected=select.value;
  const expanded=new Set([...records.querySelectorAll('details[open]')].map(node=>node.closest('[data-history-task]').dataset.historyTask));
  const services=new Set(state?.records.flatMap(record=>[record.details?.service_id,
    ...(record.details?.service_statistics || []).map(item=>item.service_id),
    ...(record.details?.results || []).map(item=>item.service_id)]).filter(Boolean));
  select.replaceChildren(...['',...services].map(id=>{const option=document.createElement('option');option.value=id;option.textContent=id || 'All Services';return option;}));
  select.value=services.has(selected)?selected:'';
  records.innerHTML=state?(filterHistoryRecords(state.records,select.value).map(renderHistoryRecord).join('') || '<p>尚无任务记录。</p>'):'';
  for(const node of records.querySelectorAll('details'))node.open=expanded.has(node.closest('[data-history-task]').dataset.historyTask);
  $('history-status').textContent=state?historyIntegrityMessage(state.integrity):'正在读取任务历史…';
}
async function refresh() {
  const button=$('history-refresh');button.disabled=true;
  try{await business.refresh('history');}
  catch(error){if(!error.stale)$('history-status').textContent=error.message;}
  finally{button.disabled=false;}
}
function open() {
  if(!dialog.open){focus=document.activeElement;dialog.showModal();}
  business.activate('history');
}
$('task-history-open').addEventListener('click',open);
workspaceSearch.registerCommand('task-history',{name:'Task History',run:open});
$('history-refresh').addEventListener('click',()=>void refresh());
$('history-service-filter').addEventListener('change',render);
$('history-close').addEventListener('click',()=>dialog.close());
dialog.addEventListener('close',()=>{if(focus?.isConnected && !focus.disabled)focus.focus({preventScroll:true});});
$('history-records').addEventListener('click',async event=>{
  const button=event.target.closest('[data-history-export]');if(!button || button.disabled)return;
  button.disabled=true;$('history-status').textContent='正在生成本地诊断包…';
  try {await exportTask(button.dataset.historyExport);$('history-status').textContent='诊断包已生成；仅在本地下载，未上传。';}
  catch(error){$('history-status').textContent=error.message;}
  finally {button.disabled=false;}
});
business.watch('history',(next,metadata)=>{
  if(metadata?.error){$('history-status').textContent=metadata.error.message;return;}
  state=next;render();
},{active:()=>dialog.open});
window.allfoldHistory={open,exportTask};
