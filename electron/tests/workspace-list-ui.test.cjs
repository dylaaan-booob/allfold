'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {taskUI}=require('./task-ui-fixture.cjs');
test('LIST retains Reader selection and identity-only Downloaded and Trash entries with no independent LIST reads or timers',async()=>{
 const journal={key:'unassigned',name:'Unassigned'};
 const papers=['downloaded','trash'].map(status=>({paper:{id:status+'-identity',title:null,identity_label:'doi: 10.5555/identity',status},journal}));
 const f=await taskUI('workspace-list.js',{page:'workspace',papers,request:async()=>{throw Error('LIST has no workflow polling');}});
 await f.get('list-downloaded').emit('click');
 assert.equal(f.get('list-view').dataset.status,'downloaded');
 assert.equal(f.get('list-index').children[0].textContent,'00doi: 10.5555/identity');
 await f.get('list-trash').emit('click');
 assert.equal(f.get('list-view').dataset.status,'trash');
 assert.equal(f.get('list-index').children[0].dataset.indexId,'trash-identity');
 await f.tick();assert.equal(f.calls.length,0);
});
test('an unchanged LIST Paper update preserves filter, selection and Reader scroll',async()=>{
 const f=await taskUI('workspace-list.js',{page:'workspace',request:async()=>({})});
 const row=f.get('list-index').children[0];
 f.get('paper-detail').scrollTop=240;
 await f.window.emit('workspace-data-changed');
 assert.equal(f.get('list-index').children[0].dataset.indexId,'journal-1');
 assert.equal(f.get('list-index').children[0],row);
 assert.equal(f.get('paper-detail').scrollTop,240);
 assert.equal(f.get('list-reader').hidden,false);
});
