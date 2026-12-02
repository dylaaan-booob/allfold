'use strict';
const {readFileSync}=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const {test}=require('node:test');

const source=readFileSync(new URL('../../frontend/ui/business-state.js','file://'+__filename),'utf8');
const apiSource=readFileSync(new URL('../../frontend/ui/api.js','file://'+__filename),'utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));

function page() {
  const window=new EventTarget(), requests=[], timers=new Map(), sockets=[];
  window.location={href:'http://127.0.0.1:18767/'};
  class Socket extends EventTarget {
    constructor(url){super();this.url=url.href;this.outbound=[];sockets.push(this);}
    send(text){this.outbound.push(JSON.parse(text));}
    close(){this.closed=true;this.dispatchEvent(new Event('close'));}
    frame(value){this.dispatchEvent(new MessageEvent('message',{data:JSON.stringify(value)}));}
    ready(stream='first',context=0,sequence=0){
      this.dispatchEvent(new Event('open'));this.frame({type:'ready',stream,context,sequence});
    }
    changed(sequence,changes,context=0,stream='first'){
      this.frame({type:'changed',stream,context,sequence,changes});
    }
  }
  let id=0;
  const allfoldUI={request(path,body,options){
    if(path==='/api/business/bootstrap')return Promise.resolve({token:'ui-token'});
    assert.equal(body,undefined,'subscription cannot replay a command');
    return new Promise((resolve,reject)=>requests.push({path,options,resolve,reject}));
  }};
  vm.runInNewContext(source,{window,allfoldUI,WebSocket:Socket,URL,Event,CustomEvent,AbortController,queueMicrotask,
    setTimeout(callback,delay){timers.set(++id,{callback,delay});return id;},
    clearTimeout(id){timers.delete(id);}});
  const state=window.businessState;
  const next=path=>{
    const index=requests.findIndex(request=>request.path===path);
    assert.notEqual(index,-1,'expected read of '+path);
    return requests.splice(index,1)[0];
  };
  const onlyTimer=()=>{
    assert.equal(timers.size,1);
    const [[id,timer]]=timers;
    timers.delete(id);timer.callback();return timer.delay;
  };
  function lifecycle(name,persisted) {
    const event=new Event(name);
    Object.defineProperty(event,'persisted',{value:persisted});
    window.dispatchEvent(event);
  }
  return {state,requests,sockets,next,onlyTimer,lifecycle,allfoldUI,timers};
}

test('one authenticated boundary shares Run reads, coalesces changes, and keeps domains independent',async()=>{
  const fixture=page(),{state,requests,sockets,next}=fixture;
  const run=[], settingsRun=[], login=[];
  state.watch('run',value=>run.push(value));
  state.watch('run',value=>settingsRun.push(value));
  state.watch('login',value=>login.push(value));
  await flush();
  assert.equal(sockets.length,1);
  assert.equal(sockets[0].url,'ws://127.0.0.1:18767/api/business/ws');
  assert.deepEqual(requests,[]);
  const socket=sockets[0];socket.ready();
  assert.deepEqual(socket.outbound,[{type:'auth',token:'ui-token'}]);
  await flush();
  const oldRun=next('/api/ui/run'),firstLogin=next('/api/login/state');
  for(let sequence=10;sequence<110;sequence+=3)socket.changed(sequence,[{domain:'run'}]);
  firstLogin.resolve('prepared');
  oldRun.resolve('initial-run');
  await flush();
  assert.deepEqual(run,['initial-run']);
  assert.deepEqual(login,['prepared']);
  next('/api/ui/run').resolve('current-run');
  await flush();
  assert.deepEqual(run,['initial-run','current-run']);
  assert.deepEqual(settingsRun,run);
  const late=[];state.watch('run',value=>late.push(value))();
  assert.deepEqual(late,['current-run']);
  socket.changed(12,[{domain:'run'}]);
  await flush();
  assert.deepEqual(requests,[]);
  fixture.lifecycle('pagehide',false);
  assert.equal(fixture.timers.size,0);
});

test('consecutive handshakes back off to the cap and authenticated readiness resets the delay',async()=>{
  const {sockets,onlyTimer,lifecycle}=page();
  for(const delay of [250,500,1000,2000,4000,8000,8000]){
    await flush();
    const socket=sockets.at(-1);
    socket.dispatchEvent(new Event('open'));
    socket.close();
    assert.equal(onlyTimer(),delay);
  }
  await flush();
  sockets.at(-1).ready();
  sockets.at(-1).close();
  assert.equal(onlyTimer(),250);
  lifecycle('pagehide',false);
});

test('hidden history, late reads, context receipts, and reconnect catch up without commands',async()=>{
  const fixture=page(),{state,requests,sockets,next}=fixture;
  let visible=false;
  const history=[], run=[], structural=[];
  state.watch('run',value=>run.push(value));
  state.watch('history',value=>history.push(value),{active:()=>visible});
  state.onChange('workspace-structure',event=>structural.push(event.reason));
  await flush();
  sockets[0].ready();
  await flush();
  assert.equal(requests.length,1);
  const oldRun=next('/api/ui/run');
  sockets[0].changed(1,[{domain:'history'}]);
  await flush();
  assert.equal(requests.length,0);
  visible=true;
  state.activate('history');
  await flush();
  const oldHistory=next('/api/history');
  assert.equal(state.observeContext('first.1'),true);
  assert.equal(oldRun.options.signal.aborted,true);
  await flush();
  const newRun=next('/api/ui/run'),newHistory=next('/api/history');
  sockets[0].frame({type:'resync',reason:'context',stream:'first',context:1,sequence:3});
  oldRun.resolve('old workspace');oldHistory.resolve('old history');
  newRun.resolve('new workspace');newHistory.resolve('new history');
  await flush();
  assert.deepEqual(run,[null,'new workspace']);
  assert.deepEqual(history,[null,'new history']);
  assert.deepEqual(structural,['context']);
  sockets[0].close();
  assert.equal(fixture.onlyTimer(),250);
  await flush();
  assert.equal(sockets.length,2);
  sockets[0].changed(10000,[{domain:'run'}],1);
  sockets[1].ready('restarted',0);
  await flush();
  next('/api/ui/run').resolve('offline completion');
  next('/api/history').resolve('recovered history');
  await flush();
  assert.equal(run.at(-1),'offline completion');
  assert.equal(history.at(-1),'recovered history');
  assert.deepEqual(structural,['context','reconnect']);
  assert.deepEqual(requests,[]);
  fixture.lifecycle('pagehide',true);
  assert.equal(sockets[1].closed,true);
  fixture.lifecycle('pageshow',true);
  await flush();
  assert.equal(sockets.length,3);
  fixture.lifecycle('pagehide',false);
});

test('Library configuration and covers resync independently of Workspace Paper updates',async()=>{
  const fixture=page(),{state,requests,sockets,next}=fixture;
  const library=[],covers=[],papers=[];
  state.watch('library',value=>library.push(value));
  state.onChange('library-cover-image',event=>covers.push(...event.resources));
  state.onChange('paper',event=>papers.push(...event.resources));
  await flush();
  const socket=sockets[0];socket.ready();
  await flush();
  next('/api/ui/library').resolve('initial Library');
  socket.changed(1,[{domain:'paper',resource:'paper-1'}]);
  await flush();
  assert.deepEqual(papers,['paper-1']);
  assert.deepEqual(covers,[]);
  assert.deepEqual(requests,[]);

  socket.changed(2,[{domain:'library'},{domain:'library-cover-image',resource:'journal-1'}]);
  await flush();
  const previous=next('/api/ui/library');
  assert.deepEqual(covers,['journal-1']);
  assert.deepEqual(papers,['paper-1']);

  assert.equal(state.observeContext('first.1'),true);
  assert.equal(previous.options.signal.aborted,true);
  await flush();
  previous.resolve('obsolete Library');
  next('/api/ui/library').resolve('current Library');
  await flush();
  assert.deepEqual(library,['initial Library',null,'current Library']);
  assert.deepEqual(requests,[]);
  fixture.lifecycle('pagehide',false);
});

test('a lost terminal read retries once and reopening can retry an earlier failed snapshot',async()=>{
  const fixture=page(),{state,requests,sockets,next}=fixture;
  let visible=true;
  const run=[],history=[];
  state.watch('run',(value,meta)=>run.push(meta?.error?.message || value));
  state.watch('history',(value,meta)=>history.push(meta?.error?.message || value),{active:()=>visible});
  await flush();
  const socket=sockets[0];socket.ready();
  await flush();
  next('/api/ui/run').resolve('running');
  next('/api/history').reject(new Error('History unavailable'));
  await flush();
  assert.deepEqual(history,['History unavailable']);
  socket.changed(1,[{domain:'run'}]);
  await flush();
  next('/api/ui/run').reject(Object.assign(new Error('Lost HTTP request'),{retryable:true}));
  await flush();
  next('/api/ui/run').resolve('finished');
  await flush();
  assert.deepEqual(run,['running','finished']);
  assert.deepEqual(requests,[]);
  visible=false;state.activate('history');
  await flush();assert.deepEqual(requests,[]);
  visible=true;state.activate('history');
  await flush();next('/api/history').resolve('current history');
  await flush();assert.deepEqual(history,['History unavailable','current history']);
  fixture.lifecycle('pagehide',false);
});

test('an unreadable success or server error body can recover through a fresh snapshot request',async()=>{
  for(const status of [200,500]) {
    const window={},document={getElementById:()=>({addEventListener(){}})};
    vm.runInNewContext(apiSource,{window,document,fetch:async()=>new Response('invalid JSON',{status})});
    await assert.rejects(window.allfoldUI.request('/api/ui/run'),error=>error.retryable===true);
  }
});

test('Library reads send a configuration stamp and discard responses from the previous context',async()=>{
  let context='fixture.4',release,sent;
  const window={businessState:{
    currentContext:()=>context,currentGeneration:()=>Number(context.at(-1)),
    observeContext:value=>value===context,
  }},document={getElementById:()=>({addEventListener(){}})};
  vm.runInNewContext(apiSource,{window,document,fetch:async(path,{headers})=>{
    sent={path,stamp:headers['X-Allfold-State-Context']};
    return new Promise(resolve=>{release=resolve;});
  }});
  const result=window.allfoldUI.request('/api/ui/library/covers/0000-0001/detail');
  context='fixture.5';
  release(new Response('{"cover":{"state":"Uploaded"}}',{headers:{'X-Allfold-State-Context':'fixture.4'}}));
  await assert.rejects(result,error=>error.stale===true);
  assert.deepEqual(sent,{path:'/api/ui/library/covers/0000-0001/detail',stamp:'fixture.4'});
});
