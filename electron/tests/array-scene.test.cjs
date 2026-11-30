'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

function sceneModel() {
  const file=path.join(__dirname,'../../frontend/ui/array-scene.js');
  return vm.runInNewContext(fs.readFileSync(file,'utf8')+'\narrayScene');
}

test('shelves follow Library Group order, fill a short shelf and split the rest evenly',()=>{
  const {buildShelves}=sceneModel();
  const group=(name,length)=>({name,journals:Array.from({length},(_,i)=>`${name}-${i+1}`)});
  const groups=[group('A',3),group('B',4),group('C',48),group('D',11),group('Ungrouped',2)];
  const shelves=buildShelves(groups,10,30);
  assert.deepEqual(Array.from(shelves,shelf=>shelf.journals.length),[10,23,22,13]);
  assert.deepEqual(Array.from(shelves.flatMap(shelf=>shelf.journals)),groups.flatMap(item=>item.journals));
  assert.deepEqual(Array.from(shelves.flatMap(shelf=>shelf.segments.filter(p=>p.name==='C').map(p=>`${p.part}/${p.parts}`))),
    ['1/3','2/3','3/3']);
  assert.deepEqual(Array.from(buildShelves([group('A',31)],10,30),shelf=>shelf.slots),[16,15]);
  const [short]=buildShelves([group('A',2)],10,30);
  assert.equal(short.slots,10);
  assert.equal(short.journals.length,2);
  assert.throws(()=>buildShelves(groups,12,8),{name:'RangeError'});
});

test('ordinary scene anchors and wide shelf range use the central CSS viewport',()=>{
  const {geometry,viewportStart,visibleSlots,scrollTarget}=sceneModel();
  const source=path.join(__dirname,'../../frontend/ui/assets/cases/white/case.json');
  const meta=JSON.parse(fs.readFileSync(source,'utf8'));
  const shell=[[128,72],[472,72],[472,520],[128,520]];
  const values={caseScale:.54,casePitch:1,shelfPitch:4.7,originX:.37,originBottom:87,selectedLift:1.35,shoulderLift:1.1};
  const ordinary=geometry(936,731,meta,shell,values,100,10,9);
  assert.equal(ordinary.wide,false);
  assert.deepEqual([ordinary.k,ordinary.x,ordinary.y,ordinary.count],[.54,346.32,644,4]);
  assert.equal(viewportStart(ordinary,9,2,0),2);
  const wide=geometry(1900,620,meta,shell,values,100,10,9);
  assert.ok(wide.wide && wide.count>4);
  assert.equal(wide.k,ordinary.k);
  assert.equal(viewportStart(wide,9,wide.count-1,0),0);
  assert.equal(viewportStart(wide,9,8,0),9-wide.count);
  const long=geometry(1100,480,meta,shell,values,130,30,9);
  assert.ok(long.wide && long.count<4);
  const position=long.count-1,visible=visibleSlots(long,position,30);
  const scroll=scrollTarget(29,30,visible,0);
  assert.ok(visible<30 && scroll===30-visible);
  assert.equal(scrollTarget(30-visible,30,visible,scroll),scroll);
});
