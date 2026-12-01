'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),path=require('node:path');
const {taskUI}=require('./task-ui-fixture.cjs');

async function fixture(){
  const f=await taskUI(path.resolve(__dirname,'../../src/allfold/web/static/ui/workspace-search.js'));
  const input=f.get('s-search'),dialog=f.get('workspace-search'),status=f.get('workspace-search-empty');
  const options=()=>f.get('workspace-search-results').children;
  const names=()=>options().map(option=>option.children[0].textContent);
  const key=(key,extras={})=>{
    const event={type:'keydown',key,preventDefault(){this.defaultPrevented=true;},...extras};
    input.dispatchEvent(event);
    return Boolean(event.defaultPrevented);
  };
  function type(value){input.value=value;input.dispatchEvent({type:'input'});}
  const open=()=>f.get('search-open').emit('click');
  return {...f,search:f.window.workspaceSearch,input,dialog,status,options,names,key,type,open};
}

test('Quick Open starts and clears to a hint; command mode alone lists every command',async()=>{
  const f=await fixture(),opened=[];
  const names=Array.from({length:12},(_,i)=>'Command '+i);
  f.search.register('papers',{label:'Paper',items:()=>[{id:'p',name:'Command paper'}],select:item=>opened.push(item.id)});
  for(const name of names)f.search.registerCommand(name,{name,run:()=>opened.push(name)});
  await f.open();
  for(const query of ['', '  \t ']){
    f.type(query);assert.deepEqual(f.names(),[]);
    assert.equal(f.status.hidden,false);assert.match(f.status.textContent,/>/);
    f.key('Enter');assert.equal(f.dialog.open,true);assert.deepEqual(opened,[]);
  }
  for(const query of ['>', '   >   ']){
    f.type(query);assert.deepEqual(f.names(),names);assert.equal(f.status.hidden,true);
  }
  f.type('>10');assert.deepEqual(f.names(),['Command 10']);
  f.type('Command');assert.deepEqual(f.names(),['Command paper']);
  for(const query of ['missing','>missing']){
    f.type(query);assert.deepEqual(f.names(),[]);assert.match(f.status.textContent,/没有匹配/);
  }
  f.type('');f.key('Enter');assert.equal(f.dialog.open,true);assert.deepEqual(opened,[]);
});

test('Quick Open combines normalized AND eligibility with fuzzy scoring only on names',async()=>{
  const f=await fixture();
  const records=[
    {id:'keyword',name:'Other',detail:'Biology',keywords:'NRL'},
    {id:'abbr',name:'Natural Research Letters',detail:'Biology'},
    {id:'unrelated',name:'NRL News',detail:'Music'},
    {id:'no-abbr',name:'The Field Guide',detail:'Biology'},
  ];
  f.search.register('journals',{label:'Journal',items:()=>records});
  await f.open();
  for(const query of [' ＮＲＬ   Biology ','bIOLogy nrl']){
    f.type(query);assert.deepEqual(f.names(),['Natural Research Letters','Other']);
  }
  // Adding query text to an already eligible item's detail cannot boost its name score.
  records.push({id:'same-name',name:'Natural Research Letters',detail:'Biology NRL',keywords:'ＮＲＬ'});
  for(const expected of [['Journal · Biology','Journal · Biology NRL'],['Journal · Biology NRL','Journal · Biology']]){
    f.search.refresh();
    assert.deepEqual(f.options().slice(0,2).map(option=>option.children[1].textContent),expected);
    records.reverse();
  }
});

test('Quick Open scores before limiting each source and merges by score with stable ties',async()=>{
  const f=await fixture();
  const papers=Array.from({length:9},(_,index)=>({id:index,name:'Paper '+index,detail:'nrl'}));
  papers.push({id:9,name:'Natural Research Letters'});
  f.search.register('papers',{label:'Paper',items:()=>papers});
  f.search.register('journals',{label:'Journal',items:()=>[{id:'j',name:'ＮＲＬ'}]});
  await f.open();f.type('nrl');
  assert.deepEqual(f.names(),['ＮＲＬ','Natural Research Letters',...papers.slice(0,7).map(paper=>paper.name)]);
  f.search.refresh();
  assert.deepEqual(f.names(),['ＮＲＬ','Natural Research Letters',...papers.slice(0,7).map(paper=>paper.name)]);
});

test('refresh retains source and ID across reorder and replacement; Enter resolves the current item',async()=>{
  const f=await fixture(),calls=[];
  const provider=(label,items)=>({label,items:()=>items,select:item=>calls.push([label,item])});
  const papers=[{id:'shared',name:'One',detail:'xyz'}];
  const journals=[{id:'shared',name:'Two',detail:'xyz'}];
  f.search.register('papers',provider('Paper',papers));
  f.search.register('journals',provider('Journal',journals));
  await f.open();f.type('xyz');f.key('ArrowDown');
  assert.equal(f.input.getAttribute('aria-activedescendant'),f.options()[1].id);
  const updated={id:'shared',name:'xyz'};
  journals[0]=updated;
  f.search.register('journals',provider('Journal',journals));
  assert.deepEqual(f.names(),['xyz','One']);
  assert.equal(f.options()[0].getAttribute('aria-selected'),'true');
  assert.equal(f.input.getAttribute('aria-activedescendant'),f.options()[0].id);
  journals[0]={...updated,detail:'current'};
  f.key('Enter');
  assert.equal(f.dialog.open,false);assert.deepEqual(calls,[['Journal',journals[0]]]);
  assert.equal(f.input.getAttribute('aria-expanded'),'false');
  await f.open();f.type('xyz');journals.pop();f.key('Enter');
  assert.deepEqual(f.names(),['One']);assert.equal(f.dialog.open,true);assert.equal(calls.length,1);
});

test('IME composition retains the current option and lets the IME consume Enter and arrows',async()=>{
  const f=await fixture(),opened=[];
  f.search.registerCommand('first',{name:'First',run:()=>opened.push('first')});
  f.search.registerCommand('second',{name:'Second',run:()=>opened.push('second')});
  await f.open();f.type('>');
  f.input.dispatchEvent({type:'compositionstart'});
  for(const key of ['ArrowDown','ArrowUp','Enter'])assert.equal(f.key(key),false);
  f.input.dispatchEvent({type:'compositionend'});
  assert.equal(f.key('ArrowDown',{isComposing:true}),false);
  assert.equal(f.key('Enter',{keyCode:229}),false);
  assert.equal(f.input.getAttribute('aria-activedescendant'),f.options()[0].id);
  assert.deepEqual(opened,[]);assert.equal(f.dialog.open,true);
  assert.equal(f.key('ArrowUp'),true);assert.equal(f.key('Enter'),true);
  assert.deepEqual(opened,['second']);assert.equal(f.dialog.open,false);
});
