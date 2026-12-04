import {createLibraryGrid} from './library-grid.js';

const $=id=>document.getElementById(id);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const libraryPath='/api/ui/library';

export function sourceSections(services, sources) {
  const sections=new Map(services.map(({id,name})=>[id,{id,name,journals:[]}]));
  const unassigned={id:null,name:'No Service',journals:[]};
  for(const source of sources)(sections.get(source.serviceId) ?? unassigned).journals.push(source);
  return [...sections.values(),unassigned].filter(section=>section.journals.length);
}

export function mountLibraryView({select,visible,editor,source}) {
  const business=window.businessState,covers=new Map(),coverReads=new Map(),coverChanges=new Set();
  const status=$('s-file-cover-status'),coverSection=$('s-file-cover-heading').parentElement;
  const gridHost=$('s-journals'), controls=$('s-journal-layout');
  const dialog=$('s-dialog'), cancel={label:'Cancel'};
  const {formRequest,showDialog,message}=editor;
  let mode='array', items=[], services=[], serviceNames='', selectedKey=null, coverJob={}, cropEditor=null;
  const coverOf=row=>covers.get(row.journal_key);
  function coverStyle(cover) {
    const crop=libraryCanvas.coverCrop(cover.width,cover.height,cover.crop);
    return `width:${cover.width/crop.size*100}%;left:${-crop.x/crop.size*100}%;top:${-crop.y/crop.size*100}%`;
  }
  libraryShelves.mount($('library-center'),select);
  const grid=createLibraryGrid(gridHost,{select,coverOf,coverStyle});

  const title=$('s-journals-title');
  let titleScroll=null;
  function stopSourceTitleScroll() {
    if(!titleScroll)return;
    const {node,frame}=titleScroll;
    cancelAnimationFrame(frame);node.scrollLeft=0;node.style.removeProperty('text-overflow');
    titleScroll=null;
  }
  function startSourceTitleScroll(node) {
    stopSourceTitleScroll();
    if(node.scrollWidth<=node.clientWidth || window.allfoldAppearance.current.reducedMotion)return;
    node.style.textOverflow='clip';
    const state={node,frame:0};let started=null;
    titleScroll=state;
    const step=now=>{
      started??=now;
      const distance=Math.max(0,node.scrollWidth-node.clientWidth);
      const travel=Math.max(0,now-started-400)*.04;
      node.scrollLeft=Math.min(distance,travel);
      state.frame=travel<distance?requestAnimationFrame(step):0;
    };
    state.frame=requestAnimationFrame(step);
  }
  title.addEventListener('pointerenter',()=>startSourceTitleScroll(title));
  title.addEventListener('pointerleave',stopSourceTitleScroll);
  window.addEventListener('resize',stopSourceTitleScroll);
  window.allfoldAppearance.subscribe(({motionChanged,fontsChanged,uiTextSizeChanged})=>{
    if(motionChanged || fontsChanged || uiTextSizeChanged)stopSourceTitleScroll();
  });

  function show() {
    controls.querySelectorAll('[data-layout]').forEach(button=>
      button.setAttribute('aria-pressed',String(button.dataset.layout===mode)));
    gridHost.hidden=mode!=='grid';
    if(!visible()){
      stopSourceTitleScroll();
      libraryShelves.show('grid');
      return;
    }
    const entries=items.map(item=>({
      id:item.key,key:item.key,name:item.name,journal_key:item.journal_key,serviceId:item.service_id,
      issn:item.identity?.issn || item.identity?.issn_l || (!item.identity?.eissn?item.identifiers?.[0]:null),
      eissn:item.identity?.eissn,
      sourceType:item.source_type, sourceId:item.identity?.source_id || item.identity?.openalex_source_id,
      cover:coverOf(item),
    }));
    const sections=sourceSections(services,entries), emptyMessage='No sources in this Service.';
    if(mode==='grid'){
      libraryShelves.show('grid');
      grid.update({sections,selected:selectedKey,emptyMessage});
    }else libraryShelves.update({groups:sections,selectedKey,emptyMessage,layout:mode});
  }

  function selectMode(next) {
    if(!['array','grid'].includes(next) || next===mode)return;
    mode=next;
    $('s-library-page').dataset.layout=mode;
    show();
    if(mode==='grid' && selectedKey)grid.reveal(selectedKey);
  }
  controls.addEventListener('click',event=>{
    const button=event.target.closest('[data-layout]');
    if(button)selectMode(button.dataset.layout);
  });

  function update({items:nextItems,services:nextServices,selected}) {
    const names=JSON.stringify(nextServices.map(({id,name})=>[id,name]));
    const sameContent=names===serviceNames && nextItems.length===items.length &&
      nextItems.every((item,index)=>item===items[index]);
    items=nextItems;services=nextServices;serviceNames=names;selectedKey=selected;
    if(sameContent && visible()){
      if(mode==='grid')grid.select(selectedKey);
      else libraryShelves.select(selectedKey);
    }else show();
  }
  function focus(key=selectedKey) {
    const node=mode==='grid'?grid.card(key):libraryShelves.canvas;
    if(mode==='grid' && key)grid.reveal(key);
    (node || $('library-center')).focus({preventScroll:true});
  }
  function setCoverDetail(id,detail) {
    const next=detail?{...detail,
      image:['Uploaded','Downloaded'].includes(detail.state)?libraryPath+'/covers/'+encodeURIComponent(id)+'/image?revision='+detail.sha256:null,
      phase:detail.state+(detail.message?' · '+detail.message:'')}:undefined;
    if(JSON.stringify(covers.get(id))===JSON.stringify(next))return;
    if(next)covers.set(id,next);else covers.delete(id);
    for(const item of items)if(item.journal_key===id){
      libraryShelves.updateCover(item.key,next);
      if(mode==='grid')grid.updateCover({id:item.key,name:item.name,journal_key:id});
    }
    renderCoverControls();
  }

  function refreshCoverImage(id) {
    coverChanges.add(id);
    if(coverReads.has(id)){coverReads.get(id).dirty=true;return;}
    const read={dirty:true,controller:new AbortController()},context=business.currentContext();
    coverReads.set(id,read);
    void (async()=>{
      let retried=false;
      while(read.dirty && !read.controller.signal.aborted && context===business.currentContext()){
        read.dirty=false;
        try {
          const data=await allfoldUI.request(libraryPath+'/covers/'+encodeURIComponent(id)+'/detail',undefined,{businessSnapshot:true,signal:read.controller.signal});
          retried=false;
          if(context===business.currentContext() && !read.dirty && !read.controller.signal.aborted)setCoverDetail(id,data.cover);
        }catch(error){
          if(error.retryable && !retried && !read.controller.signal.aborted){retried=true;read.dirty=true;}
          else if(!read.controller.signal.aborted && !error.stale)coverChanges.delete(id);
        }
      }
    })().finally(()=>{if(coverReads.get(id)===read)coverReads.delete(id);});
  }
  function clearCoverReads(){
    for(const read of coverReads.values())read.controller.abort();
    coverReads.clear();coverChanges.clear();
  }
  function loadCovers(data){
    const details=data?.covers || {};
    for(const [id,detail] of Object.entries(details))if(!coverChanges.has(id))setCoverDetail(id,detail);
    for(const id of covers.keys())if(!Object.hasOwn(details,id) && !coverReads.has(id)){setCoverDetail(id,undefined);coverChanges.delete(id);}
  }
  business.watch('library-cover-search',state=>{
    coverJob=state || {};renderCoverControls();
  });
  business.onChange('library-cover-image',({resources,resync,reason})=>{
    if(resync){clearCoverReads();if(reason==='change')business.invalidate('library');}
    for(const id of resources)refreshCoverImage(id);
  });
  window.addEventListener('pagehide',clearCoverReads);

  function renderCoverControls() {
    const row=source();
    coverSection.hidden=!row;
    if(!row)return;
    const id=row.journal_key, detail=coverOf(row),art=$('s-file-cover');
    const current=coverJob.journal_key===id,busy=coverJob.busy;
    art.hidden=!detail?.image;
    if(detail?.image){
      let img=art.firstElementChild;
      if(!img || img.getAttribute('src')!==detail.image){
        img=document.createElement('img');img.src=detail.image;art.replaceChildren(img);
      }
      img.alt=row.name+' cover';img.style.cssText=coverStyle(detail);
    }else art.replaceChildren();
    status.textContent=(detail?.phase || 'Generated')+(current && coverJob.message?' · '+coverJob.message:'');
    const buttons=coverSection.querySelector('.s-cover-controls');
    buttons.hidden=!id;
    buttons.querySelector('[data-cover=search]').disabled=busy || !coverJob.supported || coverJob.admission_open===false;
    buttons.querySelector('[data-cover=upload]').disabled=Boolean(busy);
    buttons.querySelector('[data-cover=crop]').disabled=busy || !detail?.image;
    const requestId=current && coverJob.phase==='Running'?coverJob.request_id:null;
    let cancelButton=buttons.querySelector('[data-cover=cancel]');
    if(cancelButton && cancelButton.dataset.requestId!==requestId){cancelButton.remove();cancelButton=null;}
    if(requestId){
      if(!cancelButton){
        cancelButton=document.createElement('button');cancelButton.className='s-button';cancelButton.textContent='Cancel';
        cancelButton.dataset.cover='cancel';cancelButton.dataset.requestId=requestId;buttons.append(cancelButton);
      }
      cancelButton.disabled=coverJob.cancel_requested;
    }
  }

  coverSection.addEventListener('click',event=>{
    const button=event.target.closest('[data-cover]'),row=source(),id=row?.journal_key;
    if(!button || button.disabled || !id)return;
    switch(button.dataset.cover){
      case 'search':void coverAction(libraryPath+'/covers/search',{journal_key:id});break;
      case 'upload':uploadCover({id,name:row.name});break;
      case 'crop':cropCover({id,name:row.name,journal_key:id});break;
      case 'cancel':
        if(coverJob.journal_key===id && coverJob.request_id===button.dataset.requestId && coverJob.phase==='Running')
          void coverAction(libraryPath+'/covers/search/cancel',{request_id:button.dataset.requestId});
    }
  });

  async function coverAction(path,extra={},journalKey=null) {
    try {await formRequest(path,extra,{draft:false});return true;}
    catch(error){message(error.message,'error');return false;}
    finally {
      if(!window.businessState.connected()) {
        if(journalKey)refreshCoverImage(journalKey);
        void window.businessState.refresh('library-cover-search').catch(()=>{});
      }
    }
  }
  function cropCover(j) {
    const cover=coverOf(j);
    if(!cover.image || !cover.revision || coverJob.busy)return;
    const editor={instance:null,ready:false,pending:false};
    showDialog('Crop Cover',`<div class="s-crop-stage"><img id="s-crop-image" src="${esc(cover.image)}" alt="${esc(j.name)} cover"></div><label class="s-crop-zoom">Zoom<input id="s-crop-zoom" type="range" step="any" disabled></label><p class="s-help">拖动图片或裁剪框，调整边角改变裁剪区域。Apply 立即保存。</p><p id="s-crop-error" class="s-field-error" role="alert"></p>`,[cancel,{label:'Apply',primary:true,disabled:true,run:async()=>{
      if(!editor.ready || editor.pending)return false;
      editor.pending=true;cancelButton.disabled=zoom.disabled=true;error.textContent='';editor.instance.disable();
      try {
        const data=editor.instance.getData(),epsilon=Math.max(cover.width,cover.height)*1e-7;
        const edge=(value,limit)=>value<0 && value>=-epsilon?0:value>limit && value<=limit+epsilon?limit:value;
        const size=edge(Math.min(data.width,data.height),Math.min(cover.width,cover.height));
        await formRequest(libraryPath+'/covers/'+encodeURIComponent(j.id)+'/crop',{
          cover_revision:cover.revision,x:edge(data.x,cover.width-size),y:edge(data.y,cover.height-size),size,
        },{draft:false});
        if(!window.businessState.connected())refreshCoverImage(j.id);
        return true;
      } catch(failure){error.textContent=failure.message;return false;}
      finally {editor.pending=false;cancelButton.disabled=zoom.disabled=false;editor.instance.enable();}
    }}]);
    cropEditor=editor;dialog.classList.add('s-crop-dialog');
    const img=$('s-crop-image'),zoom=$('s-crop-zoom'),error=$('s-crop-error');
    const cancelButton=$('s-dialog-actions').firstElementChild,apply=$('s-dialog-actions').lastElementChild;
    const active=()=>cropEditor===editor && dialog.open;
    zoom.addEventListener('input',()=>editor.instance?.zoomTo(Number(zoom.value)));
    void img.decode().then(()=>{
      if(!active())return;
      if(img.naturalWidth!==cover.width || img.naturalHeight!==cover.height)throw new Error('封面已更换，请重新打开 Crop。');
      const crop=libraryCanvas.coverCrop(cover.width,cover.height,cover.crop);
      editor.instance=new window.Cropper(img,{
        aspectRatio:1,viewMode:1,dragMode:'move',autoCropArea:1,
        movable:true,cropBoxMovable:true,cropBoxResizable:true,zoomable:true,
        rotatable:false,scalable:false,checkOrientation:false,checkCrossOrigin:false,toggleDragModeOnDblclick:false,
        data:{x:crop.x,y:crop.y,width:crop.size,height:crop.size},
        ready(){
          if(!active())return;
          const data=this.cropper.getImageData(),ratio=data.width/data.naturalWidth;
          zoom.min=ratio/4;zoom.max=ratio*8;zoom.value=ratio;
          editor.ready=true;apply.disabled=zoom.disabled=false;
        },
        zoom(event){if(editor.ready)zoom.value=event.detail.ratio;},
      });
    }).catch(failure=>{if(active()){error.textContent='无法初始化裁剪：'+failure.message;apply.disabled=true;}});
  }
  function uploadCover(j) {
    showDialog('Upload Cover','<label>Image file<input id="s-upload-file" type="file" accept="image/*"></label><p id="s-upload-error" role="alert"></p>',[cancel,{label:'Upload',primary:true,run:async()=>{
      const file=$('s-upload-file').files[0];if(!file){$('s-upload-error').textContent='请选择图片。';return false;}
      return await coverAction(libraryPath+'/covers/'+encodeURIComponent(j.id)+'/upload',{file},j.id);
    }}]);
  }

  function clearCropEditor() {
    cropEditor?.instance?.destroy();
    cropEditor=null;
    dialog.classList.remove('s-crop-dialog');
  }
  dialog.addEventListener('cancel',event=>{if(cropEditor?.pending)event.preventDefault();});
  dialog.addEventListener('close',()=>{if(!dialog.open)clearCropEditor();});
  return {update,show,focus,loadCovers,renderCoverControls};
}
