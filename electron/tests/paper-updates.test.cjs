'use strict';
const test=require('node:test'), assert=require('node:assert/strict');
const {readFileSync}=require('node:fs'), vm=require('node:vm');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const root=new URL('../../frontend/ui/','file://'+__filename);
function renderer({workspace='library',paperIds=[]}={}) {
  const window=new EventTarget(), listeners=new Map(), calls=[], reports=[], applied=[];
  let connected=true;
  window.businessState={
    whenReady:()=>Promise.resolve(), connected:()=>connected,
    onChange(name,callback){listeners.set(name,callback);},
  };
  window.paperStore={*ids(){yield* paperIds;},onConflict(){}};
  const uiNext={libraryIdentity:undefined,request(path,body,{signal}) {
    assert.equal(body,undefined);
    const query=new URL(path,'http://127.0.0.1').searchParams;
    return deferred({workspace:query.get('workspace_id'),ids:query.getAll('paper_id'),signal});
  }};
  function deferred(values) {
    return new Promise((resolve,reject)=>calls.push({...values,resolve,reject}));
  }
  vm.runInNewContext(readFileSync(new URL('paper-updates.js',root),'utf8'),{window,uiNext,URLSearchParams,AbortController,queueMicrotask});
  const updates=window.createPaperUpdates({
    async sync(_selection,signal){
      const value=await deferred({full:true,signal});
      if(!signal.aborted)uiNext.libraryIdentity=value;
    },
    apply:value=>applied.push(value),report:error=>reports.push(error.message),
  });
  return {updates,window,uiNext,calls,applied,reports,
    async initialized(){const start=updates.initialize();await flush();calls.shift().resolve(workspace);await start;},
    notify:(name,resources=[],reason='change')=>listeners.get(name)({resources,reason,resync:reason!=='change' || !resources.length}),
    connected(value){connected=value;window.dispatchEvent(new CustomEvent('business-connection',{detail:{connected}}));},
  };
}

test('initial and in-flight invalidations are coalesced without losing the second change',async()=>{
  const page=renderer(),{calls,applied}=page;
  page.notify('paper',['a','a']);
  const started=page.initialized();await started;await flush();
  const first=calls.shift();assert.deepEqual(first.ids,['a']);
  page.notify('paper',['a','b','b']);
  first.resolve('first');await flush();
  const second=calls.shift();assert.deepEqual(second.ids,['a','b']);second.resolve('next');
  await page.updates.drain();
  page.window.dispatchEvent(new Event('focus'));await flush();
  assert.equal(calls.length,0);assert.deepEqual(applied,['first','next']);
});

test('the first database identity arrives during Run, then ordinary completions only drain Paper work',async()=>{
  const page=renderer({workspace:null}),{calls,updates}=page;
  await page.initialized();
  page.notify('workspace-structure',['library-initialized']);page.notify('paper',['created']);
  await flush();assert.equal(calls.length,1);assert.equal(calls[0].full,true);
  calls.shift().resolve('library');await flush();
  const batch=calls.shift();assert.deepEqual(batch.ids,['created']);batch.resolve('created');
  await updates.drain();page.notify('workspace-structure',['library-initialized']);
  await updates.drain();assert.equal(calls.length,0);
});

test('shared availability reads at most 64 IDs at a time and skips a full query',async()=>{
  const ids=Array.from({length:140},(_,index)=>'id-'+index);
  const page=renderer({paperIds:ids}),{calls}=page;await page.initialized();
  page.notify('paper-availability');
  for(const expected of [ids.slice(0,64),ids.slice(64,128),ids.slice(128)]){
    await flush();const request=calls.shift();assert.deepEqual(request.ids,expected);request.resolve(expected);
  }
  await page.updates.drain();assert.equal(calls.length,0);
});

test('a failed batch remains pending, retries once and recovers on focus without blanking the Store',async()=>{
  const page=renderer(),{calls,reports,applied}=page;await page.initialized();page.notify('paper',['a']);
  for(let index=0;index<2;index++){
    await flush();calls.shift().reject(Object.assign(new Error('unavailable'),{retryable:true}));
  }
  await flush();assert.equal(calls.length,0);assert.deepEqual(reports,['unavailable']);assert.deepEqual(applied,[]);
  page.notify('paper',['a','b']);await flush();assert.equal(calls.length,0);
  page.window.dispatchEvent(new Event('focus'));await flush();
  const resumed=calls.shift();assert.deepEqual(resumed.ids,['a','b']);resumed.resolve('available');
  await page.updates.drain();assert.deepEqual(applied,['available']);
});

test('overflow and reconnect merge into a single complete read with subsequent in-flight hints preserved',async()=>{
  const page=renderer(),{calls,applied}=page;await page.initialized();page.notify('paper',['old']);await flush();
  const old=calls.shift();page.connected(false);page.connected(true);
  for(const domain of ['paper','paper-availability','workspace-structure'])page.notify(domain,[],'reconnect');
  await flush();assert.equal(old.signal.aborted,true);assert.equal(calls.length,1);
  const snapshot=calls.shift();assert.equal(snapshot.full,true);
  page.notify('paper',['new']);old.resolve('late');snapshot.resolve('library');await flush();
  const batch=calls.shift();assert.deepEqual(batch.ids,['new']);batch.resolve('new');
  await page.updates.drain();assert.deepEqual(applied,['new']);assert.equal(calls.length,0);
});

test('a local queue overflow recovers once and retains an ID invalidated during that full read',async()=>{
  const page=renderer(),{calls,applied}=page;await page.initialized();
  page.notify('paper',Array.from({length:257},(_,index)=>'id-'+index));
  await flush();assert.equal(calls.length,1);
  const full=calls.shift();assert.equal(full.full,true);
  page.notify('paper',['during']);full.resolve('library');await flush();
  const caughtUp=calls.shift();assert.deepEqual(caughtUp.ids,['during']);caughtUp.resolve('current');
  await page.updates.drain();assert.deepEqual(applied,['current']);assert.equal(calls.length,0);
});

test('a disconnected initial read stays unready until the new connection establishes the Workspace',async()=>{
  const page=renderer(),{calls,updates}=page;
  let ready=false;
  const initialized=updates.initialize().then(()=>{ready=true;});
  await flush();const first=calls.shift();page.connected(false);first.resolve('retired');await flush();
  assert.equal(ready,false);assert.equal(first.signal.aborted,true);
  page.connected(true);page.notify('workspace-structure',[],'reconnect');await flush();
  assert.equal(calls.length,1);calls.shift().resolve('current');await initialized;
  assert.equal(page.uiNext.libraryIdentity,'current');
});
