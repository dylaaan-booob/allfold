'use strict';
// Owns top-level presentation only; page controllers retain their business state.
window.workspaceNavigation = (() => {
  const $=id=>document.getElementById(id);
  const roots={workspace:$('selected-view'),library:$('library-view'),settings:$('settings-view')};
  const pages=new Map(),nav=document.querySelector('.view-nav');
  const inverse=nav.querySelector('.nav-inverse');
  for(const button of nav.querySelectorAll(':scope>button')){
    const label=document.createElement('span');
    label.append(...[...button.children].map(child=>child.cloneNode(true)));
    inverse.append(label);
  }
  let current='workspace';
  const activePage=()=>window.allfoldWorkbench?.visible()?'browser':current;
  const configuration=page=>['library','settings'].includes(page);
  function allowed(to,options={}) {
    if(!pages.has(to))return false;
    const context={from:activePage(),to,...options};
    return [...pages.values()].every(page=>page.canNavigate?.(context)!==false) &&
      pages.get(current)?.canLeave?.(context)!==false && pages.get(to).canEnter?.(context)!==false;
  }
  function layout() {
    const buttons=[...nav.querySelectorAll(':scope>button')],inverse=[...nav.querySelectorAll('.nav-inverse>span')];
    buttons.forEach((button,i)=>Object.assign(inverse[i].style,{left:button.offsetLeft+'px',top:button.offsetTop+'px',width:button.offsetWidth+'px'}));
    const button=$(activePage()+'-open'),x=button.offsetLeft,y=button.offsetTop;
    Object.assign($('view-nav-plate').style,{width:button.offsetWidth+'px',transform:`translate(${x}px,${y}px)`});
    nav.querySelector('.nav-inverse').style.transform=`translate(${-x}px,${-y}px)`;
  }
  function present() {
    for(const [name,root]of Object.entries(roots))root.inert=root.hidden=name!==current;
    const config=configuration(current);
    $('configuration-workspace').inert=$('configuration-workspace').hidden=!config;
    $('settings-shell').inert=$('settings-shell').hidden=!config;
    const footer=document.querySelector('footer');
    footer.inert=footer.hidden=false;
    $('snapshot-label').hidden=current!=='workspace';
    $('section-label').hidden=current==='library';
    if(current!=='workspace')$('mode-label').textContent=current.toUpperCase();
  }
  function refresh() {
    for(const button of nav.querySelectorAll(':scope>button')){
      const name=button.id.replace('-open','');
      button.disabled=!allowed(name);
      button.setAttribute('aria-current',name===activePage()?'page':'false');
    }
    layout();
    window.dispatchEvent(new Event('workspace-navigation-state'));
  }
  function go(to,options={}) {
    if(!allowed(to,options))return false;
    const target=pages.get(to);
    if(to==='browser')return target.open();
    if(window.allfoldWorkbench?.visible())window.allfoldWorkbench.hide({restore:false,notify:false});
    if(to!==current){
      const context={from:current,to,...options};
      pages.get(current)?.leave?.(context);
      current=to;
      present();
      $(to+'-open').scrollIntoView({block:'nearest',inline:'nearest'});
      target.enter?.(context);
    }
    target.select?.(options);
    refresh();
    return true;
  }
  nav.addEventListener('click',event=>{
    const button=event.target.closest('button');
    if(button && !button.disabled)void go(button.id.replace('-open',''),{instant:event.detail===0});
  });
  for(const name of ['Workspace','Library','Browser','Settings']){
    const key=name.toLowerCase();
    workspaceSearch.registerCommand(key,{name,run:()=>go(key,{instant:true})});
  }
  document.fonts.addEventListener('loadingdone',layout);
  window.allfoldAppearance.subscribe(({fontsChanged,uiTextSizeChanged})=>{if(fontsChanged || uiTextSizeChanged)layout();});
  new ResizeObserver(()=>{
    document.documentElement.style.setProperty('--prototype-header',document.querySelector('.masthead').getBoundingClientRect().height+'px');
    layout();
  }).observe(document.querySelector('.masthead'));
  present();refresh();
  return {
    register(name,page){pages.set(name,page);refresh();},
    go,current:activePage,refresh,
  };
})();
