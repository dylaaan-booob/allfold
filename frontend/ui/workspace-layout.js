'use strict';
// Presentation only. Workspace Controllers own selections, drafts and Reader lifecycle.
window.allfoldLayout=(()=>{
  const model=window.allfoldLayoutModel,visual=window.visualDebug;
  const sidebarId='workbench.sidebarPreferredWidth';
  const hosts=new Set(),subscribers=new Set();let active=null;
  const targets=()=>visual.values('workbench');
  const overlayActive=()=>document.body.dataset.workbench==='browser' || Boolean(document.querySelector('dialog:modal,#run-view[open]'));
  function notify() {for(const callback of subscribers)callback();}
  function sync() {for(const host of hosts)host.sync();}
  function finishDeveloperResizes() {for(const host of hosts)host.finishDeveloperResize();}
  function resizeSidebar(value,phase,owner) {
    const [min,max]=model.limits.sidebarPreferredWidth;
    const width=Math.max(min,Math.min(max,value));
    return visual.enabled?visual.update({[sidebarId]:width},phase,owner):visual.setSidebarPreference(width,phase);
  }
  function create({root,workspace,minContentWidth,preview=()=>{},visible=()=>window.workspaceNavigation.current()===workspace}) {
    const flyout=root.querySelector('.navigation-flyout'),sidebar=root.querySelector('.functional-sidebar');
    const resize=root.querySelector('.sidebar-resize');
    const triggers=[...root.querySelectorAll('[data-flyout]')],tools=[...root.querySelectorAll('[data-sidebar-view]')];
    const elements={root,flyout:triggers.length?flyout:null,sidebar,rail:root.querySelector('.navigation-rail'),
      toolRail:root.querySelector('.tool-rail'),content:root.querySelector('.workspace-content')};
    const flyoutScroll=new Map();
    let expanded=false,view=tools[0]?.dataset.sidebarView,flyoutKey=null,trigger=null,openTimer=null,closeTimer=null,drag=null,restoringFocus=false,changingPreview=false;
    const shown=()=>!root.closest('[hidden]') && !root.closest('[inert]') && visible();
    const focusable='button:not(:disabled):not([hidden]),summary,[tabindex="0"]';
    const flyoutItems=()=>[...(flyout.querySelector('[data-flyout-list]')?.querySelectorAll(focusable) || [])]
      .filter(node=>!node.closest('[hidden]') && (node.tagName==='SUMMARY' || !node.closest('details:not([open])')));
    const cancelTimers=()=>{clearTimeout(openTimer);clearTimeout(closeTimer);};
    function saveFlyoutScroll() {
      const list=flyout.querySelector('[data-flyout-list]');
      if(!flyout.hidden && !root.closest('[hidden]') && flyoutKey!==null && list)flyoutScroll.set(flyoutKey,{top:list.scrollTop,left:list.scrollLeft});
    }
    function closeFlyout({restoreFocus=true}={}) {
      cancelTimers();if(flyout.hidden)return;
      saveFlyoutScroll();
      flyout.hidden=true;flyoutKey=null;
      for(const button of triggers)button.setAttribute('aria-expanded','false');
      if(restoreFocus && trigger?.isConnected && !trigger.disabled){restoringFocus=true;trigger.focus({preventScroll:true});restoringFocus=false;}
      notify();
    }
    function openFlyout(button) {
      cancelTimers();if(button.disabled || !shown())return;
      trigger=button;
      const next=button.dataset.flyout;
      if(next!==flyoutKey){
        const focused=flyout.contains(document.activeElement);
        saveFlyoutScroll();flyout.hidden=false;changingPreview=true;
        try{preview(next);}finally{changingPreview=false;}
        flyoutKey=next;
        const list=flyout.querySelector('[data-flyout-list]'),position=flyoutScroll.get(next);
        if(list){list.scrollTop=position?.top || 0;list.scrollLeft=position?.left || 0;}
        if(focused && !flyout.contains(document.activeElement))flyout.focus({preventScroll:true});
      }else flyout.hidden=false;
      for(const entry of triggers)entry.setAttribute('aria-expanded',String(entry===button));
      notify();
    }
    function focusTool() {tools.find(button=>button.dataset.sidebarView===view)?.focus({preventScroll:true});}
    function closeSidebar() {
      if(sidebar?.contains(document.activeElement))focusTool();
      expanded=false;host.sync();
    }
    function openSidebar(next=view) {
      if(!tools.some(button=>button.dataset.sidebarView===next))return;
      view=next;expanded=true;host.sync();
    }
    const host={geometry:null,measurementElements:()=>shown()?elements:null,sync(){
      const visible=shown();
      if(drag?.developer && (!visible || !expanded))finishResize();
      const width=visible?root.getBoundingClientRect().width:0;
      if(!width){
        if(active===host){active=null;host.geometry=null;notify();}
        if(!visible)closeFlyout({restoreFocus:false});
        return;
      }
      const preferred=targets();
      active=host;host.geometry=Object.freeze(model.measure(width,preferred,minContentWidth,expanded));
      const g=host.geometry;root.dataset.sidebarMode=g.sidebarMode;root.dataset.sidebarView=view;
      root.style.setProperty('--rail-width',preferred.railWidth+'px');
      root.style.setProperty('--sidebar-width',g.sidebarEffectiveWidth+'px');
      root.style.setProperty('--flyout-width',g.flyoutEffectiveWidth+'px');
      if(sidebar)sidebar.hidden=!expanded;
      for(const panel of sidebar?.querySelectorAll('[data-functional-view]') || [])panel.hidden=panel.dataset.functionalView!==view;
      for(const button of tools){
        button.setAttribute('aria-expanded',String(expanded && button.dataset.sidebarView===view));
        button.setAttribute('aria-pressed',String(expanded && button.dataset.sidebarView===view));
      }
      resize?.setAttribute('aria-valuenow',String(preferred.sidebarPreferredWidth));notify();
    },openSidebar,closeSidebar,closeFlyout,
    finishDeveloperResize(){if(drag?.developer)finishResize();},
    finishResizeOnModeChange(){if(drag && drag.developer!==visual.enabled)finishResize();}};
    for(const button of triggers){
      button.setAttribute('aria-controls',flyout.id);button.setAttribute('aria-expanded','false');
      button.addEventListener('pointerenter',event=>{
        if(event.pointerType==='touch')return;
        cancelTimers();openTimer=setTimeout(()=>openFlyout(button),160);
      });
      button.addEventListener('pointerleave',()=>{cancelTimers();closeTimer=setTimeout(()=>closeFlyout({restoreFocus:flyout.contains(document.activeElement)}),280);});
      button.addEventListener('focusin',()=>{if(!restoringFocus)openFlyout(button);});
      button.addEventListener('click',()=>openFlyout(button));
      button.addEventListener('dragenter',()=>{cancelTimers();openTimer=setTimeout(()=>openFlyout(button),160);});
      button.addEventListener('dragover',event=>{event.preventDefault();clearTimeout(closeTimer);});
      button.addEventListener('dragleave',()=>{cancelTimers();closeTimer=setTimeout(()=>closeFlyout({restoreFocus:false}),280);});
      button.addEventListener('keydown',event=>{
        if(!['ArrowRight','ArrowDown'].includes(event.key))return;
        event.preventDefault();event.stopPropagation();openFlyout(button);
        (flyoutItems()[0] || flyout).focus({preventScroll:true});
      });
    }
    flyout.addEventListener('pointerenter',cancelTimers);
    flyout.addEventListener('pointerleave',()=>{cancelTimers();closeTimer=setTimeout(()=>closeFlyout({restoreFocus:flyout.contains(document.activeElement)}),280);});
    flyout.addEventListener('dragenter',cancelTimers);flyout.addEventListener('dragover',cancelTimers);
    flyout.addEventListener('dragleave',event=>{if(!flyout.contains(event.relatedTarget)){cancelTimers();closeTimer=setTimeout(()=>closeFlyout({restoreFocus:false}),280);}});
    for(const event of ['drop','dragend'])document.addEventListener(event,()=>closeFlyout({restoreFocus:false}));
    flyout.addEventListener('keydown',event=>{
      if(!['ArrowUp','ArrowDown'].includes(event.key))return;
      const list=flyout.querySelector('[data-flyout-list]');if(!list?.contains(event.target))return;
      const rows=flyoutItems();if(!rows.length)return;
      event.preventDefault();event.stopPropagation();
      const index=rows.indexOf(document.activeElement),delta=event.key==='ArrowDown'?1:-1;
      const next=rows[(index+delta+rows.length)%rows.length];next.focus({preventScroll:true});next.scrollIntoView({block:'nearest'});
    });
    root.addEventListener('focusout',event=>{
      if(!changingPreview && !flyout.hidden && !flyout.contains(event.relatedTarget) && !triggers.includes(event.relatedTarget))closeFlyout({restoreFocus:false});
    });
    document.addEventListener('pointerdown',event=>{
      if(!flyout.hidden && !flyout.contains(event.target) && !triggers.includes(event.target.closest('[data-flyout]')))closeFlyout({restoreFocus:false});
    });
    root.addEventListener('keydown',event=>{
      if(event.key!=='Escape' || event.defaultPrevented)return;
      if(!flyout.hidden){event.preventDefault();event.stopPropagation();closeFlyout();}
      else if(expanded && sidebar.contains(event.target)){event.preventDefault();event.stopPropagation();closeSidebar();}
    });
    for(const button of tools)button.addEventListener('click',()=>{
      if(expanded && view===button.dataset.sidebarView)closeSidebar();else openSidebar(button.dataset.sidebarView);
    });
    root.querySelector('[data-sidebar-close]')?.addEventListener('click',closeSidebar);
    root.querySelector('[data-flyout-close]').addEventListener('click',()=>closeFlyout());
    resize?.setAttribute('aria-valuemin',model.limits.sidebarPreferredWidth[0]);
    resize?.setAttribute('aria-valuemax',model.limits.sidebarPreferredWidth[1]);
    resize?.addEventListener('pointerdown',event=>{
      if(event.button!==0 || drag || !expanded || !host.geometry)return;
      event.preventDefault();
      const developer=visual.enabled,owner=developer?visual.begin():undefined;
      drag={pointer:event.pointerId,x:event.clientX,width:host.geometry.sidebarEffectiveWidth,developer,owner,moved:false};
      resize.setPointerCapture(event.pointerId);
    });
    resize?.addEventListener('pointermove',event=>{
      if(!drag || drag.pointer!==event.pointerId)return;
      if(drag.developer!==visual.enabled){finishResize();return;}
      if(!drag.moved && drag.x===event.clientX)return;
      drag.moved=true;
      if(!resizeSidebar(drag.width+drag.x-event.clientX,'input',drag.owner))finishResize();
    });
    function finishResize(event) {
      if(!drag || (event && drag.pointer!==event.pointerId))return;
      const {developer,moved,pointer,owner}=drag;drag=null;
      if(resize.hasPointerCapture(pointer))resize.releasePointerCapture(pointer);
      if(developer)visual.finish([sidebarId],owner);
      else if(moved && !visual.enabled)visual.setSidebarPreference(targets().sidebarPreferredWidth,'finish');
    }
    for(const event of ['pointerup','pointercancel','lostpointercapture'])resize?.addEventListener(event,finishResize);
    resize?.addEventListener('keydown',event=>{
      if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
      event.preventDefault();event.stopPropagation();const [min,max]=model.limits.sidebarPreferredWidth;
      resizeSidebar(event.key==='Home'?min:event.key==='End'?max:targets().sidebarPreferredWidth+(event.key==='ArrowLeft'?20:-20),'finish');
    });
    new ResizeObserver(()=>host.sync()).observe(root);hosts.add(host);host.sync();return host;
  }
  visual.subscribe('workbench',({changed})=>{if(changed)sync();});
  window.addEventListener('workspace-navigation-state',sync);
  window.addEventListener('developer-mode-change',()=>{for(const host of hosts)host.finishResizeOnModeChange();});
  new MutationObserver(records=>{
    const browserChanged=records.some(({target,attributeName})=>target===document.body && attributeName==='data-workbench');
    if(!browserChanged && !records.some(({target})=>target.tagName==='DIALOG'))return;
    // Returning from Browser can reveal the previous host at the same size.
    if(browserChanged && document.body.dataset.workbench==='allfold')sync();
    if(overlayActive())finishDeveloperResizes();
    window.dispatchEvent(new Event('workbench-overlay-change'));
  }).observe(document.body,{subtree:true,attributes:true,attributeFilter:['data-workbench','open']});
  return Object.freeze({create,overlayActive,geometry:()=>active?.geometry??null,
    measurementElements:()=>active?.measurementElements()??null,
    subscribe(callback){subscribers.add(callback);return ()=>subscribers.delete(callback);}});
})();
