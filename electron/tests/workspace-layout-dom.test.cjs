'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs'),os=require('node:os');
const runFixture=require('./fixture-process.cjs');
const run=(t,executable,args,options={})=>runFixture(t,executable,args,{
  timeout:55000,maxBuffer:1024*1024,env:{...process.env,ELECTRON_RUN_AS_NODE:''},...options,
}).catch(error=>{throw Error(`${error.message}\n${error.stdout || ''}\n${error.stderr || ''}`);});
test('Research Workspace uses shared Papers and preserves independent Library and Reader state',{timeout:90000},async t=>{
  const temp=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'allfold-reader-chain-')));
  t.after(()=>fs.rmSync(temp,{recursive:true,force:true}));
  const native=path.join(temp,'native.json'),workspace=path.join(temp,'workspace.json');
  const env={...process.env,ELECTRON_RUN_AS_NODE:''};
  await run(t,require('electron'),[path.join(__dirname,'document-extraction.fixture.cjs'),path.join(temp,'profile'),native,'--sample-only']);
  const python=process.env.ALLFOLD_SOLVER_TEST_PYTHON || path.resolve(__dirname,'../../.venv/bin/python');
  const pipeline=await run(t,python,[path.join(__dirname,'../../tests/document_metadata_pipeline.py'),native,workspace],
    {env:{...env,PYTHONPATH:path.resolve(__dirname,'../../src')}});
  assert.match(pipeline.stdout,/METADATA PIPELINE PASS/);
  const {stdout:result}=await run(t,require('electron'),[path.join(__dirname,'workspace-layout-dom.fixture.cjs'),workspace]);
  assert.match(result,/LAYOUT DOM PASS/);
});
test('Literature and Library share the Paper Reader while Workspace selection stays active',async t=>{
  const {stdout}=await run(t,require('electron'),[path.join(__dirname,'workspace-layout-dom.fixture.cjs'),'--papers']);
  assert.match(stdout,/SHARED PAPER PRESENTATION DOM PASS/);
});
test('a zero-Paper Journal supports normal-motion Inspection and Replay through Paper updates',{timeout:45000},async t=>{
  const {stdout}=await run(t,require('electron'),[path.join(__dirname,'workspace-layout-dom.fixture.cjs'),'--inspection-replay'],{timeout:35000});
  assert.match(stdout,/INSPECTION REPLAY DOM PASS/);
});
test('Style applies ordinary combinations and independent display sizes across navigation and reload',async t=>{
  const {stdout}=await run(t,require('electron'),[path.join(__dirname,'workspace-layout-dom.fixture.cjs'),'--style']);
  assert.match(stdout,/STYLE DOM PASS/);
});
test('GRID and ARRAY share the Service-organized Source directory',async t=>{
  const {stdout}=await run(t,require('electron'),[path.join(__dirname,'workspace-layout-dom.fixture.cjs'),'--grid']);
  assert.match(stdout,/GRID DOM PASS/);
});
test('startup Intro renders its continuous 2D sequence with effective Appearance colors',async t=>{
  const {stdout}=await run(t,require('electron'),[path.join(__dirname,'workspace-layout-dom.fixture.cjs'),'--intro-frames']);
  assert.match(stdout,/INTRO FRAMES PASS/);
});
test('a failed Intro module leaves the Workspace loading status and navigation usable',async t=>{
  const {stdout}=await run(t,require('electron'),[path.join(__dirname,'workspace-layout-dom.fixture.cjs'),'--intro-failure']);
  assert.match(stdout,/INTRO FAILURE RECOVERY PASS/);
});
test('Logs Reset and Browser Session remain available without a whole-Repository Reset',async t=>{
  const {stdout}=await run(t,require('electron'),[path.join(__dirname,'workspace-layout-dom.fixture.cjs'),'--settings-reset']);
  assert.match(stdout,/SETTINGS RESET DOM PASS/);
});

test('Library Sources reviews conversion, opens Library Papers and configures Sources and Category',async t=>{
  const {stdout}=await run(t,require('electron'),[path.join(__dirname,'workspace-layout-dom.fixture.cjs'),'--library-sources']);
  assert.match(stdout,/LIBRARY SOURCES DOM PASS/);
});
