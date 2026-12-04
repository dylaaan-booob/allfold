'use strict';
const assert=require('node:assert/strict');

module.exports=async function verifyGridGeometry({js,click,ready,capture,settings}){
  const grid='#s-journals',viewport=grid+' .s-grid-viewport',density='#s-grid-density';
  const card=id=>grid+' [data-journal="'+id+'"]';
  const selected="document.getElementById('s-source-file').dataset.sourceKey";
  const groupButton='#s-journal-scope [data-sidebar-trigger=access]',fileButton='[data-sidebar-trigger=file]';
  const paint=()=>js('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))');
  async function geometry(){
    await paint();
    return js(`(()=>{
      const view=document.querySelector('${viewport}'),sections=[...view.querySelectorAll('section[data-grid-group]')];
      const cards=[...view.querySelectorAll('[data-journal]')],covers=cards.map(c=>c.querySelector('.s-card-art').getBoundingClientRect());
      const captions=cards.map(c=>Boolean(c.querySelector('[data-journal-title]').getClientRects().length));
      const columns=sections.map(s=>getComputedStyle(s.querySelector('[data-journal]').parentElement).gridTemplateColumns.split(' ').length);
      const tracks=cards[0].parentElement,gap=parseFloat(getComputedStyle(tracks).columnGap);
      return {width:view.clientWidth,height:view.clientHeight,trackWidth:tracks.clientWidth,gap,columns,side:covers[0].width,captions,
        uniform:covers.every(c=>Math.abs(c.width-covers[0].width)<1 && Math.abs(c.height-c.width)<1),
        headings:sections.map(s=>[s.querySelector('.s-grid-name').textContent,Number(s.querySelector('.s-grid-count').textContent)]),
        groups:sections.map(s=>[...s.querySelectorAll('[data-journal]')].map(c=>c.dataset.journal)),
        names:cards.map(c=>[c.title,c.getAttribute('aria-label')])};
    })()`);
  }
  async function setDensity(value){
    await js(`(()=>{const input=document.querySelector('${density}');input.value='${value}';
      input.dispatchEvent(new Event('change',{bubbles:true}));})()`);
    await ready(`allfoldAppearance.current.gridDensity===${value}`);
  }
  async function expectKey(key,id){
    await js(`document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:${JSON.stringify(key)},bubbles:true,cancelable:true}))`);
    await ready(`document.activeElement.dataset.journal==='${id}' && ${selected}==='${id}'`);
  }
  const visible=()=>js(`(()=>{
    const bounds=document.querySelector('${viewport}').getBoundingClientRect();
    const selected=document.querySelector('#s-journals [data-current=true] .s-card-art').getBoundingClientRect();
    return selected.top>=bounds.top-1 && selected.bottom<=bounds.bottom+1;
  })()`);
  const {access_services:services,journals}=settings.values.library;
  const entries=services.map(service=>({name:service.name,
    items:journals.filter(journal=>journal.access_service_id===service.id)
      .map(journal=>({key:'issn:'+journal.issn,name:journal.name}))})).filter(section=>section.items.length);
  entries.push({name:'No Service',items:[
    {key:'platform:arxiv',name:'arXiv'},{key:'platform:biorxiv',name:'bioRxiv'},{key:'platform:medrxiv',name:'medRxiv'},
    ...journals.filter(journal=>!journal.access_service_id).map(journal=>({key:'issn:'+journal.issn,name:journal.name}))]});
  const expected=entries.map(section=>section.items.map(row=>row.key));
  await ready(`document.querySelector('${viewport} [data-journal]') && document.querySelector('${viewport}').dataset.columns`);
  assert.deepEqual(await js(`Array.from(document.querySelector('${density}').options,o=>Number(o.value))`),[12,24,48,80]);
  assert.equal(await js(`document.querySelector('${density}').value`),'24');
  const standard=await geometry();
  assert.deepEqual(standard.headings,entries.map(section=>[section.name,section.items.length]));
  assert.deepEqual(standard.groups,expected);
  assert.deepEqual(standard.names,entries.flatMap(section=>section.items.map(item=>[item.name,item.name])));
  const first=expected[0][0],last=expected.at(-1).at(-1);
  await click(card(first));
  await js(`window.gridFixtureCard=document.querySelector('${card(first)}')`);
  let previousSide=Infinity;
  for(const value of [12,24,48,80]){
    await setDensity(value);
    const layout=await geometry();
    assert.ok(layout.side<=previousSide,'Increasing the target density must not enlarge the covers');
    if(layout.side===previousSide){
      const columns=layout.columns[0],nextSide=(layout.trackWidth-columns*layout.gap)/(columns+1);
      assert.ok(nextSide<56,`Tied densities still have room for another column (${nextSide}px covers)`);
    }
    previousSide=layout.side;
    assert.ok(layout.uniform && new Set(layout.columns).size===1,'All sections use the same square cover size and track count');
    assert.ok(layout.side>=55.9 && new Set(layout.captions).size===1);
    if(value!==48)assert.equal(layout.captions[0],value!==80);
    assert.ok(await js(`document.querySelector('${card(first)}')===gridFixtureCard && ${selected}==='${first}'`),
      'Density change replaced the selected Journal');
  }
  await setDensity(24);
  await capture('ui06-grid-standard');
  const columns=standard.columns[0];
  const group=expected.findIndex((items,i)=>i<expected.length-1 && items.length%columns);
  assert.ok(group>=0,'The fixture needs an incomplete final row and a following Service section');
  const finalRow=expected[group],from=finalRow.at(-1);
  const target=expected[group+1][Math.min((finalRow.length-1)%columns,expected[group+1].length-1)];
  await js(`document.querySelector('${card(from)}').focus()`);
  await expectKey('ArrowDown',target);await expectKey('ArrowUp',from);
  await expectKey('Home',first);
  await expectKey('ArrowRight',expected[0][1]);await expectKey('ArrowLeft',first);
  // Find the first column of the physical row nearest one viewport below the current row.
  const pageTarget=await js(`(()=>{
    const view=document.querySelector('${viewport}'),rows=new Map();
    for(const card of view.querySelectorAll('[data-journal]')){
      const top=card.getBoundingClientRect().top;
      if(!rows.has(top))rows.set(top,card.dataset.journal);
    }
    const [start]=rows.keys(),goal=start+view.clientHeight;
    return [...rows].sort(([a],[b])=>Math.abs(a-goal)-Math.abs(b-goal))[0][1];
  })()`);
  assert.notEqual(pageTarget,first);
  await expectKey('PageDown',pageTarget);
  await js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'PageUp',bubbles:true,cancelable:true}))");
  assert.ok(await js(`${selected}!==${JSON.stringify(pageTarget)} && document.activeElement.dataset.journal===${selected}`));
  await expectKey('End',last);
  assert.ok(await visible(),'End should reveal the last cover');
  // Move the viewport away while in GRID. Switching layouts must reveal the retained Journal.
  await js(`document.querySelector('${viewport}').scrollTop=0`);
  assert.equal(await visible(),false);
  await click('#s-journal-layout [data-layout=array]');await click('#s-journal-layout [data-layout=grid]');
  await paint();assert.equal(await js(selected),last);assert.ok(await visible());

  await click(fileButton);
  const docked=await geometry();
  assert.ok(await visible(),'Docking the File should keep the previously visible deep selection on screen');
  await click(groupButton);await click(fileButton);
  const folded=await geometry();
  assert.ok(await visible(),'Folding both Sidebars should keep the previously visible deep selection on screen');

  // Browse away from the selection. Keep the first visible row under the same scroll offset.
  const anchor=await js(`(()=>{
    const v=document.querySelector('${viewport}'),node=document.querySelector('${card(expected[1][0])}');
    v.scrollTop+=node.getBoundingClientRect().top-v.getBoundingClientRect().top+8;
    return {id:node.dataset.journal,offset:node.getBoundingClientRect().top-v.getBoundingClientRect().top};
  })()`);
  await paint();assert.equal(await visible(),false);
  await click(groupButton);await paint();
  const offset=await js(`document.querySelector('${card(anchor.id)}').getBoundingClientRect().top-document.querySelector('${viewport}').getBoundingClientRect().top`);
  assert.ok(Math.abs(offset-anchor.offset)<2,'The visible row should retain its scroll offset after docking');
  assert.equal(await visible(),false,'Resizing must not jump to an off-screen selection');
  await click(groupButton);await paint();
  assert.ok(docked.width<standard.width && standard.width<folded.width);
  assert.ok(docked.columns[0]<folded.columns[0],'Docked Sidebars should change the actual GRID allocation');
  await click('#s-developer-mode');
  await js("visualDebug.update({'workbench.sidebarMode':'overlay'})");
  await click(groupButton);await click(fileButton);
  const overlay=await geometry();
  assert.equal(overlay.width,folded.width);assert.deepEqual(overlay.columns,folded.columns);
  assert.ok(Math.abs(overlay.side-folded.side)<1);
  assert.equal(await js(selected),last);
  await js("visualDebug.inherit('workbench.sidebarMode')");await click('#s-developer-mode');
  await click(fileButton);
  assert.equal((await geometry()).width,standard.width);
  await js('delete window.gridFixtureCard');
};
