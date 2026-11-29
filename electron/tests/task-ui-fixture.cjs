'use strict';
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
class Target {
  constructor(){this.listeners=new Map();}
  addEventListener(name,fn){if(!this.listeners.has(name))this.listeners.set(name,[]);this.listeners.get(name).push(fn);}
  dispatchEvent(event){for(const fn of this.listeners.get(event.type)||[])fn(event);return true;}
  async emit(name,detail){await Promise.all((this.listeners.get(name)||[]).map(fn=>fn({type:name,detail,preventDefault(){}})));await settle();}
}
class Element extends Target {
  constructor(tag='div'){super();this.tagName=tag.toUpperCase();this.children=[];this.dataset={};this.hidden=false;this.inert=false;this.disabled=false;this.open=false;this.textContent='';this.attributes={};this.style={setProperty(){},removeProperty(){}};this.classList={add(){},remove(){},toggle(){}};this.isConnected=true;}
  get textContent(){return this._text+this.children.map(node=>node.textContent).join('');}
  set textContent(value){this._text=String(value);for(const child of this.children)child.parentElement=null;this.children=[];}
  append(...nodes){for(const node of nodes){if(node.parentElement)node.parentElement.children=node.parentElement.children.filter(child=>child!==node);node.parentElement=this;this.children.push(node);}}
  insertBefore(node,reference){node.remove();node.parentElement=this;const index=this.children.indexOf(reference);this.children.splice(index<0?this.children.length:index,0,node);}
  remove(){const parent=this.parentElement;if(parent){parent.children=parent.children.filter(node=>node!==this);this.parentElement=null;}}
  prepend(...nodes){this.append(...nodes);this.children=[...nodes,...this.children.filter(node=>!nodes.includes(node))];}
  replaceChildren(...nodes){for(const node of this.children)node.parentElement=null;this.children=[];this.append(...nodes);}
  setAttribute(name,value){this.attributes[name]=String(value);}
  getAttribute(name){return this.attributes[name];}
  removeAttribute(name){delete this.attributes[name];}
  closest(selector){for(let node=this;node;node=node.parentElement)if(selector.split(',').some(value=>value==='[inert]'?node.inert:value.toUpperCase()===node.tagName))return node;return null;}
  contains(node){return this.children.includes(node);}
  querySelector(selector){return this.children.find(node=>selector.startsWith('.')?node.className===selector.slice(1):node.id===selector.slice(1)) || new Element();}
  querySelectorAll(){return [];}
  show(){this.open=true;}
  showModal(){this.show();}
  close(){const was=this.open;this.open=false;if(was)this.dispatchEvent({type:'close'});}
  focus(){}
  scrollIntoView(){}
}
async function settle(){for(let i=0;i<35;i++)await Promise.resolve();}
async function taskUI(script,{inline=true,request,ready=true,reduced=false,archiveDisabled=false,layout='array',page='run',initialLink=null,bridgeReady=true}={}){
  const elements=new Map(),get=id=>{const find=node=>node.id===id?node:node.children.map(find).find(Boolean);for(const node of elements.values()){const found=find(node);if(found)return found;}if(!elements.has(id)){const node=new Element();node.id=id;elements.set(id,node);}return elements.get(id);};
  get('allfold-pane').append(get('selected-view'));get('selected-view').append(get('kept-view'));
  for(const id of ['array-journal-issn','array-journal-eissn','array-source-stream']){const row=new Element();row.append(get(id));get('array-journal-profile').append(row);}
  get('kept-view').hidden=get('kept-view').inert=layout!=='array';
  get('selected-view').dataset.workspaceLayout=layout;get('workspace-layout').parentElement=get('array-layout-controls');
  get('s-run').append(Object.assign(new Element(),{className:'s-run-body'}));get('run-view').querySelector=selector=>selector==='.run-status-area'?get('run-status-area'):new Element();get('run-stage-layer').append(get('run-title'));get('run-stage-layer').append(get('run-status-area'));get('run-view').append(get('run-stage-layer'));get('run-status-area').append(get('run-elapsed'),get('run-stage'),get('run-description'),get('run-cancel'));
  get('run-cancel').textContent='取消 Run';
  const window=new Target(),document=new Target(),timers=new Map(),intervals=new Map(),calls=[],presentations=[];
  document.getElementById=get;document.createElement=tag=>new Element(tag);document.querySelector=()=>null;document.querySelectorAll=()=>[];document.baseURI='http://allfold.test/static/ui_next/';document.activeElement=null;document.hidden=false;
  let nextTimer=1,currentPage=page,prepares=0,refreshes=0,opens=0,visuals=0;
  const entries=[{paper:{id:'paper-1',title:'A synthetic paper'},journal:{key:'journal-1',name:'Test Journal'}}];
  window.allfoldUIPreferences={fullscreenDisabled:()=>inline,archiveDisabled:()=>archiveDisabled};window.uiWorkspace={ready:()=>ready,refresh:async()=>{refreshes++;}};
  window.uiRunPage={selectedProviders:()=>['openalex'],open:()=>{opens++;currentPage='run';return true;},report:(...args)=>calls.push(['report',...args]),canRun:()=>true,updateButtons(){},refresh:async()=>{refreshes++;}};
  window.inboxRun={available:()=>true,selection:()=>({}),prepare:async()=>{prepares++;}};
  window.uiNextInitialLink=initialLink;window.inboxKept={available:()=>bridgeReady,busy:()=>false,entries:()=>entries,candidates:()=>entries,
    candidateJournals:()=>[...new Map(window.inboxKept.candidates().map(({journal})=>[journal.key,journal])).values()].map(journal=>({...journal,members:{candidates:window.inboxKept.candidates().filter(entry=>entry.journal.key===journal.key).map(entry=>entry.paper.id)}})),
    ids:(status,filter)=>(status==='candidates'?window.inboxKept.candidates().filter(entry=>entry.journal.key===filter):window.inboxKept.entries(status)).map(entry=>entry.paper.id),
    entry:id=>{
      for(const status of ['candidates','downloaded','trash']){
        const found=(status==='candidates'?window.inboxKept.candidates():window.inboxKept.entries(status)).find(entry=>entry.paper.id===id);
        if(found)return {...found,paper:{...found.paper,status:status==='candidates'?'candidate':status}};
      }
      return null;
    },ready:()=>bridgeReady,openReader:()=>true,closeReader:()=>true,openArchivePaper:id=>window.workspaceArray?.openPaper(id)||false,setLayout:value=>{get('selected-view').dataset.workspaceLayout=value;get('kept-view').hidden=get('kept-view').inert=value!=='array';return true;},suspend(){}};
  window.workspaceNavigation={current:()=>currentPage,go:page=>{currentPage=page;return true;},register(){},refresh(){}};
  window.allfoldWorkbench={showTaskPage:async identity=>{presentations.push(identity);return true;}};
  window.allfoldLayoutModel={minOperationalSize:{array:360}};
  window.allfoldLayout={create:()=>({sync(){},closeFlyout(){}})};
  const uiNext={libraryIdentity:'library-fixture',workspaceEpoch:0,data:{},notice:message=>calls.push(['notice',message]),request:async(url,body)=>{calls.push([String(url),body]);return request(String(url),body);}};
  window.uiNext=uiNext;
  const paths={run:'/api/ui-next/run',login:'/api/login/state',history:'/api/history',settings:'/api/ui-next/settings'};
  const cached=new Map(),subscriptions=new Map();let now=Date.now();
  async function refreshDomain(domain){
    const result=await uiNext.request(paths[domain]);cached.set(domain,result);
    const subscriber=subscriptions.get(domain);
    if(subscriber?.active())subscriber.listener(result);
    return result;
  }
  function activate(domain){
    const subscriber=subscriptions.get(domain);
    if(!subscriber?.active())return;
    if(cached.has(domain))subscriber.listener(cached.get(domain));
    else void refreshDomain(domain).catch(()=>{});
  }
  window.businessState={
    watch(domain,listener,{active=()=>true}={}){subscriptions.set(domain,{listener,active});activate(domain);return ()=>subscriptions.delete(domain);},
    refresh:refreshDomain,peek:domain=>cached.get(domain),activate,connected:()=>true,whenReady:async()=>{},
  };
  const context={window,document,uiNext,workspaceSearch:{register(){},registerCommand(){},refresh(){}},URL,Date:class extends Date{static now(){return now;}},Map,Set,Math,Promise,console,
    CustomEvent:class{constructor(type,options){this.type=type;this.detail=options?.detail;}},Event:class{constructor(type){this.type=type;}},
    matchMedia:()=>Object.assign(new Target(),{matches:reduced}),localStorage:{getItem:()=>null,setItem(){}},
    setTimeout:fn=>{const id=nextTimer++;timers.set(id,fn);return id;},clearTimeout:id=>timers.delete(id),
    setInterval:fn=>{const id=nextTimer++;intervals.set(id,fn);return id;},clearInterval:id=>intervals.delete(id),
    SurfaceTransition:class{animations=[];finish(){}dispose(){}show(){}hide(){}},RunVisual:class{constructor(){visuals++;}stop(){}start(){}},
  };
  Object.assign(context,await import('../../frontend/ui/run-results.js'),await import('../../frontend/ui/business-results.js'),await import('../../frontend/ui/history-view.js'));
  vm.createContext(context);
  const source=fs.readFileSync(path.resolve(__dirname,'../../frontend/ui',script),'utf8').replace(/^import .*;\n/gm,'');
  vm.runInContext(source,context,{filename:script});await settle();
  return {window,document,get,calls,presentations,entries,setInline:value=>{inline=value;},setArchiveDisabled:value=>{archiveDisabled=value;},setBridgeReady:value=>{bridgeReady=value;},setPage:page=>{currentPage=page;},page:()=>currentPage,
    setReady:value=>{ready=value;},advanceClock:ms=>{now+=ms;},
    async changed(domain){if(subscriptions.get(domain)?.active())await refreshDomain(domain);else cached.delete(domain);await settle();},
    clearContext(){cached.clear();for(const {listener} of subscriptions.values())listener(null);},
    stats:()=>({prepares,refreshes,opens,visuals}),async tick(){const pending=[...timers.values()];timers.clear();for(const fn of [...pending,...intervals.values()])fn();await settle();},settle};
}
module.exports={taskUI,settle};
