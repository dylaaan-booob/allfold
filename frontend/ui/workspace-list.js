'use strict';
const $=id=>document.getElementById(id),reader=window.workspaceReader;
const statuses=['candidates','downloaded','trash'];
const emptyMessages={candidates:'当前没有待审阅文献。可选择 Run 检索新文献。',downloaded:'尚无已关联正文的文献。',trash:'回收区为空。'};
const index=$('list-index'),filterInput=$('list-source-filter'),indexToggle=$('list-index-toggle');
let link=window.allfoldUIInitialLink;
let status='candidates',filter='',filterName='',selected=null,missingPaper=false,ids=[];
let sourceOptions;
const indexRows=new Map(),indexPositions=new Map();
let indexResult,restorePending=false;
function applyReaderLayout(){
  const {maxWidth,gutter}=window.visualDebug.values('reader'),style=$('list-view').style;
  style.setProperty('--reader-max-width',maxWidth+'px');
  style.setProperty('--reader-gutter',gutter+'px');
}
applyReaderLayout();
window.visualDebug.subscribe('reader',({changed})=>{if(changed)applyReaderLayout();});
function rememberIndex(){
  if(indexResult!==undefined && index.clientHeight)indexPositions.set(indexResult,index.scrollTop);
}
function restoreIndex(){
  if(!restorePending || !index.clientHeight)return;
  index.scrollTop=indexPositions.get(indexResult) ?? 0;
  restorePending=false;
}
window.allfoldLayout.create({root:$('list-view'),onPanelToggle(side,open){
  if(side!=='left')return;
  if(open)restoreIndex();else rememberIndex();
}});
const shown=()=>window.workspaceNavigation.current()==='workspace';
const busy=()=>!reader.ready() || reader.busy() || $('run-view').open;

function indexRow(id) {
  let row=indexRows.get(id);
  if(row)return row;
  row=document.createElement('button');row.type='button';row.className='list-manager-row';row.dataset.indexId=id;
  for(const role of ['number','name']){
    const span=document.createElement('span');span.className='rhine-index-'+role;row.append(span);
  }
  row.addEventListener('click',()=>selectPaper(id));
  indexRows.set(id,row);
  return row;
}
function viewportAnchor(retained,reordered) {
  if(!index.clientHeight)return null;
  const bounds=index.getBoundingClientRect();
  for(const row of index.children){
    const id=row.dataset.indexId;
    if(!retained.has(id) || reordered?.has(id))continue;
    const box=row.getBoundingClientRect();
    if(box.bottom>bounds.top && box.top<bounds.bottom)return {row,top:box.top};
    if(box.top>=bounds.bottom)break;
  }
  return null;
}
function syncIndexSelection() {
  for(const [id,row] of indexRows){
    const value=String(id===selected);
    if(row.getAttribute('aria-current')!==value)row.setAttribute('aria-current',value);
  }
}
function patchIndex({preserveViewport,reordered}) {
  const retained=new Set(ids),focused=document.activeElement;
  const anchor=preserveViewport?viewportAnchor(retained,reordered):null;
  for(const [id,row] of indexRows)if(!retained.has(id)){row.remove();indexRows.delete(id);}
  ids.forEach((id,i)=>{
    const row=indexRow(id),{paper}=reader.entry(id);
    const title=paper.title || paper.identity_label || '';
    if(row.title!==title)row.title=title;
    const [number,name]=row.children,ordinal=String(i+1).padStart(2,'0');
    if(number.textContent!==ordinal)number.textContent=ordinal;
    if(name.textContent!==title)name.textContent=title;
    if(index.children[i]!==row)index.insertBefore(row,index.children[i] || null);
  });
  if(anchor)index.scrollTop+=anchor.row.getBoundingClientRect().top-anchor.top;
  if(focused?.parentElement===index && document.activeElement!==focused)focused.focus({preventScroll:true});
}
function patchFilter() {
  const options=[{key:'',name:'All sources'},...reader.sources(),{key:'unassigned',name:'Unassigned'}];
  const target=options.find(option=>option.key===filter);
  if(target)filterName=target.name;
  else options.push({key:filter,name:filterName,disabled:true});
  const description=JSON.stringify(options);
  if(sourceOptions!==description){
    filterInput.replaceChildren(...options.map(({key,name,disabled})=>{
      const option=document.createElement('option');option.value=key;option.textContent=name;option.disabled=Boolean(disabled);
      return option;
    }));
    sourceOptions=description;
  }
  filterInput.value=filter;
}
function refreshActions() {
  const disabled=busy();
  for(const next of statuses){
    const button=$('list-'+next);
    button.disabled=disabled;
    button.setAttribute('aria-pressed',String(status===next));
  }
  filterInput.disabled=indexToggle.disabled=$('list-clear-source').disabled=disabled;
  for(const row of indexRows.values())if(row.disabled!==disabled)row.disabled=disabled;
}
function renderSelection({reveal=false}={}) {
  const reading=Boolean(selected);
  syncIndexSelection();
  for(const id of ['list-reader','paper-info','paper-action-bar'])$(id).hidden=!reading;
  $('list-info-empty').hidden=reading;
  $('list-empty-state').hidden=$('list-empty').hidden=reading || !reader.ready();
  if(reading){
    reader.renderReader(selected,ids);
    if(reveal && shown() && !$('list-index-sidebar').hidden)indexRows.get(selected)?.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
  }else{
    reader.closeReader();
    const text=missingPaper?'该 Paper 不在当前 Workspace 中。':ids.length?'从 Index 选择 Paper。':filter?'当前来源没有 Paper。':emptyMessages[status];
    $('list-empty').textContent=text;
  }
  $('list-clear-source').hidden=reading || missingPaper || Boolean(ids.length) || !filter;
}
function renderIndex({preserveViewport=false,reordered}={}) {
  const result=JSON.stringify([status,filter]);
  if(result!==indexResult){
    rememberIndex();indexResult=result;restorePending=true;
  }
  ids=reader.ids(status,filter);
  if(!ids.includes(selected))selected=null;
  patchFilter();patchIndex({preserveViewport,reordered});restoreIndex();
  $('list-view').dataset.status=status;
  index.setAttribute('aria-label',`${$('list-'+status).getAttribute('aria-label') || status} Papers`);
  if(shown())$('mode-label').textContent=`LIST / ${status.toUpperCase()}`;
  renderSelection();refreshActions();
}
function selectPaper(id) {
  if(busy() || !ids.includes(id))return false;
  selected=id;missingPaper=false;
  renderSelection({reveal:true});
  return true;
}
function moveSelection(delta,{focusIndex=false}={}) {
  if(!shown() || busy() || !ids.length)return false;
  const current=ids.indexOf(selected);
  const next=current<0?(delta<0?ids.length-1:0):(current+delta+ids.length)%ids.length;
  if(!selectPaper(ids[next]))return false;
  if(focusIndex && !$('list-index-sidebar').hidden)indexRows.get(selected).focus({preventScroll:true});
  return true;
}
function changeResult(nextStatus,nextFilter) {
  if(!shown() || busy() || (status===nextStatus && filter===nextFilter))return;
  status=nextStatus;filter=nextFilter;missingPaper=false;
  renderIndex();
}
function revealEntry(entry) {
  status=entry.status;
  if(filter && filter!==entry.sourceKey)filter=entry.sourceKey;
}
function openPaper(id) {
  if(busy() || !window.workspaceNavigation.go('workspace'))return false;
  const entry=reader.entry(id);
  missingPaper=!entry;
  selected=entry?id:null;
  if(entry)revealEntry(entry);
  else allfoldUI.notice('该 Paper 不在当前 Workspace 中。');
  renderIndex();
  $(entry?'view-paper-title':'list-content').focus({preventScroll:true});
  return true;
}
window.workspaceList={
  openPaper,
  enter(){
    if(reader.ready()){$('mode-label').textContent=`LIST / ${status.toUpperCase()}`;renderSelection();}
    else $('mode-label').textContent='LIST';
    $('list-content').focus({preventScroll:true});
  },
};
window.addEventListener('workspace-data-changed',({detail})=>{
  if(!reader.ready())return;
  const priorStatus=status,priorFilter=filter;
  const entry=selected && reader.entry(selected);
  if(entry)revealEntry(entry);
  else selected=null;
  const sameResult=status===priorStatus && filter===priorFilter;
  if(!sameResult || !detail || detail.sourcesChanged || detail.statuses.has(status))
    renderIndex({preserveViewport:sameResult,reordered:detail?.reordered});
  else if(selected && detail.changedIds.has(selected))reader.renderReader(selected,ids);
});
window.addEventListener('business-workspace-context',()=>{
  status='candidates';filter=filterName='';selected=null;missingPaper=false;ids=[];sourceOptions=undefined;
  indexResult=undefined;restorePending=false;
  indexRows.clear();indexPositions.clear();index.replaceChildren();patchFilter();renderSelection();refreshActions();
  if(shown())$('mode-label').textContent='LIST';
});
for(const next of statuses)$('list-'+next).addEventListener('click',()=>changeResult(next,filter));
filterInput.addEventListener('change',()=>changeResult(status,filterInput.value));
$('list-clear-source').addEventListener('click',()=>{
  changeResult(status,'');filterInput.focus({preventScroll:true});
});
$('previous-paper').addEventListener('click',()=>moveSelection(-1));
$('next-paper').addEventListener('click',()=>moveSelection(1));
function initialize() {
  if(link && statuses.includes(link.view))status=link.view;
  if(link?.paper){
    if(!openLinkedPaper())renderIndex();
    return;
  }
  link=null;selected=reader.ids(status,filter)[0] || null;renderIndex();
}
function openLinkedPaper() {
  if(!link?.paper || busy())return false;
  const pending=link;link=null;
  if(openPaper(pending.paper))return true;
  link=pending;return false;
}
window.addEventListener('workspace-ready',initialize);
if(reader.ready())initialize();else refreshActions();
for(const event of ['paper-reading-state','workspace-navigation-state'])
  window.addEventListener(event,()=>{refreshActions();openLinkedPaper();});
function arrowKey(event) {
  if(event.defaultPrevented || $('selected-view').closest('[inert]') || !shown() || busy() ||
      event.altKey || event.metaKey || event.ctrlKey || event.shiftKey || document.querySelector('dialog[open]') ||
      event.target.isContentEditable || event.target.closest('input,textarea,select,[contenteditable]'))return;
  const vertical=event.key==='ArrowUp' || event.key==='ArrowDown';
  const horizontal=event.key==='ArrowLeft' || event.key==='ArrowRight';
  if(!vertical && (!horizontal || !selected || ids.length<2))return;
  if(moveSelection(event.key==='ArrowUp' || event.key==='ArrowLeft'?-1:1,{focusIndex:vertical}))event.preventDefault();
}
document.addEventListener('keydown',arrowKey);
