'use strict';
// Mounted hosts own open state. Business controllers own content and selections.
window.allfoldLayout=(()=>{
  const {sidebarWidths,limits}=window.allfoldLayoutModel,visual=window.visualDebug;
  const hosts=new Set(),subscribers=new Set();
  let active=null,pointerPress=null;
  const targets=()=>visual.values('workbench');
  const browserVisible=()=>document.body.dataset.workbench==='browser';
  const modalActive=()=>Boolean(document.querySelector('dialog:modal') ||
    (!browserVisible() && document.getElementById('run-view').open));
  function notify(){for(const callback of subscribers)callback();}
  function sync(){
    active=null;
    for(const host of hosts)if(host.sync())active=host;
    notify();
  }

  function create({root,onViewChange=()=>{},onPanelToggle=()=>{}}) {
    const elements={
      root,content:root.querySelector(':scope > .workspace-content'),
      leftRail:root.querySelector(':scope > .navigation-rail'),
      rightRail:root.querySelector(':scope > .tool-rail'),
      leftSidebar:root.querySelector(':scope > [data-sidebar="left"]'),
      rightSidebar:root.querySelector(':scope > [data-sidebar="right"]'),
    };
    const sides=new Map();
    let shown=false,mode,lastSide;
    for(const name of Object.keys(sidebarWidths)){
      const panel=elements[name+'Sidebar'];
      if(!panel)continue;
      const rail=elements[name+'Rail'];
      const triggers=[...rail.querySelectorAll('[data-sidebar-trigger]')];
      const [initial]=triggers;
      const widthKey=sidebarWidths[name],id='workbench.'+widthKey,[min,max]=limits[widthKey];
      const handle=panel.querySelector('.sidebar-resize'),list=panel.querySelector('[data-sidebar-list]');
      const positions=new Map();
      const direction=name==='left'?1:-1;
      let expanded=name==='left',current=initial,drag=null;
      const items=()=>[...(list?.querySelectorAll('button:not(:disabled),summary,[tabindex="0"]') || [])]
        .filter(node=>!node.closest('[hidden]') && (node.tagName==='SUMMARY' || !node.closest('details:not([open])')));
      function rememberList(){
        if(list?.clientHeight)positions.set(current,{top:list.scrollTop,left:list.scrollLeft});
      }
      function restoreList(){
        if(!list)return;
        const position=positions.get(current);
        list.scrollTop=position?.top ?? 0;list.scrollLeft=position?.left ?? 0;
      }
      const setWidth=(value,phase,owner)=>{
        const width=Math.max(min,Math.min(max,value));
        return visual.enabled?visual.update({[id]:width},phase,owner):visual.setSidebarPreference(widthKey,width,phase);
      };
      function finishResize(event){
        if(!drag || (event && drag.pointer!==event.pointerId))return;
        const {developer,moved,pointer,owner}=drag;
        drag=null;
        if(handle.hasPointerCapture(pointer))handle.releasePointerCapture(pointer);
        if(developer)visual.finish([id],owner);
        else if(moved)visual.finishSidebarPreference(widthKey);
      }
      const side={
        panel,triggers,get expanded(){return expanded;},
        contains(node){return panel.contains(node) || triggers.some(button=>button.contains(node));},
        sync(preferred,available,modeChanged){
          if(drag && (!available || !expanded || modeChanged || drag.developer!==visual.enabled))finishResize();
          if(panel.hidden===expanded){
            if(!expanded)onPanelToggle(name,false);
            panel.hidden=!expanded;
            if(expanded){restoreList();onPanelToggle(name,true);}
          }
          handle.setAttribute('aria-valuenow',String(preferred[widthKey]));
          for(const button of triggers)button.setAttribute('aria-expanded',String(expanded && button===current));
        },
        open(button){
          if(!shown || !button || button.disabled)return;
          if(button!==current){
            if(expanded)rememberList();
            const hadFocus=panel.contains(document.activeElement);
            current=button;
            onViewChange(name,button.dataset.sidebarTrigger);
            if(expanded)restoreList();
            if(hadFocus && !panel.contains(document.activeElement))panel.focus({preventScroll:true});
          }
          expanded=true;lastSide=side;sync();
        },
        close(restoreFocus=false){
          if(!expanded)return;
          rememberList();expanded=false;finishResize();
          if(restoreFocus && !current.disabled)current.focus({preventScroll:true});
        },
      };
      sides.set(name,side);
      const close=()=>{
        side.close(panel.contains(document.activeElement));
        sync();
      };
      for(const button of triggers){
        button.setAttribute('aria-controls',panel.id);
        button.addEventListener('click',()=>{
          if(expanded && button===current)close();
          else side.open(button);
        });
        button.addEventListener('keydown',event=>{
          if(!list || !expanded || button!==current ||
              !['ArrowDown',name==='left'?'ArrowRight':'ArrowLeft'].includes(event.key))return;
          event.preventDefault();event.stopPropagation();
          (items()[0] || panel).focus({preventScroll:true});
        });
      }
      panel.querySelector('[data-sidebar-close]').addEventListener('click',close);
      list?.addEventListener('keydown',event=>{
        if(event.defaultPrevented || !['ArrowUp','ArrowDown'].includes(event.key))return;
        const rows=items();
        if(!rows.length)return;
        event.preventDefault();event.stopPropagation();
        const index=rows.indexOf(document.activeElement);
        const next=event.key==='ArrowDown'?index+1:index<0?rows.length-1:index-1;
        const row=rows[(next+rows.length)%rows.length];
        row.focus({preventScroll:true});row.scrollIntoView({block:'nearest'});
      });
      handle.setAttribute('aria-controls',panel.id);
      handle.setAttribute('aria-valuemin',min);handle.setAttribute('aria-valuemax',max);
      handle.addEventListener('pointerdown',event=>{
        if(event.button!==0 || drag || !shown || !expanded || modalActive())return;
        event.preventDefault();
        const developer=visual.enabled;
        drag={pointer:event.pointerId,x:event.clientX,width:targets()[widthKey],
          developer,owner:developer?visual.begin():undefined,moved:false};
        handle.setPointerCapture(event.pointerId);
      });
      handle.addEventListener('pointermove',event=>{
        if(!drag || drag.pointer!==event.pointerId)return;
        if(drag.developer!==visual.enabled){finishResize();return;}
        const distance=event.clientX-drag.x;
        if(!drag.moved && !distance)return;
        drag.moved=true;
        if(!setWidth(drag.width+direction*distance,'input',drag.owner))finishResize();
      });
      for(const event of ['pointerup','pointercancel','lostpointercapture'])handle.addEventListener(event,finishResize);
      handle.addEventListener('keydown',event=>{
        if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
        event.preventDefault();event.stopPropagation();
        const step=event.key==='ArrowRight'?20:-20;
        setWidth(event.key==='Home'?min:event.key==='End'?max:targets()[widthKey]+direction*step,'finish');
      });
    }
    hosts.add({
      elements,
      sync(){
        const visible=!root.closest('[hidden],#allfold-pane[inert]');
        const preferred=targets();
        const nextMode=preferred.sidebarMode;
        if(shown && !visible && mode==='overlay')for(const side of sides.values())side.close();
        shown=visible;
        const modeChanged=mode!==nextMode;
        mode=nextMode;
        if(root.dataset.sidebarMode!==mode)root.dataset.sidebarMode=mode;
        root.style.setProperty('--rail-width',preferred.railWidth+'px');
        for(const [name,side] of sides){
          root.style.setProperty('--'+name+'-sidebar-width',preferred[sidebarWidths[name]]+'px');
          side.sync(preferred,visible && !root.closest('[inert]') && !modalActive(),modeChanged);
        }
        return shown;
      },
      overlays:()=>mode==='overlay'?[...sides.values()].filter(side=>side.expanded):[],
      escape(target){
        const open=this.overlays();
        return open.find(side=>side.contains(target)) || (open.includes(lastSide)?lastSide:open.at(-1));
      },
    });
    sync();
    return Object.freeze({
      open(name,view){
        const side=sides.get(name);
        side?.open(side.triggers.find(button=>button.dataset.sidebarTrigger===view));
      },
    });
  }

  // Chromium can dispatch click after a pointer-captured drag.
  document.addEventListener('pointerdown',event=>{
    if(event.isPrimary)pointerPress=event.button===0 && active?.overlays().length
      ?{id:event.pointerId,x:event.clientX,y:event.clientY,dragged:false}:null;
  },true);
  document.addEventListener('pointermove',event=>{
    if(pointerPress && pointerPress.id===event.pointerId && !pointerPress.dragged &&
        (event.clientX!==pointerPress.x || event.clientY!==pointerPress.y) &&
        event.target.hasPointerCapture(event.pointerId))pointerPress.dragged=true;
  },true);
  document.addEventListener('click',event=>{
    if(!event.detail)return;
    const dragged=pointerPress?.id===event.pointerId && pointerPress?.dragged;
    pointerPress=null;
    if(dragged || modalActive() || event.target.closest('#developer-inspector,#developer-inspector-open'))return;
    const outside=active?.overlays().filter(side=>!side.contains(event.target));
    if(!outside?.length)return;
    for(const side of outside)side.close();
    sync();
  },true);
  window.addEventListener('keydown',event=>{
    if(event.key!=='Escape' || event.defaultPrevented || modalActive() || document.querySelector(':popover-open'))return;
    const side=active?.escape(event.target);
    if(!side)return;
    event.preventDefault();side.close(true);sync();
  });
  visual.subscribe('workbench',({changed})=>{if(changed)sync();});
  for(const event of ['workspace-navigation-state','developer-mode-change'])window.addEventListener(event,sync);
  new MutationObserver(records=>{
    const presentationChanged=records.some(({target,attributeName})=>attributeName==='data-workbench' || target.tagName==='DIALOG');
    if(presentationChanged || records.some(({target})=>[...hosts].some(host=>target.contains(host.elements.root))))sync();
    if(presentationChanged)window.dispatchEvent(new Event('workbench-overlay-change'));
  }).observe(document.body,{subtree:true,attributes:true,attributeFilter:['data-workbench','open','hidden','inert']});
  return Object.freeze({create,sync,browserVisible,modalActive,measurementElements:()=>active?.elements??null,
    subscribe(callback){subscribers.add(callback);return ()=>subscribers.delete(callback);},
  });
})();
