'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {taskUI}=require('./task-ui-fixture.cjs');
const idle={phase:'idle',active:false,can_cancel:false};
const request=async url=>url.includes('/queue')?{services:[]}:idle;

test('Array disabled starts in LIST and cannot be selected until the preference is reversed',async()=>{
  const f=await taskUI('workspace-list.js',{request,arrayDisabled:true,layout:'array',page:'workspace'});
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'list');
  assert.equal(f.get('selected-view').hidden,false);
  assert.equal(f.get('list-view').hidden,false);
  assert.equal(f.get('workspace-array').hidden,true);
  await f.get('workspace-array').emit('click');
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'list');
  f.setArrayDisabled(false);
  await f.window.emit('ui-preferences-changed',{name:'arrayDisabled',value:false});
  assert.equal(f.get('workspace-array').hidden,false);
  await f.get('workspace-array').emit('click');
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'array');
});

test('disabling Array waits for a busy reader and preserves the Workspace parent',async()=>{
  const f=await taskUI('workspace-list.js',{request,layout:'array',page:'workspace'});
  let busy=true;f.window.workspaceReader.busy=()=>busy;
  f.setArrayDisabled(true);
  await f.window.emit('ui-preferences-changed',{name:'arrayDisabled',value:true});
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'array');
  assert.equal(f.get('workspace-array').hidden,true);
  busy=false;
  await f.window.emit('paper-reading-state');
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'list');
  assert.equal(f.get('selected-view').hidden,false);
  assert.equal(f.get('list-view').hidden,false);
});

test('disabled Array waits outside Workspace and applies on returning to Workspace',async()=>{
  const f=await taskUI('workspace-list.js',{request,layout:'array',page:'settings'});
  f.setArrayDisabled(true);
  await f.window.emit('ui-preferences-changed',{name:'arrayDisabled',value:true});
  assert.equal(f.page(),'settings');
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'array');
  f.setPage('workspace');
  await f.window.emit('workspace-navigation-state');
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'list');
});

test('Paper navigation locates the current Candidate, Downloaded or Trash entry and rejects missing Papers',async()=>{
  const journal={key:'journal-1',name:'Test Journal'};
  const papers=['candidate','downloaded','trash'].map(status=>({paper:{id:status+'-1',title:status,status},journal}));
  const f=await taskUI('workspace-list.js',{request,arrayDisabled:true,page:'workspace',papers});
  assert.equal(f.window.workspaceList.openPaper('candidate-1'),true);
  assert.equal(f.get('list-view').dataset.status,'candidates');
  assert.equal(f.get('list-index').children[0].getAttribute('aria-current'),'true');
  assert.equal(f.window.workspaceList.openPaper('downloaded-1'),true);
  assert.equal(f.page(),'workspace');
  assert.equal(f.get('list-view').dataset.status,'downloaded');
  assert.equal(f.get('list-index').children[0].dataset.indexId,'downloaded-1');
  assert.equal(f.window.workspaceList.openPaper('trash-1'),true);
  assert.equal(f.get('list-view').dataset.status,'trash');
  assert.equal(f.get('list-index').children[0].dataset.indexId,'trash-1');
  assert.equal(f.window.workspaceList.openPaper('missing-1'),false);
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'list');
  assert.equal(f.get('list-view').hidden,false);
});

test('startup waits for Workspace readiness before applying the disabled ARRAY layout',async()=>{
  const f=await taskUI('workspace-list.js',{request,arrayDisabled:true,layout:'array',page:'workspace',bridgeReady:false});
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'array');
  assert.equal(f.window.workspaceList.openPaper('paper-1'),false);
  f.setBridgeReady(true);
  await f.window.emit('workspace-ready');
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'list');
  assert.equal(f.get('list-view').hidden,false);
});

test('a missing linked Paper leaves a usable LIST page and an explicit notice',async()=>{
  const f=await taskUI('workspace-list.js',{request,arrayDisabled:true,layout:'array',page:'workspace',
    initialLink:{view:'list',paper:'missing-1'}});
  assert.equal(f.get('selected-view').dataset.workspaceLayout,'list');
  assert.equal(f.get('selected-view').hidden,false);
  assert.equal(f.get('list-view').hidden,false);
  assert.equal(f.calls.filter(call=>call[0]==='notice').length,1);
  assert.match(f.calls.find(call=>call[0]==='notice')[1],/Paper.*不在当前/);
});
