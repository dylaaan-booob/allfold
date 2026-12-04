'use strict';
(() => {
  const $=id=>document.getElementById(id);
  const picker=$('research-workspace-select'), removed=$('research-workspace-removed');
  const removedList=$('research-workspace-removed-list');
  const dialog=$('research-workspace-dialog'), form=$('research-workspace-form');
  const name=$('research-workspace-name'), submit=$('research-workspace-submit');
  const business=window.businessState, catalogDomain='research-workspace';
  const empty=new Set();
  let repositoryId, catalog, selection='', projection, projectedRequest, projectedRead, action, busy=false;

  function preference(id, value) {
    if(!id)return '';
    const key='allfold.researchWorkspace.'+id;
    try {
      if(value!==undefined){localStorage.setItem(key,value);return value;}
      return localStorage.getItem(key) || '';
    }catch{return value || '';}
  }

  function renderCatalog() {
    const workspaces=catalog?.workspaces || [];
    const active=workspaces.filter(workspace=>!workspace.removed_at);
    const placeholder=new Option(active.length?'Select a Workspace':'No active Workspace','');
    placeholder.disabled=true;
    const options=[placeholder,...active.map(workspace=>new Option(workspace.name,workspace.id))];
    if(selection && !active.some(workspace=>workspace.id===selection) && !catalog){
      options.push(new Option('…',selection));
    }
    picker.replaceChildren(...options);
    picker.value=selection;
    picker.disabled=repositoryId===undefined || busy;
    $('research-workspace-create').disabled=picker.disabled;
    $('list-new-workspace').disabled=picker.disabled;
    $('research-workspace-rename').disabled=$('research-workspace-remove').disabled=picker.disabled || !selection || !catalog;
    const discarded=workspaces.filter(workspace=>workspace.removed_at);
    removed.hidden=!discarded.length;
    const rows=discarded.map(workspace=>{
      const row=document.createElement('li'), label=document.createElement('span'), actions=document.createElement('div');
      actions.className='research-workspace-actions';
      label.textContent=workspace.name;
      for(const [name,activate] of [
        ['Restore',()=>void mutate('restore',workspace)],
        ['Delete',()=>void window.paperDeletion.open(repositoryId,workspace.id)],
      ]){
        const button=document.createElement('button');
        button.type='button';button.className='s-button';button.textContent=name;
        button.setAttribute('aria-label',`${name} ${workspace.name}`);
        button.disabled=busy;
        button.addEventListener('click',activate);
        actions.append(button);
      }
      row.append(label,actions);
      return row;
    });
    removedList.replaceChildren(...rows);
  }

  function notifySelection() {
    window.dispatchEvent(new Event('research-workspace-selection'));
  }

  function readProjection() {
    projectedRequest?.abort();
    projectedRequest=projectedRead=undefined;
    if(!selection || !repositoryId || !catalog)return;
    const controller=new AbortController(), target=selection, id=repositoryId;
    projectedRequest=controller;
    const path=`/api/research/workspaces/${encodeURIComponent(target)}?repository_id=${encodeURIComponent(id)}`;
    const current=()=>!controller.signal.aborted && target===selection && id===repositoryId;
    const read=()=>allfoldUI.request(path,undefined,{signal:controller.signal});
    projectedRead=read().catch(error=>{
      if(!error.retryable || !current())throw error;
      return read();
    }).then(data=>{
      if(!current())return;
      if(!Array.isArray(data.paper_ids) || data.workspace?.id!==target)throw Error('Workspace 响应异常。');
      if(data.workspace.removed_at){select('');return;}
      if(projection?.revision>data.revision)return;
      const members=new Set(data.paper_ids);
      const changed=!projection || projection.members.size!==members.size ||
        [...members].some(id=>!projection.members.has(id));
      projection={revision:data.revision,members};
      if(changed)notifySelection();
    }).catch(error=>{
      if(current() && !error.stale)allfoldUI.notice(error.message);
    });
  }

  function select(id) {
    if(id===selection)return;
    selection=id;
    preference(repositoryId,id);
    projection=undefined;
    renderCatalog();
    notifySelection();
    readProjection();
  }

  function acceptCatalog(data) {
    if(!data || data.repository_id!==repositoryId || !Array.isArray(data.workspaces) ||
      !Number.isSafeInteger(data.revision) || data.revision<(catalog?.revision ?? -1))return;
    catalog=data;
    if(selection && !data.workspaces.some(workspace=>workspace.id===selection && !workspace.removed_at)){
      select('');
    }else{
      renderCatalog();
      readProjection();
    }
  }

  function observeRepository(id) {
    if(repositoryId===id)return;
    projectedRequest?.abort();
    repositoryId=id;catalog=projection=undefined;
    selection=preference(id);
    renderCatalog();
    notifySelection();
    acceptCatalog(business.peek(catalogDomain));
    if(id)void business.refresh(catalogDomain).catch(error=>{if(!error.stale)allfoldUI.notice(error.message);});
  }

  function open(kind, workspace) {
    if(busy || repositoryId===undefined)return;
    action={kind,workspace};
    const titled={create:'New Workspace',rename:'Rename Workspace',remove:'Remove Workspace'};
    $('research-workspace-title').textContent=titled[kind];
    $('research-workspace-name-label').hidden=kind==='remove';
    name.disabled=kind==='remove';
    name.value=kind==='rename'?workspace.name:'';
    const message=$('research-workspace-remove-message');
    message.hidden=kind!=='remove';
    message.textContent=kind==='remove'?`Move “${workspace.name}” to Removed Workspaces?`:'';
    $('research-workspace-error').textContent='';
    submit.textContent=kind==='remove'?'Remove':'Save';
    dialog.showModal();
    if(!name.disabled){name.focus();name.select();}
  }

  async function mutate(kind,workspace,value) {
    if(busy || repositoryId===undefined)return;
    const epoch=allfoldUI.repositoryEpoch;
    busy=true;
    submit.disabled=$('research-workspace-cancel').disabled=true;
    renderCatalog();
    const route='/api/research/workspaces'+(workspace?`/${encodeURIComponent(workspace.id)}/${kind}`:'');
    try {
      const result=await allfoldUI.request(route,{repository_id:repositoryId,...(value===undefined?{}:{name:value})});
      if(epoch!==allfoldUI.repositoryEpoch)return;
      const selectsWorkspace=kind==='create' || kind==='restore';
      if(selectsWorkspace && repositoryId!==result.repository_id)
        preference(result.repository_id,result.workspace.id);
      if(kind==='remove' && selection===workspace.id)select('');
      if(dialog.open)dialog.close();
      if(repositoryId!==result.repository_id)await window.uiWorkspace.refresh();
      else await business.refresh(catalogDomain);
      if(epoch===allfoldUI.repositoryEpoch && selectsWorkspace &&
        catalog?.workspaces.some(workspace=>workspace.id===result.workspace.id && !workspace.removed_at))
        select(result.workspace.id);
    }catch(error){
      if(epoch!==allfoldUI.repositoryEpoch || error.stale)return;
      if(dialog.open)$('research-workspace-error').textContent=error.message;
      else allfoldUI.notice(error.message);
    }finally{
      if(epoch===allfoldUI.repositoryEpoch){
        busy=false;
        submit.disabled=$('research-workspace-cancel').disabled=false;
        renderCatalog();
      }
    }
  }

  function selectedWorkspace() {return catalog?.workspaces.find(workspace=>workspace.id===selection);}
  picker.addEventListener('change',()=>select(picker.value));
  $('research-workspace-create').addEventListener('click',()=>open('create'));
  $('list-new-workspace').addEventListener('click',()=>open('create'));
  $('research-workspace-rename').addEventListener('click',()=>{const target=selectedWorkspace();if(target)open('rename',target);});
  $('research-workspace-remove').addEventListener('click',()=>{const target=selectedWorkspace();if(target)open('remove',target);});
  $('research-workspace-cancel').addEventListener('click',()=>{if(!busy)dialog.close();});
  dialog.addEventListener('cancel',event=>{if(busy)event.preventDefault();});
  form.addEventListener('submit',event=>{
    event.preventDefault();
    if(action)void mutate(action.kind,action.workspace,name.disabled?undefined:name.value);
  });
  window.addEventListener('business-workspace-context',()=>{
    busy=false;
    if(dialog.open)dialog.close();
    submit.disabled=$('research-workspace-cancel').disabled=false;
    observeRepository(undefined);
  });
  business.watch(catalogDomain,acceptCatalog);
  window.researchWorkspaces={observeRepository, membership:()=>projection?.members || empty,
    selectedId:()=>selection,
    async refresh(){
      if(!repositoryId)return;
      await business.refresh(catalogDomain);
      await projectedRead;
    },
  };
})();
