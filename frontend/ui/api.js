'use strict';
const repositoryEnvelopes = new WeakMap();
function unreadableRepository() {
  const error=new Error('Repository 状态响应异常，请重试。');
  error.retryable=true;
  return error;
}
function validRepositoryStamp(value) {
  return Number.isSafeInteger(value?.revision) && value.revision>=0 &&
    Number.isSafeInteger(value.observation) && value.observation>=0;
}
function validateRepository(data) {
  if(!validRepositoryStamp(data) || (data.repository_id!==null && typeof data.repository_id!=='string') ||
      !Array.isArray(data.sources) || !Array.isArray(data.papers) || (data.repository_id===null && data.papers.length))
    throw unreadableRepository();
  const sourceKeys=new Set(['','unassigned']);
  for(const source of data.sources){
    if(typeof source?.key!=='string' || typeof source.name!=='string' || sourceKeys.has(source.key))throw unreadableRepository();
    sourceKeys.add(source.key);
  }
  const ids=new Set();
  for(const paper of data.papers){
    if(!validRepositoryStamp(paper) || paper.repository_id!==data.repository_id || typeof paper.id!=='string' || ids.has(paper.id))
      throw unreadableRepository();
    ids.add(paper.id);
  }
}
function validatePaperBatch(path,data) {
  if(!Array.isArray(data?.papers) || !Array.isArray(data?.missing) || !validRepositoryStamp(data))throw unreadableRepository();
  const params=new URLSearchParams(path.slice(path.indexOf('?')+1));
  const expected=new Set(params.getAll('paper_id'));
  if(data.repository_id!==params.get('repository_id'))throw unreadableRepository();
  for(const paper of data.papers){
    if(paper?.repository_id!==data.repository_id || !validRepositoryStamp(paper) || !expected.delete(paper.id))throw unreadableRepository();
  }
  for(const id of data.missing)if(!expected.delete(id))throw unreadableRepository();
  if(expected.size)throw unreadableRepository();
}
window.allfoldUI={
  csrf_token:null,
  repositoryEpoch:0,
  repositoryId:undefined,
  staleResponse(domain='Repository') {const error=new Error(`${domain} 响应已过期`);error.stale=true;return error;},
  resetRepository() {
    this.repositoryEpoch++;this.repositoryId=undefined;
  },
  isCurrentEnvelope(value) {
    const capture=repositoryEnvelopes.get(value);
    return value?.repository_id===this.repositoryId && (!capture ||
      (capture.epoch===this.repositoryEpoch && capture.generation===window.businessState?.currentGeneration?.()));
  },
  async request(path,body,options={}) {
    const epoch=this.repositoryEpoch,business=window.businessState;
    const generation=business?.currentGeneration?.();
    const {businessSnapshot=false,...fetchOptions}=options;
    const paperRequest=/^\/api\/papers(?:[/?]|$)/.test(path);
    const researchRequest=/^\/api\/research\/workspaces(?:[/?]|$)/.test(path);
    const repositoryRequest=path==='/api/ui/workspace' || paperRequest || researchRequest;
    const libraryRequest=/^\/api\/ui\/library(?:[/?]|$)/.test(path);
    const context=business?.currentContext?.();
    const paperCommand=paperRequest && body!==undefined;
    const repositoryCommand=paperCommand || researchRequest && body!==undefined;
    if(paperCommand)body={repository_id:this.repositoryId,...body};
    const headers={...fetchOptions.headers};
    if((repositoryRequest || libraryRequest) && context)headers['X-Allfold-State-Context']=context;
    if(body!==undefined)headers['Content-Type']='application/json';
    let response;
    try {
      response=await fetch(path,{cache:'no-store',...fetchOptions,headers,
        ...(body!==undefined?{method:'POST',body:JSON.stringify({csrf_token:this.csrf_token,...body})}:{}),
      });
    } catch {
      const error=new Error('无法连接 Allfold 服务，请确认应用仍在运行，然后刷新页面重试。');
      error.retryable=true;throw error;
    }
    let data;
    try{data=await response.json();}catch{
      const error=new Error(`服务响应异常 (${response.status})，请确认 Web 服务仍在运行。`);
      error.retryable=response.ok || response.status>=500;throw error;
    }
    try{
      const stamp=(repositoryRequest || libraryRequest || businessSnapshot) && response.headers?.get('X-Allfold-State-Context');
      if(repositoryRequest && (epoch!==this.repositoryEpoch || generation!==business?.currentGeneration?.() || options.signal?.aborted))
        throw this.staleResponse();
      if(libraryRequest && (generation!==business?.currentGeneration?.() || options.signal?.aborted))throw this.staleResponse('Library');
      if(stamp && !business?.observeContext(stamp))throw this.staleResponse(libraryRequest?'Library':'Repository');
      if(repositoryRequest && epoch!==this.repositoryEpoch)throw this.staleResponse();
      if(libraryRequest && context!==business?.currentContext?.())throw this.staleResponse('Library');
      if(!response.ok){
        if(repositoryRequest && this.repositoryId != null && data.repository_invalidated)
          business?.invalidateRepository();
        const error=new Error(data.message || data.error || `请求失败 (${response.status})`);
        error.state=data;error.retryable=response.status>=500;throw error;
      }
      if(path.startsWith('/api/papers?'))validatePaperBatch(path,data);
      if(repositoryRequest && Object.hasOwn(data || {},'repository_id')){
        if(this.repositoryId!=null && data.repository_id!==this.repositoryId)throw this.staleResponse();
        repositoryEnvelopes.set(data,{epoch,generation});
      }
    }
    catch(error){
      if(error.stale && repositoryCommand && response.ok){
        // A context switch invalidates the projection, never the command receipt.
        const {paper,papers,missing,revision,observation,association_revision,...receipt}=data;
        return receipt;
      }
      error.state=data;error.repositoryEpoch=epoch;throw error;
    }
    return data;
  },
  async repository(options){
    const epoch=this.repositoryEpoch,business=window.businessState,generation=business?.currentGeneration?.();
    const data=await this.request('/api/ui/workspace',undefined,options);
    if(epoch!==this.repositoryEpoch || generation!==business?.currentGeneration?.() || options?.signal?.aborted)throw this.staleResponse();
    validateRepository(data);
    if(this.repositoryId!=null && data.repository_id!==this.repositoryId)throw this.staleResponse();
    this.repositoryId=data.repository_id;
    if(data.csrf_token)this.csrf_token=data.csrf_token;
    return data;
  },
  notice(message,details=[]) {
    document.getElementById('app-notice-popover').hidePopover();
    document.getElementById('app-notice').hidden=!message;
    document.getElementById('app-notice-summary').textContent=message;
    const disclosure=document.getElementById('app-notice-details');
    disclosure.hidden=!details.length;disclosure.open=false;
    document.getElementById('app-notice-messages').replaceChildren(...details.map(text=>{
      const line=document.createElement('p');line.textContent=text;return line;
    }));
  },
};
document.getElementById('message-close').addEventListener('click',()=>allfoldUI.notice(''));
document.getElementById('app-notice-popover').addEventListener('beforetoggle',event=>{
  if(event.newState!=='open')return;
  document.getElementById('app-notice-popover-summary').textContent=document.getElementById('app-notice-summary').textContent;
  document.getElementById('app-notice-popover-messages').replaceChildren(
    ...[...document.getElementById('app-notice-messages').children].map(line=>line.cloneNode(true)));
});
