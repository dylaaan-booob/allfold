'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {taskUI}=require('./task-ui-fixture.cjs');
const idle={phase:'idle',active:false,can_cancel:false};
function keydown(document,target,key) {
  const event={type:'keydown',target,key,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;}};
  document.dispatchEvent(event);return event;
}
test('Browser controls leave the hidden Reader selection and keyboard defaults unchanged',async()=>{
  const papers=[1,2].map(number=>({
    paper:{id:'paper-'+number,title:'Paper '+number},
    journal:{key:'journal-'+number,name:'Journal '+number},
  }));
  const f=await taskUI('workspace-list.js',{
    page:'workspace',papers,membership:papers.map(({paper})=>paper.id),
    request:async url=>url.includes('/queue')?{services:[]}:idle,
  });
  const selected=()=>f.get('list-index').children.find(row=>row.getAttribute('aria-current')==='true')?.dataset.indexId;
  const first='paper-1';
  await f.get('list-index').children[0].emit('click');
  assert.equal(selected(),first);

  // Workbench makes the Allfold ancestor inert while trusted Browser controls remain active.
  f.setPage('browser');
  f.get('allfold-pane').inert=true;
  for(const id of ['browser-tab','browser-service','browser-open']){
    const event=keydown(f.document,f.get(id),'ArrowDown');
    assert.equal(selected(),first,`${id} must preserve the hidden selection`);
    assert.equal(event.defaultPrevented,false,`${id} must retain its own keyboard behavior`);
  }
});
