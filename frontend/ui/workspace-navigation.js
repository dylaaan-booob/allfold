'use strict';
// Owns top-level presentation only; page controllers retain their business state.
window.workspaceNavigation = (() => {
  const $=id=>document.getElementById(id);
  const roots={workspace:$('selected-view'),workflows:$('workflows-page'),library:$('library-view'),style:$('style-view'),settings:$('settings-view')};
  const pages=new Map(),nav=document.querySelector('.view-nav');
  const inverse=nav.querySelector('.nav-inverse');
  for(const button of nav.querySelectorAll(':scope>button')){
    const label=document.createElement('span');
    label.append(...[...button.children].map(child=>child.cloneNode(true)));
    inverse.append(label);
  }
  let current='workspace';
  const workflowHeadings={login:'login-heading',discover:'discover-heading'};
  const configuration=page=>['library','settings'].includes(page);
  function allowed(to,options={}) {
    if(!pages.has(to) || $('run-view').open)return false;
    const context={from:current,to,...options};
    return [...pages.values()].every(page=>page.canNavigate?.(context)!==false) &&
      pages.get(current)?.canLeave?.(context)!==false && pages.get(to).canEnter?.(context)!==false;
  }
  function layout() {
    const buttons=[...nav.querySelectorAll(':scope>button')],inverse=[...nav.querySelectorAll('.nav-inverse>span')];
    buttons.forEach((button,i)=>Object.assign(inverse[i].style,{left:button.offsetLeft+'px',top:button.offsetTop+'px',width:button.offsetWidth+'px'}));
    const button=$(current+'-open'),x=button.offsetLeft,y=button.offsetTop;
    Object.assign($('view-nav-plate').style,{width:button.offsetWidth+'px',transform:`translate(${x}px,${y}px)`});
    nav.querySelector('.nav-inverse').style.transform=`translate(${-x}px,${-y}px)`;
  }
  function present() {
    for(const [name,root]of Object.entries(roots))root.inert=root.hidden=name!==current;
    const config=configuration(current);
    $('configuration-workspace').inert=$('configuration-workspace').hidden=!config;
    const editable=config || current==='workflows';
    $('settings-shell').inert=$('settings-shell').hidden=!editable;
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
      button.setAttribute('aria-current',name===current?'page':'false');
    }
    layout();
    window.dispatchEvent(new Event('workspace-navigation-state'));
  }
  function go(to,options={}) {
    if(!Object.hasOwn(roots,to) || !allowed(to,options))return false;
    const heading=to==='workflows' && Object.hasOwn(workflowHeadings,options.section)?$(workflowHeadings[options.section]):null;
    if(window.allfoldWorkbench?.visible())window.allfoldWorkbench.hide({restore:to===current && !heading});
    if(to!==current){
      const context={from:current,to,...options};
      pages.get(current)?.leave?.(context);
      current=to;
      present();
      $(to+'-open').scrollIntoView({block:'nearest',inline:'nearest'});
      pages.get(to).enter?.(context);
      refresh();
    }
    if(heading){
      heading.scrollIntoView({block:'start'});
      heading.focus({preventScroll:true});
    }
    return true;
  }
  nav.addEventListener('click',event=>{
    const button=event.target.closest('button');
    if(button && !button.disabled)go(button.id.replace('-open',''),{instant:event.detail===0});
  });
  for(const [id,name] of [['workspace-open','Workspace'],['workflows-open','Workflows'],['library-open','Library'],['style-open','Style'],['settings-open','Settings']]){
    workspaceSearch.registerCommand(id,{name,run:()=>go(id.replace('-open',''),{instant:true})});
  }
  for(const [section,name] of [['login','Login'],['discover','Discover']]){
    workspaceSearch.registerCommand(section,{name,run:()=>go('workflows',{instant:true,section})});
  }
  for(const id of ['run-view']){
    const dialog=$(id);
    new MutationObserver(refresh).observe(dialog,{attributes:true,attributeFilter:['open']});
    dialog.addEventListener('close',refresh);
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
    go,current:()=>current,refresh,
  };
})();
