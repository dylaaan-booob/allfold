'use strict';
(() => {
const $=id=>document.getElementById(id);
const pad=n=>String(n).padStart(2,'0');
const listActive=()=>window.workspaceNavigation.current()==='workspace';
const syncNavigation=()=>window.workspaceNavigation.refresh();
const paragraphLayout=window.ParagraphLayout?.create($('paper-abstract'),{scrollRoot:$('paper-detail')});
const paperTools={paperId:null,fields:null,loading:false,error:'',generation:0,pending:false,focus:null,needsReload:false,resetRevision:null,inputTarget:null};
const paperToolsBusy=()=>paperTools.pending || $('paper-tools-dialog').open;
const readerBusy=paperToolsBusy;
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
  text('paper-identifiers',Object.entries(paper.external_ids).filter(([key])=>key!=='doi').map(([key,value])=>`${key}: ${value}`).join('; ') || '—');
  text('paper-indexed-terms',(paper.indexed_terms || []).map(item=>`${item.value}${item.kind || item.source ? ` (${[item.kind,item.source].filter(Boolean).join(' · ')})` : ''}`).join('; ') || '—');
  text('paper-providers',(paper.sources || []).map(source=>`${source.provider}${source.role?` (${source.role})`:''}: ${source.record_id}${source.version?` · ${source.version}`:''}`).join('; ') || '—');
  const doi=paper.external_ids.doi;
  text('paper-doi',doi || 'DOI unavailable');
  const link=doi?`https://doi.org/${encodeURI(doi)}`:null;
  if(link && $('paper-doi').getAttribute('href')!==link)$('paper-doi').setAttribute('href',link);
  else if(!link && $('paper-doi').hasAttribute('href'))$('paper-doi').removeAttribute('href');
  detail.dataset.paperId=paper.id;
  if (changed) detail.scrollTop=0;
  if(changed)resetMaterialList();
  refreshMaterialList(paper);
  renderPaperTools((!previous || ['abstract','authors','publication_date'].some(differs)) && !paperToolsBusy());
  renderReadingControls({background:true});
}
function renderReadingControls({background=false}={}) {
  if(!background){syncNavigation();window.dispatchEvent(new Event('paper-reading-state'));}
  const paper=currentPaper();if(!paper)return;
  const busy=paperToolsBusy();
  const single=readingIds.length<=1;
  for(const id of ['previous-paper','next-paper'])$(id).disabled=busy || single;
  renderCompletionControls(paper);
  renderBodyControls(paper);
  renderMaterialControls(paper);
}
const bodyRequests=new Set();
const completionRequests=new Set();
const taskStateLabels={queued:'等待执行',running:'执行中',completed:'已完成',partial:'部分完成',failed:'未完成',
  cancelled:'已取消',cancelling:'正在取消',interrupted:'已中断',cleaning_up:'正在释放资源'};
const completionReasons={storage_error:'数据库写入失败',body_acquired:'正文已关联',authority_revoked:'执行权限已变更',
  application_restart:'应用已重启',cancelled:'',expired:'已达执行期限'};
function renderCompletionControls(paper) {
  const completion=paper.completion, active=Boolean(completion?.active);
  const unavailable=completionRequests.has(paper.id) || !paper.admission.repository || paper.body_acquired;
  $('paper-completion').hidden=paper.body_acquired && !active;
  $('paper-complete-api').disabled=unavailable || active;
  $('paper-complete-web').disabled=unavailable || active || !paper.admission.native;
  $('paper-completion-retry').hidden=!['failed','partial','cancelled','interrupted'].includes(completion?.status);
  $('paper-completion-retry').disabled=unavailable || active || (completion?.operation==='web' && !paper.admission.native);
  $('paper-completion-cancel').hidden=!active;
  $('paper-completion-cancel').disabled=completionRequests.has(paper.id) || completion?.cancel_requested;
  $('paper-completion-status').hidden=!completion;
  const label=completion?.operation==='web'?'Web Completion':'API Completion';
  const reason=completionReasons[completion?.reason] ?? completion?.reason;
  $('paper-completion-status').textContent=completion?[label,completion.cancel_requested && active?'正在取消':taskStateLabels[completion.status],reason].filter(Boolean).join(' · '):'';
}
for(const operation of ['api','web'])$('paper-complete-'+operation).addEventListener('click',()=>{
  void completionAction('completion',{operation});
});
$('paper-completion-retry').addEventListener('click',()=>void completionAction('completion/retry',{task_id:currentPaper()?.completion?.task_id}));
$('paper-completion-cancel').addEventListener('click',()=>void completionAction('tasks/cancel',{task_id:currentPaper()?.completion?.task_id}));
async function completionAction(path,body) {
  const paper=currentPaper();if(!paper || completionRequests.has(paper.id))return;
  const epoch=allfoldUI.repositoryEpoch;
  completionRequests.add(paper.id);renderCompletionControls(paper);
  try {await paperCommand(paper,path,body);}
  finally {
    if(epoch===allfoldUI.repositoryEpoch){completionRequests.delete(paper.id);renderReadingControls({background:true});}
  }
}

function renderBodyControls(paper) {
  const download=paper.download;
  const active=download.active;
  const replacing=download.mode==='replace',cancelled=download.status==='cancelled';
  const unsuccessful=(!paper.body_present || replacing) && ['failed','queued','running','cancelled'].includes(download.status);
  $('paper-download').hidden=!paper.body_present && (active || paper.body_acquired);
  $('paper-download').textContent=paper.body_present?'打开 PDF':'下载正文';
  $('paper-download').disabled=bodyRequests.has(paper.id) || !paper.admission.repository || (paper.body_present?!paper.admission.native:!download.available);
  $('paper-locate').hidden=!paper.body_present;
  $('paper-locate').disabled=bodyRequests.has(paper.id) || !paper.admission.repository || !paper.admission.native;
  $('paper-download-cancel').hidden=!active;
  $('paper-download-cancel').disabled=bodyRequests.has(paper.id) || !download?.cancel_available;
  const bytes=value=>value>=1048576?(value/1048576).toFixed(1)+' MB':value>=1024?Math.round(value/1024)+' KB':value+' B';
  const serviceReasons={'service-unassigned':'当前机构访问来源没有对应的 Service。','service-ambiguous':'当前机构访问来源的 Service 映射有歧义。',
    'service-missing':'当前机构访问来源的 Service 已不存在。','service-unprepared':'当前机构访问来源的 Service 尚未 Prepare。',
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
  else if(!paper.body_present && paper.body_acquired)text='PDF 原件当前不可用。';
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
  if(!active && paper.body_present && download?.status==='completed' && accessIssues.length)text='下载成功。已跳过无法使用的机构访问来源。';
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
      {body_generation:paper.download.qualification.body_generation};
    const result=await paperCommand(paper,path,body);
    if(result?.outcome==='missing')allfoldUI.notice('PDF 文件已缺失。可在 Materials 中修复正文。');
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
function resetMaterialList() {
  materialList.request?.abort();
  Object.assign(materialList,{request:null,offset:0,next:null,refresh:false});
  $('paper-supplement-url').value='';
  $('paper-material-status').textContent='';
  $('paper-material-prev').hidden=$('paper-material-next').hidden=true;
  $('paper-material-list').replaceChildren();$('paper-material-tasks').replaceChildren();
}
function renderMaterialControls(paper) {
  const active=paper.occupancy.download || bodyRequests.has(paper.id);
  const usable=paper.admission.repository;
  const hasAbstract=Boolean(paper.abstract?.trim());
  const bodyImport=$('paper-body-import');
  bodyImport.textContent=paper.body_present?'导入替换正文':paper.body_acquired?'重新导入正文':'导入正文';
  bodyImport.disabled=!usable || !paper.admission.native || active || (!hasAbstract && !paper.body_acquired);
  $('paper-body-fetch').hidden=!paper.body_acquired;
  $('paper-body-fetch').textContent=paper.body_present?'下载替换正文':'重新下载正文';
  $('paper-body-fetch').disabled=!usable || active || !paper.admission.native;
  $('paper-supplement-import').disabled=!usable || !paper.admission.native;
  $('paper-supplement-download').querySelector('button[type=submit]').disabled=!usable;
}
async function acquireMaterial(kind,operation,url,missingSupplement) {
  const paper=currentPaper();if(!paper)return;
  const isBody=kind==='body';
  const material={kind,operation};
  if(url)material.url=url;
  if(missingSupplement){
    if(paper.id!==missingSupplement.paperId)return;
    material.mode='repair';
    material.expected_material_id=missingSupplement.id;
    material.expected_original_task_id=missingSupplement.originalTaskId;
  }
  if(isBody && paper.body_acquired){
    if(paper.body_present && !window.confirm('确认替换当前正文？新原件成功保存后才会取代当前文件。'))return;
    material.mode=paper.body_present?'replace':'repair';
    material.expected_material_id=paper.material.id;
    material.expected_original_task_id=paper.material.original_task_id;
  }
  const epoch=allfoldUI.repositoryEpoch;
  if(isBody){bodyRequests.add(paper.id);renderMaterialControls(paper);renderBodyControls(paper);}
  try {
    const result=await paperCommand(paper,'materials/acquire',{material});
    if(result?.outcome==='accepted' && url && currentPaper()?.id===paper.id) $('paper-supplement-url').value='';
  }finally{
    if(epoch===allfoldUI.repositoryEpoch && isBody){bodyRequests.delete(paper.id);renderReadingControls({background:true});}
  }
}
$('paper-body-import').addEventListener('click',()=>void acquireMaterial('body','import'));
$('paper-body-fetch').addEventListener('click',()=>void acquireMaterial('body','download'));
$('paper-supplement-import').addEventListener('click',()=>void acquireMaterial('supplement','import'));
$('paper-supplement-download').addEventListener('submit',event=>{
  event.preventDefault();
  void acquireMaterial('supplement','download',$('paper-supplement-url').value.trim());
});

function materialButton(label,run) {
  const button=document.createElement('button');button.type='button';button.className='s-button';button.textContent=label;
  button.addEventListener('click',run);return button;
}
const documentStatusLabels={pending:'等待转换',queued:'等待转换',running:'转换中',succeeded:'已转换',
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
    else if(item.kind==='supplement' && paper.admission.repository && paper.admission.native){
      row.append(materialButton('重新导入',()=>void acquireMaterial('supplement','import',null,{
        paperId:paper.id,id:item.material_id,originalTaskId:item.original_task_id})));
    }
    if(processing?.result_available)row.append(materialButton('复制 Markdown 路径',()=>void copyMaterialLocation(paper,item,processing)));
    if(processing?.result_id && !processing.result_available)row.append(document.createTextNode(
      processing.result_available===false?'处理结果文件缺失':'处理结果可用性未知'));
    if(processing?.can_cancel)row.append(materialButton('取消转换',()=>void paperCommand(paper,'tasks/cancel',{
      task_id:processing.task_id,material_id:item.material_id})));
    else if(processing && item.available===true && paper.admission.repository){
      row.append(materialButton(processing.status==='succeeded'?'重新转换':'重试转换',()=>void paperCommand(
        paper,`materials/${item.material_id}/process`,{task_id:processing.task_id})));
    }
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
async function refreshMaterialList(paper=currentPaper()) {
  if(!paper || !$('paper-materials').open)return;
  if(materialList.request){materialList.refresh=true;return;}
  const request=materialList.request=new AbortController();
  const query=new URLSearchParams({scope:'paper',paper_id:paper.id,repository_id:paper.repository_id,offset:materialList.offset,limit:20});
  try {
    const detail=await allfoldUI.request(`/api/research/workspaces/views/read?${query}`,undefined,{signal:request.signal});
    if(materialList.request===request && currentPaper()?.id===paper.id){$('paper-material-status').textContent='';showMaterials(detail.paper.materials,paper);}
  }catch(error){
    if(materialList.request===request && !error.stale)$('paper-material-status').textContent=error.message;
  }finally{
    if(materialList.request===request){
      materialList.request=null;
      if(materialList.refresh){materialList.refresh=false;void refreshMaterialList();}
    }
  }
}
$('paper-materials').addEventListener('toggle',()=>{if($('paper-materials').open)void refreshMaterialList();});
$('paper-material-prev').addEventListener('click',()=>{materialList.offset=Math.max(0,materialList.offset-20);void refreshMaterialList();});
$('paper-material-next').addEventListener('click',()=>{if(materialList.next!=null){materialList.offset=materialList.next;void refreshMaterialList();}});
window.businessState.onChange('paper',({resources,resync,reason})=>{
  const paper=currentPaper();
  if(reason==='change' && paper && (resync || resources.includes(paper.id)))void refreshMaterialList(paper);
});
function renderPaperTools(reload=false) {
  const paper=currentPaper();
  const visible=Boolean(ready && listActive() && paper && !paper.body_acquired && window.visualDebug.enabled);
  $('paper-dev-tools').hidden=!visible;
  document.documentElement.classList.toggle('paper-tools-active',visible);
  const paperId=visible?paper.id:null;
  if(paperTools.paperId!==paperId){
    Object.assign(paperTools,{paperId,fields:null,error:'',loading:false,needsReload:false,resetRevision:null,generation:paperTools.generation+1});
    document.querySelectorAll('[data-paper-reset]').forEach(node=>{node.checked=false;});
  }
  if(!visible)return;
  if(reload)paperTools.needsReload=true;
  const checks=[...document.querySelectorAll('[data-paper-reset]')],checked=checks.some(node=>node.checked);
  if(!paperToolsBusy() && !paperTools.loading && !checked &&
      (paperTools.needsReload || (!paperTools.fields && !paperTools.error)))void loadPaperFields(paperId);
  const busy=paperToolsBusy();
  const toolReady=Boolean(paper.admission.repository && paperTools.fields && !paperTools.loading && !busy);
  checks.forEach(node=>{node.disabled=!toolReady;});
  $('paper-reset-fields').disabled=!toolReady || !checked;
  $('paper-abstract-input').disabled=!toolReady || Boolean(paperTools.fields.abstract?.trim());
  $('paper-tools-status').textContent=paperTools.pending?'正在保存…':paperTools.loading?'正在读取字段…':paperTools.error;
}
async function loadPaperFields(paperId) {
  const generation=++paperTools.generation;
  paperTools.loading=true;paperTools.fields=null;paperTools.error='';paperTools.needsReload=false;
  try {
    const fields=await allfoldUI.request(`/api/papers/${paperId}/fields?repository_id=${encodeURIComponent(allfoldUI.repositoryId || '')}`);
    if(generation===paperTools.generation && paperTools.paperId===paperId)paperTools.fields=fields;
  }catch(error){if(generation===paperTools.generation)paperTools.error=error.message;}
  finally {if(generation===paperTools.generation){paperTools.loading=false;renderPaperTools();}}
}
function updatePaperSave() {
  const target=paperTools.inputTarget && paperStore.get(paperTools.inputTarget.id);
  $('paper-dialog-save').disabled=paperTools.pending || !target?.admission.repository || target.body_acquired || !$('paper-input-text').value.trim();
}
window.businessState.onChange('workspace-structure',({reason})=>{
  if(reason==='change' || !paperTools.paperId)return;
  if(paperTools.loading){
    paperTools.generation++;paperTools.loading=false;
  }
  renderPaperTools(true);
});
function openAbstractInput() {
  const paper=currentPaper();
  if(!paper || $('paper-dev-tools').hidden || paperToolsBusy() || $('paper-abstract-input').disabled)return;
  paperTools.focus=document.activeElement;
  paperTools.inputTarget={id:paper.id,repository_id:paper.repository_id,revision:paperTools.fields?.revision};
  $('paper-tools-paper').textContent=paper.title;
  $('paper-dialog-error').textContent='';$('paper-input-text').value='';$('paper-dialog-save').disabled=true;
  $('paper-tools-dialog').showModal();renderReadingControls();$('paper-input-text').focus();
}

async function submitPaperEdit(kind) {
  const input=kind==='input', paper=currentPaper(), target=input?paperTools.inputTarget:paper;
  if(!target || paperTools.pending || (!input && !paperTools.fields))return;
  const fields=[...document.querySelectorAll('[data-paper-reset]:checked')].map(node=>node.dataset.paperReset);
  if(input ? $('paper-dialog-save').disabled : $('paper-reset-fields').disabled)return;
  const body={repository_id:target.repository_id,
    ...(input?{revision:target.revision,abstract:$('paper-input-text').value}
      :{revision:paperTools.resetRevision || paperTools.fields.revision,fields})};
  const epoch=allfoldUI.repositoryEpoch;
  paperTools.pending=true;$('paper-dialog-save').disabled=true;$('paper-dialog-cancel').disabled=true;
  $('paper-dialog-error').textContent='';renderReadingControls();
  let saved=false;
  try {
    const result=await allfoldUI.request(`/api/papers/${target.id}/${input?'abstract/input':'fields/reset'}`,body);
    if(epoch!==allfoldUI.repositoryEpoch)return;
    saved=true;
    if(input)$('paper-tools-dialog').close();
    else {
      document.querySelectorAll('[data-paper-reset]').forEach(node=>{node.checked=false;});
      paperTools.resetRevision=null;
    }
    paperTools.fields=null;
    const message=confirmPaperCommand(result,target.id,epoch);
    allfoldUI.notice(message || (input?'摘要已保存。':'所选字段已清空。'));
  }catch(error){
    if(epoch!==allfoldUI.repositoryEpoch)return;
    if(saved)allfoldUI.notice(`字段已保存，但界面刷新失败：${error.message}`);
    else if(input)$('paper-dialog-error').textContent=error.message;
    else {paperTools.error=error.message;allfoldUI.notice(error.message);}
  }finally{
    if(epoch!==allfoldUI.repositoryEpoch)return;
    paperTools.pending=false;$('paper-dialog-cancel').disabled=false;renderPaperTools(true);
    updatePaperSave();renderReadingControls();
    if(input && !$('paper-tools-dialog').open)$('paper-abstract-input').focus();
  }
}
$('paper-dev-tools').addEventListener('change',()=>{
  paperTools.resetRevision=document.querySelector('[data-paper-reset]:checked')
    ? paperTools.resetRevision || paperTools.fields?.revision : null;
  renderPaperTools();
});
$('paper-reset-fields').addEventListener('click',()=>void submitPaperEdit('reset'));
$('paper-abstract-input').addEventListener('click',openAbstractInput);
$('paper-input-text').addEventListener('input',updatePaperSave);
$('paper-dialog-save').addEventListener('click',()=>void submitPaperEdit('input'));
$('paper-dialog-cancel').addEventListener('click',()=>{if(!paperTools.pending)$('paper-tools-dialog').close();});
$('paper-tools-dialog').addEventListener('cancel',event=>{if(paperTools.pending)event.preventDefault();});
$('paper-tools-dialog').addEventListener('close',()=>{
  paperTools.inputTarget=null;
  if(!paperTools.pending)renderPaperTools(true);
  renderReadingControls();
  if(!paperTools.pending && paperTools.focus?.isConnected)paperTools.focus.focus();
});
function applyPaperResponse(result) {
  if(allfoldUI.isCurrentEnvelope(result))applyPaperChanges(paperStore.accept(result));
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
const repositorySources=new Map();
let sources;

function memberIds(filter='') {
  orderedIds ??= Array.from(paperStore.values()).sort(paperOrder).map(paper=>paper.id);
  const membership=researchWorkspaces.membership();
  if(!membership && !filter)return orderedIds;
  return orderedIds.filter(id=>(!membership || membership.has(id)) && (!filter || sourceOf(paperStore.get(id)).key===filter));
}
function paperEntry(id) {
  const paper=paperStore.get(id);
  if(!paper)return null;
  const {key:sourceKey,name:sourceName}=sourceOf(paper);
  return {paper,sourceKey,sourceName};
}
function paperSources() {
  if(!sources){
    repositorySources.clear();
    for(const paper of paperStore.values())if(paper.source_key && !repositorySources.has(paper.source_key))
      repositorySources.set(paper.source_key,{key:paper.source_key,name:paper.source_name});
    sources=[...repositorySources.values()].sort((left,right)=>left.name.localeCompare(right.name));
  }
  return sources;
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
  if(sourcesChanged)sources=undefined;
  if(paperTools.inputTarget && changedIds.has(paperTools.inputTarget.id))updatePaperSave();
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
  renderPaperTools();
}
window.workspaceReader={
  ready:()=>ready,
  busy:readerBusy,
  ids:memberIds,
  entry:paperEntry,
  sources:paperSources,
  renderReader,closeReader,
};
window.addEventListener('workspace-navigation-state',()=>renderPaperTools());
window.addEventListener('developer-mode-change',()=>renderReadingControls());
window.addEventListener('business-workspace-context',()=>{
  ready=false;explicitSync=undefined;
  allfoldUI.resetRepository();paperStore.clear();orderedIds=sources=undefined;repositorySources.clear();
  bodyRequests.clear();completionRequests.clear();resetMaterialList();
  Object.assign(paperTools,{paperId:null,fields:null,loading:false,error:'',pending:false,focus:null,needsReload:false,
    resetRevision:null,inputTarget:null,generation:paperTools.generation+1});
  if($('paper-tools-dialog').open)$('paper-tools-dialog').close();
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
    paragraphLayout?.suspend();
  },
  enter(){
    paragraphLayout?.resume();window.workspaceList?.enter();renderReadingControls();
  },
});
void paperUpdates.initialize().catch(()=>{});
})();
