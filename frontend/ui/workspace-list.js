'use strict';
const $=id=>document.getElementById(id),reader=window.workspaceReader;
const research=window.researchWorkspaces;
const index=$('list-index'),filterInput=$('list-source-filter'),indexToggle=$('list-index-toggle');
const root=$('list-view');
const newView=()=>({filter:'',filterName:'',selected:null,missingPaper:false,readingPosition:null});
let workspaceView=newView(), libraryView=newView(), view=workspaceView;
let link=window.allfoldUIInitialLink;
let ids=[];
let sourceOptions;
const indexRows=new Map(),indexPositions=new Map();
let indexResult,restorePending=false,readerRestorePending=false;
function applyReaderLayout(){
  const {maxWidth,gutter}=window.visualDebug.values('reader'),style=root.style;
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
function rememberReadingPosition(){
  const position=reader.capturePosition();
  if(position)view.readingPosition=position;
}
function restoreReadingPosition(){
  if(readerRestorePending && view.selected)readerRestorePending=!reader.restorePosition(view.readingPosition);
}
window.allfoldLayout.create({root,onPanelToggle(side,open){
  if(side==='right' && open)reader.refreshInfo();
  if(side!=='left')return;
  if(open)restoreIndex();else rememberIndex();
}});
const inLibrary=()=>view===libraryView;
const shown=()=>!root.closest('[hidden], [inert]');
const scopeIds=filter=>reader.ids(filter,{library:inLibrary()});
const resultKey=()=>JSON.stringify([inLibrary()?'library':research.selectedId(),view.filter]);
const busy=()=>!reader.ready() || reader.busy();

function indexRow(id) {
  let row=indexRows.get(id);
  if(row)return row;
  row=document.createElement('button');row.type='button';row.className='list-manager-row';row.dataset.indexId=id;
  for(const role of ['number','name']){
    const span=document.createElement('span');span.className='rhine-index-'+role;row.append(span);
  }
  const availability=document.createElement('span');
  availability.className='paper-evidence';availability.hidden=true;row.append(availability);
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
    const value=String(id===view.selected);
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
    if(paper.body_status)window.researchPanel.renderAvailability(row.lastElementChild,paper);
    if(index.children[i]!==row)index.insertBefore(row,index.children[i] || null);
  });
  if(anchor)index.scrollTop+=anchor.row.getBoundingClientRect().top-anchor.top;
  if(focused?.parentElement===index && document.activeElement!==focused)focused.focus({preventScroll:true});
}
function patchFilter() {
  const options=[{key:'',name:'All sources'},...reader.sources(scopeIds())];
  const target=options.find(option=>option.key===view.filter);
  if(target)view.filterName=target.name;
  else options.push({key:view.filter,name:view.filterName,disabled:true});
  const description=JSON.stringify(options);
  if(sourceOptions!==description){
    filterInput.replaceChildren(...options.map(({key,name,disabled})=>{
      const option=document.createElement('option');option.value=key;option.textContent=name;option.disabled=Boolean(disabled);
      return option;
    }));
    sourceOptions=description;
  }
  filterInput.value=view.filter;
}
function refreshActions() {
  const disabled=busy();
  filterInput.disabled=indexToggle.disabled=$('list-clear-source').disabled=disabled;
  for(const row of indexRows.values())if(row.disabled!==disabled)row.disabled=disabled;
}
function renderSelection({reveal=false}={}) {
  const reading=Boolean(view.selected), noWorkspace=!inLibrary() && !research.selectedId();
  syncIndexSelection();
  for(const id of ['list-reader','paper-info','paper-action-bar'])$(id).hidden=!reading;
  $('list-info-empty').hidden=reading;
  $('list-empty-state').hidden=reading || !reader.ready();
  $('list-new-workspace').hidden=!noWorkspace;
  filterInput.hidden=noWorkspace;
  if(reading){
    reader.renderReader(view.selected,ids);
    restoreReadingPosition();
    if(reveal && shown() && !$('list-index-sidebar').hidden)indexRows.get(view.selected)?.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
  }else{
    readerRestorePending=false;
    reader.closeReader();
    const text=noWorkspace?'选择或创建一个 Workspace。':view.missingPaper?'找不到该 Paper。':
      ids.length?'从 Index 选择 Paper。':view.filter?'当前来源没有 Paper。':'没有 Paper。';
    $('list-empty').textContent=text;
  }
  $('list-clear-source').hidden=reading || view.missingPaper || Boolean(ids.length) || !view.filter || noWorkspace;
}
function renderIndex({preserveViewport=false,reordered}={}) {
  const result=resultKey();
  if(result!==indexResult){
    rememberIndex();indexResult=result;restorePending=true;
  }
  ids=scopeIds(view.filter);
  if(!ids.includes(view.selected))view.selected=null;
  patchFilter();patchIndex({preserveViewport,reordered});restoreIndex();
  if(shown())$('mode-label').textContent='LIST';
  renderSelection();refreshActions();
}
function selectPaper(id) {
  if(busy() || !ids.includes(id))return;
  if(!inLibrary())window.researchPanel.showPapers();
  view.selected=id;view.missingPaper=false;
  renderSelection({reveal:true});
}
function moveSelection(delta) {
  if(!shown() || busy() || !ids.length)return;
  const current=ids.indexOf(view.selected);
  const next=current<0?(delta<0?ids.length-1:0):(current+delta+ids.length)%ids.length;
  selectPaper(ids[next]);
}
function changeResult(nextFilter) {
  if(!shown() || busy() || view.filter===nextFilter)return;
  view.filter=nextFilter;view.missingPaper=false;
  renderIndex();
}
function revealEntry(entry) {
  if(view.filter && view.filter!==entry.sourceKey){view.filter=entry.sourceKey;view.filterName=entry.sourceName;}
}
function openPaper(id) {
  if(busy())return false;
  const entry=reader.entry(id);
  const navigation=window.workspaceNavigation;
  if(navigation.current()!=='library' || !inLibrary() || !shown()){
    const member=research.membership().has(id);
    if(!navigation.go(member?'workspace':'library', member?{}:{section:'papers'}))return false;
  }
  if(!inLibrary())window.researchPanel.showPapers();
  view.missingPaper=!entry;
  view.selected=entry?id:null;
  if(entry)revealEntry(entry);
  renderIndex();
  $(entry?'view-paper-title':'list-content').focus({preventScroll:true});
  return true;
}

function mount(host,nextView) {
  if(root.parentElement!==host){
    rememberIndex();
    host.append(root);
  }
  if(view!==nextView)readerRestorePending=true;
  view=nextView;
  root.dataset.paperScope=inLibrary()?'library':'workspace';
  root.setAttribute('aria-label',inLibrary()?'Library Papers':'Workspace Papers');
  root.querySelector('.research-workspace-controls').hidden=inLibrary();
  window.researchPanel.setWorkspaceVisible(!inLibrary());
  if(reader.ready())renderIndex();
  reader.updateVisibility();
}

window.workspaceList={
  openPaper,rememberReadingPosition,restoreReadingPosition,
  mountWorkspace(){
    mount($('selected-view'),workspaceView);
    $('list-content').focus({preventScroll:true});
  },
  mountLibrary(source){
    if(source){
      libraryView.filter=source.sourceKey || '';
      libraryView.filterName=source.sourceName || '';
      libraryView.missingPaper=false;
    }
    mount($('library-papers-view'),libraryView);
  },
};
window.addEventListener('workspace-data-changed',({detail})=>{
  if(!reader.ready())return;
  if(!inLibrary() && detail?.sourcesChanged && research.membership().has(view.selected)){
    const entry=reader.entry(view.selected);
    if(entry)revealEntry(entry);
  }
  const sameResult=resultKey()===indexResult;
  if(!sameResult || !detail || detail.sourcesChanged || detail.reordered.size)
    renderIndex({preserveViewport:sameResult,reordered:detail?.reordered});
  else{
    for(const id of detail.changedIds){
      const row=indexRows.get(id),paper=reader.entry(id)?.paper;
      if(row && paper?.body_status)window.researchPanel.renderAvailability(row.lastElementChild,paper);
    }
    if(view.selected && detail.changedIds.has(view.selected))reader.renderReader(view.selected,ids);
  }
});
window.addEventListener('business-workspace-context',()=>{
  const library=inLibrary();
  workspaceView=newView();libraryView=newView();view=library?libraryView:workspaceView;
  ids=[];sourceOptions=undefined;
  indexResult=undefined;restorePending=false;
  indexRows.clear();indexPositions.clear();index.replaceChildren();patchFilter();renderSelection();refreshActions();
  if(shown())$('mode-label').textContent='LIST';
});
filterInput.addEventListener('change',()=>changeResult(filterInput.value));
$('list-clear-source').addEventListener('click',()=>{
  changeResult('');
  ($('list-index-sidebar').hidden?indexToggle:filterInput).focus({preventScroll:true});
});
$('previous-paper').addEventListener('click',()=>moveSelection(-1));
$('next-paper').addEventListener('click',()=>moveSelection(1));
function initialize() {
  if(link?.paper){
    if(!openLinkedPaper())renderIndex();
    return;
  }
  link=null;renderIndex();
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
