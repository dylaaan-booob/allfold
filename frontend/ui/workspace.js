'use strict';
(() => {
const $=id=>document.getElementById(id);
const pad=n=>String(n).padStart(2,'0');
const listActive=()=>window.workspaceNavigation.current()==='workspace';
const syncNavigation=()=>window.workspaceNavigation.refresh();
const paperMetadata=$('paper-metadata-details');
const paragraphLayout=window.ParagraphLayout?.create($('paper-abstract'),{scrollRoot:$('paper-detail')});
const paperTools={paperId:null,fields:null,loading:false,error:'',generation:0,pending:false,focus:null,needsReload:false,resetRevision:null,inputTarget:null};
const paperToolsBusy=()=>paperTools.pending || $('paper-tools-dialog').open;
const readerBusy=()=>decisionPending || paperToolsBusy();
let ready=false,decisionPending=false,explicitSync;
let renderedPaper=null,renderedSourceName,readingIds=[];
const currentPaper=()=>renderedPaper && paperStore.get(renderedPaper.id);

const params=new URLSearchParams(location.search);
const view=params.get('view') || 'list',id=params.get('paper');
const validLink=['list','candidates','downloaded','trash'].includes(view) &&
  [...params.keys()].every(key=>['view','paper'].includes(key)) &&
  params.getAll('view').length<=1 && params.getAll('paper').length<=1 &&
  (!params.has('paper') || /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id));
window.allfoldUIInitialLink=validLink?{view,paper:id?.toLowerCase() || null}:null;

function renderField(id, text, missing, bars=1) {
  const root=$(id); root.replaceChildren();
  if (!missing) { root.textContent=text; return; }
  const placeholder=document.createElement('span');placeholder.className='missing-field';
  placeholder.setAttribute('aria-label','暂无内容');
  for (let i=0;i<bars;i++) { const bar=document.createElement('span'); bar.className='missing-ink'; placeholder.append(bar); }
  root.append(placeholder);
}
function renderPaperPosition() {
  const index=readingIds.indexOf(renderedPaper.id),position=`${pad(index+1)} / ${pad(readingIds.length)}`;
  if($('paper-position').textContent!==position)$('paper-position').textContent=position;
}
function renderPaper(previous) {
  const paper=currentPaper(); if (!paper) return;
  const text=(id,value)=>{if($(id).textContent!==value)$(id).textContent=value;};
  const differs=field=>!previous || JSON.stringify(previous[field])!==JSON.stringify(paper[field]);
  const detail=$('paper-detail'), changed=detail.dataset.paperId!==paper.id;
  if(changed) {paperMetadata.open=true;paragraphLayout?.clear();}
  text('view-paper-title',paper.title || paper.identity_label); text('view-paper-id',paper.id);
  renderPaperPosition();
  renderPaperFields(paper, ['abstract','authors','publication_date'].filter(differs));
  if(['ordinary_dates','first_public_at','preprints'].some(differs))
    window.allfoldPaperDates.render(paper,$('paper-dates'),$('paper-date-evidence'));
  text('paper-source',paper.conference || paper.journal || renderedSourceName || '—');
  text('paper-identifiers',Object.entries(paper.external_ids).filter(([key])=>key!=='doi').map(([key,value])=>`${key}: ${value}`).join('; ') || '—');
  text('paper-indexed-terms',(paper.indexed_terms || []).map(item=>`${item.value}${item.kind || item.source ? ` (${[item.kind,item.source].filter(Boolean).join(' · ')})` : ''}`).join('; ') || '—');
  text('paper-providers',(paper.sources || []).map(source=>`${source.provider}${source.role?` (${source.role})`:''}: ${source.record_id}${source.version?` · ${source.version}`:''}`).join('; ') || '—');
  const doi=paper.external_ids.doi;
  text('paper-doi',doi || 'DOI unavailable');
  const link=doi?`https://doi.org/${encodeURI(doi)}`:null;
  if(link && $('paper-doi').getAttribute('href')!==link)$('paper-doi').setAttribute('href',link);
  else if(!link && $('paper-doi').hasAttribute('href'))$('paper-doi').removeAttribute('href');
  detail.dataset.paperId=paper.id;
  detail.classList.toggle('abstract-locked', !paper.abstract?.trim());
  if (changed) detail.scrollTop=0;
  renderPaperTools((!previous || ['abstract','authors','publication_date'].some(differs)) && !paperToolsBusy());
  renderReadingControls({background:true});
  if(differs('abstract'))fillAbstractPlaceholder();
}
function renderPaperFields(paper, fields) {
  if (fields.includes('authors')) {
    renderField('paper-authors',paper.authors.join(', '),!paper.authors.length);
    if (paper.authors.length) {
      $('paper-authors').replaceChildren(...paper.authors.flatMap((name,index) => {
        const author=document.createElement('span'); author.className='paper-author'; author.textContent=name;
        return index ? [document.createTextNode('; '),author] : [author];
      }));
    }
  }
  if (fields.includes('publication_date')) {
    renderField('paper-date',paper.publication_date,!paper.publication_date);

  }
  if (fields.includes('abstract')) {
    if(paragraphLayout && paper.abstract?.trim()) {
      paragraphLayout.setText(paper.abstract);
    } else {
      paragraphLayout?.clear();
      renderField('paper-abstract',paper.abstract,!paper.abstract?.trim());
    }
  }
  const missing=Number(!paper.authors.length)+Number(!paper.publication_date);
  $('paper-metadata-summary').textContent=`Infos${missing ? ` · ${missing} missing` : ''}`;
}
function fillAbstractPlaceholder() {
  const placeholder=$('paper-abstract').querySelector('.missing-field');
  if(!placeholder || !currentPaper() || !listActive())return;
  const root=$('paper-abstract'), metrics=abstractLineMetrics(root);
  const top=metrics.top+24;
  root.style.setProperty('--abstract-ink-top',`${top}px`);
  root.style.setProperty('--abstract-ink-height',`${metrics.height}px`);
  root.style.setProperty('--abstract-line-height',`${metrics.lineHeight}px`);
  const height=root.getBoundingClientRect().height;
  const count=Math.max(1,Math.ceil((height-top)/metrics.lineHeight));
  placeholder.replaceChildren(...Array.from({length:count},(_,i) => {
    const bar=document.createElement('span'); bar.className='missing-ink';
    bar.style.setProperty('--abstract-line',i);
    if (i===count-1) bar.style.height=`${Math.max(0,height-top-i*metrics.lineHeight)}px`;
    return bar;
  }));
}
function paperOccupied(paper) {
  return paper.occupancy.collection || paper.occupancy.download || paper.occupancy.local !== null;
}
function renderReadingControls({background=false}={}) {
  if(!background){syncNavigation();window.dispatchEvent(new Event('paper-reading-state'));}
  const paper=currentPaper();if(!paper)return;
  const busy=decisionPending || paperToolsBusy();
  const single=readingIds.length<=1;
  for(const id of ['previous-paper','next-paper'])$(id).disabled=busy || single;
  const reading=listActive();
  $('reject-paper').hidden=paper.excluded;
  $('reject-paper').disabled=busy || !reading || !paper.admission.workspace;
  $('restore-paper').hidden=!paper.excluded;
  $('restore-paper').disabled=busy || !reading || !paper.admission.workspace;
  $('restore-paper').textContent=paper.metadata_present?'Restore':'解除排除';
  $('clear-paper-metadata').hidden=!paper.excluded || !paper.metadata_present;
  $('clear-paper-metadata').disabled=busy || !reading || !paper.admission.workspace || paperOccupied(paper);
  const collection=paper.collection;
  $('paper-collection').hidden=!paper.metadata_present;
  const collectionLabels={not_started:'尚未采集',queued:'等待采集',running:'正在采集',completed:'采集完成',failed:'采集未完成',cancelled:'采集已取消'};
  let collectionStatus=collectionLabels[collection.status] || '';
  if(collection.cleaning_up)collectionStatus='正在清理采集资源…';
  else if(!collection.active && paper.occupancy.collection)collectionStatus='正在等待此前的采集资源释放…';
  else if(!collection.active && ['queued','running'].includes(collection.status))collectionStatus='上次采集未结束';
  else if(collection.status==='failed' && collection.reason==='storage-error')collectionStatus='采集已结束，但数据库终态保存失败；存储恢复后可重试。';
  else if(collection.warning)collectionStatus=collection.warning;
  $('paper-collection-status').textContent=collectionStatus;
  $('paper-collection-retry').hidden=paper.excluded || !['failed','cancelled'].includes(collection.status);
  $('paper-collection-retry').disabled=busy || !collection.retry_available;
  const retryReasons={'paper-busy':'Paper 资源尚未结束','workspace-maintenance':'Workspace 暂时无法接受任务',
    'service-unprepared':'请先在 Login 中打开此 Manual Service','service-missing':'此 Paper 的 Service 已不存在'};
  $('paper-collection-retry').title=retryReasons[collection.retry_reason] || '';
  renderBodyControls(paper);
  if(!background)fillAbstractPlaceholder();
}
const bodyRequests=new Set();
function renderBodyControls(paper) {
  const download=paper.download;
  const active=download.active;
  const localDelete=paper.occupancy.local==='delete';
  $('paper-body-actions').hidden=!paper.occupancy.download && !paper.body_present && (!paper.metadata_present || paper.excluded);
  $('paper-download').hidden=!paper.body_present && (active || paper.excluded || !paper.metadata_present);
  $('paper-download').textContent=paper.body_present?'打开 PDF':'Download';
  $('paper-download').disabled=bodyRequests.has(paper.id) || !paper.admission.workspace || localDelete || (paper.body_present?!paper.admission.native:!download.available);
  $('paper-locate').hidden=!paper.body_present;
  $('paper-locate').disabled=bodyRequests.has(paper.id) || !paper.admission.workspace || localDelete || !paper.admission.native;
  $('paper-delete-body').hidden=!paper.body_present || !paper.excluded;
  $('paper-delete-body').disabled=bodyRequests.has(paper.id) || !paper.admission.workspace || paperOccupied(paper);
  $('paper-download-cancel').hidden=!active;
  $('paper-download-cancel').disabled=bodyRequests.has(paper.id) || !download?.cancel_available;
  const bytes=value=>value>=1048576?(value/1048576).toFixed(1)+' MB':value>=1024?Math.round(value/1024)+' KB':value+' B';
  const serviceReasons={'service-unassigned':'当前机构访问来源没有对应的 Service。','service-ambiguous':'当前机构访问来源的 Service 映射有歧义。',
    'service-missing':'当前机构访问来源的 Service 已不存在。','service-unprepared':'当前机构访问来源的 Service 尚未 Prepare。',
    'service-invalidated':'当前来源使用的 Service 访问上下文已失效。'};
  const accessIssues=(download?.source_observations || []).filter(item=>serviceReasons[item.pdf_reason]);
  let text='';
  if(active){
    text=download.cleaning_up?'正在清理下载资源…':download.status==='queued'?'等待下载':'正在下载';
    if(download.received_bytes>0)text+=' · '+bytes(download.received_bytes)+(download.total_bytes?' / '+bytes(download.total_bytes):'');
  }else if(paper.occupancy.download)text='正在等待此前的下载资源释放…';
  else if(!paper.body_present && ['failed','queued','running','cancelled'].includes(download.status))text=download.status==='cancelled'?'下载已取消':'下载未完成';
  if(!active && !paper.body_present && download?.reason){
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
    text=reasons[download.reason] || text;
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
  const workspace=paper.workspace_id,epoch=allfoldUI.workspaceEpoch,id=paper.id;
  const qualification=action==='cancel'?{task_id:paper.download.task_id,attempt:paper.download.attempt}:
    ['open','locate','delete'].includes(action)?{body_generation:paper.download.qualification.body_generation}:
      {qualification:{...paper.download.qualification,attempt:paper.download.attempt}};
  bodyRequests.add(id);renderBodyControls(paper);
  try {
    const result=await allfoldUI.request(`/api/papers/${id}/body/${action}`,{workspace_id:workspace,...qualification});
    const message=confirmPaperCommand(result,id,epoch);
    if(epoch===allfoldUI.workspaceEpoch){
      if(message)allfoldUI.notice(message);
      else if(result.outcome==='missing')allfoldUI.notice('PDF 文件已缺失，已移除当前正文关联。');
    }
  }catch(error){if(epoch===allfoldUI.workspaceEpoch && !error.stale)allfoldUI.notice(error.message);}
  finally{
    if(epoch===allfoldUI.workspaceEpoch){bodyRequests.delete(id);renderReadingControls();}
  }
}
$('paper-download').addEventListener('click',()=>void bodyAction(currentPaper()?.body_present?'open':'download'));
$('paper-locate').addEventListener('click',()=>void bodyAction('locate'));
$('paper-delete-body').addEventListener('click',()=>void bodyAction('delete'));
$('paper-download-cancel').addEventListener('click',()=>void bodyAction('cancel'));
$('paper-collection-retry').addEventListener('click',async()=>{
  const paper=currentPaper();
  if(!paper || $('paper-collection-retry').disabled)return;
  const workspace=paper.workspace_id, epoch=allfoldUI.workspaceEpoch, id=paper.id;
  const captured={attempt:paper.collection.attempt,token:{...paper.collection.retry.token}};
  decisionPending=true;renderReadingControls();
  try {
    const result=await allfoldUI.request(`/api/papers/${id}/collection/retry`,{workspace_id:workspace,...captured});
    const message=confirmPaperCommand(result,id,epoch);
    if(message)allfoldUI.notice(message);
  }catch(error){if(epoch===allfoldUI.workspaceEpoch && !error.stale)allfoldUI.notice(error.message);}
  finally {if(epoch===allfoldUI.workspaceEpoch){decisionPending=false;renderReadingControls();}}
});

function renderPaperTools(reload=false) {
  const paper=currentPaper();
  const visible=Boolean(ready && listActive() && paper?.metadata_present && !paper.excluded && window.visualDebug.enabled);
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
  const busy=decisionPending || paperToolsBusy();
  const toolReady=Boolean(paper.admission.workspace && paperTools.fields && !paperTools.loading && !busy);
  checks.forEach(node=>{node.disabled=!toolReady;});
  $('paper-reset-fields').disabled=!toolReady || !checked;
  $('paper-abstract-input').disabled=!toolReady || Boolean(paperTools.fields.abstract?.trim());
  $('paper-tools-status').textContent=paperTools.pending?'正在保存…':paperTools.loading?'正在读取字段…':paperTools.error;
}
async function loadPaperFields(paperId) {
  const generation=++paperTools.generation;
  paperTools.loading=true;paperTools.fields=null;paperTools.error='';paperTools.needsReload=false;
  try {
    const fields=await allfoldUI.request(`/api/papers/${paperId}/fields?workspace_id=${encodeURIComponent(allfoldUI.workspaceId || '')}`);
    if(generation===paperTools.generation && paperTools.paperId===paperId)paperTools.fields=fields;
  }catch(error){if(generation===paperTools.generation)paperTools.error=error.message;}
  finally {if(generation===paperTools.generation){paperTools.loading=false;renderPaperTools();}}
}
function updatePaperSave() {
  const target=paperTools.inputTarget && paperStore.get(paperTools.inputTarget.id);
  $('paper-dialog-save').disabled=paperTools.pending || !target?.admission.workspace || !target.metadata_present ||
    target.excluded || !$('paper-input-text').value.trim();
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
  paperTools.inputTarget={id:paper.id,workspace_id:paper.workspace_id,revision:paperTools.fields?.revision};
  $('paper-tools-paper').textContent=paper.title;
  $('paper-dialog-error').textContent='';$('paper-input-text').value='';$('paper-dialog-save').disabled=true;
  $('paper-tools-dialog').showModal();renderReadingControls();$('paper-input-text').focus();
}

async function submitPaperEdit(kind) {
  const input=kind==='input', paper=currentPaper(), target=input?paperTools.inputTarget:paper;
  if(!target || paperTools.pending || (!input && !paperTools.fields))return;
  const fields=[...document.querySelectorAll('[data-paper-reset]:checked')].map(node=>node.dataset.paperReset);
  if(input ? $('paper-dialog-save').disabled : $('paper-reset-fields').disabled)return;
  const body={workspace_id:target.workspace_id,
    ...(input?{revision:target.revision,abstract:$('paper-input-text').value}
      :{revision:paperTools.resetRevision || paperTools.fields.revision,fields})};
  const epoch=allfoldUI.workspaceEpoch;
  paperTools.pending=true;$('paper-dialog-save').disabled=true;$('paper-dialog-cancel').disabled=true;
  $('paper-dialog-error').textContent='';renderReadingControls();
  let saved=false;
  try {
    const result=await allfoldUI.request(`/api/papers/${target.id}/${input?'abstract/input':'fields/reset'}`,body);
    if(epoch!==allfoldUI.workspaceEpoch)return;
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
    if(epoch!==allfoldUI.workspaceEpoch)return;
    if(saved)allfoldUI.notice(`字段已保存，但界面刷新失败：${error.message}`);
    else if(input)$('paper-dialog-error').textContent=error.message;
    else {paperTools.error=error.message;allfoldUI.notice(error.message);}
  }finally{
    if(epoch!==allfoldUI.workspaceEpoch)return;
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
  if(epoch!==allfoldUI.workspaceEpoch || result.workspace_id!==allfoldUI.workspaceId)return null;
  try {
    applyPaperResponse(result);
  }catch(error){
    paperUpdates.invalidate(paperId);
    return `操作已完成，但界面刷新失败：${error.message}`;
  }
  if(!result.paper || result.refresh_error)paperUpdates.invalidate(paperId);
  return result.refresh_error || result.warning;
}
async function paperAction(action) {
  const paper=currentPaper();
  if(!paper || decisionPending || paperToolsBusy())return;
  const paperId=paper.id,workspaceId=allfoldUI.workspaceId,epoch=allfoldUI.workspaceEpoch;
  decisionPending=true;renderReadingControls();
  try {
    const result=await allfoldUI.request(`/api/ui/papers/${paperId}/${action}`,{workspace_id:workspaceId,expected_status:paper.status});
    const message=confirmPaperCommand(result,paperId,epoch);
    if(message)allfoldUI.notice(message);
  } catch(error) {if(epoch===allfoldUI.workspaceEpoch && !error.stale)allfoldUI.notice(error.message);}
  finally {if(epoch===allfoldUI.workspaceEpoch){decisionPending=false;renderReadingControls();}}
}

const statuses=['candidates','downloaded','trash'];
const statusOf=paper=>paper?.status==='candidate'?'candidates':
  paper?.status==='downloaded' || paper?.status==='trash'?paper.status:null;
const displayTitle=paper=>paper.title || paper.identity_label || '';
const unassigned={key:'unassigned',name:'Unassigned'};
let sources=new Map(),sourceStamp;
const sourceOf=paper=>sources.get(paper.journal_key) || unassigned;
const orderText=(left,right)=>left===right?0:left<right?-1:1;
const candidateOrder=(left,right)=>orderText(right.discovered_at || '',left.discovered_at || '') ||
  orderText(right.publication_date || '',left.publication_date || '') ||
  orderText(displayTitle(left),displayTitle(right)) || orderText(left.id,right.id);
const fileOrder=(left,right)=>(right.first_public_at || right.publication_date || '').localeCompare(left.first_public_at || left.publication_date || '') ||
  (right.discovered_at || '').localeCompare(left.discovered_at || '') || orderText(left.id,right.id);
const orderFor=status=>status==='candidates'?candidateOrder:fileOrder;
const lists=new Map();

function memberIds(status,filter='') {
  if(!statuses.includes(status))return [];
  if(!lists.has(status)){
    const papers=Array.from(paperStore.values()).filter(paper=>statusOf(paper)===status);
    lists.set(status,papers.sort(orderFor(status)).map(paper=>paper.id));
  }
  const ids=lists.get(status);
  return filter?ids.filter(id=>sourceOf(paperStore.get(id)).key===filter):ids;
}
function paperEntry(id) {
  const paper=paperStore.get(id),status=statusOf(paper);
  if(!status)return null;
  const {key:sourceKey,name:sourceName}=sourceOf(paper);
  return {paper,status,sourceKey,sourceName};
}
function updateSnapshotCount() {
  $('snapshot-label').textContent=`${memberIds('candidates').length} CANDIDATES / WORKSPACE`;
  $('downloaded-count').textContent=pad(memberIds('downloaded').length);
  $('trash-count').textContent=pad(memberIds('trash').length);
}
function applyPaperChanges(changes,{sourcesChanged=false}={}) {
  if(!sourcesChanged && !changes.length)return;
  const affected=new Set(),changedIds=new Set(),reordered=new Set();
  let searchChanged=sourcesChanged;
  for(const {id,previous,paper} of changes){
    changedIds.add(id);
    const before=statusOf(previous),after=statusOf(paper);
    if(!before && !after)continue;
    if(before!==after || orderFor(after)(previous,paper)!==0){
      reordered.add(id);
      for(const status of [before,after])if(status){affected.add(status);lists.delete(status);}
    }
    if(before!==after || previous.journal_key!==paper.journal_key || displayTitle(previous)!==displayTitle(paper)){
      if(after)affected.add(after);
      searchChanged=true;
    }
    if(previous?.conference!==paper?.conference || previous?.journal!==paper?.journal ||
        previous?.external_ids?.doi!==paper?.external_ids?.doi)searchChanged=true;
  }
  if(reordered.size)updateSnapshotCount();
  if(paperTools.inputTarget && changedIds.has(paperTools.inputTarget.id))updatePaperSave();
  window.dispatchEvent(new CustomEvent('workspace-data-changed',{detail:{statuses:affected,changedIds,reordered,sourcesChanged}}));
  if(searchChanged || reordered.size)workspaceSearch.refresh();
}
function updateSources(data) {
  if(sourceStamp && (data.observation<sourceStamp.observation || data.revision<sourceStamp.revision))return false;
  sourceStamp={revision:data.revision,observation:data.observation};
  if(sources.size===data.sources.length && data.sources.every(source=>sources.get(source.key)?.name===source.name))return false;
  sources=new Map(data.sources.map(source=>[source.key,source]));
  return true;
}
function renderReader(paperId,ids) {
  const paper=paperStore.get(paperId),previous=renderedPaper;
  if(!paper)return;
  const sourceName=sourceOf(paper).name;
  renderedPaper=paper;readingIds=ids;
  if(previous!==paper || renderedSourceName!==sourceName){
    renderedSourceName=sourceName;
    renderPaper(previous?.id===paperId?previous:null);
  }else{
    renderPaperPosition();
    renderReadingControls({background:true});
  }
}
function closeReader() {
  if(!renderedPaper)return;
  renderedPaper=null;renderedSourceName=undefined;readingIds=[];
  paragraphLayout?.clear();paperMetadata.open=false;
  for(const id of ['view-paper-title','view-paper-id','paper-position','paper-authors','paper-date','paper-source',
    'paper-identifiers','paper-indexed-terms','paper-providers','paper-doi','paper-abstract','paper-collection-status','paper-download-status'])$(id).replaceChildren();
  window.allfoldPaperDates.render(null,$('paper-dates'),$('paper-date-evidence'));
  $('paper-doi').removeAttribute('href');delete $('paper-detail').dataset.paperId;
  $('paper-metadata-summary').textContent='Infos';
  renderPaperTools();
}
window.workspaceReader={
  ready:()=>ready,
  busy:readerBusy,
  ids:memberIds,
  entry:paperEntry,
  sources:()=>sources.values(),
  renderReader,closeReader,
};
$('reject-paper').addEventListener('click',()=>void paperAction('reject'));
$('restore-paper').addEventListener('click',()=>void paperAction(currentPaper()?.metadata_present?'restore':'unexclude'));
$('clear-paper-metadata').addEventListener('click',()=>void paperAction('clear-metadata'));
new ResizeObserver(fillAbstractPlaceholder).observe($('list-reader'));
window.allfoldAppearance.subscribe(({fontsChanged,sizeChanged,uiTextSizeChanged})=>{
  if(fontsChanged || sizeChanged || uiTextSizeChanged)fillAbstractPlaceholder();
});
document.fonts.addEventListener('loadingdone',fillAbstractPlaceholder);
window.addEventListener('workspace-navigation-state',()=>renderPaperTools());
window.addEventListener('developer-mode-change',()=>renderReadingControls());
window.addEventListener('business-workspace-context',()=>{
  ready=false;decisionPending=false;explicitSync=undefined;
  allfoldUI.resetWorkspace();paperStore.clear();lists.clear();sources.clear();sourceStamp=undefined;
  bodyRequests.clear();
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
  *items(){for(const status of statuses)for(const id of memberIds(status))yield searchPaper(paperEntry(id));},
  // Recheck the Paper's current classification or absence when opening the result.
  get:id=>({id}),
  select:({id})=>window.workspaceList?.openPaper(id),
});
const paperUpdates=window.createPaperUpdates({
  async sync(signal){
    const data=await allfoldUI.workspace({signal});
    if(signal.aborted)return;
    if(!allfoldUI.isCurrentEnvelope(data))throw allfoldUI.staleResponse();
    const sourcesChanged=updateSources(data);
    applyPaperChanges(paperStore.acceptSnapshot(data),{sourcesChanged});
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
    const work=paperUpdates.synchronize();
    explicitSync=work;syncNavigation();
    try{
      await work;
      if(!ready)throw new Error($('load-status').textContent);
    }finally{
      if(explicitSync===work){explicitSync=undefined;syncNavigation();}
    }
  },
};
window.workspaceRun={
  available:()=>ready && !readerBusy() && !window.uiRun?.active(),
  prepare:()=>paperUpdates.drain(),
};
window.addEventListener('pagehide',event=>{
  if(!event.persisted)paragraphLayout?.destroy();
});
window.workspaceNavigation.register('workspace',{
  canNavigate:()=>!readerBusy() && !explicitSync,
  leave(){
    paragraphLayout?.suspend();window.workspaceList?.leave();
  },
  enter(){
    paragraphLayout?.resume();window.workspaceList?.enter();renderReadingControls();
  },
});
void paperUpdates.initialize().catch(()=>{});
})();
