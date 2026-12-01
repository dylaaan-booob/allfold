'use strict';
const assert=require('node:assert/strict');

module.exports=async function verifyGrid({js,click,ready,capture,settings,apiMutations,holdNextLibrarySave}) {
  const cards='#s-journals [data-journal]';
  const card=id=>cards+'[data-journal="'+id+'"]';
  const ids=()=>settings.values.library.journals.map(j=>j.issn);
  const writes=()=>apiMutations.filter(route=>route==='/api/ui/settings/autosave').length;
  const original=structuredClone(settings.values.library.journals),initial=ids();
  const selected=initial[8],target=initial[4];
  const drag=async(from,to,side,changeFilter=false)=>js(`(()=>{
    const a=document.querySelector(${JSON.stringify(card(from))}),b=document.querySelector(${JSON.stringify(card(to))});
    const transfer=new DataTransfer(),rect=b.getBoundingClientRect();
    const fire=(node,type)=>node.dispatchEvent(new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer:transfer,
      clientX:rect.left+rect.width*${side==='before'?.25:.75},clientY:rect.top+4}));
    fire(a,'dragstart');fire(b,'dragover');
    const marker=b.dataset.drop;
    if(${changeFilter})document.querySelector('#s-entities [data-entity=all]').click();
    fire(b,'drop');fire(a,'dragend');return marker;
  })()`);
  const settle=()=>js('allfoldAutosave.flush()');
  await ready(`document.querySelector('${cards}')`);
  await click(card(selected));
  assert.equal(await drag(selected,target,'before'),'before');
  assert.ok(await settle());
  const moved=initial.filter(id=>id!==selected);
  moved.splice(initial.indexOf(target),0,selected);
  assert.deepEqual(ids(),moved,'Dropping before the target moves one Journal in the formal order');
  await click('#s-undo');assert.ok(await settle());assert.deepEqual(ids(),initial);

  // Moving to the penultimate slot keeps the final existing card as the insertion anchor.
  const lastInGroup=original.filter(j=>j.group===original[1].group).at(-1).issn;
  assert.equal(await drag(initial[7],lastInGroup,'before'),'before');assert.ok(await settle());
  assert.equal(await js(`document.querySelector(${JSON.stringify(card(lastInGroup))}).previousElementSibling.dataset.journal`),initial[7]);
  await click('#s-undo');assert.ok(await settle());assert.deepEqual(ids(),initial);

  // The Service filter projects odd-index Journals, including an Ungrouped Journal.
  await click('[data-sidebar-trigger=access]');await click('#s-entities [data-entity=svc_fixture]');
  const filtered=await js(`Array.from(document.querySelectorAll('${cards}'),el=>el.dataset.journal)`);
  assert.deepEqual(filtered,[...initial.filter((_,i)=>i%4===1),...initial.filter((_,i)=>i%4===3 && i!==3),initial[3]]);
  await click(card(initial[7]));
  const before=writes();
  assert.equal(await drag(initial[7],initial[1],'after'),'after');assert.ok(await settle());
  const cross=[initial[0],initial[1],initial[7],...initial.slice(2,7),...initial.slice(8)];
  assert.deepEqual(ids(),cross);
  assert.deepEqual(settings.values.library.journals[2],{...original[7],group:original[1].group});
  assert.equal(writes(),before+1,'Group and position use one save');
  assert.equal(await js("document.getElementById('s-journal-file').dataset.journalKey"),initial[7]);
  const projected=[initial[1],initial[7],...initial.filter((_,i)=>i%4===1 && i!==1),
    ...initial.filter((_,i)=>i%4===3 && i!==3 && i!==7),initial[3]];
  assert.deepEqual(await js(`Array.from(document.querySelectorAll('${cards}'),el=>el.dataset.journal)`),projected);
  await click('#s-journal-layout [data-layout=array]');
  await ready("document.querySelector('#journal-ticks [data-journal]')");
  assert.deepEqual(await js("Array.from(document.querySelectorAll('#journal-ticks [data-journal]'),el=>el.dataset.journal)"),
    projected);
  assert.equal(await js("document.getElementById('s-journal-file').dataset.journalKey"),initial[7]);
  await click('#s-journal-layout [data-layout=grid]');
  assert.equal(await js("document.getElementById('s-journal-file').dataset.journalKey"),initial[7]);
  await click('#s-undo');assert.ok(await settle());
  assert.deepEqual(settings.values.library.journals,original);
  await capture('grid-service-filter');
  const unchanged=writes();
  await drag(initial[1],initial[1],'after');assert.ok(await settle());
  assert.equal(writes(),unchanged);assert.equal(await js("document.getElementById('s-undo').disabled"),true);

  await drag(initial[7],initial[1],'after',true);assert.ok(await settle());
  assert.equal(writes(),unchanged,'Changing the filter during drag cancels its drop');
  assert.deepEqual(settings.values.library.journals,original);

  // Removing an unrelated Journal invalidates the saved position and must survive Undo.
  await drag(initial[7],initial[1],'after');assert.ok(await settle());
  await click(card(initial[3]));await click('#s-remove-journal');
  await click('#s-dialog-actions .s-primary');assert.ok(await settle());
  const retained=structuredClone(settings.values.library.journals),savedWrites=writes();
  assert.equal(await js("document.getElementById('s-undo').disabled"),true,'An unrelated membership change immediately discards the position Undo');
  await click('#s-undo');assert.ok(await settle());
  assert.equal(writes(),savedWrites);
  assert.deepEqual(settings.values.library.journals,retained);

  // A late save receipt must keep a second GRID drop made while the first write is in flight.
  const receipt=holdNextLibrarySave();
  await drag(initial[0],initial[4],'after');
  const release=await receipt;
  try{await drag(initial[0],initial[1],'before');}finally{release();}
  assert.ok(await settle());
  const latest=settings.values.library.journals;
  assert.equal(latest.findIndex(j=>j.issn===initial[0])+1,latest.findIndex(j=>j.issn===initial[1]));
  assert.equal(latest.find(j=>j.issn===initial[0]).group,original[1].group);
  assert.deepEqual(latest.filter(j=>j.issn!==initial[0]),retained.filter(j=>j.issn!==initial[0]));
};
