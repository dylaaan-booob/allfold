'use strict';
const assert=require('node:assert/strict');

module.exports=async function verifyGrid({js,click,ready,capture,settings,apiMutations}) {
  const cards='#s-journals [data-journal]';
  const card=key=>cards+'[data-journal="'+key+'"]';
  const filtered=()=>js(`Array.from(document.querySelectorAll('${cards}'),node=>node.dataset.journal)`);
  const selected="document.getElementById('s-source-file').dataset.sourceKey";
  const service='#s-entities [data-entity="svc_fixture"]';
  const expected=settings.values.library.journals.filter(journal=>journal.access_service_id==='svc_fixture')
    .map(journal=>'issn:'+journal.issn);
  await ready(`document.querySelector('${cards}')`);
  const writes=apiMutations.length;
  await click('[data-sidebar-trigger=access]');
  await click(service);
  assert.deepEqual(await filtered(),expected);
  await click(card(expected[2]));
  assert.equal(await js(selected),expected[2]);
  assert.equal(await js(`document.querySelector('${cards}').draggable`),false);

  await click('#s-journal-layout [data-layout=array]');
  await ready("document.querySelector('#journal-ticks [data-journal]')");
  assert.deepEqual(await js("Array.from(document.querySelectorAll('#journal-ticks [data-journal]'),node=>node.dataset.journal)"),expected);
  assert.equal(await js(selected),expected[2]);
  await click('#s-journal-layout [data-layout=grid]');
  assert.equal(await js(selected),expected[2]);
  await capture('grid-service-filter');

  await click('#s-entities [data-entity=none]');
  const unassigned=await filtered();
  assert.ok(unassigned.includes('platform:arxiv'));
  assert.ok(unassigned.includes('platform:medrxiv'));
  assert.ok(unassigned.includes('platform:biorxiv'));
  assert.ok(!unassigned.includes(expected[2]));
  assert.equal(await js(selected),undefined);
  await click('#s-entities [data-entity=all]');
  assert.ok((await filtered()).includes(expected[2]));
  assert.equal(apiMutations.length,writes,'Navigation did not save any configuration');
};
