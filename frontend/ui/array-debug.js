'use strict';
function arrayDebugDimensions(values,maxHeight) {
  return {height:Math.min(values.height??maxHeight,maxHeight)};
}

// The handles edit the same visual parameters as the Inspector.
window.createArrayDebug=(stage,measureScene)=>{
  const $=id=>stage.querySelector('#'+id),visual=window.visualDebug;
  const collection=stage.querySelector('.collection'),inspection=stage.querySelector('.inspection-controls');
  const browseWidgets={},inspectionWidgets={};
  const clamp=(n,min,max)=>Math.max(min,Math.min(max,n));
  let view='none',scene='',editing=false,editable=false,dragging=null;
  const maxHeight=()=>Math.max(1,stage.parentElement.clientHeight);
  const canEdit=()=>visual.enabled && editing && editable && scene==='array';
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
  const bottom=$('debug-bottom'),heightId='array.height';
  const resizeTo=(target,phase,owner)=>visual.update({[heightId]:clamp(target,1,maxHeight())},phase,owner);
  bindDrag(bottom,()=>heightId,()=>({}),(event,drag)=>
    resizeTo(Math.round(event.clientY-stage.getBoundingClientRect().top),'input',drag.owner));
  bottom.addEventListener('keydown',event=>{
    if(!canEdit() || view!=='selected')return;
    const direction={ArrowUp:-1,ArrowDown:1}[event.key];
    if(!direction)return;
    event.preventDefault();
    resizeTo(stage.clientHeight+direction*(event.shiftKey?40:10));
  });
  for(const handle of stage.querySelectorAll('.array-widget-handle')){
    const widget=handle.parentElement,id='array.positions.'+handle.dataset.widget;
    const area=widget.closest('.inspection-controls') || collection;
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
  function layout() {
    const available=maxHeight(),{height}=arrayDebugDimensions(visual.values('array'),available);
    stage.style.height=`${height}px`;
    bottom.setAttribute('aria-valuenow',Math.round(height));
    bottom.setAttribute('aria-valuemin','1');
    bottom.setAttribute('aria-valuemax',Math.round(available));
  }
  return {
    get values(){return visual.values('array');},
    get editable(){return editable;},
    get view(){return view;},
    get scene(){return scene;},
    measurementElements() {
      if(view==='none')return null;
      const journal=view==='journal';
      return {stage,canvas:$('array'),scene:measureScene(),widgetContainer:journal?inspection:collection,
        widgets:scene==='array'?(journal?inspectionWidgets:browseWidgets):{}};
    },
    layout,
    setEditing(next) {
      editing=next;
      stage.classList.toggle('debug-resize',editing);
      if(!canEdit())finishDrag();
    },
    setContext(nextView,canAdjust,nextScene) {
      if(nextView===view && canAdjust===editable && nextScene===scene)return;
      if(nextView!==view || nextScene!==scene || !canAdjust)finishDrag();
      view=nextView;editable=canAdjust;scene=nextScene;
      stage.dataset.debugView=view;
      stage.classList.toggle('debug-editable',canAdjust && scene==='array');
      window.dispatchEvent(new Event('array-editability-change'));
    },
  };
};
