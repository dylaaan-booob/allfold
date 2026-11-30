'use strict';
// Browser presentation uses the shared workspace rail. Native pages keep their own authority.
window.allfoldWorkbench=(()=>{
  const $=id=>document.getElementById(id),desktop=window.allfoldDesktop;
  const pane=$('browser-pane'),tabList=$('browser-tabs'),inspector=$('developer-inspector');
  let visible=false,returning=false,returnFocus=null,sequence=0,frame=null,state={tabs:[],selected:null};
  let scrollSnapshot=[],workspaceAtShow=null;
  let savedServices={scope:null,services:[]};

  function suspended(rect){
    if(layout.modalActive())return true;
    return [...document.querySelectorAll('[data-sidebar-mode="overlay"] > [data-sidebar],#developer-inspector,:popover-open')].some(overlay=>{
      if(overlay.closest('[hidden],[inert]') || !overlay.checkVisibility({visibilityProperty:true}))return false;
      const box=overlay.getBoundingClientRect();
      return box.width>0 && box.height>0 && box.left<rect.right && box.right>rect.left
        && box.top<rect.bottom && box.bottom>rect.top;
    });
  }
  function publish() {
    if(!desktop)return;
    const rect=$('browser-body').getBoundingClientRect();
    void desktop.setBrowserPresentation({sequence:++sequence,visible,suspended:visible && suspended(rect),
      bounds:visible?{x:rect.left,y:rect.top,width:rect.width,height:rect.height}:null}).catch(()=>{
      $('browser-message').textContent='Browser 显示未能更新，请重新打开 Browser。';
    });
  }
  function schedule(){if(frame!==null)return;frame=requestAnimationFrame(()=>{frame=null;publish();});}

  const layout=window.allfoldLayout;
  layout.create({root:pane});
  function present(value,{restore=true}={}) {
    if(visible===value)return;
    if(value){
      returnFocus=document.activeElement;workspaceAtShow=window.workspaceNavigation.current();
      scrollSnapshot=[...$('allfold-pane').querySelectorAll('*')].filter(node=>node.scrollTop || node.scrollLeft).map(node=>({
        node,top:node.scrollTop,left:node.scrollLeft,firstChild:node.firstChild,paper:node.dataset.paperId,
      }));
    }
    visible=value;document.body.dataset.workbench=value?'browser':'allfold';
    $('allfold-pane').inert=value;pane.hidden=!value;
    $('browser-open').setAttribute('aria-pressed',String(value));
    if(value){
      inspectorPosition.observe(inspector,{attributes:true,attributeFilter:['style']});
      layoutObserver.observe(inspector);
    }else{
      inspectorPosition.disconnect();
      layoutObserver.unobserve(inspector);
    }
    layout.sync();
    if(!value){
      $('app-notice-popover')?.hidePopover?.();
      returning=true;
      const target=returnFocus?.isConnected && !returnFocus.disabled && !returnFocus.closest('[hidden]')?returnFocus:$('browser-open');
      if(restore)target.focus({preventScroll:true});
      requestAnimationFrame(()=>{
        if(restore && !visible && window.workspaceNavigation.current()===workspaceAtShow){
          for(const saved of scrollSnapshot)if(saved.node.isConnected && saved.node.firstChild===saved.firstChild && saved.node.dataset.paperId===saved.paper){
            saved.node.scrollTop=saved.top;saved.node.scrollLeft=saved.left;
          }
        }
        scrollSnapshot=[];
        returning=false;
      });
    }
    publish();schedule();
  }
  async function show() {
    if(!desktop){window.allfoldUI.notice('请在 Electron 桌面应用中使用 Browser');return false;}
    try {render(await desktop.showBrowser());present(true);return true;}
    catch(error){window.allfoldUI.notice(error.message);return false;}
  }
  async function showTaskPage({workflowId,taskId,parentTaskId,pageId}={}) {
    if(!desktop || !(workflowId || taskId || parentTaskId || pageId))return false;
    try {
      const snapshot=await desktop.browserState(),pages=snapshot.tabs.filter(page=>{
        if(pageId && page.id!==pageId)return false;
        const association=page.association;
        return (!workflowId || association?.workflow_id===workflowId)
          && (!taskId || association?.task_id===taskId)
          && (!parentTaskId || association?.parent_task_id===parentTaskId);
      });
      const score=page=>(page.association?.active?100:0)+(page.id===snapshot.taskPageId?20:0)
        +({popup:30}[page.association?.role] || 0);
      pages.sort((a,b)=>score(b)-score(a) || b.id-a.id);
      if(!pages.length){window.allfoldUI.notice('当前任务尚无可查看的网页，或页面已关闭。');return false;}
      // Selecting a Page controls presentation only.
      await selectPage(pages[0].id);return true;
    }catch(error){window.allfoldUI.notice(error.message);return false;}
  }
  async function selectPage(id) {
    render(await desktop.browserCommand({action:'select',id}));
    present(true);
  }
  async function command(action,extra={}) {
    if(!desktop)return;
    try {
      $('browser-message').textContent='';
      if(action==='select')await selectPage(extra.id);else render(await desktop.browserCommand({action,...extra}));
    }catch(_){$('browser-message').textContent='操作未完成，请检查页面或任务状态。';}
  }
  function syncChildren(parent,children) {
    const wanted=new Set(children);
    for(const child of [...parent.children])if(!wanted.has(child))child.remove();
    children.forEach((child,index)=>{
      const current=parent.children[index] || null;
      if(child!==current)parent.insertBefore(child,current);
    });
  }
  function tabRow(page) {
    const row=document.createElement('div');row.className='browser-tab';row.dataset.pageId=String(page.id);
    const select=document.createElement('button'),close=document.createElement('button');
    select.type=close.type='button';close.textContent='×';
    select.addEventListener('click',()=>void command('select',{id:page.id}));
    close.addEventListener('click',()=>void command('close',{id:page.id}));
    row.append(select,close);return row;
  }
  function groupPages(tabs) {
    const groups=new Map(),byId=new Map(tabs.map(page=>[page.id,page])),byOrigin=new Map();
    const scope=savedServices.scope?.scope_id;
    const serviceGroup=(scope,id,name)=>({key:scope+':'+id,name,scope,id});
    const origin=value=>{try{const url=new URL(value);return ['https:','http:'].includes(url.protocol) && !url.username && !url.password?url.origin:null;}catch(_){return null;}};
    if(scope)for(const service of savedServices.services){
      const group=serviceGroup(scope,service.id,service.name);
      groups.set(group.key,{...group,pages:[]});
      const accessOrigin=origin(service.access_url);
      if(accessOrigin)byOrigin.set(accessOrigin,byOrigin.has(accessOrigin)?null:group);
    }
    function groupFor(page) {
      // Recorded task associations win. URL matching below is display only.
      const seen=new Set();
      for(let entry=page;entry && !seen.has(entry.id);entry=byId.get(entry.association?.source_page_id || entry.openerId)){
        seen.add(entry.id);
        const association=entry.association,scope=association?.service_scope?.scope_id,id=association?.service_id;
        if(scope && id){
          const saved=scope===savedServices.scope?.scope_id?savedServices.services.find(service=>service.id===id):null;
          return serviceGroup(scope,id,saved?.name || 'Service '+id);
        }
        if(association?.role==='carsi-portal'){
          const targetOrigin=origin(page.url);
          const matched=(!scope || scope===savedServices.scope?.scope_id) && targetOrigin!=='https://ds.carsi.edu.cn' && byOrigin.get(targetOrigin);
          if(matched)return matched;
          return {key:'carsi',name:'CARSI'};
        }
        if(association?.paper_id)return {key:'other',name:'Other'};
      }
      return {key:'other',name:'Other'};
    }
    for(const page of tabs){
      const group=groupFor(page);
      if(!groups.has(group.key))groups.set(group.key,{...group,pages:[]});
      groups.get(group.key).pages.push(page);
    }
    const rank=group=>group.key==='carsi'?0:group.key==='other'?2:1;
    return [...groups.values()].sort((a,b)=>rank(a)-rank(b) || a.name.localeCompare(b.name));
  }
  function renderGroups(tabs) {
    const focused=document.activeElement;
    const sections=new Map([...tabList.children].map(section=>[section.dataset.groupKey,section]));
    const rows=new Map([...sections.values()].flatMap(section=>[...section.children[1].children].map(row=>[row.dataset.pageId,row])));
    const groups=groupPages(tabs);
    syncChildren(tabList,groups.map(group=>{
      let section=sections.get(group.key);
      if(!section){
        section=document.createElement('details');section.dataset.groupKey=group.key;section.open=true;
        section.append(document.createElement('summary'),document.createElement('div'));
      }
      const [heading,list]=section.children;
      heading.textContent=group.name;section.dataset.scope=group.scope || '';section.dataset.serviceId=group.id || '';
      if(group.scope)heading.title=`Scope ${group.scope} · ${group.id}`;
      syncChildren(list,group.pages.map(page=>{
        const row=rows.get(String(page.id)) || tabRow(page);
        const [select,close]=row.children,title=page.title || 'New page';
        row.dataset.selected=String(page.id===state.selected);
        select.textContent=(page.error?'! ':page.loading?'… ':'')+title;
        select.title=title;select.setAttribute('aria-pressed',row.dataset.selected);
        close.hidden=Boolean(page.managed);close.disabled=Boolean(page.busy);
        close.setAttribute('aria-label','关闭 '+title);
        return row;
      }));
      return section;
    }));
    // Moving a focused row between groups can detach it temporarily.
    if(focused?.isConnected && document.activeElement!==focused && !focused.disabled && tabList.contains(focused)){
      const collapsed=[...tabList.children].find(group=>!group.open && group.children[1].contains(focused));
      (collapsed?collapsed.children[0]:focused).focus({preventScroll:true});
    }
  }
  function render(value) {
    state=value || state;
    const tabs=state.tabs || [],selected=tabs.find(page=>page.id===state.selected);
    renderGroups(tabs);
    const url=$('browser-url'),locked=Boolean(selected?.managed || selected?.busy);
    if(document.activeElement!==url || locked)url.value=selected?.url || '';
    url.readOnly=locked;url.disabled=!selected;
    $('browser-go').disabled=!selected || locked;
    $('browser-back').disabled=locked || !selected?.back;$('browser-forward').disabled=locked || !selected?.forward;
    $('browser-reload').disabled=!selected || Boolean(selected.busy);
    $('browser-message').textContent=selected?.error?.kind==='load'?`页面加载失败（${selected.error.code || 'load_failed'}），请刷新。`:
      selected?.error?.kind==='renderer'?'页面渲染进程已退出，请刷新。':selected?.loading?'正在加载…':({waiting:'正在等待验证…',handling:'正在处理 Cloudflare…',manual:({mfa:'需要完成 MFA 验证',institution:'需要完成机构认证',login:'需要登录',hcaptcha:'需要完成 hCaptcha 验证',
          imperva:'需要完成 Imperva 验证'})[selected?.challengeKind] || '需要人工验证',
        recovered:'访问已恢复',failed:'访问受阻，请检查当前页面'})[selected?.challenge] || '';
    $('browser-empty').hidden=Boolean(selected);
    $('browser-status').textContent=`BROWSER · ${tabs.length} PAGES`;
    window.workspaceSearch.refresh();
    schedule();
  }

  $('browser-open').addEventListener('click',()=>{if(visible)present(false);else void show();});
  $('browser-return').addEventListener('click',()=>present(false));
  $('browser-new').addEventListener('click',()=>void command('new'));
  for(const action of ['back','forward','reload'])
    $('browser-'+action).addEventListener('click',()=>void command(action,{id:state.selected}));
  $('browser-address').addEventListener('submit',event=>{
    event.preventDefault();if(!$('browser-go').disabled)void command('navigate',{id:state.selected,url:$('browser-url').value.trim()});
  });
  desktop?.onBrowserState(render);
  desktop?.onBrowserPresentation(value=>{if(value?.visible)present(true);});
  desktop?.onBrowserLayout(schedule);
  if(desktop)void desktop.browserState().then(render).catch(()=>{});
  new MutationObserver(()=>{if(visible)publish();}).observe(document.body,{subtree:true,attributes:true,attributeFilter:['open','hidden','data-sidebar-mode']});
  const inspectorPosition=new MutationObserver(schedule);
  const layoutObserver=new ResizeObserver(schedule);
  for(const element of [$('browser-body'),document.querySelector('.browser-controls'),document.querySelector('.masthead')])layoutObserver.observe(element);
  window.addEventListener('resize',schedule);
  document.addEventListener('toggle',()=>{if(visible)publish();schedule();},true);
  window.allfoldLayout.subscribe(schedule);

  window.workspaceSearch.register('services',{
    label:'Service',
    items:()=>savedServices.services.map(service=>({id:service.id,name:service.name,keywords:service.access_url})),
    select:item=>{
      if(!window.workspaceNavigation.go('workflows',{instant:true,section:'login'}))return false;
      window.dispatchEvent(new CustomEvent('workflow-service-selected',{detail:{serviceId:item.id}}));
      return true;
    },
  });
  window.workspaceSearch.register('browser-tabs',{
    label:'Browser Tab',
    items:()=>state.tabs.map(page=>({id:page.id,name:page.title || 'New page',detail:page.url})),
    select:item=>selectPage(item.id),
  });
  window.workspaceSearch.registerCommand('browser',{name:'Browser',run:show});
  window.businessState.watch('browser-services',snapshot=>{
    const next=snapshot || {scope:null,services:[]};
    if(JSON.stringify(next)===JSON.stringify(savedServices))return;
    savedServices=next;render(state);
  });
  return {show,showTaskPage,hide:options=>present(false,options),visible:()=>visible,presentationChanging:()=>visible || returning};
})();
