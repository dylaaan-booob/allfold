const $=id=>document.getElementById(id),bridge=window.workspaceReader;
const states=Object.fromEntries(['candidates','downloaded','trash'].map(status=>[status,{filter:null,selected:null,reader:false,indexPosition:0,indexScroll:0,indexLeft:0,bodyScroll:0,bodyPaper:null,missingLinkPaper:false}]));
let status='candidates',ui=states.candidates;
let initialized=false,readerRefreshPending=false;
let indexStatus=null,lastBusy=null;
const indexRows=new Map();
const arrayDisabled=()=>window.allfoldUIPreferences?.arrayDisabled()===true;
let arrayPreferenceQueued=false;
function queueArrayPreference() {
  if(arrayPreferenceQueued)return;
  arrayPreferenceQueued=true;
  void Promise.resolve().then(()=>{
    arrayPreferenceQueued=false;
    if(arrayDisabled() && $('selected-view').dataset.workspaceLayout!=='list')setLayout('list');
  });
}
const listShown=()=>window.workspaceNavigation.current()==='workspace' && $('selected-view').dataset.workspaceLayout==='list';
const layoutHost=window.allfoldLayout.create({root:$('list-view'),workspace:'workspace',minContentWidth:window.allfoldLayoutModel.minOperationalSize.list});
const switchBusy=()=>!initialized || !bridge.available() || bridge.busy() || $('run-view').open;
const currentIds=()=>bridge.ids(status,ui.filter);
const journals=()=>status==='candidates'?bridge.candidateJournals():[];
function indexRow(id,hasCount) {
  let row=indexRows.get(id);
  if(row)return row;
  row=document.createElement('button');row.className='list-manager-row';row.dataset.indexId=id;
  for(const role of hasCount?['number','name','count']:['number','name']){
    const span=document.createElement('span');span.className='rhine-index-'+role;row.append(span);
  }
  row.addEventListener('click',()=>selectIndex(id));
  indexRows.set(id,row);
  return row;
}
function viewportAnchor(index) {
  if(!index.clientHeight)return null;
  const bounds=index.getBoundingClientRect();
  for(const row of index.children){
    const box=row.getBoundingClientRect();
    if(box.bottom>bounds.top && box.top<bounds.bottom)return {row,top:box.top};
  }
  return null;
}
function patchIndex(choices,selected,preserveViewport) {
  const index=$('list-index'),focused=document.activeElement;
  const anchor=preserveViewport?viewportAnchor(index):null,restoring=indexStatus!==status;
  if(restoring){indexStatus=status;indexRows.clear();index.replaceChildren();}
  const ids=new Set(choices.map(choice=>choice.id));
  for(const [id,row] of indexRows)if(!ids.has(id)){row.remove();indexRows.delete(id);}
  const maxCount=choices.reduce((max,choice)=>Math.max(max,choice.count || 0),10);
  choices.forEach(({id,name,count},i)=>{
    const row=indexRow(id,count!==undefined),current=String(id===selected);
    if(row.title!==name)row.title=name;
    if(row.getAttribute('aria-current')!==current)row.setAttribute('aria-current',current);
    const rail=count===undefined?'6px':Math.round(6+18*Math.log10(count+1)/Math.log10(maxCount+1))+'px';
    if(row.style.getPropertyValue?.('--index-rail')!==rail)row.style.setProperty('--index-rail',rail);
    const fields=[String(i).padStart(2,'0'),name];
    if(count!==undefined)fields.push(String(count));
    fields.forEach((value,position)=>{
      if(row.children[position].textContent!==value)row.children[position].textContent=value;
    });
    const disabled=switchBusy();if(row.disabled!==disabled)row.disabled=disabled;
    const at=index.children[i] || null;
    if(at!==row)index.insertBefore(row,at);
  });
  if(restoring || !preserveViewport){
    index.scrollTop=ui.indexScroll;index.scrollLeft=ui.indexLeft;
  }
  if(anchor?.row.parentElement===index)index.scrollTop+=anchor.row.getBoundingClientRect().top-anchor.top;
  if(focused?.parentElement===index && document.activeElement!==focused)focused.focus({preventScroll:true});
  if(listShown() && !preserveViewport){
    indexRows.get(selected)?.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
    ui.indexScroll=index.scrollTop;ui.indexLeft=index.scrollLeft;
  }
}
function refreshActions() {
  const layout=$('workspace-layout'),host=$($('selected-view').dataset.workspaceLayout==='list'?'list-layout-controls':'array-layout-controls');
  if(layout.parentElement!==host)host.append(layout);
  window.workspaceNavigation.refresh();
  const busy=switchBusy();
  for(const id of ['workspace-array','workspace-list','list-candidates','list-downloaded','list-trash'])$(id).disabled=busy;
  $('workspace-array').hidden=arrayDisabled();
  $('workspace-array').disabled=busy || arrayDisabled();
  queueArrayPreference();
  $('workspace-array').setAttribute('aria-pressed',String($('selected-view').dataset.workspaceLayout==='array'));
  $('workspace-list').setAttribute('aria-pressed',String($('selected-view').dataset.workspaceLayout==='list'));
  $('list-candidates').setAttribute('aria-pressed',String(status==='candidates'));
  for(const kind of ['downloaded','trash'])$('list-'+kind).setAttribute('aria-pressed',String(status===kind));
  $('list-index-toggle').dataset.flyout=status;
  $('list-status').hidden=$('selected-view').dataset.workspaceLayout!=='list';
  if(lastBusy!==busy){
    lastBusy=busy;
    for(const row of indexRows.values())row.disabled=busy;
  }
}
function render({preserveViewport=false}={}) {
  if(!initialized)return;
  const candidates=journals();
  if(status==='candidates' && !candidates.some(journal=>journal.key===ui.filter))
    ui.filter=candidates[ui.indexPosition % candidates.length]?.key || null;
  const ids=currentIds();
  if(!ids.includes(ui.selected))ui.selected=ui.missingLinkPaper?null:(ids[(status!=='candidates'?ui.indexPosition:0) % ids.length] || null);
  const choices=status==='candidates'
    ? candidates.map(journal=>({id:journal.key,name:journal.name,count:journal.members.candidates.length}))
    : ids.map(id=>{const {paper}=bridge.entry(id);return {id,name:paper.title || paper.identity_label};});
  const selected=status==='candidates'?ui.filter:ui.selected;
  ui.indexPosition=Math.max(0,choices.findIndex(choice=>choice.id===selected));
  $('list-index').setAttribute('aria-label',status==='candidates'?'Candidate Journals':status==='trash'?'Trash Papers':'Downloaded Papers');
  patchIndex(choices,selected,preserveViewport);
  $('list-journal-profile').hidden=status!=='candidates';
  const journal=candidates.find(journal=>journal.key===ui.filter);
  $('list-journal-name').textContent=journal?.name || '尚无待审阅来源';
  $('list-journal-issn').textContent=journal?.issn || '—';
  $('list-journal-eissn').textContent=journal?.eissn || '—';
  $('list-journal-subject').textContent=journal?.group || journal?.logicalGroupName || '—';
  $('list-journal-labels').textContent=journal?.labels?.join('; ') || '—';
  $('list-view').dataset.status=status;
  if(listShown()){
    $('mode-label').textContent=`LIST / ${status.toUpperCase()}`;
    if(ui.selected){
      if(!ui.reader || ui.bodyPaper!==ui.selected)openReader(ui.selected);
    }else closeReader();
  }
  $('list-reader').hidden=!ui.reader;
  $('list-reading-tools').hidden=!ui.reader;
  $('list-empty').hidden=Boolean(ui.selected);
  $('list-empty').textContent=ui.missingLinkPaper?'当前视图中没有该 Paper。':status==='downloaded'?'尚无已关联正文的文献。':status==='trash'?'回收区为空。':'当前没有待审阅文献。可选择 Run 检索新文献。';
  refreshActions();layoutHost.sync();
}
function saveScroll() {
  ui.indexScroll=$('list-index').scrollTop;ui.indexLeft=$('list-index').scrollLeft;
  if(ui.reader)ui.bodyScroll=$('paper-detail').scrollTop;
}
function selectIndex(id,{closeFlyout=true}={}) {
  if(switchBusy())return false;
  const choices=status==='candidates'?journals().map(journal=>journal.key):currentIds();
  if(!choices.includes(id))return false;
  saveScroll();
  if(status==='candidates'){
    if(ui.filter!==id){ui.filter=id;ui.selected=null;}
  }else ui.selected=id;
  ui.missingLinkPaper=false;render();if(closeFlyout)layoutHost.closeFlyout();return true;
}
function moveIndex(delta) {
  if(switchBusy() || !listShown())return false;
  const rows=[...$('list-index').children];
  if(!rows.length)return false;
  const current=rows.findIndex(row=>row.getAttribute('aria-current')==='true'),next=current+delta;
  const position=(next+rows.length)%rows.length;
  if(!selectIndex(rows[position].dataset.indexId,{closeFlyout:false}))return false;
  const row=$('list-index').children[position];
  if(!$('list-flyout').hidden){row.focus({preventScroll:true});row.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});}
  saveScroll();return true;
}
function openReader(id) {
  if(!listShown())return false;
  const wasReading=ui.reader,previous=ui.bodyPaper;
  // Mount the shared Reader after recording the current selection.
  ui.reader=true;ui.bodyPaper=id;
  if(!bridge.openReader(id,status,ui.filter)){
    ui.reader=wasReading;ui.bodyPaper=previous;readerRefreshPending=true;return false;
  }
  readerRefreshPending=false;
  ui.selected=id;ui.missingLinkPaper=false;
  $('list-reader').hidden=false;
  $('paper-detail').scrollTop=previous===id?ui.bodyScroll:0;
  return true;
}
function closeReader() {
  if(bridge.busy())return false;
  saveScroll();
  if(ui.reader && !bridge.closeReader())return false;
  readerRefreshPending=false;
  ui.reader=false;$('list-reader').hidden=true;return true;
}
function setLayout(layout) {
  if(window.workspaceNavigation.current()!=='workspace' || switchBusy() || !['array','list'].includes(layout) || (layout==='array' && arrayDisabled()))return false;
  if($('selected-view').dataset.workspaceLayout===layout)return true;
  if(!closeReader())return false;
  layoutHost.closeFlyout({restoreFocus:false});
  if(!bridge.setLayout(layout))return false;
  render();refreshActions();return true;
}
function setStatus(next) {
  if(!listShown() || switchBusy() || !Object.hasOwn(states,next))return false;
  if(next===status)return true;
  if(!closeReader())return false;
  status=next;ui=states[status];layoutHost.closeFlyout({restoreFocus:false});render();return true;
}
function openPaper(id) {
  if(switchBusy())return false;
  const entry=bridge.entry(id);
  if(!entry || !window.workspaceNavigation.go('workspace') || !setLayout('list'))return false;
  if(!closeReader())return false;
  layoutHost.closeFlyout({restoreFocus:false});
  const candidate=entry.paper.status==='candidate';
  status=candidate?'candidates':entry.paper.status;ui=states[status];
  ui.filter=candidate?entry.journal.key:null;ui.selected=id;ui.missingLinkPaper=false;
  render();$('view-paper-title').focus({preventScroll:true});return true;
}
window.workspaceList={
  openPaper,
  followClassification(next,id,filter){
    if(!Object.hasOwn(states,next))return;
    saveScroll();const previous=ui;
    status=next;ui=states[status];
    Object.assign(ui,{filter,selected:id,reader:true,bodyPaper:id,bodyScroll:previous.bodyScroll,missingLinkPaper:false});
    if(previous!==ui)previous.reader=false;
  },
  leave(){saveScroll();bridge.suspend();layoutHost.closeFlyout({restoreFocus:false});},
  enter(){queueArrayPreference();render();$('list-content').focus({preventScroll:true});},
};
window.addEventListener('workspace-data-changed',event=>{
  initialized=bridge.ready();
  if(!initialized || !listShown())return;
  if(!event.detail || event.detail.statuses.has(status)){
    saveScroll();render({preserveViewport:true});return;
  }
  for(const [id,view] of event.detail.renamedIds || []){
    const row=indexRows.get(id);
    if(view!==status || !row)continue;
    const {paper}=bridge.entry(id),name=paper.title || paper.identity_label;
    row.title=name;row.children[1].textContent=name;
  }
});
window.addEventListener('business-workspace-context',()=>{
  initialized=false;readerRefreshPending=false;indexStatus=null;indexRows.clear();
  for(const value of Object.values(states))Object.assign(value,{filter:null,selected:null,reader:false,indexPosition:0,indexScroll:0,indexLeft:0,bodyScroll:0,bodyPaper:null,missingLinkPaper:false});
  $('list-reader').hidden=true;$('list-index').replaceChildren();refreshActions();
});
window.addEventListener('list-reader-empty',()=>{ui.reader=false;ui.selected=null;ui.bodyPaper=null;ui.bodyScroll=0;$('list-reader').hidden=true;});
window.addEventListener('list-paper-selected',event=>{ui.selected=event.detail;ui.bodyPaper=event.detail;ui.bodyScroll=0;render();});
for(const next of Object.keys(states))$('list-'+next).addEventListener('click',()=>setStatus(next));
$('workspace-array').addEventListener('click',()=>setLayout('array'));
$('workspace-list').addEventListener('click',()=>setLayout('list'));
$('list-index').addEventListener('scroll',()=>{ui.indexScroll=$('list-index').scrollTop;ui.indexLeft=$('list-index').scrollLeft;});
function initialize(){
  initialized=bridge.ready();render();
  const initial=window.allfoldUIInitialLink;
  if(initial?.paper && !openPaper(initial.paper)){ui.missingLinkPaper=true;render();allfoldUI.notice('该 Paper 不在当前 Workspace 中。');}
}
if(bridge.available())initialize();else window.addEventListener('workspace-ready',initialize,{once:true});
window.addEventListener('ui-preferences-changed',()=>{queueArrayPreference();refreshActions();});
window.addEventListener('resize',()=>layoutHost.sync());
refreshActions();
window.addEventListener('paper-reading-state',()=>{if(listShown() && !bridge.busy() && readerRefreshPending)render();else refreshActions();});
window.addEventListener('workspace-navigation-state',()=>{
  const busy=switchBusy();
  for(const id of ['workspace-array','workspace-list','list-candidates','list-downloaded','list-trash'])$(id).disabled=busy;
  $('workspace-array').hidden=arrayDisabled();queueArrayPreference();
});
document.addEventListener('keydown',event=>{
  if(event.defaultPrevented || $('selected-view').closest('[inert]') || !listShown() || !['ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(event.key) ||
      event.altKey || event.metaKey || event.ctrlKey || event.shiftKey || switchBusy() || document.querySelector('dialog[open]') ||
      event.target.isContentEditable || event.target.closest('input,textarea,select,[contenteditable]'))return;
  if(['ArrowLeft','ArrowRight'].includes(event.key)){
    if(!ui.reader)return;
    const button=$(event.key==='ArrowLeft'?'previous-paper':'next-paper');if(button.disabled)return;
    button.click();event.preventDefault();
  }else if(moveIndex(event.key==='ArrowUp'?-1:1))event.preventDefault();
});
