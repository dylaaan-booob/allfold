'use strict';
const workspaceEnvelopes = new WeakMap();
function unreadableWorkspace() {
  const error=new Error('Workspace 状态响应异常，请重试。');
  error.retryable=true;
  return error;
}
function validWorkspaceStamp(value) {
  return Number.isSafeInteger(value?.revision) && value.revision>=0 &&
    Number.isSafeInteger(value.observation) && value.observation>=0;
}
function validateWorkspace(data) {
  if(!validWorkspaceStamp(data) || (data.workspace_id!==null && typeof data.workspace_id!=='string') ||
      !Array.isArray(data.sources) || !Array.isArray(data.papers) || (data.workspace_id===null && data.papers.length))
    throw unreadableWorkspace();
  const sourceKeys=new Set(['','unassigned']);
  for(const source of data.sources){
    if(typeof source?.key!=='string' || typeof source.name!=='string' || sourceKeys.has(source.key))throw unreadableWorkspace();
    sourceKeys.add(source.key);
  }
  const ids=new Set();
  for(const paper of data.papers){
    if(!validWorkspaceStamp(paper) || paper.workspace_id!==data.workspace_id || typeof paper.id!=='string' || ids.has(paper.id))
      throw unreadableWorkspace();
    ids.add(paper.id);
  }
}
function validatePaperBatch(path,data) {
  if(!Array.isArray(data?.papers) || !Array.isArray(data?.missing) || !validWorkspaceStamp(data))throw unreadableWorkspace();
  const params=new URLSearchParams(path.slice(path.indexOf('?')+1));
  const expected=new Set(params.getAll('paper_id'));
  if(data.workspace_id!==params.get('workspace_id'))throw unreadableWorkspace();
  for(const paper of data.papers){
    if(paper?.workspace_id!==data.workspace_id || !validWorkspaceStamp(paper) || !expected.delete(paper.id))throw unreadableWorkspace();
  }
  for(const id of data.missing)if(!expected.delete(id))throw unreadableWorkspace();
  if(expected.size)throw unreadableWorkspace();
}
window.allfoldUI={
  csrf_token:null,
  workspaceEpoch:0,
  workspaceId:undefined,
  staleResponse(domain='Workspace') {const error=new Error(`${domain} 响应已过期`);error.stale=true;return error;},
  resetWorkspace() {
    this.workspaceEpoch++;this.workspaceId=undefined;
  },
  isCurrentEnvelope(value) {
    const capture=workspaceEnvelopes.get(value);
    return value?.workspace_id===this.workspaceId && (!capture ||
      (capture.epoch===this.workspaceEpoch && capture.generation===window.businessState?.currentGeneration?.()));
  },
  async request(path,body,options={}) {
    const epoch=this.workspaceEpoch,business=window.businessState;
    const generation=business?.currentGeneration?.();
    const {businessSnapshot=false,...fetchOptions}=options;
    const paperRequest=/^\/api\/(?:ui\/)?papers(?:[/?]|$)/.test(path);
    const workspaceRequest=path==='/api/ui/workspace' || paperRequest;
    const libraryRequest=/^\/api\/ui\/library(?:[/?]|$)/.test(path);
    const context=business?.currentContext?.();
    const paperCommand=paperRequest && body!==undefined;
    if(paperCommand)body={workspace_id:this.workspaceId,...body};
    const headers={...fetchOptions.headers};
    if((workspaceRequest || libraryRequest) && context)headers['X-Allfold-State-Context']=context;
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
      const stamp=(workspaceRequest || libraryRequest || businessSnapshot) && response.headers?.get('X-Allfold-State-Context');
      if(workspaceRequest && (epoch!==this.workspaceEpoch || generation!==business?.currentGeneration?.() || options.signal?.aborted))
        throw this.staleResponse();
      if(libraryRequest && (generation!==business?.currentGeneration?.() || options.signal?.aborted))throw this.staleResponse('Library');
      if(stamp && !business?.observeContext(stamp))throw this.staleResponse(libraryRequest?'Library':'Workspace');
      if(workspaceRequest && epoch!==this.workspaceEpoch)throw this.staleResponse();
      if(libraryRequest && context!==business?.currentContext?.())throw this.staleResponse('Library');
      if(!response.ok){
        if(workspaceRequest && this.workspaceId != null && data.workspace_invalidated)
          business?.invalidateWorkspace();
        const error=new Error(data.message || data.error || `请求失败 (${response.status})`);
        error.state=data;error.retryable=response.status>=500;throw error;
      }
      if(path.startsWith('/api/papers?'))validatePaperBatch(path,data);
      if(workspaceRequest && Object.hasOwn(data || {},'workspace_id')){
        if(this.workspaceId!=null && data.workspace_id!==this.workspaceId)throw this.staleResponse();
        workspaceEnvelopes.set(data,{epoch,generation});
      }
    }
    catch(error){
      if(error.stale && paperCommand && response.ok){
        // A context switch invalidates the projection, never the command receipt.
        const {paper,papers,fields,missing,revision,observation,...receipt}=data;
        return receipt;
      }
      error.state=data;error.workspaceEpoch=epoch;throw error;
    }
    return data;
  },
  async workspace(options){
    const epoch=this.workspaceEpoch,business=window.businessState,generation=business?.currentGeneration?.();
    const data=await this.request('/api/ui/workspace',undefined,options);
    if(epoch!==this.workspaceEpoch || generation!==business?.currentGeneration?.() || options?.signal?.aborted)throw this.staleResponse();
    validateWorkspace(data);
    if(this.workspaceId!=null && data.workspace_id!==this.workspaceId)throw this.staleResponse();
    this.workspaceId=data.workspace_id;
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
