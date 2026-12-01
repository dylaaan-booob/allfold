'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');

function preferences(saved={},storageError=false) {
  const storage=new Map(Object.entries(saved)),events=[];
  const window={dispatchEvent:event=>events.push(event)};
  const context=vm.createContext({window,CustomEvent:class {constructor(type,options){this.type=type;this.detail=options.detail;}},
    localStorage:{getItem:key=>storage.get(key)??null,setItem(key,value){if(storageError)throw Error('Storage unavailable');storage.set(key,value);}}});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../../frontend/ui/ui-preferences.js'),'utf8'),context);
  return {api:window.allfoldUIPreferences,storage,events};
}

test('fullscreen tasks stay enabled with legacy animation and ARRAY values',()=>{
  for(const oldValue of ['true','false']){
    const {api}=preferences({'allfold.run-animation-disabled':oldValue,'allfold.ui.array-disabled':oldValue});
    assert.equal(api.fullscreenDisabled(),false);
  }
});
test('fullscreen preference persists and publishes only a changed value',()=>{
  const {api,storage,events}=preferences();
  api.setFullscreenDisabled(true);
  api.setFullscreenDisabled(true);
  assert.equal(api.fullscreenDisabled(),true);
  assert.deepEqual(events.map(event=>({type:event.type,...event.detail})),[
    {type:'ui-preferences-changed',name:'fullscreenDisabled',value:true},
  ]);
  assert.equal(preferences(Object.fromEntries(storage)).api.fullscreenDisabled(),true);
});

test('invalid local values use the default and storage failure keeps the session preference',()=>{
  const {api,events}=preferences({'allfold.ui.fullscreen-disabled':'yes'},true);
  assert.equal(api.fullscreenDisabled(),false);
  assert.throws(()=>api.setFullscreenDisabled(true),/Storage unavailable/);
  assert.equal(api.fullscreenDisabled(),true);
  assert.equal(events[0].detail.value,true);
  assert.throws(()=>api.setFullscreenDisabled('true'),/boolean/);
  assert.equal(api.fullscreenDisabled(),true);
});

test('startup skip persists across restarts independently of Run and Style',()=>{
  const {api,storage}=preferences({'allfold.ui.fullscreen-disabled':'true'});
  assert.equal(api.skipStartupIntro(),false);
  api.setSkipStartupIntro(true);
  const appearance=preferencesContextAppearance(storage);
  appearance.applyPreset('builtin:glass');
  appearance.restoreDefaultPreset();
  const restored=preferences(Object.fromEntries(storage)).api;
  assert.equal(restored.skipStartupIntro(),true);
  assert.equal(restored.fullscreenDisabled(),true);
  restored.setFullscreenDisabled(false);
  assert.equal(restored.skipStartupIntro(),true);
});

function preferencesContextAppearance(storage){
  const window={};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../../frontend/ui/appearance.js'),'utf8'),{
    window,localStorage:{getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value)},
  });
  return window.allfoldAppearance;
}
