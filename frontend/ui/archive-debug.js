'use strict';
function archiveDebugDimensions(values,width,maxHeight,defaultPane,defaultReader) {
  const pane=value=>Math.max(1,Math.min(Math.max(1,width-1),value));
  return {paneWidth:pane(values.paneWidth??defaultPane),readerPaneWidth:pane(values.readerPaneWidth??defaultReader),
    height:Math.min(values.height??maxHeight,maxHeight)};
}

// The handles edit the same visual parameters as the Inspector.
const archiveDebug=(()=>{
  const $=id=>document.getElementById(id),stage=$('selected-view'),visual=window.visualDebug;
  const collection=stage.querySelector('.collection'),pane=stage.querySelector('.file-panel');
  const inspection=stage.querySelector('.review-left'),readerPane=stage.querySelector('.review-right');
  const browseWidgets={},inspectionWidgets={};
  const clamp=(n,min,max)=>Math.max(min,Math.min(max,n));
  let view='none',editing=false,editable=false,dragging=null;
  const maxHeight=()=>Math.max(1,stage.parentElement.clientHeight);
  const canEdit=()=>visual.enabled && editing && editable;
  function finishDrag() {
    if(!dragging)return;
    const {handle,pointer,id,owner}=dragging;
    dragging=null;
    stage.classList.remove('debug-dragging');
    if(handle.hasPointerCapture(pointer))handle.releasePointerCapture(pointer);
    visual.finish([id],owner);
  }
  function bindDrag(handle,parameter,start,move) {
    handle.addEventListener('pointerdown',event=>{
      if(event.button!==0 || !canEdit() || dragging)return;
      event.preventDefault();
      dragging={handle,pointer:event.pointerId,id:parameter(),owner:visual.begin(),...start(event)};
      handle.setPointerCapture(event.pointerId);
      stage.classList.add('debug-dragging');
    });
    const isDragging=event=>dragging?.handle===handle && dragging.pointer===event.pointerId;
    handle.addEventListener('pointermove',event=>{
      if(isDragging(event) && (!canEdit() || !move(event,dragging)))finishDrag();
    });
    for(const event of ['pointerup','pointercancel','lostpointercapture'])
      handle.addEventListener(event,event=>{if(isDragging(event))finishDrag();});
  }
  for(const [id,axis] of [['debug-split','x'],['debug-bottom','y']]){
    const handle=$(id);
    const parameter=()=>axis==='y'?'archive.height':view==='journal'?'archive.readerPaneWidth':'archive.paneWidth';
    const resizeTo=(id,target,phase,owner)=>{
      const max=axis==='x'?Math.max(1,stage.clientWidth-1):maxHeight();
      return visual.update({[id]:clamp(target,1,max)},phase,owner);
    };
    bindDrag(handle,parameter,()=>({}),(event,drag)=>{
      const box=stage.getBoundingClientRect();
      return resizeTo(drag.id,Math.round(axis==='x'?box.right-event.clientX:event.clientY-box.top),'input',drag.owner);
    });
    handle.addEventListener('keydown',event=>{
      if(!canEdit() || (axis==='y' && view==='journal'))return;
      const direction=(axis==='x'?{ArrowLeft:1,ArrowRight:-1}:{ArrowUp:-1,ArrowDown:1})[event.key];
      if(!direction)return;
      event.preventDefault();
      const panel=document.querySelector(view==='journal'?'#journal-view .review-right':'.file-panel');
      resizeTo(parameter(),(axis==='x'?panel.offsetWidth:stage.clientHeight)+direction*(event.shiftKey?40:10));
    });
  }
  for(const handle of document.querySelectorAll('.archive-widget-handle')){
    const widget=handle.parentElement,id='archive.positions.'+handle.dataset.widget;
    const area=widget.closest('.review-left') || collection;
    const widgets=area===inspection?inspectionWidgets:browseWidgets;
    widgets[handle.dataset.widget]=widget;
    function place(x,y,phase,owner) {
      const box=area.getBoundingClientRect(),rect=widget.getBoundingClientRect();
      const left=clamp(x,0,Math.max(0,box.width-rect.width)),top=clamp(y,0,Math.max(0,box.height-rect.height));
      return visual.update({[id]:{x:(left+rect.width/2)/Math.max(1,box.width),y:(top+rect.height/2)/Math.max(1,box.height)}},phase,owner);
    }
    bindDrag(handle,()=>id,event=>{
      const rect=widget.getBoundingClientRect();
      return {dx:event.clientX-rect.left,dy:event.clientY-rect.top};
    },(event,drag)=>{
      const box=area.getBoundingClientRect();
      return place(event.clientX-box.left-drag.dx,event.clientY-box.top-drag.dy,'input',drag.owner);
    });
    handle.addEventListener('keydown',event=>{
      if(!canEdit())return;
      const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
      if(!delta)return;
      event.preventDefault();
      event.stopPropagation();
      const step=event.shiftKey?40:10;
      place(widget.offsetLeft+delta[0]*step,widget.offsetTop+delta[1]*step);
    });
  }
  function layout(defaultPane,defaultReader) {
    const width=stage.clientWidth,dimensions=archiveDebugDimensions(visual.values('archive'),width,maxHeight(),defaultPane,defaultReader);
    const {height}=dimensions,pane=view==='journal'?dimensions.readerPaneWidth:dimensions.paneWidth;
    stage.style.height=`${height}px`;
    for(const [id,value,max] of [['debug-split',width-pane,width],['debug-bottom',height,maxHeight()]]){
      $(id).setAttribute('aria-valuenow',Math.round(value));
      $(id).setAttribute('aria-valuemin','1');
      $(id).setAttribute('aria-valuemax',Math.round(max));
    }
    return dimensions;
  }
  return {
    get values(){return visual.values('archive');},
    get editable(){return editable;},
    get view(){return view;},
    measurementElements() {
      if(view==='none')return null;
      const journal=view==='journal';
      return {root:stage,stage,canvas:$('archive'),content:journal?inspection:collection.hidden?$('empty-inbox'):collection,
        pane:journal?null:pane,readerPane:journal?readerPane:null,widgets:journal?inspectionWidgets:browseWidgets};
    },
    layout,
    setEditing(next) {
      editing=next;
      stage.classList.toggle('debug-resize',editing);
      if(!canEdit())finishDrag();
    },
    setContext(nextView,canAdjust) {
      if(nextView===view && canAdjust===editable)return;
      if(nextView!==view || !canAdjust)finishDrag();
      view=nextView;editable=canAdjust;
      stage.dataset.debugView=view;
      stage.classList.toggle('debug-editable',editable);
      window.dispatchEvent(new Event('archive-editability-change'));
    },
  };
})();
