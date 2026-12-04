'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');

test('GRID and ARRAY group Sources by their Service and keep unassigned sources last',async()=>{
  const {sourceSections}=await import('../../frontend/ui/library-view.js');
  const services=[{id:'A',name:'Service A'},{id:'B',name:'Service B'},{id:'empty',name:'Empty Service'}];
  const sources=[{id:'one',serviceId:'B'},{id:'arxiv'},{id:'two',serviceId:'A'},{id:'three',serviceId:'B'}];
  const sections=sourceSections(services,sources);
  assert.deepEqual(sections.map(({name,journals})=>[name,journals.map(source=>source.id)]),
    [['Service A',['two']],['Service B',['one','three']],['No Service',['arxiv']]]);
});

test('density selects feasible cover columns using the available central rectangle',async()=>{
  const {gridGeometry}=await import('../../frontend/ui/library-grid.js');
  const viewport={width:696,height:620,gap:16,caption:26,compactMinimum:96};
  const layouts=[12,24,48,80].map(density=>gridGeometry({...viewport,density}));
  assert.ok(layouts.every(({side})=>side>=56));
  assert.ok(layouts.every(({columns},i)=>!i || columns>layouts[i-1].columns));
  assert.deepEqual(layouts.map(({captions})=>captions),[true,true,false,false]);
  assert.ok(gridGeometry({...viewport,width:1280,density:24}).columns>layouts[1].columns);
  assert.ok(gridGeometry({...viewport,height:220,density:24}).columns>layouts[1].columns);
  assert.deepEqual(gridGeometry({...viewport,width:45,density:80}),{columns:1,side:45,captions:false});
});

test('keyboard navigation follows actual rows across partial Service-section boundaries',async()=>{
  const {nextGridId}=await import('../../frontend/ui/library-grid.js');
  const rows=[['A','B','C'],['D','E'],['F','G','H'],['I']];
  const tops={A:0,D:100,F:258,I:360};
  const move=(id,key)=>nextGridId(rows,id,key,240,first=>tops[first]);
  assert.equal(move('C','ArrowDown'),'E');
  assert.equal(move('E','ArrowDown'),'G');
  assert.equal(move('H','ArrowUp'),'E');
  assert.equal(move('E','ArrowRight'),'F');
  assert.equal(move('F','ArrowLeft'),'E');
  assert.equal(move('I','ArrowRight'),'I');
  assert.equal(move('B','PageDown'),'G');
  assert.equal(move('G','PageUp'),'B');
  assert.equal(move('H','Home'),'A');
  assert.equal(move('C','End'),'I');
});
