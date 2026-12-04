'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
function fixture(){
  const requests=[];
  const node={addEventListener(){}};
  let generation=0;
  const businessState={currentGeneration:()=>generation,observeContext:stamp=>stamp==='stream.0'};
  const context={window:{businessState},document:{getElementById:()=>node},fetch:()=>new Promise(resolve=>requests.push((data,stamp='stream.0')=>resolve({ok:true,headers:{get:()=>stamp},json:async()=>data}))),URL,URLSearchParams,Error};
  for(const script of ['api.js','paper-store.js'])
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../../frontend/ui',script),'utf8'),context);
  return {api:context.window.allfoldUI,store:context.window.paperStore,requests,reconnect:()=>generation++};
}
const repository_id='library-a';
const paper=(id,revision,observation,fields={})=>({repository_id,id,revision,observation,...fields});
const batch=(revision,observation,papers=[],missing=[])=>({repository_id,revision,observation,papers,missing,sources:[]});

test('library revisions from concurrent requests do not order different Papers',async()=>{
  const {api,store,requests}=fixture();
  const initial=api.repository();requests.shift()(batch(1,1,[paper('a',1,1),paper('b',1,1)]));
  store.acceptSnapshot(await initial);
  const a=api.request('/api/papers?repository_id=library-a&paper_id=a');
  const b=api.request('/api/papers?repository_id=library-a&paper_id=b');
  requests[0](batch(5,5,[paper('a',3,5,{title:'A changed'})]));store.accept(await a);
  requests[1](batch(4,4,[paper('b',2,4,{title:'B changed'})]));store.accept(await b);
  assert.equal(store.get('a').title,'A changed');
  assert.equal(store.get('b').title,'B changed');
  assert.equal(store.accept(batch(3,3,[paper('a',2,3,{title:'Old A'})])).length,0);
});

test('a delayed full read preserves changes and inserts newer than its snapshot',()=>{
  const {store}=fixture();
  store.acceptSnapshot(batch(1,1,[paper('a',1,1),paper('b',1,1)]));
  const b=store.get('b');
  store.accept(batch(7,7,[paper('a',2,7,{title:'Latest Paper'}),paper('new',1,7)]));
  store.acceptSnapshot(batch(6,6,[paper('a',1,6,{title:'Earlier Paper'}),paper('b',1,6)]));
  assert.equal(store.get('a').title,'Latest Paper');
  assert.equal(store.get('new').id,'new');
  assert.equal(store.get('b'),b);
});

test('observed release at the same persistent revision supersedes unfinished progress',()=>{
  const {store}=fixture();
  store.acceptSnapshot(batch(1,1,[paper('a',1,1)]));
  for(const [observation,download] of [
    [4,{task_id:'old',active:true,progress_sequence:6,cancel_available:true}],
    [5,{task_id:'old',active:true,progress_sequence:6,cancel_available:false}],
    [8,{task_id:null,active:false,progress_sequence:0,status:'failed',reason:'storage-error'}],
    [6,{task_id:'old',active:true,progress_sequence:7}],
  ])store.accept(batch(1,observation,[paper('a',1,observation,{download})]));
  assert.equal(store.get('a').download.active,false);
  assert.equal(store.get('a').download.reason,'storage-error');
});

test('incomparable persisted and live data retain the coherent view and request a confirmation',()=>{
  const {store}=fixture(),conflicts=[];
  store.onConflict(id=>conflicts.push(id));
  store.acceptSnapshot(batch(8,8,[paper('a',3,8,{title:'New title'})]));
  store.accept(batch(7,9,[paper('a',2,9,{title:'Old title',occupancy:{any:false}})]));
  assert.equal(store.get('a').title,'New title');
  assert.equal(store.get('a').occupancy,undefined);
  assert.deepEqual(conflicts,['a']);
});

test('only explicit missing IDs are removed and an older result cannot put them back',()=>{
  const {store}=fixture();
  store.acceptSnapshot(batch(1,1,[paper('a',1,1),paper('hidden',1,1,{body_present:false})]));
  store.accept(batch(3,3,[],['a','missing']));
  store.accept(batch(2,2,[paper('a',1,2),paper('missing',1,2)]));
  assert.equal(store.get('a'),undefined);
  assert.equal(store.get('missing'),undefined);
  assert.equal(store.get('hidden').body_present,false);
});

test('an unrelated Paper update preserves missing-abstract authority and old-connection reads cannot enter the Store',async()=>{
  const {api,store,requests,reconnect}=fixture();
  const initial=api.repository();requests.shift()(batch(3,3,[paper('a',1,3),paper('b',1,3)]));store.acceptSnapshot(await initial);
  const paperRead=api.request('/api/papers?repository_id=library-a&paper_id=b');
  store.accept(batch(5,5,[paper('a',2,5)]));
  requests.shift()(batch(4,4,[paper('b',1,4,{abstract_revision:'captured-digest'})]));
  store.accept(await paperRead);
  assert.equal(store.get('b').abstract_revision,'captured-digest');
  const stale=api.request('/api/papers?repository_id=library-a&paper_id=b');
  reconnect();requests.shift()(batch(6,6,[paper('b',3,6)]));
  await assert.rejects(stale,error=>error.stale===true);
  assert.equal(store.get('b').revision,1);
});

test('a late successful command acknowledges the original operation independently of its projection',async()=>{
  const {api,store,requests,reconnect}=fixture();
  const initial=api.repository();requests.shift()(batch(3,3,[paper('a',1,3)]));store.acceptSnapshot(await initial);
  const save=api.request('/api/papers/a/abstract/input',{abstract:'Human draft'});
  store.accept(batch(5,5,[paper('a',3,5,{abstract:'New content'})]));
  requests.shift()({repository_id,revision:4,saved:true,paper:paper('a',2,4,{abstract:'Human draft'})});
  const saved=await save;
  assert.equal(saved.saved,true);
  store.accept(saved);
  assert.equal(store.get('a').abstract,'New content');
  const open=api.request('/api/papers/a/body/open',{});
  reconnect();requests.shift()({repository_id,revision:6,outcome:'opened',paper:paper('a',3,6)});
  const opened=await open;
  assert.equal(opened.outcome,'opened');
  assert.equal(opened.paper,undefined);
});

test('a prior Workspace read cannot replace the current identity',async()=>{
  const {api,requests}=fixture();
  const old=api.repository();api.resetRepository();const next=api.repository();
  requests[1]({...batch(0,0),repository_id:'library-b'});await next;
  requests[0]({repository_id,revision:99});await assert.rejects(old,error=>error.stale===true);
  assert.equal(api.repositoryId,'library-b');
});

test('an unreadable complete or incomplete batch response does not confirm Workspace or deletion',async()=>{
  const {api,store,requests}=fixture();
  const malformed=api.repository();requests.shift()({revision:1,papers:[]});
  await assert.rejects(malformed,error=>error.retryable===true);
  assert.equal(api.repositoryId,undefined);
  const initial=api.repository();requests.shift()(batch(1,1,[paper('a',1,1),paper('b',1,1)]));
  store.acceptSnapshot(await initial);
  const incomplete=api.request('/api/papers?repository_id=library-a&paper_id=a&paper_id=b');
  requests.shift()(batch(2,2,[],['a']));
  await assert.rejects(incomplete,error=>error.retryable===true);
  assert.equal(store.get('a').id,'a');
  assert.equal(store.get('b').id,'b');
});

test('an invalid source projection cannot bind a Workspace identity',async()=>{
  const {api,requests}=fixture();
  const broken=api.repository();
  requests.shift()({...batch(0,0),sources:[{key:'journal-a',name:'A'},{key:'journal-a',name:'Duplicate A'}]});
  await assert.rejects(broken,error=>error.retryable===true);
  assert.equal(api.repositoryId,undefined);
});

test('an aborted complete response cannot establish the Workspace identity',async()=>{
  const {api,requests}=fixture(),controller=new AbortController();
  const old=api.repository({signal:controller.signal});
  controller.abort();
  requests.shift()(batch(0,0));
  await assert.rejects(old,error=>error.stale===true);
  assert.equal(api.repositoryId,undefined);
});

test('the Service index follows accepted membership and drops confirmed missing Papers',()=>{
  const {store}=fixture();
  store.acceptSnapshot(batch(1,1,[paper('a',1,1,{access_service_ids:['manual']}),paper('b',1,1)]));
  assert.deepEqual([...store.idsForService('manual')],['a']);
  store.accept(batch(2,2,[paper('a',2,2,{access_service_ids:['other']})]));
  assert.deepEqual([...store.idsForService('manual')],[]);
  assert.deepEqual([...store.idsForService('other')],['a']);
  store.accept(batch(3,3,[],['a']));
  assert.deepEqual([...store.idsForService('other')],[]);
});
