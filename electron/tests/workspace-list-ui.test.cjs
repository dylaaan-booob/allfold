'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {taskUI}=require('./task-ui-fixture.cjs');
const first={key:'journal-1',name:'First Journal'},second={key:'journal-2',name:'Second Journal'};
const unassigned={key:'unassigned',name:'Unassigned'};
const items=f=>f.get('list-index').children;
const rowIds=f=>items(f).map(row=>row.dataset.indexId);
const selection=f=>f.get('paper-detail').dataset.paperId;
const changeSource=async(f,id)=>{const input=f.get('list-source-filter');input.value=id;await input.emit('change');};
const request=async()=>{throw Error('LIST has no direct workflow reads');};
function entry(id,status,journal=first,title=id){return {paper:{id,status,title,identity_label:'pmid: 1234'},journal};}

test('the Candidate Index opens Papers across followed sources and includes identity fallback',async()=>{
 const papers=[entry('paper-a','candidate'),entry('paper-b','candidate',second,null)];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,request});
 assert.deepEqual(rowIds(f),['paper-a','paper-b']);
 assert.match(items(f)[1].textContent,/pmid: 1234/);
 await items(f)[1].emit('click');
 assert.equal(selection(f),'paper-b');
 assert.equal(items(f)[1].getAttribute('aria-current'),'true');
});

test('LIST opens identity-only Downloaded and Trash entries with no independent reads or timers',async()=>{
 const papers=['downloaded','trash'].map(status=>entry(status+'-identity',status,unassigned,null));
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,request});
 for(const status of ['downloaded','trash']){
   await f.get('list-'+status).emit('click');
   assert.equal(f.get('list-view').dataset.status,status);
   assert.deepEqual(rowIds(f),[status+'-identity']);
   assert.equal(items(f)[0].textContent,'01pmid: 1234');
   await items(f)[0].emit('click');
   assert.equal(selection(f),status+'-identity');
 }
 await f.tick();assert.equal(f.calls.length,0);
});

test('the selected source filters all statuses, and an empty followed source can be cleared explicitly',async()=>{
 const papers=[entry('a','candidate'),entry('b','candidate',unassigned),entry('c','downloaded',unassigned),entry('d','trash',unassigned)];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,sources:[first,second],request});
 assert.deepEqual(f.get('list-source-filter').children.map(option=>option.value),['',first.key,second.key,'unassigned']);
 await changeSource(f,first.key);
 assert.equal(selection(f),'a');
 await changeSource(f,second.key);
 assert.equal(selection(f),undefined);
 assert.deepEqual(rowIds(f),[]);
 assert.equal(f.get('list-clear-source').hidden,false);
 await f.window.emit('workspace-data-changed');
 assert.equal(f.get('list-source-filter').value,second.key);
 await f.get('list-clear-source').emit('click');
 assert.equal(f.get('list-source-filter').value,'');
 assert.deepEqual(rowIds(f),['a','b']);
 await changeSource(f,'unassigned');
 assert.deepEqual(rowIds(f),['b']);
 await f.get('list-downloaded').emit('click');
 assert.equal(f.get('list-source-filter').value,'unassigned');
 assert.deepEqual(rowIds(f),['c']);
 await f.get('list-trash').emit('click');
 assert.deepEqual(rowIds(f),['d']);
});

test('an unchanged LIST Paper update keeps the selected row and Reader position',async()=>{
 const f=await taskUI('workspace-list.js',{page:'workspace',request});
 const row=items(f)[0];
 f.get('paper-detail').scrollTop=240;
 await f.window.emit('workspace-data-changed');
 assert.equal(items(f)[0],row);
 assert.equal(selection(f),'paper-1');
 assert.equal(f.get('paper-detail').scrollTop,240);
 assert.equal(f.get('list-reader').hidden,false);
});

test('Reader follows a selected Paper into its current status and source, then clears when it becomes invisible',async()=>{
 const chosen=entry('chosen','candidate');
 const papers=[chosen,entry('other','downloaded',unassigned)];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,sources:[first,second],request});
 await changeSource(f,first.key);
 assert.equal(selection(f),'chosen');
 chosen.paper.status='downloaded';chosen.journal=second;
 await f.window.emit('workspace-data-changed');
 assert.equal(f.get('list-view').dataset.status,'downloaded');
 assert.equal(f.get('list-source-filter').value,second.key);
 assert.deepEqual(rowIds(f),['chosen']);
 chosen.journal=unassigned;
 await f.window.emit('workspace-data-changed');
 assert.equal(f.get('list-source-filter').value,'unassigned');
 assert.equal(selection(f),'chosen');
 chosen.paper.status=null;
 await f.window.emit('workspace-data-changed');
 assert.equal(selection(f),undefined);
 assert.deepEqual(rowIds(f),['other']);
 assert.equal(f.get('list-reader').hidden,true);
});

test('Reader keys retain the current Paper and the stepper wraps through filtered results',async()=>{
 const papers=[entry('a','candidate'),entry('b','candidate',second),entry('c','candidate')];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,request});
 await changeSource(f,first.key);
 assert.deepEqual(rowIds(f),['a','c']);
 await f.get('next-paper').emit('click');
 assert.equal(selection(f),'c');
 f.document.dispatchEvent({type:'keydown',key:'ArrowRight',target:f.get('paper-detail'),preventDefault(){},stopPropagation(){}});
 assert.equal(selection(f),'c');
 await f.get('next-paper').emit('click');
 assert.equal(selection(f),'a');
 await f.get('previous-paper').emit('click');
 assert.equal(selection(f),'c');
});

test('Paper lookup returns from Library and reveals the target’s current status and source',async()=>{
 const papers=[entry('candidate-1','candidate'),entry('downloaded-1','downloaded',second),entry('trash-1','trash',unassigned)];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,request});
 await changeSource(f,first.key);
 f.setPage('library');
 assert.equal(f.window.workspaceList.openPaper('downloaded-1'),true);
 assert.equal(f.page(),'workspace');
 assert.equal(f.get('list-view').dataset.status,'downloaded');
 assert.equal(f.get('list-source-filter').value,second.key);
 assert.equal(selection(f),'downloaded-1');
 assert.equal(f.window.workspaceList.openPaper('trash-1'),true);
 assert.equal(f.get('list-view').dataset.status,'trash');
 assert.deepEqual(rowIds(f),['trash-1']);
 assert.equal(selection(f),'trash-1');
});

test('a deep link waits for Workspace readiness and selects the actual Paper status',async()=>{
 const f=await taskUI('workspace-list.js',{page:'workspace',papers:[entry('trash-1','trash')],request,bridgeReady:false,
   initialLink:{view:'candidates',paper:'trash-1'}});
 assert.equal(selection(f),undefined);
 f.setBridgeReady(true);
 await f.window.emit('workspace-ready');
 assert.equal(f.get('list-view').dataset.status,'trash');
 assert.equal(selection(f),'trash-1');
});

test('a missing linked Paper clears selection and reports the missing target',async()=>{
 const f=await taskUI('workspace-list.js',{page:'workspace',request,initialLink:{view:'list',paper:'missing-1'}});
 assert.equal(selection(f),undefined);
 assert.deepEqual(rowIds(f),['paper-1']);
 assert.equal(f.get('list-empty').hidden,false);
 assert.match(f.get('list-empty').textContent,/Paper.*不在当前/);
 assert.match(f.calls.find(call=>call[0]==='notice')[1],/Paper.*不在当前/);
});
