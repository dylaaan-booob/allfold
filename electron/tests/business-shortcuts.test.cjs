'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {taskUI}=require('./task-ui-fixture.cjs');
const idle={phase:'idle',active:false,can_cancel:false};
function keydown(document,target,key) {
  const event={type:'keydown',target,key,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;}};
  document.dispatchEvent(event);return event;
}
for(const status of ['candidates','downloaded','trash'])test(`Browser controls leave the hidden ${status} selection and keyboard defaults unchanged`,async()=>{
  const papers=[1,2].map(number=>({
    paper:{id:'paper-'+number,title:'Paper '+number,status:status==='candidates'?'candidate':status},
    journal:{key:'journal-'+number,name:'Journal '+number},
  }));
  const f=await taskUI('workspace-list.js',{page:'workspace',papers,request:async url=>url.includes('/queue')?{services:[]}:idle});
  if(status!=='candidates')await f.get('list-'+status).emit('click');
  const selected=()=>f.get('list-index').children.find(row=>row.getAttribute('aria-current')==='true')?.dataset.indexId;
  const first=status==='candidates'?'journal-1':'paper-1',second=status==='candidates'?'journal-2':'paper-2';
  assert.equal(selected(),first);

  // Workbench makes the Allfold ancestor inert while trusted Browser controls remain active.
  f.get('allfold-pane').inert=true;
  for(const id of ['browser-tab','browser-service','browser-open']){
    const event=keydown(f.document,f.get(id),'ArrowDown');
    assert.equal(selected(),first,`${id} must preserve the hidden selection`);
    assert.equal(event.defaultPrevented,false,`${id} must retain its own keyboard behavior`);
  }

  f.get('allfold-pane').inert=false;
  const event=keydown(f.document,f.get('list-index'),'ArrowDown');
  assert.equal(selected(),second);
  assert.equal(event.defaultPrevented,true);
});
