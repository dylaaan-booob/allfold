'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const snapshotKey='allfold.developer-snapshot',layoutKey='allfold.workbench-layout';
const sidebar='workbench.sidebarPreferredWidth',count='archive.positions.count',lift='archive.liftEndMs',total='archive.totalDurationMs';
const scripts=['workspace-layout-model.js','visual-debug-state.js'].map(name=>
  fs.readFileSync(path.join(__dirname,'../../frontend/ui',name),'utf8')).join('\n');
const json=value=>JSON.parse(JSON.stringify(value));
function visualFixture(storage=new Map([['inbox-rhine.developer-mode','true'],[layoutKey,'{"sidebarPreferredWidth":420}']])){
  const window={};
  vm.runInNewContext(scripts,{window,TextEncoder,localStorage:{
    getItem:key=>storage.get(key)??null,
    setItem:(key,value)=>storage.set(key,value),
  }});
  return {visual:window.visualDebug,storage};
}

test('export keeps sparse overrides and suggests only changes from source defaults',()=>{
  const {visual,storage}=visualFixture();
  visual.update({[sidebar]:320,'archive.height':null,[count]:{x:.12345,y:.93},[lift]:700});
  const before=[...storage];
  const exported=json(visual.exportParameters({
    viewportWidth:600,viewportHeight:480,devicePixelRatio:2,visualViewportScale:1,
    sidebarEffectiveWidth:260,path:'/private/location',token:'sensitive',
  }));
  assert.deepEqual(exported,{
    schemaVersion:1,
    baseline:{applicationVersion:null,buildId:null,defaults:{
      [sidebar]:320,'archive.height':null,[count]:null,[lift]:180,[total]:600,
    }},
    overrides:{[sidebar]:320,'archive.height':null,[count]:{x:.12345,y:.93},[lift]:700,[total]:701},
    changes:{
      [count]:{defaultValue:null,suggestedValue:{x:.12345,y:.93}},
      [lift]:{defaultValue:180,suggestedValue:700},
      [total]:{defaultValue:600,suggestedValue:701},
    },
    environment:{viewportWidth:600,viewportHeight:480,devicePixelRatio:2,visualViewportScale:1},
    dirty:true,
  });
  assert.deepEqual([...storage],before);
  visual.update({[sidebar]:480});
  assert.deepEqual(json(visual.exportParameters().changes[sidebar]),{defaultValue:320,suggestedValue:480});
});

test('export captures the last accepted preview without saving or creating another undo step',()=>{
  const {visual,storage}=visualFixture();
  const owner=visual.begin(),stored=[...storage];
  visual.update({'archive.height':200},'input',owner);
  visual.update({'archive.height':225},'input',owner);
  assert.deepEqual(json(visual.exportParameters().overrides),{'archive.height':225});
  assert.equal(visual.update({'archive.height':250},'input',owner),false);
  assert.deepEqual([...storage],stored);
  visual.undo();
  assert.deepEqual(json(visual.exportParameters().overrides),{});
  assert.equal(visual.status().canUndo,false);
});

test('Content dimensions are optional exchange environment entries with no effect on overrides',()=>{
  const {visual,storage}=visualFixture();
  const stored=[...storage],status=json(visual.status());
  const viewport={viewportWidth:600,viewportHeight:480,devicePixelRatio:2,visualViewportScale:1};
  const first=json(visual.exportParameters({...viewport,contentWidth:504,contentHeight:312.5,sidebarMode:'overlay'}));
  const second=json(visual.exportParameters({...viewport,contentWidth:0,contentHeight:undefined}));
  assert.deepEqual(first.environment,{...viewport,contentWidth:504,contentHeight:312.5});
  assert.deepEqual(second.environment,viewport);
  assert.deepEqual(first.overrides,{});
  assert.deepEqual(first.changes,{});
  assert.equal(first.dirty,false);
  first.environment[sidebar]=560;
  first.environment['archive.height']=312.5;
  const preview=visual.previewImport(JSON.stringify(first));
  assert.deepEqual(json(preview.applied),[]);
  assert.equal(visual.applyImport(preview),true);
  assert.deepEqual(json(visual.exportParameters().overrides),{});
  assert.deepEqual(json(visual.status()),status);
  assert.deepEqual([...storage],stored);
});

test('an older source baseline previews replacement, skipped IDs and known default changes',()=>{
  const {visual,storage}=visualFixture();
  visual.update({[sidebar]:480,'archive.height':275.5});
  const before=json(visual.exportParameters()),stored=[...storage];
  const preview=visual.previewImport(JSON.stringify({
    schemaVersion:1,
    baseline:{applicationVersion:'0.0.9',buildId:'ab123cd',defaults:{[sidebar]:300,[count]:null,[lift]:200}},
    overrides:{[sidebar]:320,[count]:{x:.58,y:.27},[lift]:400,
      'archive.retired':true,['__proto__']:{polluted:true},constructor:'ignored'},
    changes:{[total]:{suggestedValue:800}},environment:{sidebarPreference:475,path:'ignored'},
  }));
  assert.deepEqual(json(preview),{
    applied:[{id:sidebar,value:320},{id:count,value:{x:.58,y:.27}},{id:lift,value:400}],
    removed:[{id:'archive.height',value:275.5}],
    skipped:['archive.retired','__proto__','constructor'],
    baselineChanges:[{id:sidebar,exportedDefault:300,currentDefault:320},{id:lift,exportedDefault:200,currentDefault:180}],
    baseline:{applicationVersion:'0.0.9',buildId:'ab123cd'},
  });
  assert.deepEqual(json(visual.exportParameters()),before);
  assert.deepEqual([...storage],stored);
});

test('import rejects files whose current parameters would need coercion or timing repair',()=>{
  const {visual,storage}=visualFixture();
  visual.update({[total]:900});
  const before=json(visual.exportParameters()),stored=[...storage],status=json(visual.status());
  const exchange=overrides=>JSON.stringify({schemaVersion:1,overrides});
  for(const [file,error] of [
    ['{',/invalid JSON/],
    ['[]',/JSON object/],
    ['{"schemaVersion":2,"overrides":{}}',/schemaVersion/],
    ['{"schemaVersion":1,"overrides":[]}',/overrides/],
    [exchange({[sidebar]:480,[lift]:'400'}),/archive\.liftEndMs/],
    [exchange({[sidebar]:480.5}),/sidebarPreferredWidth/],
    [exchange({[sidebar]:900}),/sidebarPreferredWidth/],
    [exchange({[count]:{x:1.1,y:.2}}),/archive\.positions\.count/],
    [exchange({[count]:{x:.3,y:.2,unit:'px'}}),/archive\.positions\.count/],
    ['{"schemaVersion":1,"overrides":{"archive.height":1e309}}',/archive\.height/],
    [exchange({[lift]:600}),/must be greater/],
    [exchange({[lift]:500,[total]:500}),/must be greater/],
    [exchange({retired:'多'.repeat(Math.floor(visual.maxExchangeBytes/2))}),/exceeds/],
  ])assert.throws(()=>visual.previewImport(file),error);
  assert.deepEqual(json(visual.exportParameters()),before);
  assert.deepEqual(json(visual.status()),status);
  assert.deepEqual([...storage],stored);
});

test('confirmed import replaces sparse overrides atomically as one undoable operation',()=>{
  const {visual:source}=visualFixture();
  source.update({[sidebar]:320,'archive.height':null,[count]:{x:.33,y:.67},[lift]:650});
  const file=source.exportParameters();
  file.changes['archive.panelShift']={suggestedValue:72};
  file.overrides['archive.removed']=null;
  const {visual,storage}=visualFixture();
  visual.update({[sidebar]:500,'archive.paneWidth':250});
  assert.equal(visual.save(),true);
  const stored=[...storage],before=json(visual.exportParameters().overrides);
  const preview=visual.previewImport(JSON.stringify(file));
  const events=[];
  for(const group of ['workbench','archive'])visual.subscribe(group,event=>events.push({group,...event}));
  assert.equal(visual.applyImport(preview),true);
  const imported=json(visual.exportParameters().overrides);
  assert.deepEqual(imported,{[sidebar]:320,'archive.height':null,[count]:{x:.33,y:.67},[lift]:650,[total]:651});
  assert.deepEqual(events.map(({group,phase})=>[group,phase]),[['workbench','finish'],['archive','finish']]);
  assert.equal(visual.status().dirty,true);
  assert.deepEqual([...storage],stored);

  visual.undo();
  assert.deepEqual(json(visual.exportParameters().overrides),before);
  assert.equal(visual.status().dirty,false);
  visual.redo();
  assert.deepEqual(json(visual.exportParameters().overrides),imported);
  assert.equal(visual.status().dirty,true);
  visual.save();
  assert.deepEqual(json(visualFixture(storage).visual.exportParameters().overrides),imported);

  const empty=visual.previewImport('{"schemaVersion":1,"overrides":{}}');
  assert.equal(empty.applied.length,0);
  assert.equal(empty.removed.length,5);
  assert.equal(visual.applyImport(empty),true);
  assert.deepEqual(json(visual.exportParameters().overrides),{});
  assert.equal(visual.values('workbench').sidebarPreferredWidth,420);
  visual.undo();
  assert.deepEqual(json(visual.exportParameters().overrides),imported);
});

test('stale, disabled or already confirmed previews cannot replace working overrides',()=>{
  const {visual}=visualFixture();
  const file='{"schemaVersion":1,"overrides":{"archive.height":125}}';
  const beforeEdit=visual.previewImport(file);
  visual.update({[sidebar]:500});
  visual.undo();
  assert.equal(visual.applyImport(beforeEdit),false);
  assert.equal(visual.status().canRedo,true);
  const unchanged=visual.previewImport('{"schemaVersion":1,"overrides":{"archive.retired":null}}');
  assert.equal(unchanged.applied.length,0);
  assert.equal(visual.applyImport(unchanged),true);
  assert.equal(visual.status().canRedo,true);

  const beforeModeChange=visual.previewImport(file);
  visual.setEnabled(false);
  assert.equal(visual.applyImport(beforeModeChange),false);
  visual.setEnabled(true);
  assert.equal(visual.applyImport(beforeModeChange),false);

  const current=visual.previewImport(file);
  assert.equal(visual.applyImport(current),true);
  assert.equal(visual.applyImport(current),false);
  assert.equal(visual.status().canRedo,false);
  assert.deepEqual(json(visual.exportParameters().overrides),{'archive.height':125});
});
