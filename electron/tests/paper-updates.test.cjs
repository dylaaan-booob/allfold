'use strict';
const test=require('node:test'), assert=require('node:assert/strict');
const {readFileSync}=require('node:fs'), vm=require('node:vm');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const root=new URL('../../frontend/ui/','file://'+__filename);
function renderer({workspace='library',paperIds=[],servicePaperIds={}}={}) {
  const window=new EventTarget(), listeners=new Map(), calls=[], reports=[], applied=[], timers=new Map();
  let timerId=0;
  let connected=true;
  window.businessState={
    whenReady:()=>Promise.resolve(), connected:()=>connected,
    onChange(name,callback){listeners.set(name,callback);},
  };
  window.paperStore={*ids(){yield* paperIds;},*idsForService(id){yield* servicePaperIds[id] || [];},onConflict(){}};
  const allfoldUI={repositoryId:undefined,request(path,body,{signal}) {
    assert.equal(body,undefined);
    const query=new URL(path,'http://127.0.0.1').searchParams;
    return deferred({workspace:query.get('repository_id'),ids:query.getAll('paper_id'),signal});
  }};
  function deferred(values) {
    return new Promise((resolve,reject)=>calls.push({...values,resolve,reject}));
  }
  vm.runInNewContext(readFileSync(new URL('paper-updates.js',root),'utf8'),{window,allfoldUI,URLSearchParams,AbortController,queueMicrotask,
    setTimeout(callback,delay){timers.set(++timerId,{callback,delay});return timerId;},
    clearTimeout(id){timers.delete(id);},
  });
  const updates=window.createPaperUpdates({
    async sync(signal){
      const value=await deferred({full:true,signal});
      if(!signal.aborted)allfoldUI.repositoryId=value;
    },
    apply:value=>applied.push(value),report:error=>reports.push(error.message),
  });
  return {updates,window,allfoldUI,calls,applied,reports,timers,
    wakeRecovery(){const [id,timer]=[...timers][0];timers.delete(id);timer.callback();return timer.delay;},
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
  page.notify('workspace-structure',['papers-initialized']);page.notify('paper',['created']);
  await flush();assert.equal(calls.length,1);assert.equal(calls[0].full,true);
  calls.shift().resolve('library');await flush();
  const batch=calls.shift();assert.deepEqual(batch.ids,['created']);batch.resolve('created');
  await updates.drain();page.notify('workspace-structure',['papers-initialized']);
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
  assert.equal(page.allfoldUI.repositoryId,'current');
});

test('fresh hints recover a healthy but still focused connection with no periodic retries',async()=>{
  const page=renderer(),{calls,applied,timers}=page;await page.initialized();page.notify('paper',['a']);
  await flush();calls.shift().reject(new Error('temporarily unavailable'));await flush();
  assert.equal(timers.size,0);
  page.notify('paper',['a']);page.notify('paper',['b']);await flush();
  assert.equal(timers.size,1);assert.equal(calls.length,0);
  assert.ok(page.wakeRecovery()>0);await flush();
  const recovered=calls.shift();assert.deepEqual(recovered.ids,['a','b']);recovered.resolve('recovered');
  await page.updates.drain();assert.deepEqual(applied,['recovered']);assert.equal(timers.size,0);
});

test('disconnecting during Run confirmation keeps the handoff pending until a new snapshot',async()=>{
  const page=renderer(),{calls,updates,applied}=page;await page.initialized();page.notify('paper',['a']);await flush();
  const read=calls.shift(),pending=updates.drain();
  page.connected(false);read.resolve('old connection');
  await assert.rejects(pending,/重新同步/);assert.equal(read.signal.aborted,true);assert.deepEqual(applied,[]);
  page.connected(true);page.notify('workspace-structure',[],'reconnect');await flush();
  const resync=calls.shift();assert.equal(resync.full,true);
  const confirmed=updates.drain();resync.resolve('library');await confirmed;
  assert.equal(calls.length,0);
});

test('a Service readiness change reads only the Papers that depend on that Service',async()=>{
  const page=renderer({paperIds:['a','b','c'],servicePaperIds:{manual:['b']}}),{calls}=page;
  await page.initialized();page.notify('paper-availability',['manual']);await flush();
  const batch=calls.shift();assert.deepEqual(batch.ids,['b']);batch.resolve('eligible');
  await page.updates.drain();assert.equal(calls.length,0);
});

test('a final hint received during a failing batch triggers bounded recovery',async()=>{
  const page=renderer(),{calls,timers}=page;await page.initialized();page.notify('paper',['a']);await flush();
  const first=calls.shift();page.notify('paper',['b']);first.reject(new Error('temporarily unavailable'));
  await flush();assert.equal(timers.size,1);
  page.wakeRecovery();await flush();const next=calls.shift();
  assert.deepEqual(next.ids,['b','a']);next.resolve('confirmed');await page.updates.drain();
  assert.equal(timers.size,0);
});

test('Run confirmation waits for a replacement snapshot already running after overflow',async()=>{
  const page=renderer(),{calls,applied}=page;await page.initialized();page.notify('paper',['a']);await flush();
  const first=calls.shift();let confirmed=false;
  const handoff=page.updates.drain().then(()=>{confirmed=true;});
  page.notify('workspace-structure',[],'overflow');await flush();
  const replacement=calls.shift();assert.equal(replacement.full,true);
  assert.equal(first.signal.aborted,true);first.resolve('obsolete');
  await flush();assert.equal(confirmed,false);assert.deepEqual(applied,[]);
  replacement.resolve('library');await handoff;assert.equal(confirmed,true);
});

test('an explicit Workspace refresh confirms the complete read after a pending Paper batch',async()=>{
  const page=renderer(),{calls,updates}=page;
  await page.initialized();page.notify('paper',['a']);await flush();
  const first=calls.shift();
  let confirmed=false;
  const refresh=updates.synchronize().then(()=>{confirmed=true;});
  first.resolve('accepted Paper update');await flush();
  const snapshot=calls.shift();assert.equal(snapshot.full,true);
  assert.equal(confirmed,false);
  snapshot.resolve('library');await refresh;
  assert.equal(confirmed,true);
});
