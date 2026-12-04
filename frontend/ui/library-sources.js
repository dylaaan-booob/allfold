import {mountLibraryView} from './library-view.js';

const endpoint='/api/ui/library/sources';
const libraryPath='/api/ui/library';
const $=id=>document.getElementById(id);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cancel={label:'Cancel'};

const markup=`<section id="s-library-page" class="s-panel workbench-layout" data-layout="array" aria-labelledby="library-open" hidden>
<nav class="navigation-rail" aria-label="Library navigation">
<div id="s-journal-scope" class="rail-group">
<button class="rail-button" data-sidebar-trigger="access" aria-label="Service Directory" title="Service Directory"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 10h16v11H4zM8 10V7a4 4 0 0 1 8 0v3M12 14v3"/></svg></button>
</div>
<div id="s-journal-layout" class="rail-group" role="group" aria-label="Source layout">
<button class="rail-button" data-layout="array" title="ARRAY" aria-label="ARRAY"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 15l6-9h10l-6 9zM4 15v3h10l6-9V6M14 15v3"/></svg></button>
<button class="rail-button" data-layout="grid" title="GRID" aria-label="GRID"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"/></svg></button>
</div></nav>
<aside id="journal-directory-sidebar" class="workspace-sidebar" data-sidebar="left" aria-label="Service Directory" tabindex="-1" hidden>
<div class="sidebar-resize" role="separator" tabindex="0" aria-label="Resize Directory" aria-orientation="vertical"></div>
<div class="sidebar-heading"><span>SERVICE DIRECTORY</span><button data-sidebar-close aria-label="Close Directory">×</button></div>
<div id="s-entities" class="s-directory-list" data-sidebar-list></div>
<div class="s-directory-order"><button id="s-new-entity" class="s-button" type="button">New Service</button>
<button id="s-edit-entity" class="s-button" type="button" disabled>Edit</button><button id="s-delete-entity" class="s-button" type="button" disabled>Remove</button></div></aside>
<div class="s-browser workspace-content" tabindex="-1">
<div class="s-browser-head s-journals-head"><h2 id="s-journals-title">All Sources</h2><div class="s-journal-add">
<button id="s-source-convert" class="s-button" type="button" hidden>Review Library conversion</button><button id="s-add-journal" class="s-button" type="button">Add Source</button></div></div>
<p id="s-library-feedback" class="s-help" role="status" hidden></p>
<div id="library-center" tabindex="-1"><div id="s-journals" class="s-journal-grid" hidden></div></div></div>
<aside id="journal-sidebar" class="workspace-sidebar" data-sidebar="right" aria-label="Source File" hidden>
<div class="sidebar-resize" role="separator" tabindex="0" aria-label="Resize Source File" aria-orientation="vertical"></div>
<div class="sidebar-heading"><span>SOURCE FILE</span><button data-sidebar-close aria-label="Close Source File">×</button></div>
<div class="sidebar-scroll">
<p id="s-journal-file-empty" class="s-help">Select a Source.</p>
<article id="s-source-file" hidden>
<header><h2 id="s-source-name"></h2><p id="s-source-identifiers"></p></header>
<section id="s-source-profile" hidden><h3>Profile</h3><dl id="s-journal-publication"></dl></section>
<div class="s-source-file-actions">
<label hidden>ISSN<select id="s-source-issn"></select></label>
<button id="s-source-configure" type="button" class="s-button">Add Source</button>
<button id="s-source-papers-toggle" type="button" class="s-button">View Papers</button>
</div>
<section id="s-source-service" hidden><h3>Service</h3>
<label>Saved Service<select id="s-journal-service"></select></label>
<button id="s-journal-service-choice" type="button" class="s-button">Discover / choose Service</button>
</section>
<form id="s-source-categories" hidden><label>Category<textarea name="categories" rows="3" placeholder="One native category per line"></textarea></label>
<button type="submit" class="s-button">Save Category</button></form>
<section aria-labelledby="s-file-cover-heading"><h3 id="s-file-cover-heading">Cover</h3>
<div id="s-file-cover" class="s-card-art" hidden></div><p id="s-file-cover-status" class="s-cover-status" role="status"></p>
<div class="s-cover-controls"><button data-cover="search" class="s-button" type="button">Search</button>
<button data-cover="upload" class="s-button" type="button">Upload</button><button data-cover="crop" class="s-button" type="button">Crop</button></div>
</section>
<p id="s-source-file-status" class="s-help" role="status"></p>
</article></div></aside>
<nav class="tool-rail" aria-label="Library tools"><button class="rail-button" data-sidebar-trigger="file" aria-controls="journal-sidebar" title="Source File" aria-label="Source File"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 3h16v18H4zM8 7h8M8 12h8M8 17h4"/></svg></button></nav>
</section>`;

export function mountLibrarySources({editor,visible}) {
  const host=$('library-sources-view') || $('library-view');
  host.insertAdjacentHTML('beforeend',markup);
  const root=$('s-library-page'), business=window.businessState;
  const layout=window.allfoldLayout.create({root});
  const file=$('s-source-file'), directory=$('s-entities'), status=$('s-library-feedback'), fileStatus=$('s-source-file-status');
  const candidates=$('s-source-issn'), configure=$('s-source-configure'), viewPapers=$('s-source-papers-toggle');
  const category=$('s-source-categories'), categoryInput=category.elements.categories;
  const dialog=$('s-dialog');
  const {showDialog,formRequest,acceptOperation,message}=editor;
  let snapshot=null, libraryState=null, selectedKey=null, candidate=null, filter='all', pending=false;
  let categoryDraft=null, lookup=null, profileIssue='', directoryIssue='';
  const selected=()=>candidate || snapshot?.items.find(row=>row.key===selectedKey);
  const savedServices=()=>editor.library?.services || [];
  const coverView=mountLibraryView({select,visible,editor,source:selected});
  const journal=id=>editor.library?.journals.find(row=>row.id===id);
  const matches=(row,value)=>value==='all' || (row.service_id || 'none')===value;
  function selection(row,{open=false}={}) {
    if(row?.key!==selectedKey){fileStatus.textContent='';categoryDraft=null;}
    selectedKey=row?.key || null;
    if(open)layout.open('right','file');
    render();
  }
  function select(key) {
    candidate=null;
    selection(snapshot?.items.find(row=>row.key===key));
  }
  function render() {
    const items=snapshot?.items || [], services=savedServices();
    if(filter!=='all' && filter!=='none' && !services.some(row=>row.id===filter))filter='all';
    const filters=[{id:'all',name:'All Sources'},{id:'none',name:'No Service'},...services];
    const title=filters.find(row=>row.id===filter).name;
    $('s-journals-title').textContent=title;
    const rows=new Map([...directory.children].map(button=>[button.dataset.entity,button]));
    const buttons=filters.map(({id,name})=>{
      const button=rows.get(id) || document.createElement('button');
      button.type='button';button.className='list-manager-row s-directory-row';
      button.dataset.entity=id;button.setAttribute('aria-current',String(filter===id));button.title=name;
      const count=items.filter(row=>matches(row,id)).length;
      if(button.dataset.label!==name || button.dataset.count!==String(count)){
        button.innerHTML=`<span class="rhine-index-name">${esc(name)}</span><span class="rhine-index-count">${count}</span>`;
        button.dataset.label=name;button.dataset.count=count;
      }
      return button;
    });
    const keep=new Set(buttons);
    for(const child of [...directory.children])if(!keep.has(child))child.remove();
    buttons.forEach((button,index)=>{if(directory.children[index]!==button)directory.insertBefore(button,directory.children[index] || null);});
    const canEdit=Boolean(editor.library && !snapshot?.retired_access?.length && !pending);
    $('s-new-entity').disabled=!canEdit;
    $('s-edit-entity').disabled=$('s-delete-entity').disabled=!canEdit || !services.some(row=>row.id===filter);
    $('s-source-convert').hidden=!snapshot?.retired_access?.length;
    $('s-source-convert').disabled=pending;
    status.textContent=[directoryIssue,snapshot?.repository_issue,profileIssue].filter(Boolean).join(' ');
    status.hidden=!status.textContent;
    const filtered=items.filter(row=>matches(row,filter));
    if(snapshot && !candidate && selectedKey && !filtered.some(row=>row.key===selectedKey)){
      categoryDraft=null;fileStatus.textContent='';selectedKey=null;
    }
    coverView.update({items:filtered,services,selected:selectedKey});
    renderFile();
  }

  function renderFile() {
    const row=selected();
    $('s-journal-file-empty').hidden=Boolean(row);
    file.hidden=!row;
    if(!row){delete file.dataset.sourceKey;return;}
    if(file.dataset.sourceKey!==row.key){
      file.dataset.sourceKey=row.key;file.parentElement.scrollTop=0;
    }
    $('s-source-name').textContent=row.name;
    const numbers=[...new Set([...(row.identifiers || []),...(row.actual_identifiers || [])])];
    const sourceId=row.source_id || row.identity?.openalex_source_id || row.identity?.source_id;
    $('s-source-identifiers').textContent=[row.source_type,...numbers,sourceId].filter(Boolean).join(' · ');
    const profile=libraryState?.journal_metadata?.[row.journal_key] || row;
    const identity=profile.identity_source;
    const evidence=identity && [identity.provider,identity.source_id,identity.snapshot].filter(Boolean).join(' · ');
    $('s-source-profile').hidden=!profile.publisher && !evidence;
    $('s-journal-publication').innerHTML=(profile.publisher?`<div><dt>Publisher</dt><dd>${esc(profile.publisher)}</dd></div>`:'')+
      (evidence?`<div><dt>Identity source</dt><dd>${esc(evidence)}</dd></div>`:'');
    const options=row.add_options || [];
    const requiresIssn=row.source_type==='journal' && numbers.length>0 && row.key.startsWith('openalex:');
    const editable=Boolean(snapshot && !pending && !snapshot.retired_access?.length);
    const optionKey=JSON.stringify(options);
    if(candidates.dataset.options!==optionKey){
      candidates.dataset.options=optionKey;
      candidates.replaceChildren(...options.map((option,i)=>new Option(`${option.identifier} · ${option.name}`,String(i))));
    }
    candidates.parentElement.hidden=row.configured || options.length<=1;
    configure.hidden=!row.configured && (!row.identity || row.identity.kind==='platform' || row.key.startsWith('serial:'));
    configure.disabled=!editable || (!row.configured && requiresIssn && !options.length);
    configure.textContent=row.configured?'Remove Source':'Add Source';
    if(!row.configured && requiresIssn && !options.length && !fileStatus.textContent)
      fileStatus.textContent='Look up this Journal in the Registry and choose a verified ISSN.';
    viewPapers.disabled=!row.paper_count;
    const draftJournal=row.journal_key && journal(row.journal_key);
    $('s-source-service').hidden=!draftJournal;
    if(draftJournal){
      const select=$('s-journal-service'), serviceOptions=savedServices().map(({id,name})=>[id,name]);
      const stamp=JSON.stringify(serviceOptions);
      if(select.dataset.options!==stamp){
        select.dataset.options=stamp;
        select.replaceChildren(new Option('No Service',''),...serviceOptions.map(([id,name])=>new Option(name,id)));
      }
      select.value=draftJournal.serviceId || '';select.disabled=!editable;
      $('s-journal-service-choice').disabled=!editable;
    }
    category.hidden=row.identity?.kind!=='platform';
    if(!category.hidden){
      const baseline=(row.categories || []).join('\n');
      const value=categoryDraft ?? baseline;
      if(categoryInput.value!==value)categoryInput.value=value;
      categoryInput.readOnly=!editable;
      category.querySelector('button').disabled=!editable || categoryInput.value===baseline;
    }
    coverView.renderCoverControls();
  }

  directory.addEventListener('click',event=>{
    const button=event.target.closest('[data-entity]');
    if(!button)return;
    filter=button.dataset.entity;candidate=null;render();
  });
  directory.addEventListener('keydown',event=>{
    if(!['ArrowUp','ArrowDown'].includes(event.key))return;
    const rows=[...directory.children], index=rows.indexOf(event.target), offset=event.key==='ArrowUp'?-1:1;
    if(index<0 || !rows.length)return;
    const target=rows[(index+offset+rows.length)%rows.length];
    event.preventDefault();target.click();target.focus();
  });

  async function write(path,body) {
    if(!snapshot || pending)return false;
    const revision=snapshot.revision;
    pending=true;fileStatus.textContent='';renderFile();
    try {
      const receipt=await editor.writeSource(path,{...body,base_revision:revision});
      if(receipt.source_key)selectedKey=receipt.source_key;
      candidate=null;categoryDraft=null;
      await business.refresh('library-sources').catch(error=>{directoryIssue=error.message;});
      return true;
    }catch(error){fileStatus.textContent=error.message;return false;}
    finally{pending=false;render();}
  }

  configure.addEventListener('click',()=>{
    const row=selected();
    if(!row)return;
    if(row.configured){
      showDialog('Remove Source',`<p>${esc(row.name)}</p><p>Remove its configuration and Service assignment from Library.</p>`,
        [cancel,{label:'Remove Source',primary:true,run:()=>write(endpoint+'/configuration',{source_key:row.key,action:'remove'})}]);
      return;
    }
    const choice=row.add_options?.[Number(candidates.value || '0')];
    void write(endpoint+'/configuration',{source_key:row.key,action:'add',
      journal_name:choice?.name || (row.key.startsWith('issn:')?row.name:undefined),journal_issn:choice?.identifier});
  });
  viewPapers.addEventListener('click',()=>{
    const row=selected();
    if(row?.paper_count)window.dispatchEvent(new CustomEvent('allfold:source-papers',{
      detail:{sourceKey:row.key,sourceName:row.name}}));
  });
  category.addEventListener('input',()=>{categoryDraft=categoryInput.value;renderFile();});
  category.addEventListener('submit',event=>{
    event.preventDefault();
    const row=selected();
    if(row)void write(endpoint+'/configuration',{source_key:row.key,action:'categories',
      categories:categoryInput.value.split('\n').map(value=>value.trim()).filter(Boolean)});
  });
  $('s-journal-service').addEventListener('change',event=>{
    const id=selected()?.journal_key, serviceId=event.target.value || null;
    if(id)editor.edit(state=>{
      const row=state.journals.find(item=>item.id===id);
      if(row)row.serviceId=serviceId;
    });
  });
  $('s-journal-service-choice').addEventListener('click',()=>{
    const row=selected(), j=row && journal(row.journal_key);
    if(j)void journalResources(j).catch(error=>message(error.message,'error'));
  });

  function openRegistry() {
    showDialog('Source Registry',`<form id="s-source-search" role="search"><input name="q" type="search" maxlength="300"
      required autocomplete="off" aria-label="Search Sources" placeholder="Name / ISSN / Source ID">
      <button type="submit" class="s-button">Search</button></form><p id="s-source-status" class="s-help" role="status"></p><div id="s-source-rows"></div>`,[cancel]);
    const form=$('s-source-search'), results=$('s-source-rows'), resultStatus=$('s-source-status');
    form.elements.q.focus();
    form.addEventListener('submit',async event=>{
      event.preventDefault();
      const q=form.elements.q.value.trim();
      if(!q)return;
      lookup?.abort();
      const controller=new AbortController();lookup=controller;
      resultStatus.textContent='Searching…';
      results.replaceChildren();
      try{
        const data=await allfoldUI.request(endpoint+'/search?'+new URLSearchParams({q}),undefined,{signal:controller.signal});
        if(!dialog.open || !form.isConnected || controller.signal.aborted)return;
        resultStatus.textContent=data.registry_issue || (data.candidates.length?'':'No matching sources.');
        for(const row of data.candidates){
          const button=document.createElement('button');
          button.type='button';button.className='s-source-row';button.dataset.key=row.key;
          button.innerHTML=`<span>${esc(row.name)}</span><small>${esc([row.source_type,(row.identifiers || []).join(' / ')].filter(Boolean).join(' · '))}</small>`;
          button.addEventListener('click',()=>{
            dialog.close();filter='all';candidate=row;selection(row,{open:true});configure.focus();
          });
          results.append(button);
        }
      }catch(error){if(!controller.signal.aborted && !error.stale)resultStatus.textContent=error.message;}
      finally{if(lookup===controller)lookup=null;}
    });
    dialog.addEventListener('close',()=>{if(!form.isConnected || !dialog.open)lookup?.abort();},{once:true});
  }
  $('s-add-journal').addEventListener('click',openRegistry);
  $('s-source-convert').addEventListener('click',()=>{
    const entries=snapshot?.retired_access || [];
    if(!entries.length)return;
    showDialog('Convert Library configuration',`<p>These old access mappings will be retired.</p><ul>${
      entries.map(([issn,service])=>`<li>${esc(issn)} · ${esc(service)}</li>`).join('')}</ul>`,
      [cancel,{label:'Convert Library',primary:true,run:()=>write(endpoint+'/convert',{})}]);
  });

  function currentDialogState(){
    const context=business.currentContext(), version=editor.dialogVersion;
    return ()=>context===business.currentContext() && version===editor.dialogVersion && visible();
  }
  async function editService(existing) {
    const stillCurrent=currentDialogState(), data=await formRequest(libraryPath+'/catalog',{}, {draft:false,readOnly:true});
    if(!stillCurrent())return;
    showDialog(existing?'Edit Service':'New Service',`<label>Access Method<select id="s-new-service-method"><option value="carsi">CARSI</option><option value="manual">Manual Login</option></select></label>
      <label id="s-new-service-picker">CARSI Resource<select id="s-new-service-catalog">${carsiOptions(data.resources)}</select></label>
      <label id="s-new-service-name-label">Service name<input id="s-new-entity-name" autocomplete="off"></label>
      <label id="s-new-service-url-label">Public HTTP(S) URL<input id="s-new-service-url" type="url"></label><p id="s-entity-error" role="alert"></p>`,
      [cancel,{label:'Save Service',primary:true,run:()=>{
        const method=$('s-new-service-method').value, name=(method==='carsi'?$('s-new-service-catalog').value:$('s-new-entity-name').value).trim();
        const url=$('s-new-service-url').value.trim(), error=$('s-entity-error');
        if(!name || /[|\p{C}\u2028\u2029]/u.test(name)){error.textContent='Enter a valid Service name.';return false;}
        if(method==='manual' && !/^https?:\/\//i.test(url)){error.textContent='Enter a public HTTP(S) URL.';return false;}
        if(savedServices().some(row=>row.id!==existing?.id && row.name.toLowerCase()===name.toLowerCase())){
          error.textContent='A Service with this name already exists.';return false;
        }
        const id=existing?.id || 'svc_'+crypto.randomUUID().replaceAll('-','');
        editor.edit(state=>{
          const row=state.services.find(service=>service.id===id);
          const values={id,name,method,url:method==='manual'?url:row?.url || ''};
          if(row)Object.assign(row,values);else state.services.push(values);
        });
        filter=id;candidate=null;render();
      }}]);
    const method=$('s-new-service-method'), catalog=$('s-new-service-catalog');
    if(existing){
      method.value=existing.method;
      if(existing.method==='carsi' && !Array.from(catalog.options).some(option=>option.value===existing.name))
        catalog.append(new Option(existing.name,existing.name));
      catalog.value=existing.name;
      $('s-new-entity-name').value=existing.name;$('s-new-service-url').value=existing.url;
    }
    const sync=()=>{
      const manual=method.value==='manual';
      $('s-new-service-picker').hidden=manual;$('s-new-service-name-label').hidden=!manual;$('s-new-service-url-label').hidden=!manual;
    };
    method.onchange=sync;sync();
  }
  $('s-new-entity').addEventListener('click',()=>void editService().catch(error=>message(error.message,'error')));
  $('s-edit-entity').addEventListener('click',()=>{
    const service=savedServices().find(row=>row.id===filter);
    if(service)void editService(service).catch(error=>message(error.message,'error'));
  });
  $('s-delete-entity').addEventListener('click',()=>{
    const service=savedServices().find(row=>row.id===filter);
    if(service)void editor.removeService(service.id).catch(error=>message(error.message,'error'));
  });

  function carsiOptions(resources) {
    return '<option value="">Choose a resource</option>'+resources.map(r=>
      `<option value="${esc(r.production)}">${esc(r.production)}${r.unavailable_reason?' (Unavailable)':''}</option>`).join('');
  }
  async function journalResources(j) {
    const context=window.businessState.currentContext(),version=editor.dialogVersion;
    const stillSelected=()=>visible() && selected()?.journal_key===j.id && !$('journal-sidebar').hidden &&
      journal(j.id) && context===window.businessState.currentContext() && version===editor.dialogVersion;
    if(!await window.allfoldAutosave?.flush()){message('配置尚未保存，草稿保留；请重试或处理冲突。','error');return;}
    if(!stillSelected())return;
    const base=libraryPath+'/journals/'+encodeURIComponent(j.id);
    const catalog=await formRequest(libraryPath+'/catalog',{}, {draft:false,readOnly:true});
    if(!stillSelected())return;
    const {resources}=catalog,current=savedServices().find(s=>s.id===journal(j.id).serviceId);
    const choice=async(method)=>{
      if(context!==window.businessState.currentContext() || !journal(j.id)){message('期刊状态已更新，请重新打开 Service。','error');return false;}
      const extra={selection_method:method};
      if(method==='carsi'){
        extra.selection_name=$('s-resource-catalog').value;
        if(!extra.selection_name){$('s-resource-status').textContent='请先选择 CARSI 资源。';return false;}
      }else if(method==='manual'){
        extra.selection_name=$('s-resource-name').value;
        extra.selection_url=$('s-resource-url').value;
      }
      return await acceptOperation(await formRequest(base+'/service',extra));
    };
    showDialog('Journal Service · '+j.name,`<p>当前默认：${esc(current?.name || 'Unresolved')}</p><label>CARSI Resource<select id="s-resource-catalog">${carsiOptions(resources)}</select></label><label>Manual Service name<input id="s-resource-name"></label><label>Manual public HTTP(S) URL<input id="s-resource-url" type="url"></label><p id="s-resource-status" role="status"></p><details id="s-resource-evidence" hidden><summary>GOKB evidence</summary><pre></pre></details>`,[
      cancel,
      {label:'Discover GOKB',run:async()=>{
        const select=$('s-resource-catalog'),status=$('s-resource-status'),evidence=$('s-resource-evidence');
        const original=select.value;
        status.textContent='正在查询 GOKB…';evidence.hidden=true;
        try {
          const result=await formRequest(base+'/resolve',{}, {draft:false,readOnly:true});
          if(context!==window.businessState.currentContext() || !dialog.open || !select.isConnected)return false;
          const candidate=result.unique_candidate?.resource.production;
          const preselected=select.value===original && candidate && resources.some(r=>r.production===candidate);
          if(preselected)select.value=candidate;
          status.textContent={
            unique:preselected?'已选中 GOKB 匹配的 CARSI 资源，可保存或改选。':'GOKB 找到唯一匹配，已保留当前选择。',
            ambiguous:'GOKB 找到多个可能匹配，请选择 CARSI 资源。',
            no_results:'GOKB 未找到该 Journal，可直接选择 CARSI 资源。',
            unresolved:'GOKB 未找到可靠的单一匹配，可直接选择 CARSI 资源。',
            unavailable:result.error || 'GOKB 查询失败，可直接选择 CARSI 资源。',
          }[result.status];
          if(result.gokb){
            evidence.querySelector('pre').textContent=JSON.stringify({gokb:result.gokb,candidates:result.candidates},null,2);
            evidence.hidden=false;
          }
        }catch(error){if(dialog.open && status.isConnected)status.textContent=error.message;}
        return false;
      }},
      {label:'Save CARSI',primary:true,run:()=>choice('carsi')},
      {label:'Save Manual',run:()=>choice('manual')},
      {label:'Keep Unresolved',run:()=>choice('unresolved')},
    ]);
    if(current?.method==='carsi' && resources.some(r=>r.production===current.name))$('s-resource-catalog').value=current.name;
  }


  const sourceReadsActive=()=>visible() || $('workspace-search').open;
  function activateReads(){
    business.activate('library-sources');business.activate('library');
  }
  let sourcesVisible=visible();
  window.addEventListener('quick-open-shown',activateReads);
  window.addEventListener('workspace-navigation-state',()=>{
    const wasVisible=sourcesVisible;
    sourcesVisible=visible();
    if(sourcesVisible && !wasVisible)activateReads();
  });
  business.watch('library-sources',(data,{error}={})=>{
    if(error){directoryIssue=error.message;render();return;}
    const previous=snapshot?.association_revision;
    directoryIssue='';
    const contextChanged=snapshot && data?.repository_id!==snapshot.repository_id;
    snapshot=data;
    if(!data || contextChanged){candidate=null;categoryDraft=null;fileStatus.textContent='';}
    if(data && previous!==data.association_revision)window.dispatchEvent(new CustomEvent('allfold:source-projection',{
      detail:{associationRevision:data.association_revision}}));
    render();
    workspaceSearch.refresh();
  },{active:sourceReadsActive});
  business.watch('library',(data,{error}={})=>{
    profileIssue=error?.message || (data?.issues || []).map(issue=>issue.message).join(' ');
    libraryState=data;
    coverView.loadCovers(data);
    render();
    workspaceSearch.refresh();
  },{active:sourceReadsActive});
  const invalidate=()=>business.invalidate('library-sources');
  for(const domain of ['library','paper','workspace-structure'])business.onChange(domain,invalidate);

  workspaceSearch.register('library',{
    label:'Source',
    get:id=>snapshot?.items.find(row=>row.key===id),
    items:()=>snapshot?.items.map(row=>({id:row.key,name:row.name,
      detail:row.identifiers?.join(' / '),keywords:(libraryState?.journal_metadata?.[row.journal_key]?.aliases || [])
        .map(alias=>alias.name).join(' ')})) || [],
    select:row=>{
      if(!window.workspaceNavigation.go('library',{instant:true,section:'sources'}))return false;
      candidate=null;filter='all';selection(row,{open:true});coverView.focus(row.key);return true;
    },
  });
  function activate(){
    sourcesVisible=visible();
    if(sourcesVisible)activateReads();
    else lookup?.abort();
    coverView.show();
  }
  return {root,activate,render,focus:()=>coverView.focus(),focusAdd:()=>$('s-add-journal').focus(),invalidate};
}
