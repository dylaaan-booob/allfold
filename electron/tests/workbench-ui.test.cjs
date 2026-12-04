'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
function fixture({preferences={},tabs=[],services={scope:{scope_id:'scope-a'},services:[]}}={}) {
  const elements=new Map(),frames=[],observers=[],resizers=[],calls=[],storage=new Map(Object.entries(preferences));
  class Element extends EventTarget {
    constructor(id=''){super();this.id=id;this.hidden=false;this.inert=false;this.open=false;this.children=[];this.dataset={};this.attributes={};
      this.style={setProperty:(name,value)=>{this.style[name]=value;}};this.value='';this.isConnected=true;this.disabled=false;}
    setAttribute(name,value){this.attributes[name]=String(value);}
    getAttribute(name){return this.attributes[name];}
    replaceChildren(...children){this.children=children;}
    append(...children){for(const child of children)this.insertBefore(child,null);}
    insertBefore(child,next){child.remove();child.parentElement=this;this.children.splice(next?this.children.indexOf(next):this.children.length,0,child);}
    remove(){if(this.parentElement){if(this.contains(document.activeElement))document.activeElement=document.body;this.parentElement.children=this.parentElement.children.filter(child=>child!==this);}this.parentElement=null;}
    contains(node){return node===this || this.children.some(child=>child.contains(node));}
    closest(selector){return selector.includes('[hidden]')?(this.hidden?this:this.parentElement?.closest(selector)):null;}
    focus(){for(let parent=this.parentElement;parent;parent=parent.parentElement)if(parent.localName==='details' && !parent.open && !parent.children[0].contains(this))return;document.activeElement=this;}
    getBoundingClientRect(){return this.id==='browser-body'?{x:0,y:160,left:0,top:160,width:720,height:600,right:720,bottom:760}:{x:0,y:0,left:0,top:0,width:1000,height:600};}
    querySelectorAll(){return [];}
    checkVisibility(){return !this.hidden;}
    scrollIntoView(){}
  }
  const document={addEventListener(){},body:new Element('body'),documentElement:new Element('html'),activeElement:null,
    getElementById:id=>{if(!elements.has(id))elements.set(id,new Element(id));return elements.get(id);},
    createElement:tag=>Object.assign(new Element(),{localName:tag}),
    querySelector:selector=>selector==='.masthead'?document.getElementById('masthead'):document.getElementById('footer'),
    querySelectorAll:selector=>selector==='dialog[open]'?[...elements.values()].filter(node=>node.open):[]};
  const window=new EventTarget();window.window=window;
  window.workspaceNavigation={current:()=>window.workspace || 'workspace',register(){},refresh(){}};
  const searchProviders=new Map();
  window.allfoldLayout={create(){},sync(){},subscribe(){},
    modalActive:()=>[...elements.values()].some(node=>node.open)};
  window.workspaceSearch={register:(domain,provider)=>searchProviders.set(domain,provider),registerCommand(){},refresh(){}};
  window.allfoldUI={notice:message=>calls.push({notice:message})};
  let receiveServices;
  window.businessState={watch(domain,listener){assert.equal(domain,'browser-services');receiveServices=listener;listener(services);}};
  let state={selected:null,tabs,taskPageId:null};
  window.allfoldDesktop={browserState:async()=>state,showBrowser:async()=>state,
    browserCommand:async command=>{calls.push(command);if(command.action==='select')state={...state,selected:command.id};return state;},
    setBrowserPresentation:async value=>{calls.push(value);},
    onBrowserState:fn=>{window.receiveState=fn;},onBrowserPresentation:fn=>{window.receivePresentation=fn;},onBrowserLayout:fn=>{window.receiveLayout=fn;}};
  const context=vm.createContext({window,document,Event,CustomEvent,URL,Map,Set,console,
    localStorage:{getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value)},
    requestAnimationFrame:fn=>{frames.push(fn);return frames.length;},cancelAnimationFrame(){},
    ResizeObserver:class {constructor(fn){resizers.push(fn);}observe(){}unobserve(){}},MutationObserver:class {constructor(fn){observers.push(fn);}observe(){}disconnect(){}},
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../../frontend/ui/workbench.js'),'utf8'),context);
  const flush=()=>{while(frames.length)frames.shift()();};
  return {window,document,calls,storage,flush,searchProviders,resize:()=>{for(const fn of resizers)fn();},mutate:()=>{for(const fn of observers)fn();},
    setState:value=>{state=value;window.receiveState(value);},setServices:value=>receiveServices(value)};
}
test('Browser presentation preserves business DOM and suspends native content for trusted dialogs',async()=>{
  const f=fixture(),page=f.document.getElementById('selected-view'),input=f.document.createElement('input');
  const reader=f.document.getElementById('paper-detail');reader.scrollTop=230;reader.scrollLeft=0;reader.dataset.paperId='paper-a';
  f.document.getElementById('allfold-pane').querySelectorAll=()=>[reader];
  page.append(input);input.value='unsaved';input.focus();await f.window.allfoldWorkbench.show();f.flush();
  assert.equal(f.document.body.dataset.workbench,'browser');assert.equal(page.children[0].value,'unsaved');
  assert.equal(f.document.getElementById('allfold-pane').inert,true);
  assert.equal(f.calls.at(-1).visible,true);
  const history=f.document.getElementById('history-dialog');history.open=true;f.mutate();f.flush();
  assert.equal(f.calls.at(-1).suspended,true);
  history.open=false;f.mutate();f.flush();assert.equal(f.calls.at(-1).suspended,false);
  reader.scrollTop=80;f.window.allfoldWorkbench.hide();f.flush();assert.equal(f.calls.at(-1).visible,false);
  assert.equal(f.document.getElementById('allfold-pane').inert,false);
  assert.equal(reader.scrollTop,230);
  assert.equal(input.value,'unsaved');assert.equal(f.document.activeElement,input);
});
test('Login task handoff restores the source control on return from Browser',async()=>{
  const f=fixture(),input=f.document.getElementById('login-show-task-page');f.window.workspace='settings';input.focus();
  f.setState({selected:3,taskPageId:8,tabs:[{id:8,association:{workflow_id:'login-a',task_id:'prepare-a',active:true,role:'carsi-portal'}}]});
  assert.equal(await f.window.allfoldWorkbench.showTaskPage({workflowId:'login-a'}),true);f.flush();
  assert.equal(f.document.getElementById('browser-pane').hidden,false);
  f.window.allfoldWorkbench.hide();f.flush();assert.equal(f.document.activeElement,input);
  assert.equal(f.window.workspace,'settings');assert.equal(f.calls.filter(call=>call.action==='select').at(-1).id,8);
});
test('overlapping Overlay Sidebar suspends the native Page; hidden and non-overlapping panes do not',async()=>{
  const f=fixture();await f.window.allfoldWorkbench.show();f.flush();
  const overlay=f.document.getElementById('tabs-sidebar');overlay.getBoundingClientRect=()=>({left:30,top:170,width:280,height:300,right:310,bottom:470});
  const queries=f.document.querySelectorAll;f.document.querySelectorAll=selector=>selector.includes('[data-sidebar]')?[overlay]:queries(selector);
  f.mutate();f.flush();assert.equal(f.calls.at(-1).suspended,true);
  overlay.hidden=true;f.mutate();f.flush();assert.equal(f.calls.at(-1).suspended,false);
  overlay.hidden=false;overlay.getBoundingClientRect=()=>({left:800,top:170,width:200,height:300});
  f.mutate();f.flush();assert.equal(f.calls.at(-1).suspended,false);
});
test('Browser body resize after host zoom publishes freshly measured CSS bounds',async()=>{
  const f=fixture();await f.window.allfoldWorkbench.show();f.flush();
  const previous=f.calls.filter(call=>call.sequence).at(-1);
  f.document.getElementById('browser-body').getBoundingClientRect=()=>({left:0,top:120,width:480,height:400});
  f.resize();f.flush();
  const current=f.calls.filter(call=>call.sequence).at(-1);
  assert.ok(current.sequence>previous.sequence);
  assert.deepEqual({...current.bounds},{x:0,y:120,width:480,height:400});
  assert.equal(current.visible,true);
});
test('task handoff selects its existing active Page and keeps the business page available',async()=>{
  const f=fixture(),flow=f.document.getElementById('login-main');
  const association=(workflow_id,task_id,role,active)=>({workflow_id,task_id,role,active});
  f.setState({selected:4,taskPageId:8,tabs:[
    {id:4,association:null},{id:7,association:association('flow-a','prepare','service-resource',false)},
    {id:8,association:association('flow-a','document','article',true)},
    {id:9,association:association('flow-b','other','popup',true)}]});
  assert.equal(await f.window.allfoldWorkbench.showTaskPage({workflowId:'flow-a'}),true);f.flush();
  assert.equal(f.calls.find(call=>call.action==='select').id,8);
  assert.equal(f.calls.some(call=>call.action==='new'),false);
  assert.equal(flow.hidden,false);assert.equal(f.calls.at(-1).suspended,false);
  f.window.allfoldWorkbench.hide();f.flush();assert.equal(flow.hidden,false);
  assert.equal(await f.window.allfoldWorkbench.showTaskPage({workflowId:'missing'}),false);
});
test('WoS handoff finds a CARSI child task by captured workflow and precise Paper tasks stay scoped',async()=>{
  const f=fixture();
  f.setState({selected:4,taskPageId:8,tabs:[
    {id:4,association:null},
    {id:8,association:{workflow_id:'query-1',task_id:'prepare-2',parent_task_id:'query-1',role:'carsi-portal',active:true}},
    {id:9,association:{workflow_id:'query-other',task_id:'prepare-other',role:'carsi-portal',active:true}},
    {id:10,association:{workflow_id:'paper-1',task_id:'prepare-3',role:'service-resource',active:false}},
    {id:11,association:{workflow_id:'paper-1',task_id:'document-4',parent_task_id:'collection-2',role:'article',active:true}}]});
  assert.equal(await f.window.allfoldWorkbench.showTaskPage({workflowId:'query-1'}),true);
  assert.equal(f.calls.filter(call=>call.action==='select').at(-1).id,8);
  assert.equal(await f.window.allfoldWorkbench.showTaskPage({workflowId:'paper-1',taskId:'prepare-3'}),true);
  assert.equal(f.calls.filter(call=>call.action==='select').at(-1).id,10);
  assert.equal(await f.window.allfoldWorkbench.showTaskPage({workflowId:'paper-1',parentTaskId:'collection-2'}),true);
  assert.equal(f.calls.filter(call=>call.action==='select').at(-1).id,11);
  assert.equal(f.calls.some(call=>call.action==='new'),false);
});
test('one grouped list preserves Page identities, scope and managed toolbar controls',async()=>{
  const f=fixture({services:{scope:{scope_id:'scope-a'},services:[{id:'service-a',name:'Library',access_method:'manual'}]}});
  await f.window.allfoldWorkbench.show();await Promise.resolve();
  const page=(id,scope,service,role)=>({id,title:'Page '+id,url:'https://same.test/',back:true,forward:true,association:
    role?{role,service_scope:scope?{scope_id:scope}:null,service_id:service}:null});
  f.setState({selected:1,tabs:[{...page(1,'scope-a','service-a','article'),managed:true},page(2,'scope-b','service-a','popup'),
    page(3,null,null,'carsi-portal'),page(4,null,null,null),{...page(5,null,null,'popup'),openerId:3}]});
  const list=f.document.getElementById('browser-tabs'),groups=list.children;
  assert.equal(groups.length,4);
  assert.deepEqual(groups.map(group=>group.children[0].textContent),['CARSI','Library','Service service-a','Other']);
  assert.deepEqual(groups.map(group=>group.children[1].children.map(row=>Number(row.dataset.pageId))),[[3,5],[1],[2],[4]]);
  assert.equal(groups[1].children[1].children[0].children[1].hidden,true);
  assert.equal(f.document.getElementById('browser-url').readOnly,true);
  assert.equal(f.document.getElementById('browser-back').disabled,true);
  assert.equal(f.document.getElementById('browser-reload').disabled,false);
  f.setState({selected:1,tabs:[{...page(1,'scope-b','service-a','article'),managed:true,busy:true}]});
  assert.equal(list.children.length,2);
  assert.equal(list.children.find(group=>group.dataset.groupKey==='scope-a:service-a').children[1].children.length,0);
  assert.equal(list.children.find(group=>group.dataset.groupKey==='scope-b:service-a').children[1].children[0].dataset.pageId,'1');
  assert.equal(f.document.getElementById('browser-reload').disabled,true);
});

test('configured Service groups remain without retained pages and CARSI popups use a unique configured access origin',async()=>{
  const services={scope:{scope_id:'scope-a'},services:[
    {id:'oxford',name:'Oxford',access_method:'carsi',access_url:'https://academic.example/journals'},
    {id:'taylor',name:'Taylor',access_method:'carsi',access_url:'https://taylor.example/'},
  ]};
  const f=fixture({services});await f.window.allfoldWorkbench.show();await Promise.resolve();
  const list=f.document.getElementById('browser-tabs');
  assert.deepEqual(list.children.map(group=>group.children[0].textContent),['Oxford','Taylor']);
  const portal={id:1,title:'CARSI',url:'https://ds.carsi.edu.cn/resource/resource.php',association:{role:'carsi-portal',service_scope:{scope_id:'scope-a'}}};
  const detail={id:2,url:'https://ds.carsi.edu.cn/resource/resourceDetail.php',openerId:1};
  const target={id:3,title:'Verification',url:'https://taylor.example/',openerId:2,association:{role:'popup',source_page_id:2}};
  const before=JSON.stringify(target);
  f.setState({selected:3,tabs:[portal,detail,target]});
  const pages=name=>list.children.find(group=>group.children[0].textContent===name).children[1].children.map(row=>row.dataset.pageId);
  assert.deepEqual(pages('CARSI'),['1','2']);assert.deepEqual(pages('Taylor'),['3']);assert.deepEqual(pages('Oxford'),[]);
  assert.equal(JSON.stringify(target),before,'display grouping must not assign a task or access identity');
  const row=list.children.find(group=>group.children[0].textContent==='Taylor').children[1].children[0];
  row.children[0].focus();target.url='https://taylor.example/doi/abs/10.5555/example';
  f.setState({selected:3,tabs:[portal,detail,target]});
  assert.equal(list.children.find(group=>group.children[0].textContent==='Taylor').children[1].children[0],row);
  assert.equal(f.document.activeElement,row.children[0]);
  assert.equal(f.calls.some(call=>call.action && call.action!=='select'),false);
});

test('saved Browser Services update Browser groups and Quick Open without replacing native Pages',async()=>{
  const scope={scope_id:'scope-a'},service={id:'service-a',name:'Original',access_url:'https://fixture.example/'};
  const f=fixture({services:{scope,services:[service]}});
  await f.window.allfoldWorkbench.show();
  f.setState({selected:1,tabs:[{id:1,title:'Existing Page',association:{service_scope:scope,service_id:service.id}}]});
  const list=f.document.getElementById('browser-tabs'),group=list.children[0],row=group.children[1].children[0];
  row.children[0].focus();
  f.setServices({scope,services:[{...service,name:'Renamed'}, {id:'service-b',name:'New Service'}]});
  assert.equal(group.children[0].textContent,'Renamed');
  assert.equal(group.children[1].children[0],row);
  assert.equal(f.document.activeElement,row.children[0]);
  assert.deepEqual(list.children.map(entry=>entry.children[0].textContent),['New Service','Renamed']);
  assert.deepEqual(f.searchProviders.get('services').items().map(item=>item.name),['Renamed','New Service']);
  assert.equal(f.calls.some(call=>call.action),false);
});

test('ambiguous configured origins do not infer a Service and recorded scoped associations take precedence',async()=>{
  const f=fixture({services:{scope:{scope_id:'scope-a'},services:[
    {id:'one',name:'One',access_url:'https://shared.example/a'},
    {id:'two',name:'Two',access_url:'https://shared.example/b'},
    {id:'unique',name:'Unique',access_url:'https://unique.example/'},
  ]}});
  await f.window.allfoldWorkbench.show();await Promise.resolve();
  const portal={id:1,url:'https://ds.carsi.edu.cn/resource/resource.php',association:{role:'carsi-portal',service_scope:{scope_id:'scope-a'}}};
  f.setState({selected:2,tabs:[portal,{id:2,url:'https://shared.example/article',openerId:1},
    {id:3,url:'https://unique.example/article',association:{role:'service-target',service_scope:{scope_id:'old-scope'},service_id:'old-service'}},
    {id:4,url:'https://unique.example.evil.test/article',openerId:1}]});
  const groups=f.document.getElementById('browser-tabs').children;
  const ids=key=>groups.find(group=>group.dataset.groupKey===key).children[1].children.map(row=>row.dataset.pageId);
  assert.deepEqual(ids('carsi'),['1','2','4']);assert.deepEqual(ids('scope-a:unique'),[]);
  assert.deepEqual(ids('old-scope:old-service'),['3']);
});

test('a focused CARSI row moving into a collapsed Service group focuses its summary without expanding it',async()=>{
  const f=fixture({services:{scope:{scope_id:'scope-a'},services:[{id:'taylor',name:'Taylor',access_url:'https://taylor.example/'}]}});
  await f.window.allfoldWorkbench.show();await Promise.resolve();
  const portal={id:1,url:'https://ds.carsi.edu.cn/resource/resource.php',association:{role:'carsi-portal',service_scope:{scope_id:'scope-a'}}};
  const target={id:2,url:'https://ds.carsi.edu.cn/resource/resourceDetail.php',openerId:1};
  f.setState({selected:2,tabs:[portal,target]});
  const list=f.document.getElementById('browser-tabs'),group=list.children.find(node=>node.dataset.serviceId==='taylor');
  group.open=false;
  const row=list.children.find(node=>node.dataset.groupKey==='carsi').children[1].children[1];row.children[0].focus();
  target.url='https://taylor.example/';f.setState({selected:2,tabs:[portal,target]});
  assert.equal(group.open,false);assert.equal(group.children[1].children[0],row);
  assert.equal(f.document.activeElement,group.children[0]);
});

test('Browser status belongs to the selected page and distinguishes verification from business tasks',async()=>{
  const f=fixture();await f.window.allfoldWorkbench.show();
  const page={id:1,url:'https://fixture.example',loading:false,challenge:'waiting',challengeKind:'cloudflare'};
  const other={id:2,url:'https://other.example',loading:false,challenge:'manual',challengeKind:'mfa'};
  f.setState({selected:1,taskPageId:2,taskRunning:true,tabs:[page,other]});
  assert.equal(f.document.getElementById('browser-message').textContent,'正在等待验证…');
  f.setState({selected:2,taskPageId:1,taskRunning:true,tabs:[page,other]});
  assert.equal(f.document.getElementById('browser-message').textContent,'需要完成 MFA 验证');
  f.setState({selected:1,tabs:[{...page,challenge:'recovered'}]});
  assert.equal(f.document.getElementById('browser-message').textContent,'访问已恢复');
});
