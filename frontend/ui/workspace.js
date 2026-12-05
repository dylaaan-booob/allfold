'use strict';
(() => {
const $=id=>document.getElementById(id);
const pad=n=>String(n).padStart(2,'0');
const listActive=()=>['workspace','library'].includes(window.workspaceNavigation.current()) &&
  !$('list-view').closest('[hidden], [inert]');
const syncNavigation=()=>window.workspaceNavigation.refresh();
const paragraphLayout=window.ParagraphLayout?.create($('paper-abstract'),{scrollRoot:$('paper-detail')});
const abstractDialog=$('paper-abstract-dialog');
const abstractInput={target:null,pending:false};
const readerBusy=()=>abstractInput.pending || abstractDialog.open;
let ready=false,explicitSync;
let renderedPaper=null,readingIds=[];
const currentPaper=()=>renderedPaper && paperStore.get(renderedPaper.id);

const params=new URLSearchParams(location.search);
const view=params.get('view') || 'list',id=params.get('paper');
const validLink=view==='list' &&
  [...params.keys()].every(key=>['view','paper'].includes(key)) &&
  params.getAll('view').length<=1 && params.getAll('paper').length<=1 &&
  (!params.has('paper') || /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id));
window.allfoldUIInitialLink=validLink?{view,paper:id?.toLowerCase() || null}:null;

function renderPaperPosition() {
  const index=readingIds.indexOf(renderedPaper.id),position=`${pad(index+1)} / ${pad(readingIds.length)}`;
  if($('paper-position').textContent!==position)$('paper-position').textContent=position;
}
function renderPaper(previous) {
  const paper=currentPaper(); if (!paper) return;
  const text=(id,value)=>{if($(id).textContent!==value)$(id).textContent=value;};
  const differs=field=>!previous || JSON.stringify(previous[field])!==JSON.stringify(paper[field]);
  const detail=$('paper-detail'), changed=detail.dataset.paperId!==paper.id;
  if(changed)paragraphLayout?.clear();
  text('view-paper-title',paper.title || paper.identity_label);
  renderPaperPosition();
  text('paper-authors',paper.authors.join('; ') || 'Unknown');
  text('paper-date',paper.publication_date || 'Unknown');
  if(differs('abstract')){
    if(paragraphLayout && paper.abstract?.trim())paragraphLayout.setText(paper.abstract);
    else {
      paragraphLayout?.clear();
      text('paper-abstract',paper.abstract?.trim() ? paper.abstract : 'Unknown');
    }
  }
  if(['ordinary_dates','first_public_at','preprints'].some(differs))
    window.allfoldPaperDates.render(paper,$('paper-dates'),$('paper-date-evidence'));
  text('paper-source',paper.conference || paper.journal || paper.source_name || 'Unknown');
  const doi=paper.external_ids.doi;
  text('paper-identifiers',(paper.identities || []).filter(({namespace,value})=>namespace!=='doi' || value!==doi)
    .map(({namespace,value})=>`${namespace}: ${value}`).join('; ') || '—');
  text('paper-indexed-terms',(paper.indexed_terms || []).map(item=>`${item.value}${item.kind || item.source ? ` (${[item.kind,item.source].filter(Boolean).join(' · ')})` : ''}`).join('; ') || '—');
  text('paper-providers',(paper.sources || []).map(source=>`${source.provider}${source.role?` (${source.role})`:''}: ${source.record_id}${source.version?` · ${source.version}`:''}`).join('; ') || '—');
  text('paper-doi',doi || 'DOI unavailable');
  const link=doi?`https://doi.org/${encodeURI(doi)}`:null;
  if(link && $('paper-doi').getAttribute('href')!==link)$('paper-doi').setAttribute('href',link);
  else if(!link && $('paper-doi').hasAttribute('href'))$('paper-doi').removeAttribute('href');
  detail.dataset.paperId=paper.id;
  if (changed) detail.scrollTop=0;
  if(changed){resetMaterialList();void refreshPaperInfo(paper);}
  renderReadingControls({background:true});
}
function renderReadingControls({background=false}={}) {
  if(!background){syncNavigation();window.dispatchEvent(new Event('paper-reading-state'));}
  const paper=currentPaper();if(!paper)return;
  const busy=readerBusy();
  const single=readingIds.length<=1;
  for(const id of ['previous-paper','next-paper'])$(id).disabled=busy || single;
  renderCompletionControls(paper);
  renderBodyControls(paper);
  renderMaterialControls(paper);
  renderAbstractInput(paper);
}
const bodyRequests=new Set();
const completionRequests=new Set();
const taskStateLabels={queued:'等待执行',running:'执行中',completed:'已完成',partial:'部分完成',failed:'未完成',
  cancelled:'已取消',cancelling:'正在取消',interrupted:'已中断',cleaning_up:'正在释放资源'};
const completionReasons={storage_error:'数据库写入失败',body_acquired:'正文已关联',authority_revoked:'执行权限已变更',
  application_restart:'应用已重启',cancelled:'',expired:'已达执行期限'};
function renderCompletionControls(paper) {
  const completion=paper.completion, active=Boolean(completion?.active);
  const incomplete=['failed','partial','cancelled','interrupted'].includes(completion?.status);
  $('paper-completion').hidden=!active && !incomplete;
  $('paper-completion-cancel').hidden=!active;
  $('paper-completion-cancel').disabled=completionRequests.has(paper.id) || completion?.cancel_requested;
  const label=completion?.operation==='web'?'Web Completion':'API Completion';
  const reason=completionReasons[completion?.reason] ?? completion?.reason;
  const status=$('paper-completion-status');
  status.hidden=!active && !incomplete;
  status.textContent=status.hidden?'':[label,completion.cancel_requested && active?'正在取消':taskStateLabels[completion.status],reason].filter(Boolean).join(' · ');
}
$('paper-completion-cancel').addEventListener('click',async ()=>{
  const paper=currentPaper();if(!paper?.completion?.active || completionRequests.has(paper.id))return;
  const epoch=allfoldUI.repositoryEpoch;
  completionRequests.add(paper.id);renderCompletionControls(paper);
  try {await paperCommand(paper,'tasks/cancel',{task_id:paper.completion.task_id});}
  finally {
    if(epoch===allfoldUI.repositoryEpoch){completionRequests.delete(paper.id);renderReadingControls({background:true});}
  }
});

function renderBodyControls(paper) {
  const download=paper.download;
  const active=download.active;
  const replacing=download.mode==='replace',cancelled=download.status==='cancelled';
  const unsuccessful=(!paper.body_present || replacing) && ['failed','queued','running','cancelled'].includes(download.status);
  $('paper-download').hidden=!paper.body_present && active;
  $('paper-download').textContent=paper.body_present?(paper.material?.is_pdf===false?'打开正文':'打开 PDF'):'下载正文';
  $('paper-download').disabled=bodyRequests.has(paper.id) || !paper.admission.repository ||
    (paper.body_present?!paper.admission.native:!(download.available || download.repair_available));
  $('paper-locate').hidden=!paper.body_present;
  $('paper-locate').textContent=paper.material?.is_pdf===false?'定位正文':'定位 PDF';
  $('paper-locate').disabled=bodyRequests.has(paper.id) || !paper.admission.repository || !paper.admission.native;
  $('paper-download-cancel').hidden=!active;
  $('paper-download-cancel').disabled=bodyRequests.has(paper.id) || !download?.cancel_available;
  const bytes=value=>value>=1048576?(value/1048576).toFixed(1)+' MB':value>=1024?Math.round(value/1024)+' KB':value+' B';
  const serviceReasons={'service-unassigned':'当前机构访问来源没有对应的 Service。','service-ambiguous':'当前机构访问来源的 Service 映射有歧义。',
    'service-missing':'当前机构访问来源的 Service 已不存在。','service-unprepared':'当前机构访问来源的 Service 尚未 Prepare。',
    'service-unavailable':'当前机构访问来源的 Service 没有可用入口。',
    'service-invalidated':'当前来源使用的 Service 访问上下文已失效。'};
  const accessIssues=(download?.source_observations || []).filter(item=>serviceReasons[item.pdf_reason]);
  let text='';
  if(active){
    text=download.cleaning_up?'正在释放材料获取资源…':download.status==='queued'?'等待获取正文':download.operation==='import'?'正在导入正文':'正在下载正文';
    if(download.received_bytes>0)text+=' · '+bytes(download.received_bytes)+(download.total_bytes?' / '+bytes(download.total_bytes):'');
  }else if(paper.occupancy.download)text='正在等待此前的下载资源释放…';
  else if(unsuccessful){
    const action=replacing?'正文替换':download.mode==='repair'?'正文修复':download.operation==='import'?'导入':'下载';
    text=action+(cancelled?'已取消':'未完成');
  }
  else if(!paper.body_present && paper.body_acquired)text='正文原件当前不可用。';
  if(!active && unsuccessful && download.reason && !(replacing && cancelled)){
    const reasons={'storage-error':'数据库写入失败；存储恢复后可重新下载。','path-conflict':'目标 PDF 已存在，未覆盖文件。',
      'output-cleanup':'下载已结束，但临时文件清理失败。','file-io':'正文文件写入失败。',
      'native-output':'原生下载输出文件无法安全使用。','local-completion':'正文文件发布或关联失败。',
      'access-blocked':'当前来源访问受阻。','access-challenge':'当前来源需要完成验证。',
      'access-login':'当前来源需要登录。','access-authorization':'当前来源拒绝访问。',
      'entry-unavailable':'当前来源的下载入口不可用。','reader-unavailable':'当前来源的 Reader 不可用。',
      'native-action':'当前来源未取得正文。','parse-failed':'当前来源解析失败。',
      'partial-response':'当前来源只取得部分解析结果。','non-pdf':'当前响应不是 PDF。',
      'source-failed':'当前来源请求失败。','no-pdf-entry':'当前来源没有可用正文入口。',
      'no-pdf-candidates':'没有剩余的合格 PDF 候选。','provider-unavailable':'后续 PDF 来源不可用。',
      ...serviceReasons,
      'response-loop':'当前来源重复返回相同响应。','expired':'下载已到达父任务期限。',
      'cancelled':'下载已取消。','stale':'本次下载的 Paper 或任务资格已失效。'};
    const reason=reasons[download.reason];
    text=!replacing && reason?reason:[text,reason || download.reason].filter(Boolean).join(' · ');
  }
  if(!active && !paper.body_present && download?.source_observations?.some(item=>item.subsequent_attempted))text+=' 已尝试后续来源。';
  if(!active && paper.body_present && download?.status==='completed' && accessIssues.length)text='已跳过无法使用的机构访问来源。';
  if(!active && download?.warning)text=[text,download.warning].filter(Boolean).join(' ');
  $('paper-download-status').textContent=text;
  $('paper-download-status').title=accessIssues
    .map(item=>`${serviceReasons[item.pdf_reason]}${item.service_id?` · ${item.service_id}`:''}`).join('\n');
  $('paper-download-status').hidden=!text;
}
async function bodyAction(action) {
  const paper=currentPaper();if(!paper || bodyRequests.has(paper.id))return;
  const epoch=allfoldUI.repositoryEpoch;
  bodyRequests.add(paper.id);renderReadingControls({background:true});
  try {
    const path=action==='cancel'?'tasks/cancel':`body/${action}`;
    const body=action==='cancel'?{task_id:paper.download.task_id,attempt:paper.download.attempt}:
      {body_generation:paper.body_generation};
    const result=await paperCommand(paper,path,body);
    if(result?.outcome==='missing')allfoldUI.notice('正文原件已缺失，可重新下载或导入。');
  }
  finally{
    if(epoch===allfoldUI.repositoryEpoch){bodyRequests.delete(paper.id);renderReadingControls({background:true});}
  }
}
$('paper-download').addEventListener('click',()=>{
  if(currentPaper()?.body_present)void bodyAction('open');
  else void acquireMaterial('body','download');
});
$('paper-locate').addEventListener('click',()=>void bodyAction('locate'));
$('paper-download-cancel').addEventListener('click',()=>void bodyAction('cancel'));

async function paperCommand(paper,path,body) {
  const epoch=allfoldUI.repositoryEpoch;
  try {
    const result=await allfoldUI.request(`/api/papers/${paper.id}/${path}`,{repository_id:paper.repository_id,...body});
    if(epoch!==allfoldUI.repositoryEpoch)return;
    const message=confirmPaperCommand(result,paper.id,epoch);
    if(!result.repository_id)paperUpdates.invalidate(paper.id);
    if(message)allfoldUI.notice(message);
    if(result.accepted===false)allfoldUI.notice('该任务已结束或已变化。');
    return result;
  }catch(error){if(epoch===allfoldUI.repositoryEpoch && !error.stale)allfoldUI.notice(error.message);}
}

const materialList={request:null,offset:0,next:null,refresh:false};
const supplementRequests=new Set();
function resetMaterialList() {
  materialList.request?.abort();
  Object.assign(materialList,{request:null,offset:0,next:null,refresh:false});
  $('paper-workspaces').textContent='';
  $('paper-material-status').textContent='';
  $('paper-material-prev').hidden=$('paper-material-next').hidden=true;
  $('paper-material-list').replaceChildren();$('paper-material-tasks').replaceChildren();
}
function renderMaterialControls(paper) {
  const active=paper.download.active || paper.occupancy.download || Boolean(paper.occupancy.local) || bodyRequests.has(paper.id);
  const native=paper.admission.repository && paper.admission.native;
  const bodyImport=$('paper-body-import');
  bodyImport.hidden=paper.body_present || paper.download.active;
  bodyImport.disabled=!native || active || (!paper.abstract?.trim() && !paper.body_acquired);
  $('paper-supplement-import').disabled=!native || supplementRequests.has(paper.id);
}
async function acquireMaterial(kind,operation) {
  const paper=currentPaper();if(!paper)return;
  const isBody=kind==='body', requests=isBody?bodyRequests:supplementRequests;
  if(requests.has(paper.id) || (isBody && paper.body_present))return;
  const material={kind,operation};
  if(isBody && paper.body_acquired){
    material.mode='repair';
    material.expected_material_id=paper.material.id;
    material.expected_original_task_id=paper.material.original_task_id;
  }
  const epoch=allfoldUI.repositoryEpoch;
  requests.add(paper.id);renderReadingControls({background:true});
  try {
    const result=await paperCommand(paper,'materials/acquire',{material});
    if(result?.outcome==='accepted' || result?.outcome==='completed')void refreshPaperInfo();
  }finally{
    if(epoch===allfoldUI.repositoryEpoch){requests.delete(paper.id);renderReadingControls({background:true});}
  }
}
$('paper-body-import').addEventListener('click',()=>void acquireMaterial('body','import'));
$('paper-supplement-import').addEventListener('click',()=>void acquireMaterial('supplement','import'));

function materialButton(label,run) {
  const button=document.createElement('button');button.type='button';button.className='s-button';button.textContent=label;
  button.addEventListener('click',run);return button;
}
const documentStatusLabels={pending:'等待转换',queued:'等待转换',running:'转换中',
  failed:'转换失败',cancelled:'转换已取消',interrupted:'转换已中断'};
async function copyMaterialLocation(paper,item,processing) {
  const selection=processing?{representation:'processed',result_id:processing.result_id}:{};
  const result=await paperCommand(paper,`materials/${item.material_id}/locate`,selection);
  if(result?.status==='missing')allfoldUI.notice(processing?'处理结果文件缺失。':'材料原件缺失。');
  if(!result?.path)return;
  try{await navigator.clipboard.writeText(result.path);allfoldUI.notice(processing?'已复制 Markdown 路径。':'已复制原件路径。');}
  catch{allfoldUI.notice('无法复制材料路径。');}
}
function showMaterials(page,paper) {
  $('paper-material-list').replaceChildren(...page.items.map(item=>{
    const row=document.createElement('li');
    const processing=item.processing;
    row.textContent=[item.kind==='body'?'正文':item.display_name || 'Supplement',item.source_version,item.source_url,
      item.available===false?'原件缺失':item.available===null?'原件可用性未知':null,
      processing && documentStatusLabels[processing.status],processing?.reason,...(processing?.warnings || [])].filter(Boolean).join(' · ');
    if(item.available!==false)row.append(materialButton('复制原件路径',()=>void copyMaterialLocation(paper,item)));
    if(processing?.result_available)row.append(materialButton('复制 Markdown 路径',()=>void copyMaterialLocation(paper,item,processing)));
    if(processing?.result_id && !processing.result_available)row.append(document.createTextNode(
      processing.result_available===false?'处理结果文件缺失':'处理结果可用性未知'));
    if(processing?.can_cancel)row.append(materialButton('取消转换',()=>void paperCommand(paper,'tasks/cancel',{
      task_id:processing.task_id,material_id:item.material_id})));
    return row;
  }));
  $('paper-material-tasks').replaceChildren(...page.tasks.filter(task=>task.kind==='supplement' && task.status!=='completed').map(task=>{
    const row=document.createElement('li');
    row.textContent=[task.operation==='import'?'导入 Supplement':'下载 Supplement',taskStateLabels[task.status],task.reason].filter(Boolean).join(' · ');
    if(task.can_cancel)row.append(materialButton('取消',()=>void paperCommand(paper,'tasks/cancel',{task_id:task.task_id,attempt:task.attempt})));
    return row;
  }));
  materialList.next=page.next_offset;
  $('paper-material-prev').hidden=materialList.offset===0;
  $('paper-material-next').hidden=page.next_offset==null;
}
async function refreshPaperInfo(paper=currentPaper()) {
  if(!paper || !listActive() || $('list-sidebar').hidden || $('paper-info').hidden ||
      $('list-content').hasAttribute('data-research-panel'))return;
  if(materialList.request){materialList.refresh=true;return;}
  const request=materialList.request=new AbortController();
  const query=new URLSearchParams({scope:'paper',paper_id:paper.id,repository_id:paper.repository_id,offset:materialList.offset,limit:20});
  try {
    const detail=await allfoldUI.request(`/api/research/workspaces/views/read?${query}`,undefined,{signal:request.signal});
    if(materialList.request!==request || currentPaper()?.id!==paper.id)return;
    $('paper-workspaces').textContent=(detail.paper.workspaces || []).map(workspace=>
      workspace.name+(workspace.removed_at?' (Removed)':'')).join(' · ') || '—';
    $('paper-material-status').textContent='';
    if(detail.paper.materials)showMaterials(detail.paper.materials,paper);
  }catch(error){
    if(materialList.request===request && !error.stale)$('paper-material-status').textContent=error.message;
  }finally{
    if(materialList.request===request){
      materialList.request=null;
      if(materialList.refresh){materialList.refresh=false;void refreshPaperInfo();}
    }
  }
}
$('paper-materials').addEventListener('toggle',()=>{if($('paper-materials').open)void refreshPaperInfo();});
$('paper-material-prev').addEventListener('click',()=>{materialList.offset=Math.max(0,materialList.offset-20);void refreshPaperInfo();});
$('paper-material-next').addEventListener('click',()=>{if(materialList.next!=null){materialList.offset=materialList.next;void refreshPaperInfo();}});
window.businessState.onChange('research-workspace',()=>{void refreshPaperInfo();});
window.businessState.onChange('paper',({resources,resync,reason})=>{
  const paper=currentPaper();
  if(reason==='change' && paper && (resync || resources.includes(paper.id)) && $('paper-materials').open)
    void refreshPaperInfo(paper);
});
function renderAbstractInput(paper) {
  const button=$('paper-abstract-input');
  button.hidden=!paper.abstract_revision;
  button.disabled=!paper.admission.repository || readerBusy();
}
function updateAbstractSave() {
  if(!abstractInput.target)return;
  const paper=paperStore.get(abstractInput.target.id);
  const changed=paper?.abstract_revision!==abstractInput.target.revision;
  $('paper-dialog-save').disabled=abstractInput.pending || changed || !paper?.admission.repository || !$('paper-input-text').value.trim();
  if(changed && !abstractInput.pending)$('paper-dialog-error').textContent='该 Paper 的摘要已更新或当前不可编辑。';
}
$('paper-abstract-input').addEventListener('click',()=>{
  const paper=currentPaper();
  if(!paper?.abstract_revision || readerBusy() || $('paper-abstract-input').disabled)return;
  abstractInput.target={id:paper.id,repository_id:paper.repository_id,revision:paper.abstract_revision};
  $('paper-abstract-paper').textContent=displayTitle(paper);
  $('paper-dialog-error').textContent='';$('paper-input-text').value='';
  updateAbstractSave();abstractDialog.showModal();renderReadingControls();$('paper-input-text').focus();
});
$('paper-abstract-form').addEventListener('submit',async event=>{
  event.preventDefault();
  const target=abstractInput.target;
  if(!target || $('paper-dialog-save').disabled)return;
  const {id,...authority}=target, epoch=allfoldUI.repositoryEpoch;
  abstractInput.pending=true;$('paper-dialog-cancel').disabled=true;
  $('paper-dialog-error').textContent='';updateAbstractSave();
  try {
    const result=await allfoldUI.request(`/api/papers/${id}/abstract/input`,{...authority,abstract:$('paper-input-text').value});
    if(epoch!==allfoldUI.repositoryEpoch)return;
    abstractDialog.close();
    const message=confirmPaperCommand(result,id,epoch);
    allfoldUI.notice(message || '摘要已保存。');
  }catch(error){
    if(epoch===allfoldUI.repositoryEpoch && !error.stale)$('paper-dialog-error').textContent=error.message;
  }finally{
    if(epoch===allfoldUI.repositoryEpoch){
      abstractInput.pending=false;$('paper-dialog-cancel').disabled=false;
      updateAbstractSave();renderReadingControls();
    }
  }
});
$('paper-input-text').addEventListener('input',updateAbstractSave);
$('paper-dialog-cancel').addEventListener('click',()=>{if(!abstractInput.pending)abstractDialog.close();});
abstractDialog.addEventListener('cancel',event=>{if(abstractInput.pending)event.preventDefault();});
abstractDialog.addEventListener('close',()=>{
  abstractInput.target=null;
  renderReadingControls();
  if(!$('paper-abstract-input').hidden)$('paper-abstract-input').focus();
  else $('paper-abstract-heading').focus();
});
function applyPaperResponse(result) {
  if(!allfoldUI.isCurrentEnvelope(result))return;
  if(result.revision>=snapshotRevision) checkSourceAssociations(result.association_revision);
  applyPaperChanges(paperStore.accept(result));
}
function confirmPaperCommand(result,paperId,epoch) {
  if(epoch!==allfoldUI.repositoryEpoch || result.repository_id!==allfoldUI.repositoryId)return null;
  try {
    applyPaperResponse(result);
  }catch(error){
    paperUpdates.invalidate(paperId);
    return `操作已完成，但界面刷新失败：${error.message}`;
  }
  if(!result.paper || result.refresh_error)paperUpdates.invalidate(paperId);
  return result.refresh_error || result.warning;
}
const displayTitle=paper=>paper?.title || paper?.identity_label || '';
const sourceOf=paper=>({key:paper?.source_key || 'unassigned',name:paper?.source_name || 'Unassigned'});
const orderText=(left,right)=>left===right?0:left<right?-1:1;
const paperOrder=(left,right)=>orderText(right.discovered_at || '',left.discovered_at || '') ||
  orderText(right.publication_date || '',left.publication_date || '') ||
  orderText(displayTitle(left),displayTitle(right)) || orderText(left.id,right.id);
let orderedIds;
let associationRevision, snapshotRevision;

function memberIds(filter='',{library=false}={}) {
  orderedIds ??= Array.from(paperStore.values()).sort(paperOrder).map(paper=>paper.id);
  if(library && !filter)return orderedIds;
  const membership=researchWorkspaces.membership();
  return orderedIds.filter(id=>(library || membership.has(id)) && (!filter || sourceOf(paperStore.get(id)).key===filter));
}
function paperEntry(id) {
  const paper=paperStore.get(id);
  if(!paper)return null;
  const {key:sourceKey,name:sourceName}=sourceOf(paper);
  return {paper,sourceKey,sourceName};
}
function paperSources(ids) {
  const sources=new Map();
  for(const id of ids){
    const {key,name}=sourceOf(paperStore.get(id));
    if(!sources.has(key))sources.set(key,{key,name});
  }
  return [...sources.values()].sort((left,right)=>left.name.localeCompare(right.name));
}
function updateSnapshotCount() {
  const count=memberIds().length;
  $('snapshot-label').textContent=`${count} ${count===1?'PAPER':'PAPERS'}`;
}
function applyPaperChanges(changes) {
  if(!changes.length)return;
  const changedIds=new Set(),reordered=new Set();
  let sourcesChanged=false,searchChanged=false;
  for(const {id,previous,paper} of changes){
    changedIds.add(id);
    if(!previous || !paper || paperOrder(previous,paper)!==0)reordered.add(id);
    if(previous?.source_key!==paper?.source_key || previous?.source_name!==paper?.source_name)sourcesChanged=true;
    if(previous?.conference!==paper?.conference || previous?.journal!==paper?.journal ||
        previous?.external_ids?.doi!==paper?.external_ids?.doi)searchChanged=true;
  }
  if(reordered.size){orderedIds=undefined;updateSnapshotCount();}
  if(abstractInput.target && changedIds.has(abstractInput.target.id))updateAbstractSave();
  window.dispatchEvent(new CustomEvent('workspace-data-changed',{detail:{changedIds,reordered,sourcesChanged}}));
  if(searchChanged || reordered.size || sourcesChanged)workspaceSearch.refresh();
}
window.addEventListener('research-workspace-selection',()=>{
  updateSnapshotCount();
  window.dispatchEvent(new Event('workspace-data-changed'));
});
function renderReader(paperId,ids) {
  const paper=paperStore.get(paperId),previous=renderedPaper;
  if(!paper)return;
  renderedPaper=paper;readingIds=ids;
  if(previous!==paper){
    renderPaper(previous?.id===paperId?previous:null);
  }else{
    renderPaperPosition();
    renderReadingControls({background:true});
  }
}
function closeReader() {
  if(!renderedPaper)return;
  renderedPaper=null;readingIds=[];
  paragraphLayout?.clear();
  for(const id of ['view-paper-title','paper-position','paper-authors','paper-date','paper-source',
    'paper-identifiers','paper-indexed-terms','paper-providers','paper-doi','paper-abstract','paper-completion-status','paper-download-status'])$(id).replaceChildren();
  resetMaterialList();
  window.allfoldPaperDates.render(null,$('paper-dates'),$('paper-date-evidence'));
  $('paper-doi').removeAttribute('href');delete $('paper-detail').dataset.paperId;
}
function capturePosition() {
  const detail=$('paper-detail');
  if(!renderedPaper || !detail.clientHeight)return null;
  return {paperId:renderedPaper.id,top:detail.scrollTop,paragraph:paragraphLayout?.capturePosition()};
}
function restorePosition(saved) {
  const detail=$('paper-detail');
  if(!renderedPaper || !detail.clientHeight)return false;
  const position=saved?.paperId===renderedPaper.id?saved:null;
  detail.scrollTop=position?.top ?? 0;
  paragraphLayout?.applyPosition(position?.paragraph);
  return true;
}
let readerVisible;
function updateReaderVisibility() {
  const visible=listActive();
  if(visible===readerVisible)return;
  readerVisible=visible;
  if(visible){
    paragraphLayout?.resume();
    void refreshPaperInfo();
  }else paragraphLayout?.suspend();
}
window.workspaceReader={
  ready:()=>ready,
  busy:readerBusy,
  ids:memberIds,
  entry:paperEntry,
  sources:paperSources,
  renderReader,closeReader,capturePosition,restorePosition,refreshInfo:refreshPaperInfo,updateVisibility:updateReaderVisibility,
};
window.addEventListener('workspace-navigation-state',updateReaderVisibility);
window.addEventListener('business-workspace-context',()=>{
  ready=false;explicitSync=undefined;
  allfoldUI.resetRepository();paperStore.clear();orderedIds=undefined;
  associationRevision=snapshotRevision=undefined;
  bodyRequests.clear();supplementRequests.clear();completionRequests.clear();resetMaterialList();
  Object.assign(abstractInput,{target:null,pending:false});
  $('paper-dialog-cancel').disabled=false;
  if(abstractDialog.open)abstractDialog.close();
  closeReader();updateSnapshotCount();
  $('load-status').textContent='正在载入 Workspace…';$('load-status').hidden=false;
  renderReadingControls();workspaceSearch.refresh();
});
function searchPaper({paper,sourceName}) {
  return {id:paper.id,name:displayTitle(paper),detail:paper.conference || paper.journal || sourceName,
    keywords:paper.external_ids.doi};
}
workspaceSearch.register('papers',{
  label:'Paper',
  *items(){for(const id of paperStore.ids())yield searchPaper(paperEntry(id));},
  get:paperEntry,
  select:({paper})=>window.workspaceList?.openPaper(paper.id),
});
const paperUpdates=window.createPaperUpdates({
  async sync(signal){
    const data=await allfoldUI.repository({signal});
    if(signal.aborted)return;
    if(!allfoldUI.isCurrentEnvelope(data))throw allfoldUI.staleResponse();
    associationRevision=data.association_revision;snapshotRevision=data.revision;
    applyPaperChanges(paperStore.acceptSnapshot(data));
    researchWorkspaces.observeRepository(data.repository_id);
    if(!ready){
      ready=true;$('load-status').hidden=true;
      updateSnapshotCount();
      window.dispatchEvent(new Event('workspace-ready'));
      renderReadingControls();
    }
  },
  apply:applyPaperResponse,
  report(error){
    if(!ready)$('load-status').textContent=`读取失败：${error.message}`;
    allfoldUI.notice(error.message);
  },
});
function checkSourceAssociations(revision) {
  if(revision && associationRevision && revision!==associationRevision)paperUpdates.invalidateSnapshot();
}
window.addEventListener('allfold:source-projection',event=>checkSourceAssociations(event.detail.associationRevision));
window.businessState.onChange('library',({reason})=>{
  if(reason==='change')paperUpdates.invalidateSnapshot();
});
window.uiWorkspace={
  ready:()=>ready,
  async refresh(){
    const work=paperUpdates.synchronize().then(()=>researchWorkspaces.refresh());
    explicitSync=work;syncNavigation();
    try{
      await work;
      if(!ready)throw new Error($('load-status').textContent);
    }finally{
      if(explicitSync===work){explicitSync=undefined;syncNavigation();}
    }
  },
};
window.addEventListener('pagehide',event=>{
  if(!event.persisted)paragraphLayout?.destroy();
});
window.workspaceNavigation.register('workspace',{
  canNavigate:()=>!readerBusy() && !explicitSync,
  leave(){
    window.workspaceList?.rememberReadingPosition();
    paragraphLayout?.suspend();readerVisible=false;
  },
  select(){
    window.workspaceList?.mountWorkspace();renderReadingControls({background:true});
  },
});
void paperUpdates.initialize().catch(()=>{});
})();
