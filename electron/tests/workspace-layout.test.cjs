'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const layoutKey='allfold.workbench-layout',archiveKey='inbox-rhine.archive-debug',snapshotKey='allfold.developer-snapshot';
const modeKey='inbox-rhine.developer-mode';
const ui=path.join(__dirname,'../../frontend/ui');
function load(context,...scripts){
  vm.createContext(context);
  for(const name of scripts)vm.runInContext(fs.readFileSync(path.join(ui,name),'utf8'),context);
}
function model(){const window={};load({window},'workspace-layout-model.js');return window.allfoldLayoutModel;}
function visualFixture(storage=new Map(),blocked={}){
  const window={};
  const localStorage={
    getItem(key){if(blocked.read || blocked.readKey===key)throw Error('unavailable');return storage.get(key)??null;},
    setItem(key,value){if(blocked.write)throw Error('unavailable');storage.set(key,value);},
  };
  load({window,localStorage},'workspace-layout-model.js','visual-debug-state.js');
  return window.visualDebug;
}
test('rails are allocated first; sidebar yields to the content minimum and overlays below its own minimum',()=>{
  const m=model(),targets=m.targets();
  assert.deepEqual({...m.measure(1200,targets,360,true)},{sidebarMode:'docked',sidebarEffectiveWidth:320,contentWidth:784,flyoutEffectiveWidth:280});
  assert.deepEqual({...m.measure(740,targets,360,true)},{sidebarMode:'docked',sidebarEffectiveWidth:284,contentWidth:360,flyoutEffectiveWidth:280});
  assert.deepEqual({...m.measure(715,targets,360,true)},{sidebarMode:'overlay',sidebarEffectiveWidth:320,contentWidth:619,flyoutEffectiveWidth:280});
  assert.equal(m.measure(400,targets,360,true).sidebarEffectiveWidth,304);
  assert.equal(m.measure(1200,targets,360,false).contentWidth,1104);
  assert.equal(m.measure(1200,targets,360,false).sidebarMode,'closed');
  assert.equal(m.measure(1200,targets,360,true).sidebarEffectiveWidth,320);
  assert.equal(targets.sidebarPreferredWidth,320);
});
test('current targets validate dimensions independently',()=>{
  const m=model();
  assert.deepEqual({...m.targets({railWidth:0,sidebarPreferredWidth:'400',flyoutPreferredWidth:Infinity})},{railWidth:48,flyoutPreferredWidth:280,sidebarPreferredWidth:320});
  assert.deepEqual({...m.targets({railWidth:60,sidebarPreferredWidth:420})},{railWidth:60,flyoutPreferredWidth:280,sidebarPreferredWidth:420});
  assert.deepEqual({...m.targets(null)},{railWidth:48,flyoutPreferredWidth:280,sidebarPreferredWidth:320});
});
function fixture(preferences={}) {
  const elements=new Map(),timers=new Map(),observers=[],storage=new Map(Object.entries(preferences)),previews=[];
  let timerId=0,width=1200,current='workspace';
  class Element {
    constructor(id=''){this.id=id;this.dataset={};this.hidden=false;this.isConnected=true;this.disabled=false;this.children=[];this.listeners=new Map();this.attributes={};this.style={setProperty:(k,v)=>this.style[k]=v};this.scrollTop=0;this.scrollLeft=0;}
    addEventListener(name,fn){if(!this.listeners.has(name))this.listeners.set(name,[]);this.listeners.get(name).push(fn);}
    emit(name,props={}){const event={target:this,preventDefault(){this.defaultPrevented=true;},stopPropagation(){},...props};for(const fn of this.listeners.get(name)||[])fn(event);return event;}
    setAttribute(name,value){this.attributes[name]=String(value);}
    getAttribute(name){return this.attributes[name];}
    append(...nodes){for(const node of nodes){node.parent=this;this.children.push(node);}}
    contains(node){return this===node || this.children.some(child=>child.contains(node));}
    closest(selector){if(selector==='[hidden]')return this.hidden?this:this.parent?.closest(selector);if(selector==='[data-flyout]')return this.dataset.flyout?this:this.parent?.closest(selector);return null;}
    focus(){if(document.activeElement===this)return;const previous=document.activeElement;document.activeElement=this;this.emit('focusin',{relatedTarget:previous});}
    getBoundingClientRect(){return {width};}
    querySelector(selector){return this.queries?.[selector] || null;}
    querySelectorAll(selector){return this.queries?.[selector] || [];}
    setPointerCapture(pointer){this.capturedPointer=pointer;}
    hasPointerCapture(pointer){return this.capturedPointer===pointer;}
    releasePointerCapture(pointer){
      if(!this.hasPointerCapture(pointer))return;
      this.capturedPointer=undefined;
      this.emit('lostpointercapture',{pointerId:pointer});
    }
  }
  const get=id=>{if(!elements.has(id))elements.set(id,new Element(id));return elements.get(id);};
  const window=new Element(),document=new Element();document.activeElement=null;document.getElementById=get;
  document.documentElement={classList:{contains:()=>true}};document.body=new Element();
  window.workspaceNavigation={current:()=>current};
  const context={window,document,localStorage:{getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value)},
    setTimeout:fn=>{timers.set(++timerId,fn);return timerId;},clearTimeout:id=>timers.delete(id),
    ResizeObserver:class{constructor(fn){observers.push(fn);}observe(){}},MutationObserver:class{observe(){}}};
  load(context,'workspace-layout-model.js','visual-debug-state.js','workspace-layout.js');
  const root=get('root'),flyout=get('flyout'),sidebar=get('sidebar'),resize=get('resize'),input=get('draft'),reader=get('reader'),main=get('main');flyout.hidden=true;
  const index=get('index');index.dataset.flyout='index';const access=get('access');access.dataset.flyout='access';
  const info=get('info');info.dataset.sidebarView='info';const record=get('record');record.dataset.sidebarView='record';
  const panel=get('panel');panel.dataset.functionalView='info';const other=get('other');other.dataset.functionalView='record';
  sidebar.queries={'[data-functional-view]':[panel,other]};sidebar.append(input,resize,panel,other);main.append(reader);root.append(flyout,sidebar,index,access,info,record,main);
  root.queries={'.navigation-flyout':flyout,'.functional-sidebar':sidebar,'.sidebar-resize':resize,'.workspace-content':main,
    '[data-flyout]':[index,access],'[data-sidebar-view]':[info,record],'[data-sidebar-close]':get('close'),'[data-flyout-close]':get('dismiss')};
  const host=window.allfoldLayout.create({root,workspace:'workspace',minContentWidth:360,preview:key=>previews.push(key)});
  const tick=()=>{const pending=[...timers.values()];timers.clear();for(const fn of pending)fn();};
  return {host,get,window,document,root,flyout,sidebar,resize,index,access,info,record,input,reader,main,previews,storage,tick,
    resizeTo:value=>{width=value;for(const fn of observers)fn();},navigate:page=>{current=page;window.emit('workspace-navigation-state');}};
}
test('hover/focus/touch flyouts preserve content and selection; crossing the boundary cancels delayed dismissal',()=>{
  const f=fixture();f.reader.scrollTop=240;f.input.value='unsaved';
  const before=f.host.geometry.contentWidth;
  f.index.emit('pointerenter',{pointerType:'mouse'});assert.equal(f.flyout.hidden,true);
  f.tick();assert.deepEqual(f.previews,['index']);
  f.index.emit('pointerleave');f.flyout.emit('pointerenter');f.tick();assert.equal(f.flyout.hidden,false);
  f.access.emit('pointerenter',{pointerType:'mouse'});f.tick();assert.deepEqual(f.previews,['index','access']);
  assert.equal(f.host.geometry.contentWidth,before);assert.equal(f.reader.scrollTop,240);assert.equal(f.input.value,'unsaved');
  f.flyout.emit('pointerleave');f.tick();assert.equal(f.flyout.hidden,true);
  f.index.emit('pointerenter',{pointerType:'touch'});f.tick();assert.equal(f.flyout.hidden,true);
  f.index.emit('click');assert.equal(f.flyout.hidden,false);
  f.flyout.focus();f.root.emit('keydown',{key:'Escape',target:f.flyout});assert.equal(f.flyout.hidden,true);assert.equal(f.document.activeElement,f.index);
  f.access.focus();assert.equal(f.flyout.hidden,false);f.host.closeFlyout();assert.equal(f.flyout.hidden,true);
});
test('tools toggle and switch views; resizing and workspace navigation keep drafts, scroll and sidebar state',()=>{
  const f=fixture();f.input.value='draft';f.reader.scrollTop=200;f.input.focus();
  f.info.emit('pointerenter');assert.equal(f.sidebar.hidden,true);
  f.info.emit('click');assert.equal(f.root.dataset.sidebarMode,'docked');
  f.input.focus();f.sidebar.scrollTop=130;
  f.resizeTo(700);assert.equal(f.root.dataset.sidebarMode,'overlay');assert.equal(f.host.geometry.contentWidth,604);
  assert.equal(f.document.activeElement,f.input);assert.equal(f.input.value,'draft');assert.equal(f.sidebar.scrollTop,130);assert.equal(f.reader.scrollTop,200);
  f.navigate('settings');f.navigate('workspace');assert.equal(f.sidebar.hidden,false);assert.equal(f.input.value,'draft');
  f.resizeTo(1200);assert.equal(f.host.geometry.sidebarEffectiveWidth,320);
  f.record.emit('click');assert.equal(f.sidebar.hidden,false);assert.equal(f.root.dataset.sidebarView,'record');assert.equal(f.get('panel').hidden,true);
  f.record.emit('click');assert.equal(f.sidebar.hidden,true);
});
test('ordinary Sidebar adjustments persist preferred width; development gestures keep it separate',()=>{
  const f=fixture({[layoutKey]:'{"railWidth":60,"sidebarPreferredWidth":400}'});
  const debug=f.window.visualDebug;
  f.info.emit('click');f.resizeTo(500);
  assert.equal(f.host.geometry.sidebarEffectiveWidth,400);
  f.resize.emit('keydown',{key:'ArrowLeft'});
  assert.deepEqual(JSON.parse(f.storage.get(layoutKey)),{sidebarPreferredWidth:420});
  f.resizeTo(400);
  assert.equal(f.host.geometry.sidebarEffectiveWidth,304);
  assert.equal(debug.values('workbench').sidebarPreferredWidth,420);
  f.resizeTo(1200);
  assert.equal(f.host.geometry.sidebarEffectiveWidth,420);
  debug.setEnabled(true);
  f.resize.emit('pointerdown',{button:0,pointerId:1,clientX:400});
  f.resize.emit('pointermove',{pointerId:1,clientX:360});
  f.resize.emit('pointerup',{pointerId:1});
  assert.equal(f.host.geometry.sidebarEffectiveWidth,460);
  assert.equal(debug.status().dirty,true);
  assert.equal(debug.save(),true);
  debug.setEnabled(false);
  assert.equal(f.host.geometry.sidebarEffectiveWidth,420);
  assert.deepEqual(JSON.parse(f.storage.get(layoutKey)),{sidebarPreferredWidth:420});
});
test('navigating away from a developer Sidebar drag settles one edit and releases the old gesture',()=>{
  const f=fixture({[layoutKey]:'{"sidebarPreferredWidth":420}'});
  const debug=f.window.visualDebug,preferred=()=>debug.values('workbench').sidebarPreferredWidth;
  f.info.emit('click');
  f.resize.emit('keydown',{key:'ArrowLeft'});
  assert.equal(preferred(),440);
  assert.equal(debug.status().canUndo,false);
  debug.setEnabled(true);
  f.resize.emit('pointerdown',{button:0,pointerId:1,clientX:400});
  f.resize.emit('pointermove',{pointerId:1,clientX:380});
  f.resize.emit('pointermove',{pointerId:1,clientX:355});
  assert.equal(f.host.geometry.sidebarEffectiveWidth,485);
  f.navigate('settings');
  assert.equal(f.resize.hasPointerCapture(1),false);
  f.resize.emit('pointermove',{pointerId:1,clientX:320});
  f.resize.emit('pointerup',{pointerId:1});
  assert.equal(preferred(),485);
  assert.equal(debug.undo(),true);
  assert.equal(preferred(),440);
  assert.equal(debug.status().canUndo,false);
  assert.equal(debug.redo(),true);
  assert.equal(preferred(),485);
  assert.deepEqual(JSON.parse(f.storage.get(layoutKey)),{sidebarPreferredWidth:440});
});
test('mode changes preserve working overrides in session; Defaults previews source values and Inherit restores the Sidebar preference',()=>{
  const storage=new Map([[layoutKey,'{"sidebarPreferredWidth":420}']]);
  const debug=visualFixture(storage);
  const preferred=()=>debug.values('workbench').sidebarPreferredWidth;
  const height=()=>debug.values('archive').height;
  assert.equal(preferred(),420);
  debug.setEnabled(true);
  assert.equal(debug.status().dirty,false);
  debug.update({'workbench.sidebarPreferredWidth':460,'archive.height':520});
  assert.equal(debug.save(),true);
  const baseline=storage.get(snapshotKey);
  debug.defaults();
  assert.equal(preferred(),320);
  assert.equal(height(),null);
  assert.equal(storage.get(snapshotKey),baseline);
  assert.equal(storage.get(layoutKey),'{"sidebarPreferredWidth":420}');
  debug.setEnabled(false);
  assert.equal(preferred(),420);
  assert.equal(debug.status().dirty,true);
  debug.setEnabled(true);
  assert.equal(preferred(),320);
  debug.inherit('workbench.sidebarPreferredWidth');
  assert.equal(preferred(),420);
  debug.revert();
  assert.equal(preferred(),460);
  assert.equal(height(),520);
  assert.equal(debug.status().dirty,false);
  debug.update({'archive.height':540});
  const off=visualFixture(storage);
  assert.equal(off.values('archive').height,null);
  assert.equal(off.values('workbench').sidebarPreferredWidth,420);
  storage.set(modeKey,'true');
  const reloaded=visualFixture(storage);
  assert.equal(reloaded.values('archive').height,520);
  assert.equal(reloaded.values('workbench').sidebarPreferredWidth,460);
});
test('legacy migration splits Shelf and Rail/Flyout overrides from Sidebar preference and honors an empty new snapshot',()=>{
  const storage=new Map([
    [layoutKey,'{"railWidth":60,"flyoutPreferredWidth":320,"sidebarPreferredWidth":420}'],
    [archiveKey,'{"height":600,"paneWidth":null,"shelfCapacity":0,"liftEndMs":800,"positions":{"count":{"x":-1,"y":2},"ruler":{"x":"0.1","y":0.2}}}'],
    ['allfold.browser-services-width','460'],
  ]);
  const debug=visualFixture(storage);
  assert.deepEqual({...debug.values('workbench')},{railWidth:48,flyoutPreferredWidth:280,sidebarPreferredWidth:420});
  assert.equal(debug.values('archive').height,null);
  assert.equal(debug.values('archive').liftEndMs,180);
  assert.equal(debug.values('archive').positions.count,null);
  assert.deepEqual(JSON.parse(storage.get(snapshotKey)),{version:1,overrides:{
    'workbench.railWidth':60,'workbench.flyoutPreferredWidth':320,'archive.height':600,'archive.liftEndMs':800,
    'archive.totalDurationMs':801,'archive.positions.count':{x:0,y:1},
  }});
  debug.setEnabled(true);
  assert.equal(debug.values('archive').height,600);
  assert.equal(debug.values('archive').paneWidth,null);
  assert.equal(debug.values('archive').shelfCapacity,15);
  assert.equal(debug.values('archive').totalDurationMs,801);
  assert.deepEqual({...debug.values('archive').positions.count},{x:0,y:1});
  assert.equal(debug.values('archive').positions.ruler,null);
  assert.equal(storage.get('allfold.browser-services-width'),'460');
  storage.set(snapshotKey,'{"version":1,"overrides":{}}');
  const empty=visualFixture(storage);
  empty.setEnabled(true);
  assert.equal(empty.values('archive').height,null);
  assert.deepEqual({...empty.values('workbench')},{railWidth:48,flyoutPreferredWidth:280,sidebarPreferredWidth:420});
  assert.equal(empty.status().dirty,false);
  assert.equal(storage.get(snapshotKey),'{"version":1,"overrides":{}}');
});
test('invalid fields, unreadable storage and failed writes keep accepted values and the last successful baseline',()=>{
  const storage=new Map([
    [layoutKey,'{"sidebarPreferredWidth":1,"railWidth":"60"}'],
    [archiveKey,'{"height":600}'],
    [snapshotKey,'{"version":1,"overrides":{"workbench.sidebarPreferredWidth":"500","archive.height":-1,"archive.liftEndMs":900,"archive.totalDurationMs":110,"archive.positions.count":{"x":2,"y":0.25},"unknown":"ignored"}}'],
  ]);
  const blocked={};
  const debug=visualFixture(storage,blocked);
  debug.setEnabled(true);
  assert.equal(debug.values('workbench').sidebarPreferredWidth,320);
  assert.equal(debug.values('archive').height,null);
  assert.deepEqual({...debug.values('archive').positions.count},{x:1,y:0.25});
  assert.equal(debug.values('archive').totalDurationMs,901);
  const baseline=storage.get(snapshotKey);
  debug.update({'archive.height':450});
  blocked.write=true;
  assert.equal(debug.save(),false);
  assert.equal(debug.status().dirty,true);
  assert.ok(debug.status().error);
  assert.equal(debug.values('archive').height,450);
  assert.equal(storage.get(snapshotKey),baseline);
  debug.revert();
  assert.equal(debug.values('archive').height,null);
  assert.equal(debug.values('archive').totalDurationMs,901);
  storage.set(snapshotKey,'broken');
  const broken=visualFixture(storage);
  broken.setEnabled(true);
  assert.equal(broken.values('archive').height,null);
  assert.ok(broken.status().error);
  const unreadable=visualFixture(storage,{read:true});
  assert.equal(unreadable.values('archive').height,null);
  assert.ok(unreadable.status().error);
  const migrationStorage=new Map([[archiveKey,'{"height":610}'],[layoutKey,'{"railWidth":60,"sidebarPreferredWidth":420}']]);
  const migrationBlocked={write:true};
  const migration=visualFixture(migrationStorage,migrationBlocked);
  migration.setEnabled(true);
  assert.equal(migration.values('archive').height,610);
  assert.equal(migration.status().dirty,true);
  assert.ok(migration.status().error);
  assert.equal(migrationStorage.get(archiveKey),'{"height":610}');
  assert.equal(migrationStorage.has(snapshotKey),false);
  migrationBlocked.write=false;
  migration.setEnabled(false);
  migration.setSidebarPreference(450);
  const migrated=visualFixture(migrationStorage);
  migrated.setEnabled(true);
  assert.equal(migrated.values('workbench').railWidth,60);
  assert.equal(migrated.values('workbench').sidebarPreferredWidth,450);
});
test('Sidebar preference writes preserve unread legacy layout until the developer fields can migrate',()=>{
  const legacy='{"railWidth":70,"flyoutPreferredWidth":410,"sidebarPreferredWidth":350}';
  const storage=new Map([[layoutKey,legacy]]);
  const blocked={readKey:layoutKey};
  const debug=visualFixture(storage,blocked);
  debug.setSidebarPreference(390);
  assert.equal(debug.values('workbench').sidebarPreferredWidth,390);
  assert.equal(storage.get(layoutKey),legacy);
  assert.match(debug.status().error,/Sidebar 偏好保存失败/);
  delete blocked.readKey;
  debug.setSidebarPreference(390);
  assert.deepEqual(JSON.parse(storage.get(layoutKey)),{railWidth:70,flyoutPreferredWidth:410,sidebarPreferredWidth:390});
  const reloaded=visualFixture(storage);
  reloaded.setEnabled(true);
  assert.deepEqual({...reloaded.values('workbench')},{railWidth:70,flyoutPreferredWidth:410,sidebarPreferredWidth:390});
});
test('Archive timing updates publish one consistent value per input and a separate finish; position/default updates remain typed',()=>{
  const debug=visualFixture();
  debug.setEnabled(true);
  const archive=debug.values.bind(null,'archive');
  const events=[];
  debug.subscribe('archive',event=>events.push([event.phase,event.changed,archive().liftEndMs,archive().totalDurationMs]));
  debug.update({'archive.liftEndMs':800},'input');
  debug.finish(['archive.liftEndMs']);
  assert.deepEqual(events,[['input',true,800,801],['finish',false,800,801]]);
  const position={x:0.5,y:0.75};
  debug.update({'archive.height':300,'archive.positions.ruler':position});
  position.x=1;
  assert.equal(archive().positions.ruler.x,0.5);
  assert.equal(Object.isFrozen(archive().positions.ruler),true);
  assert.equal(debug.update({'archive.height':0,'archive.liftEndMs':'500'}),false);
  assert.equal(archive().height,300);
  assert.equal(archive().liftEndMs,800);
  debug.update({'archive.height':null,'archive.positions.ruler':null});
  assert.equal(archive().height,null);
  assert.equal(archive().positions.ruler,null);
});
test('one continuous timing edit restores the whole sparse pair through one Undo and Redo',()=>{
  const debug=visualFixture();
  debug.setEnabled(true);
  const archive=()=>debug.values('archive'),lift='archive.liftEndMs',total='archive.totalDurationMs';
  const finished=[];
  debug.subscribe('archive',({ids,phase,changed})=>{
    if(phase==='finish')finished.push({ids:[...ids],changed,values:[archive().liftEndMs,archive().totalDurationMs]});
  });
  const edit=debug.begin();
  for(const value of [550,650,720])assert.equal(debug.update({[lift]:value},'input',edit),true);
  assert.deepEqual([archive().liftEndMs,archive().totalDurationMs],[720,721]);
  assert.equal(debug.status().canUndo,true);
  debug.finish([lift],edit);
  debug.finish([lift],edit);
  assert.deepEqual(finished,[{ids:[lift,total],changed:false,values:[720,721]}]);
  assert.equal(debug.undo(),true);
  assert.equal(debug.hasOverride(lift),false);
  assert.equal(debug.hasOverride(total),false);
  assert.deepEqual(finished.at(-1),{ids:[lift,total],changed:true,values:[180,600]});
  assert.equal(debug.status().canUndo,false);
  assert.equal(debug.status().canRedo,true);
  assert.equal(debug.redo(),true);
  assert.equal(debug.hasOverride(lift),true);
  assert.equal(debug.hasOverride(total),true);
  assert.deepEqual(finished.at(-1),{ids:[lift,total],changed:true,values:[720,721]});
});
test('Save leaves visual history intact and Undo restores explicit defaults, Auto, positions and inheritance',()=>{
  const storage=new Map([[layoutKey,'{"sidebarPreferredWidth":420}'],[modeKey,'true']]);
  const debug=visualFixture(storage),sidebar='workbench.sidebarPreferredWidth',count='archive.positions.count',height='archive.height';
  debug.update({[sidebar]:320,[count]:{x:0.25,y:0.75},[height]:480});
  assert.equal(debug.save(),true);
  const baseline=storage.get(snapshotKey);
  debug.defaults();
  assert.equal(debug.hasOverride(count),true);
  assert.equal(debug.values('archive').positions.count,null);
  assert.equal(debug.hasOverride(height),true);
  assert.equal(debug.values('archive').height,null);
  assert.equal(debug.undo(),true);
  assert.deepEqual({...debug.values('archive').positions.count},{x:0.25,y:0.75});
  assert.equal(debug.values('archive').height,480);
  assert.equal(debug.status().dirty,false);
  assert.equal(debug.redo(),true);
  debug.inherit(sidebar);
  assert.equal(debug.hasOverride(sidebar),false);
  assert.equal(debug.values('workbench').sidebarPreferredWidth,420);
  assert.equal(debug.undo(),true);
  assert.equal(debug.hasOverride(sidebar),true);
  assert.equal(debug.values('workbench').sidebarPreferredWidth,320);
  debug.revert();
  assert.equal(debug.status().dirty,false);
  assert.equal(debug.undo(),true);
  assert.equal(debug.values('archive').positions.count,null);
  assert.equal(debug.status().dirty,true);
  assert.equal(storage.get(snapshotKey),baseline);
  assert.equal(storage.get(layoutKey),'{"sidebarPreferredWidth":420}');
  const reloaded=visualFixture(storage);
  assert.equal(reloaded.values('workbench').sidebarPreferredWidth,320);
  assert.deepEqual({...reloaded.values('archive').positions.count},{x:0.25,y:0.75});
  assert.equal(reloaded.status().canUndo,false);
  assert.equal(reloaded.status().canRedo,false);
});
test('only a new sparse change branches history and interruption ends the active edit',()=>{
  const panelShift='archive.panelShift',height='archive.height',debug=visualFixture();
  debug.setEnabled(true);
  debug.update({[panelShift]:12});
  debug.update({[panelShift]:25});
  debug.undo();
  assert.equal(debug.update({[panelShift]:-1}),false);
  assert.equal(debug.update({[panelShift]:12}),true);
  assert.equal(debug.update({}),true);
  const noChange=debug.begin();
  debug.update({[panelShift]:20},'input',noChange);
  assert.equal(debug.status().canRedo,false);
  debug.update({[panelShift]:12},'input',noChange);
  debug.finish([panelShift],noChange);
  assert.equal(debug.status().canRedo,true);
  const interrupted=debug.begin();
  debug.update({[height]:null},'input',interrupted);
  debug.setEnabled(false);
  assert.equal(debug.setSidebarPreference(410),true);
  debug.setEnabled(true);
  assert.equal(debug.hasOverride(height),true);
  assert.equal(debug.values('workbench').sidebarPreferredWidth,410);
  assert.equal(debug.status().canRedo,false);
  assert.equal(debug.update({[height]:460},'input',interrupted),false);
  assert.equal(debug.undo(),true);
  assert.equal(debug.hasOverride(height),false);
  assert.equal(debug.undo(),true);
  assert.equal(debug.hasOverride(panelShift),false);
  assert.equal(debug.status().canUndo,false);
});
test('Shelf capacity finishes once even when a later operation interrupted its preview',()=>{
  const cap='archive.shelfCapacity',debug=visualFixture();
  debug.setEnabled(true);
  const finished=[];
  debug.subscribe('archive',({phase,ids})=>{
    if(phase==='finish' && ids.includes(cap))finished.push(debug.values('archive').shelfCapacity);
  });
  const first=debug.begin();
  debug.update({[cap]:16},'input',first);
  const later=debug.begin();
  assert.equal(debug.update({[cap]:0},'input',later),false);
  assert.deepEqual(finished,[]);
  debug.update({[cap]:17},'input',later);
  debug.finish([cap],first);
  debug.finish([cap],later);
  assert.deepEqual(finished,[16,17]);
  debug.undo();
  assert.deepEqual(finished,[16,17,16]);
});
