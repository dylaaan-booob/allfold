'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');

test('GRID groups filtered Journals in Library order, leaving ungrouped last',async()=>{
  const {groupJournals}=await import('../../frontend/ui/library-groups.js');
  const groups=['Biology','Physics','Empty'].map(name=>({id:name,name}));
  const journals=[
    {id:'A',groupId:'Physics',labels:['Data','Theory']},{id:'B',groupId:null,labels:['Data']},
    {id:'C',groupId:'Biology',labels:['Data']},{id:'D',groupId:'Biology',labels:[]},
    {id:'E',groupId:'Physics',labels:['Data']},
  ];
  const sections=groupJournals(groups,journals.filter(j=>j.labels.includes('Data')));
  assert.deepEqual(sections.map(({name,journals})=>[name,journals.map(j=>j.id)]),
    [['Biology',['C']],['Physics',['A','E']],['Ungrouped',['B']]]);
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

test('keyboard navigation follows actual rows across partial Group boundaries',async()=>{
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
