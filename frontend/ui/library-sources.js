const endpoint='/api/ui/library/sources';
const researchRead='/api/research/workspaces/views/read';
const $=id=>document.getElementById(id);

function button(label,action,className='s-button'){
  const node=document.createElement('button');
  node.type='button';node.className=className;node.textContent=label;
  node.addEventListener('click',action);
  return node;
}

export function createLibrarySources({visible,showFile,showJournal,saveSource}){
  const business=window.businessState;
  const directory=$('s-source-directory'),results=$('s-source-rows'),file=$('s-source-file');
  const status=$('s-source-status'),fileStatus=$('s-source-file-status');
  const search=$('s-source-search'),input=search.elements.q,scope=$('s-source-scope');
  const categories=$('s-source-categories'),categoryInput=categories.elements.categories;
  const paperRows=$('s-source-paper-rows'),paperToggle=$('s-source-papers-toggle'),more=$('s-source-papers-more');
  const draftCategories=new Map();
  let snapshot,selectedKey=null,selectedRow=null,lookup=null,followedOnly=false,searchController;
  let paperView=false,paperController,nextOffset=null,pending=false;

  function selected(){
    const local=snapshot?.items.find(row=>row.key===selectedKey);
    const match=lookup?.find(row=>row.key===selectedKey);
    return local?{...match,...local}:match || selectedRow;
  }
  function resetPapers(){
    paperController?.abort();paperController=null;paperView=false;nextOffset=null;
    paperRows.replaceChildren();paperRows.hidden=more.hidden=true;
    paperToggle.setAttribute('aria-expanded','false');
  }
  function clearLookup(){
    searchController?.abort();searchController=null;lookup=null;input.value='';
  }
  function showScope(mode){
    const wasSearching=lookup!==null || Boolean(searchController);
    clearLookup();followedOnly=mode;
    if(wasSearching && !snapshot?.items.some(row=>row.key===selectedKey))choose(null);
    status.textContent=snapshot?.repository_issue || (snapshot?.items.length?'':'没有来源。');
    render();
  }
  function choose(row){
    if(row?.key!==selectedKey){
      resetPapers();fileStatus.textContent='';
    }
    selectedKey=row?.key || null;selectedRow=row;
    if(row)showFile();
    render();
  }
  function render(){
    if(!visible()){
      file.hidden=true;return;
    }
    const source=selected();
    const selectedJournal=showJournal(source?.followed?source?.journal_key:null,Boolean(source));
    for(const control of scope.querySelectorAll('[data-followed]'))
      control.setAttribute('aria-pressed',String(lookup===null && (control.dataset.followed==='true')===followedOnly));
    const rows=lookup || (snapshot?.items || []).filter(row=>!followedOnly || row.followed);
    const activeKey=document.activeElement?.dataset.sourceKey;
    results.replaceChildren(...rows.map(row=>{
      const item=button('',()=>choose(row),'s-source-row');
      item.dataset.sourceKey=row.key;item.setAttribute('aria-current',String(row.key===selectedKey));
      const name=document.createElement('span'),detail=document.createElement('small');
      name.textContent=row.name;
      detail.textContent=[row.identifiers?.join(' · '),row.identity?row.registry_type || row.source_type:'Unverified']
        .filter(Boolean).join(' · ');
      item.append(name,detail);
      return item;
    }));
    if(activeKey)results.querySelector(`[data-source-key="${CSS.escape(activeKey)}"]`)?.focus({preventScroll:true});
    file.hidden=!source;
    if(!source)return;
    $('s-source-summary').hidden=selectedJournal;
    $('s-source-name').textContent=source.name;
    $('s-source-identifiers').textContent=[
      source.identity?source.registry_type || source.source_type:'Unverified',
      source.source_id || source.identity?.source_id || source.identity?.openalex_source_id,
      ...(source.identifiers || []),source.publisher,
    ].filter(Boolean).join(' · ');
    const sourceIsJournal=source.identity?.kind==='serial' ||
      (source.registry_type==='journal' && source.identifiers?.length);
    const choices=source.follow_options?.length?source.follow_options:
      source.identity?.kind==='serial'?(source.identifiers || []).map(identifier=>({name:source.name,identifier})):[];
    const select=$('s-source-issn'),selection=select.value;
    select.replaceChildren(...choices.map(choice=>new Option(choice.identifier,choice.identifier)));
    if(choices.some(choice=>choice.identifier===selection))select.value=selection;
    select.parentElement.hidden=source.followed || !choices.length || Boolean(source.journal_key);
    const change=$('s-source-follow');
    change.textContent=source.followed?'Unfollow':'Follow';
    change.hidden=!source.followed && (sourceIsJournal?!choices.length:!source.identity);
    change.disabled=pending || !snapshot;
    change.onclick=()=>{
      const choice=choices.find(entry=>entry.identifier===select.value);
      const payload={followed:!source.followed};
      if(!source.followed && choice)Object.assign(payload,{
        journal_name:choice.name,journal_issn:choice.identifier,
      });
      void save(source,payload);
    };

    categories.hidden=source.identity?.kind!=='platform';
    if(!categories.hidden){
      const value=draftCategories.get(source.key) ?? (source.categories || []).join('\n');
      if(categoryInput.value!==value)categoryInput.value=value;
      categoryInput.disabled=pending;
      categories.querySelector('button').disabled=pending || !snapshot || !draftCategories.has(source.key);
    }
    paperToggle.disabled=!source.paper_count || !snapshot?.repository_id;
    paperToggle.textContent=source.paper_count?'Papers ('+source.paper_count+')':'Papers';
  }

  async function save(source,change){
    if(!snapshot || pending)return;
    fileStatus.textContent='';pending=true;render();
    try {
      const sourceKey=source.journal_key?'issn:'+source.journal_key:source.key;
      const saved=await saveSource({...change,base_revision:snapshot.revision,source_key:sourceKey});
      if(!saved)return;
      if(change.categories)draftCategories.delete(source.key);
      if(lookup)lookup=lookup.map(row=>row.key===source.key?{
        ...row,followed:change.followed ?? row.followed,categories:change.categories ?? row.categories,
      }:row);
      if(selectedKey===source.key){
        const updated=snapshot?.items.find(row=>row.key===source.key) ||
          snapshot?.items.find(row=>row.journal_key && row.journal_key===(source.journal_key || change.journal_issn));
        selectedKey=updated?.key || selectedKey;
        selectedRow=updated || {...source,followed:change.followed ?? source.followed,
          categories:change.categories ?? source.categories};
      }
    } catch(error){
      if(!error.stale)fileStatus.textContent=error.message;
      business.invalidate('library-sources');
    } finally{
      pending=false;render();
    }
  }

  async function readPapers(offset){
    const source=selected(),repository=snapshot?.repository_id;
    if(!source || !repository || paperController)return;
    const controller=new AbortController();paperController=controller;
    const query=new URLSearchParams({scope:'library_papers',repository_id:repository,
      source_key:source.key,limit:'20',offset:String(offset)});
    more.disabled=true;fileStatus.textContent='';
    try{
      const data=await allfoldUI.request(researchRead+'?'+query,undefined,{signal:controller.signal});
      if(controller.signal.aborted || selectedKey!==source.key || !paperView)return;
      const rows=data.items.map(paper=>button(paper.title || paper.primary_identity?.value || 'Paper',()=>{
        if(!window.workspaceList.openPaper(paper.paper_id))fileStatus.textContent='请等待 Workspace 就绪后重试。';
      },'s-source-paper-row'));
      if(offset===0)paperRows.replaceChildren(...rows);else paperRows.append(...rows);
      paperRows.hidden=false;nextOffset=data.next_offset;more.hidden=nextOffset===null;
    } catch(error){
      if(!controller.signal.aborted && !error.stale)fileStatus.textContent=error.message;
    } finally{
      if(paperController===controller)paperController=null;
      more.disabled=false;
    }
  }
  paperToggle.onclick=()=>{
    if(paperView){resetPapers();return;}
    paperView=true;paperToggle.setAttribute('aria-expanded','true');void readPapers(0);
  };
  more.onclick=()=>{if(nextOffset!==null)void readPapers(nextOffset);};
  for(const control of scope.querySelectorAll('[data-followed]'))
    control.onclick=()=>showScope(control.dataset.followed==='true');
  categories.addEventListener('input',()=>{
    if(selectedKey)draftCategories.set(selectedKey,categoryInput.value);
    categories.querySelector('button').disabled=pending || !snapshot;
  });
  categories.addEventListener('submit',event=>{
    event.preventDefault();
    const source=selected();
    if(source)void save(source,{categories:categoryInput.value.split('\n').map(line=>line.trim()).filter(Boolean)});
  });
  search.addEventListener('submit',async event=>{
    event.preventDefault();
    const q=input.value.trim();
    if(!q){showScope(followedOnly);return;}
    searchController?.abort();
    const controller=new AbortController();searchController=controller;
    status.textContent='Searching…';
    try{
      const data=await allfoldUI.request(endpoint+'/search?'+new URLSearchParams({q}),undefined,{signal:controller.signal});
      if(controller.signal.aborted)return;
      lookup=data.candidates;
      status.textContent=data.registry_issue || (lookup.length?'':'未找到匹配来源。');
      render();
    } catch(error){
      if(!controller.signal.aborted && !error.stale)status.textContent=error.message;
    } finally{
      if(searchController===controller)searchController=null;
    }
  });

  const refresh=()=>business.invalidate('library-sources');
  for(const domain of ['library','paper','workspace-structure'])business.onChange(domain,refresh);
  business.watch('library-sources',(data,{error}={})=>{
    if(error){status.textContent=error.message;return;}
    const previous=selected();
    snapshot=data;
    if(!snapshot){
      clearLookup();resetPapers();selectedKey=selectedRow=null;draftCategories.clear();
    } else if(paperView && previous?.paper_count!==selected()?.paper_count)resetPapers();
    if(lookup===null)status.textContent=snapshot?.repository_issue || (snapshot?.items.length?'':'没有来源。');
    render();
  },{active:visible});

  return {render,activate(){
    directory.hidden=!visible();
    if(visible()) {
      business.activate('library-sources');
      if(!snapshot && !status.textContent)status.textContent='Loading…';
    } else {
      searchController?.abort();resetPapers();
    }
    render();
  }};
}
