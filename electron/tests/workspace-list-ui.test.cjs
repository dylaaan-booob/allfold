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
function entry(id,journal=first,title=id){return {paper:{id,title,identity_label:'pmid: 1234'},journal};}

test('Library Papers includes identity fallback and is available with no active Workspace',async()=>{
 const papers=[entry('paper-a'),entry('paper-b',second,null)];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,request});
 assert.deepEqual(rowIds(f),[]);
 assert.equal(f.get('list-new-workspace').hidden,false);
 f.window.workspaceNavigation.go('library',{section:'papers'});
 assert.deepEqual(rowIds(f),['paper-a','paper-b']);
 assert.match(items(f)[1].textContent,/pmid: 1234/);
 await items(f)[1].emit('click');
 assert.equal(selection(f),'paper-b');
 assert.equal(items(f)[1].getAttribute('aria-current'),'true');
});

test('a Workspace has its own membership and the shared Reader opens other Papers in Library',async()=>{
 const papers=[entry('first'),entry('shared',second),entry('third',second)];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,membership:['first','shared'],request});
 assert.deepEqual(rowIds(f),['first','shared']);
 await items(f)[1].emit('click');
 f.setMembership(['shared','third']);
 await f.window.emit('workspace-data-changed');
 assert.deepEqual(rowIds(f),['shared','third']);
 assert.equal(selection(f),'shared');
 assert.equal(f.window.workspaceList.openPaper('first'),true);
 assert.equal(f.page(),'library');
 assert.equal(f.window.researchWorkspaces.selectedId(),'fixture-workspace');
 assert.deepEqual(rowIds(f),['first','shared','third']);
 assert.equal(selection(f),'first');
 f.window.workspaceNavigation.go('workspace');
 assert.deepEqual(rowIds(f),['shared','third']);
 assert.equal(selection(f),'shared');
 await f.tick();assert.equal(f.calls.length,0);
});

test('source filtering applies to the selected Workspace and can be cleared explicitly',async()=>{
 const papers=[entry('a'),entry('b',unassigned),entry('c',second),entry('d',unassigned)];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,membership:['a','b','d'],request});
 assert.deepEqual(f.get('list-source-filter').children.map(option=>option.value),['',first.key,'unassigned']);
 await changeSource(f,first.key);
 await items(f)[0].emit('click');
 assert.equal(selection(f),'a');
 f.setMembership(['b','d']);
 await f.window.emit('workspace-data-changed');
 assert.equal(selection(f),undefined);
 assert.deepEqual(rowIds(f),[]);
 assert.equal(f.get('list-clear-source').hidden,false);
 await f.window.emit('workspace-data-changed');
 assert.equal(f.get('list-source-filter').value,first.key);
 await f.get('list-clear-source').emit('click');
 assert.equal(f.get('list-source-filter').value,'');
 assert.deepEqual(rowIds(f),['b','d']);
 await changeSource(f,'unassigned');
 assert.deepEqual(rowIds(f),['b','d']);
});

test('an unchanged LIST Paper update keeps the selected row and Reader position',async()=>{
 const f=await taskUI('workspace-list.js',{page:'workspace',membership:['paper-1'],request});
 const row=items(f)[0];
 await row.emit('click');
 f.get('paper-detail').scrollTop=240;
 await f.window.emit('workspace-data-changed');
 assert.equal(items(f)[0],row);
 assert.equal(selection(f),'paper-1');
 assert.equal(f.get('paper-detail').scrollTop,240);
 assert.equal(f.get('list-reader').hidden,false);
});

test('Reader follows the current source, then clears selection when a Paper leaves this Workspace',async()=>{
 const chosen=entry('chosen');
 const papers=[chosen,entry('other',unassigned)];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,membership:['chosen','other'],request});
 const sourceChange={sourcesChanged:true,reordered:new Set(),changedIds:new Set(['chosen'])};
 await changeSource(f,first.key);
 await items(f)[0].emit('click');
 assert.equal(selection(f),'chosen');
 chosen.journal=second;
 await f.window.emit('workspace-data-changed',sourceChange);
 assert.equal(f.get('list-source-filter').value,second.key);
 assert.deepEqual(rowIds(f),['chosen']);
 chosen.journal=unassigned;
 await f.window.emit('workspace-data-changed',sourceChange);
 assert.equal(f.get('list-source-filter').value,'unassigned');
 assert.equal(selection(f),'chosen');
 f.setMembership(['other']);
 await f.window.emit('workspace-data-changed');
 assert.equal(selection(f),undefined);
 assert.deepEqual(rowIds(f),['other']);
 assert.equal(f.get('list-reader').hidden,true);
});

test('Reader keys retain the current Paper and the stepper wraps through filtered results',async()=>{
 const papers=[entry('a'),entry('b',second),entry('c')];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,membership:['a','b','c'],request});
 await changeSource(f,first.key);
 assert.deepEqual(rowIds(f),['a','c']);
 await items(f)[0].emit('click');
 await f.get('next-paper').emit('click');
 assert.equal(selection(f),'c');
 f.document.dispatchEvent({type:'keydown',key:'ArrowRight',target:f.get('paper-detail'),preventDefault(){},stopPropagation(){}});
 assert.equal(selection(f),'c');
 await f.get('next-paper').emit('click');
 assert.equal(selection(f),'a');
 await f.get('previous-paper').emit('click');
 assert.equal(selection(f),'c');
});

test('Paper lookup uses the active Workspace for members and reveals other sources in Library',async()=>{
 const papers=[entry('paper-1'),entry('paper-2',second),entry('paper-3',unassigned)];
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,membership:['paper-1','paper-2'],request});
 await changeSource(f,first.key);
 f.setPage('library');
 assert.equal(f.window.workspaceList.openPaper('paper-2'),true);
 assert.equal(f.page(),'workspace');
 assert.equal(f.get('list-source-filter').value,second.key);
 assert.equal(selection(f),'paper-2');
 f.window.workspaceNavigation.go('library',{section:'papers'});
 f.window.workspaceList.mountLibrary({sourceKey:second.key,sourceName:second.name});
 assert.equal(f.window.workspaceList.openPaper('paper-3'),true);
 assert.equal(f.page(),'library');
 assert.deepEqual(rowIds(f),['paper-3']);
 assert.equal(selection(f),'paper-3');
});

test('a deep link waits for Repository readiness and opens the shared Paper in Library',async()=>{
 const f=await taskUI('workspace-list.js',{page:'workspace',papers:[entry('paper-3')],request,bridgeReady:false,
   initialLink:{view:'list',paper:'paper-3'}});
 assert.equal(selection(f),undefined);
 f.setBridgeReady(true);
 await f.window.emit('workspace-ready');
 assert.equal(f.page(),'library');
 assert.equal(selection(f),'paper-3');
});

test('a missing linked Paper clears selection and reports the missing target',async()=>{
 const f=await taskUI('workspace-list.js',{page:'workspace',request,initialLink:{view:'list',paper:'missing-1'}});
 assert.equal(selection(f),undefined);
 assert.deepEqual(rowIds(f),['paper-1']);
 assert.equal(f.get('list-empty').hidden,false);
 assert.match(f.get('list-empty').textContent,/找不到该 Paper/);
});
