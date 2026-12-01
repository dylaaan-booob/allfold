'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const snapshotKey='allfold.developer-snapshot',layoutKey='allfold.workbench-layout';
const sidebar='workbench.sidebarPreferredWidth',count='array.positions.count',lift='array.liftEndMs',total='array.totalDurationMs';
const scripts=['appearance.js','workspace-layout-model.js','visual-debug-state.js'].map(name=>
  fs.readFileSync(path.join(__dirname,'../../frontend/ui',name),'utf8')).join('\n');
const json=value=>JSON.parse(JSON.stringify(value));
function visualFixture(storage=new Map([['allfold.developer-mode','true'],[layoutKey,'{"sidebarPreferredWidth":420}']]),media={}){
  const properties=new Map();
  const root={style:{setProperty:(name,value)=>properties.set(name,value)},dataset:{}};
  const window={matchMedia:query=>media[query],document:{documentElement:root}};
  vm.runInNewContext(scripts,{window,TextEncoder,crypto:require('node:crypto').webcrypto,localStorage:{
    getItem:key=>storage.get(key)??null,
    setItem:(key,value)=>storage.set(key,value),
  }});
  return {visual:window.visualDebug,appearance:window.allfoldAppearance,storage,properties};
}

test('export keeps sparse overrides and suggests only changes from source defaults',()=>{
  const {visual,storage}=visualFixture();
  visual.update({[sidebar]:320,'array.height':null,[count]:{x:.12345,y:.93},[lift]:700});
  const before=[...storage];
  const exported=json(visual.exportParameters({
    viewportWidth:600,viewportHeight:480,devicePixelRatio:2,visualViewportScale:1,
    sidebarEffectiveWidth:260,path:'/private/location',token:'sensitive',
  }));
  assert.deepEqual(exported,{
    schemaVersion:2,
    baseline:{applicationVersion:null,buildId:null,defaults:{
      [sidebar]:320,'array.height':null,[count]:null,[lift]:180,[total]:600,
    }},
    overrides:{[sidebar]:320,'array.height':null,[count]:{x:.12345,y:.93},[lift]:700,[total]:701},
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
  visual.update({'array.height':200},'input',owner);
  visual.update({'array.height':225},'input',owner);
  assert.deepEqual(json(visual.exportParameters().overrides),{'array.height':225});
  assert.equal(visual.update({'array.height':250},'input',owner),false);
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
  first.environment['array.height']=312.5;
  const preview=visual.previewImport(JSON.stringify(first));
  assert.deepEqual(json(preview.applied),[]);
  assert.equal(visual.applyImport(preview),true);
  assert.deepEqual(json(visual.exportParameters().overrides),{});
  assert.deepEqual(json(visual.status()),status);
  assert.deepEqual([...storage],stored);
});

test('an older source baseline previews replacement, skipped IDs and known default changes',()=>{
  const {visual,storage}=visualFixture();
  visual.update({[sidebar]:480,'array.height':275.5});
  const before=json(visual.exportParameters()),stored=[...storage];
  const preview=visual.previewImport(JSON.stringify({
    schemaVersion:2,
    baseline:{applicationVersion:'0.0.9',buildId:'ab123cd',defaults:{[sidebar]:300,[count]:null,[lift]:200}},
    overrides:{[sidebar]:320,[count]:{x:.58,y:.27},[lift]:400,
      'array.retired':true,['__proto__']:{polluted:true},constructor:'ignored'},
    changes:{[total]:{suggestedValue:800}},environment:{sidebarPreference:475,path:'ignored'},
  }));
  assert.deepEqual(json(preview),{
    applied:[{id:sidebar,value:320},{id:count,value:{x:.58,y:.27}},{id:lift,value:400}],
    removed:[{id:'array.height',value:275.5}],
    skipped:['array.retired','__proto__','constructor'],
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
  const exchange=overrides=>JSON.stringify({schemaVersion:2,overrides});
  for(const [file,error] of [
    ['{',/invalid JSON/],
    ['[]',/JSON object/],
    ['{"schemaVersion":3,"overrides":{}}',/schemaVersion/],
    ['{"schemaVersion":2,"overrides":[]}',/overrides/],
    [exchange({[sidebar]:480,[lift]:'400'}),/array\.liftEndMs/],
    [exchange({[sidebar]:480.5}),/sidebarPreferredWidth/],
    [exchange({[sidebar]:900}),/sidebarPreferredWidth/],
    [exchange({'reader.gutter':-1}),/reader\.gutter/],
    [exchange({[count]:{x:1.1,y:.2}}),/array\.positions\.count/],
    [exchange({[count]:{x:.3,y:.2,unit:'px'}}),/array\.positions\.count/],
    ['{"schemaVersion":2,"overrides":{"array.height":1e309}}',/array\.height/],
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
  source.update({[sidebar]:320,'reader.maxWidth':600,'array.height':null,[count]:{x:.33,y:.67},[lift]:650});
  const file=source.exportParameters();
  file.overrides['array.shelfCapacity']=6;
  file.overrides['array.removed']=null;
  const {visual,storage}=visualFixture();
  visual.update({[sidebar]:500,'array.minSlots':5});
  assert.equal(visual.save(),true);
  const stored=[...storage],before=json(visual.exportParameters().overrides);
  const preview=visual.previewImport(JSON.stringify(file));
  assert.ok(preview.skipped.includes('array.shelfCapacity'));
  const events=[];
  for(const group of ['workbench','reader','array'])visual.subscribe(group,event=>events.push({group,...event}));
  assert.equal(visual.applyImport(preview),true);
  const imported=json(visual.exportParameters().overrides);
  assert.deepEqual(imported,{[sidebar]:320,'reader.maxWidth':600,'array.height':null,[count]:{x:.33,y:.67},[lift]:650,[total]:651});
  assert.deepEqual(events.map(({group,phase})=>[group,phase]),[['workbench','finish'],['reader','finish'],['array','finish']]);
  assert.equal(visual.values('reader').maxWidth,600);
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

  const empty=visual.previewImport('{"schemaVersion":2,"overrides":{}}');
  assert.equal(empty.applied.length,0);
  assert.equal(empty.removed.length,6);
  assert.equal(visual.applyImport(empty),true);
  assert.deepEqual(json(visual.exportParameters().overrides),{});
  assert.equal(visual.values('workbench').sidebarPreferredWidth,420);
  visual.undo();
  assert.deepEqual(json(visual.exportParameters().overrides),imported);
});

test('stale, disabled or already confirmed previews cannot replace working overrides',()=>{
  const {visual}=visualFixture();
  const file='{"schemaVersion":2,"overrides":{"array.height":125}}';
  const beforeEdit=visual.previewImport(file);
  visual.update({[sidebar]:500});
  visual.undo();
  assert.equal(visual.applyImport(beforeEdit),false);
  assert.equal(visual.status().canRedo,true);
  const unchanged=visual.previewImport('{"schemaVersion":2,"overrides":{"array.retired":null}}');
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
  assert.deepEqual(json(visual.exportParameters().overrides),{'array.height':125});
});

test('normal preferences, System changes and branch-specific colors preserve the saved developer baseline',()=>{
  const query=()=>({matches:false,addEventListener(type,fn){this.change=fn;}});
  const dark=query(),reduce=query();
  const {visual,appearance,storage}=visualFixture(undefined,{'(prefers-color-scheme: dark)':dark,'(prefers-reduced-motion: reduce)':reduce});
  const bg='appearance.palette.classic.dark.bg';
  appearance.setPreference('mode','system');
  assert.equal(appearance.current.colors.bg,'#eeede7');
  dark.matches=true;dark.change();
  assert.equal(appearance.current.colors.bg,'#0b0b0b');
  assert.equal(appearance.preference('mode'),'system');
  assert.equal(visual.status().canUndo,false);
  const owner=visual.begin();
  visual.update({[bg]:'#123456'},'input',owner);
  visual.update({[bg]:'#345678'},'input',owner);
  visual.finish([bg],owner);
  assert.equal(appearance.current.hasActiveOverrides,true);
  dark.matches=false;dark.change();
  assert.equal(appearance.current.hasActiveOverrides,false);
  dark.matches=true;dark.change();
  assert.equal(appearance.current.colors.bg,'#345678');
  visual.undo();
  assert.equal(appearance.current.colors.bg,'#0b0b0b');
  assert.equal(visual.status().canUndo,false);
  visual.redo();
  visual.update({'appearance.palette':'classic'});
  assert.equal(visual.save(),true);
  appearance.setPreference('palette','hearth');
  reduce.matches=true;reduce.change();
  assert.equal(visual.status().dirty,false);
  assert.equal(appearance.current.palette,'classic');
  assert.equal(appearance.current.reducedMotion,true);
  visual.setEnabled(false);
  assert.equal(appearance.current.colors.bg,'#140b05');
  visual.setEnabled(true);
  visual.inherit('appearance.palette');
  assert.equal(appearance.current.palette,'hearth');
  const file=visual.exportParameters();
  assert.equal(file.overrides[bg],'#345678');
  const sameColor=visual.previewImport(JSON.stringify({...file,baseline:{defaults:{[bg]:'#0B0B0B'}}}));
  assert.deepEqual(json(sameColor.baselineChanges),[]);
  const preview=visual.previewImport(JSON.stringify({...file,baseline:{defaults:{[bg]:'#ab1234','appearance.mode':'system'}}}));
  assert.deepEqual(json(preview.baselineChanges),[
    {id:'appearance.mode',exportedDefault:'system',currentDefault:'light'},
    {id:bg,exportedDefault:'#ab1234',currentDefault:'#0b0b0b'},
  ]);
  assert.equal(visual.applyImport(preview),true);
  const restored=visualFixture(storage).appearance;
  assert.equal(restored.current.palette,'classic');
  assert.equal(restored.preference('palette'),'hearth');
  assert.equal(visual.update({[bg]:'red'}),false);
  assert.throws(()=>visual.previewImport(JSON.stringify({...file,overrides:{'appearance.abstractSize':'110'}})),/Invalid value/);
  visual.defaults();
  assert.equal(appearance.current.mode,'light');
  assert.equal(visual.hasOverride(bg),true);
  assert.equal(visual.hasOverride('appearance.mode'),true);
  assert.ok(JSON.stringify(visual.exportParameters(),null,2).length<visual.maxExchangeBytes);
});
test('invalid ordinary fields use formal defaults individually and failed saves retain usable session choices',()=>{
  const storage=new Map([['allfold.ui.appearance','{"palette":"sweetpie","abstractSize":"125","uiFont":"system-sans"}']]);
  const {appearance}=visualFixture(storage);
  assert.equal(appearance.current.palette,'classic');
  assert.equal(appearance.current.abstractSize,100);
  assert.equal(appearance.current.uiFont,'system-sans');
  storage.set=()=>{throw Error('quota');};
  appearance.setPreference('readingFont','system-sans');
  assert.equal(appearance.current.readingFont,'system-sans');
  assert.match(appearance.storageError,/未保存/);
  assert.throws(()=>appearance.setPreference('abstractSize',120),/Invalid/);
});

test('CUSTOM derives the selected mode from six ordinary source colors, including after restart',()=>{
  const storage=new Map(),dark={matches:false,addEventListener(type,fn){this.change=fn;}};
  const {appearance,visual}=visualFixture(storage,{'(prefers-color-scheme: dark)':dark});
  const custom={light:{bg:'#d0e0ff',fg:'#221144',accent:'#202060'},dark:{bg:'#001133',fg:'#fffabc',accent:'#ffffee'}};
  assert.equal(visual.enabled,false);
  for(const [mode,source] of Object.entries(custom))
    for(const [key,value] of Object.entries(source))appearance.setCustomColor(mode,key,value);
  appearance.setPreference('palette','custom');
  appearance.setPreference('mode','system');
  assert.equal(appearance.current.colors['fg-soft'],'#453a69');
  assert.equal(appearance.current.colors.panel,'#d6e7ff');
  assert.equal(appearance.current.colors['on-accent'],custom.light.bg);
  dark.matches=true;dark.change();
  assert.equal(appearance.current.colors.fg,custom.dark.fg);
  assert.equal(appearance.current.colors['on-accent'],custom.dark.bg);
  appearance.setPreference('palette','classic');
  assert.equal(appearance.current.colors.bg,'#0b0b0b');
  const reopened=visualFixture(storage).appearance;
  reopened.setPreference('palette','custom');
  assert.deepEqual(json(reopened.preference('custom')),custom);
  assert.equal(reopened.current.colors.accent,custom.light.accent);
});

test('display percentages persist independently and developer scale overrides inherit the updated ordinary choice',()=>{
  const {appearance,visual,storage,properties}=visualFixture();
  for(const key of ['uiTextSize','arrayScale','inspectionScale'])assert.equal(appearance.current[key],100);
  const beforeAbstract=properties.get('--text-abstract');
  appearance.setPreference('abstractSize',125);
  appearance.setPreference('uiTextSize',150);
  assert.equal(appearance.current.sizes.label,19.5);
  assert.equal(properties.get('--text-body'),'21px');
  assert.equal(properties.get('--text-abstract'),beforeAbstract);
  assert.equal(properties.get('--abstract-scale'),'1.25');
  assert.equal(properties.get('--ui-text-scale'),'1.5');
  let change;
  appearance.subscribe(event=>{change=event;});
  appearance.setPreference('arrayScale',115);
  assert.equal(change.arrayScaleChanged,true);
  assert.equal(change.inspectionScaleChanged,false);
  appearance.setPreference('inspectionScale',130);
  visual.update({'appearance.arrayScale':80});
  appearance.setPreference('arrayScale',90);
  assert.equal(appearance.current.arrayScale,80);
  assert.equal(appearance.current.inspectionScale,130);
  visual.inherit('appearance.arrayScale');
  assert.equal(appearance.current.arrayScale,90);
  const reopened=visualFixture(storage).appearance;
  assert.equal(reopened.current.uiTextSize,150);
  assert.equal(reopened.current.arrayScale,90);
  assert.equal(reopened.current.inspectionScale,130);
  assert.throws(()=>appearance.setPreference('arrayScale','90'),/Invalid/);
});

test('GRID density persists and inherits the latest ordinary choice independently of its spacing overrides',()=>{
  const {appearance,visual,storage}=visualFixture();
  const id='appearance.gridDensity';
  assert.equal(appearance.current.gridDensity,24);
  for(const density of [12,24,48,80]){
    appearance.setPreference('gridDensity',density);
    assert.equal(visualFixture(storage).appearance.current.gridDensity,density);
  }
  assert.throws(()=>appearance.setPreference('gridDensity',40),/Invalid/);
  assert.equal(visual.update({[id]:12,'grid.gap':12,'grid.inset':20,'grid.sectionGap':32}),true);
  assert.deepEqual(json(visual.values('grid')),{gap:12,inset:20,sectionGap:32});
  assert.equal(visual.save(),true);
  const reopened=visualFixture(storage);
  assert.equal(reopened.appearance.current.gridDensity,12);
  assert.equal(reopened.visual.values('grid').sectionGap,32);
  appearance.setPreference('gridDensity',48);
  assert.equal(appearance.current.gridDensity,12);
  assert.equal(visual.update({'grid.inset':-1}),false);
  visual.inherit(id);
  assert.equal(appearance.current.gridDensity,48);
  visual.undo();
  assert.equal(appearance.current.gridDensity,12);
  visual.setEnabled(false);
  assert.equal(appearance.current.gridDensity,48);
  assert.deepEqual(json(visual.values('grid')),{gap:16,inset:24,sectionGap:24});
});

test('user presets restore ordinary CUSTOM sources, mode and case without capturing overrides or display choices',()=>{
  const dark={matches:true,addEventListener(type,fn){this.change=fn;}};
  const {appearance,visual,storage}=visualFixture(undefined,{'(prefers-color-scheme: dark)':dark});
  const custom={light:{bg:'#d0e0ff',fg:'#221144',accent:'#dd0000'},dark:{bg:'#21004c',fg:'#eeeeba',accent:'#99ffee'}};
  for(const [mode,source] of Object.entries(custom))
    for(const [key,value] of Object.entries(source))appearance.setCustomColor(mode,key,value);
  appearance.setPreference('palette','custom');
  appearance.setPreference('mode','system');
  appearance.setPreference('caseId','blackout');
  visual.update({'appearance.palette.custom.dark.accent':'#ff1111','appearance.caseId':'white'});
  assert.equal(appearance.current.colors.accent,'#ff1111');
  assert.equal(appearance.current.caseId,'white');
  const id=appearance.savePreset('Deep water');
  assert.deepEqual(json(appearance.userPresets),[{id,name:'Deep water',palette:'custom',mode:'system',caseId:'blackout',custom}]);
  appearance.setCustomColor('dark','accent','#dd6622');
  appearance.setCustomColor('light','fg','#123456');
  const independent={uiFont:'system-sans',readingFont:'system-sans',uiTextSize:125,abstractSize:110,
    arrayScale:115,inspectionScale:130,gridDensity:80,motion:'reduce'};
  for(const [name,value] of Object.entries(independent))appearance.setPreference(name,value);
  assert.deepEqual(json(appearance.builtinPresets.map(({name,palette,caseId})=>[name,palette,caseId])),[
    ['CLASSIC','classic','white'],['BLACKOUT','classic','blackout'],['HAZARD','hazard','hazard'],
    ['HEARTH','hearth','frost'],['MATCHA','matcha','marble'],['COLD FRONT','front','tide'],
    ['LIVEWIRE','livewire','glass'],['FLARE','flare','coral'],
  ]);
  for(const preset of appearance.builtinPresets){
    appearance.applyPreset(preset.id);
    assert.equal(appearance.preference('mode'),'system');
    assert.equal(appearance.preference('caseId'),preset.caseId);
    assert.equal(appearance.preference('palette'),preset.palette);
  }
  appearance.restoreDefaultPreset();
  assert.equal(appearance.preference('mode'),'light');
  assert.equal(appearance.preference('caseId'),'white');
  assert.equal(appearance.preference('palette'),'classic');
  const reopened=visualFixture(storage).appearance;
  assert.equal(reopened.userPresets.length,1);
  reopened.applyPreset(id);
  assert.equal(reopened.current.mode,'system');
  assert.equal(reopened.current.resolvedMode,'light');
  assert.equal(reopened.current.caseId,'blackout');
  assert.deepEqual(json(reopened.preference('custom')),custom);
  assert.equal(reopened.current.palette,'custom');
  for(const [name,value] of Object.entries(independent))assert.equal(reopened.current[name],value);
  reopened.deletePreset(id);
  assert.equal(visualFixture(storage).appearance.userPresets.length,0);
  assert.equal(reopened.current.caseId,'blackout');
  assert.equal(reopened.current.palette,'custom');
});

test('CUSTOM case presets retain their recipe across edits, reload and an Inspector case override',()=>{
  const {appearance,visual,storage}=visualFixture();
  const first={base:'#2b3240',accent:'#e2722b',pattern:'stripes'};
  const second={base:'#7fa37a',accent:'#84aecb',pattern:'blocks'};
  assert.deepEqual(json(appearance.preference('customCase')),first);
  assert.equal(appearance.current.frost,true);
  appearance.setCustomCase(first);
  appearance.setPreference('frost',false);
  const id=appearance.savePreset('Striped case');
  visual.update({'appearance.caseId':'white'});
  appearance.setCustomCase(second);
  assert.equal(appearance.current.caseId,'white');
  assert.deepEqual(json(appearance.preference('customCase')),second);
  assert.throws(()=>appearance.setCustomCase({...second,pattern:'__proto__'}),/recipe/);
  assert.throws(()=>appearance.setCustomCase({...second,base:'#abcabc'}),/recipe/);
  const reopened=visualFixture(storage).appearance;
  assert.deepEqual(json(reopened.preference('customCase')),second);
  assert.deepEqual(json(reopened.userPresets[0].customCase),first);
  const changes=[];
  reopened.subscribe(event=>changes.push(event.caseChanged));
  reopened.applyPreset(id);
  assert.deepEqual(changes,[true]);
  assert.equal(reopened.current.caseId,'custom');
  assert.deepEqual(json(reopened.current.customCase),first);
  assert.equal(reopened.current.frost,false);
  assert.equal(Object.hasOwn(reopened.userPresets[0],'frost'),false);
});

test('ARRAY slot limits and decimal steps are validated together in edits and exchange',()=>{
  const {visual,storage}=visualFixture();
  const min='array.minSlots',max='array.maxSlots',scale='array.caseScale';
  assert.equal(visual.update({[max]:7}),false);
  assert.equal(visual.update({[min]:6,[max]:7,[scale]:.63}),true);
  assert.equal(visual.update({[scale]:.634}),false);
  assert.throws(()=>visual.previewImport(JSON.stringify({schemaVersion:2,overrides:{[min]:20,[max]:12}})),/must be at most/);
  visual.save();
  const reopened=visualFixture(storage).visual;
  assert.deepEqual([reopened.values('array').minSlots,reopened.values('array').maxSlots,reopened.values('array').caseScale],[6,7,.63]);
  reopened.inherit(min);
  assert.deepEqual([reopened.values('array').minSlots,reopened.values('array').maxSlots],[10,10]);
  assert.equal(reopened.update({[lift]:650}),true);
  reopened.inherit(total);
  assert.equal(reopened.hasOverride(total),false);
  assert.deepEqual([reopened.values('array').liftEndMs,reopened.values('array').totalDurationMs],[599,600]);
  reopened.undo();
  assert.deepEqual([reopened.values('array').liftEndMs,reopened.values('array').totalDurationMs],[650,651]);
});

test('older Appearance settings and presets keep active fields on the next ordinary save',()=>{
  const key='allfold.ui.appearance';
  const custom={light:{bg:'#eeeedd',fg:'#111122',accent:'#c04e25'},dark:{bg:'#122330',fg:'#e4e9ce',accent:'#4fc9b2'}};
  const customCase={base:'#7fa37a',accent:'#84aecb',pattern:'blocks'};
  const preset={id:'user:old',name:'Saved combination',palette:'custom',mode:'dark',caseId:'custom',custom,customCase};
  const previous=JSON.stringify({palette:'flare',caseId:'frost',readingFont:'system-sans',roomCase:'white',
    roomLightWhite:'l3',userPresets:[{...preset,roomCase:'blackout',roomLight:'unrecognized'}]});
  const storage=new Map([[key,previous]]);
  const {appearance}=visualFixture(storage);
  assert.equal(storage.get(key),previous);
  assert.equal(appearance.current.palette,'flare');
  assert.equal(appearance.current.caseId,'frost');
  assert.deepEqual(json(appearance.userPresets),[preset]);
  appearance.applyPreset(preset.id);
  const saved=JSON.parse(storage.get(key));
  assert.equal(saved.palette,'custom');
  assert.equal(saved.mode,'dark');
  assert.equal(saved.caseId,'custom');
  assert.deepEqual(saved.custom,custom);
  assert.deepEqual(saved.customCase,customCase);
  assert.equal(saved.readingFont,'system-sans');
  assert.equal(Object.hasOwn(saved,'roomCase'),false);
  assert.equal(Object.hasOwn(saved,'roomLightWhite'),false);
  assert.deepEqual(saved.userPresets,[preset]);
});

test('older Inspector snapshots and imports retain active overrides through save, export and Undo',()=>{
  const previous=JSON.stringify({version:2,overrides:{'array.caseScale':.7,'appearance.roomCase':'white','room.fadeMs':260}});
  const storage=new Map([['allfold.developer-mode','true'],[snapshotKey,previous]]);
  const {visual}=visualFixture(storage);
  assert.equal(storage.get(snapshotKey),previous);
  assert.equal(visual.values('array').caseScale,.7);
  assert.deepEqual(json(visual.exportParameters().overrides),{'array.caseScale':.7});
  const preview=visual.previewImport(JSON.stringify({schemaVersion:2,overrides:{
    'appearance.roomLightWhite':'l3','room.pressMs':250,'grid.gap':8,
  }}));
  assert.deepEqual(json(preview.skipped),['appearance.roomLightWhite','room.pressMs']);
  assert.ok(visual.applyImport(preview));
  assert.equal(visual.values('grid').gap,8);
  assert.deepEqual(json(visual.exportParameters().overrides),{'grid.gap':8});
  visual.undo();
  assert.deepEqual(json(visual.exportParameters().overrides),{'array.caseScale':.7});
  assert.ok(visual.save());
  assert.deepEqual(JSON.parse(storage.get(snapshotKey)),{version:2,overrides:{'array.caseScale':.7}});
});
