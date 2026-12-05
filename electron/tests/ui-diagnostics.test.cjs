'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {createLogger,withLogContext}=require('../src/shared/logging.cjs');

test('UI errors are recorded once per startup independently of presentation and task context',()=>{
  const output=[];
  const logger=createLogger({runtimeId:'fixture',scopeId:'a'.repeat(64),stderr:line=>output.push(JSON.parse(line))});
  const error={ui_category:'runtime',ui_error_type:'TypeError',ui_script:'workspace.js',ui_line:12,ui_column:5};
  withLogContext({workflow_id:'some_workflow'},()=>logger.logUIException(error));
  logger.logUIException({...error,ui_view:'library',ui_layout:'array'});
  assert.equal(output.length,1);
  assert.equal(output[0].event,'ui_exception');
  assert.equal(output[0].code,'ui_exception');
  assert.equal(output[0].workflow_id,undefined);
});

const {fixture,ErrorEvent,origin}=require('./ui-diagnostics.fixture.cjs');
const {initializeLogging,diagnosticsStatus}=require('../src/shared/logging.cjs');
const {ui_exception_limit:limit}=require('../../src/allfold/diagnostic_schema.json');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {randomUUID}=require('node:crypto');
const runFixture=require('./fixture-process.cjs');

test('an uncaught TypeError in a sandboxed Electron window reaches the recent diagnostics ZIP',{timeout:35000},async t=>{
  const root=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'allfold-ui-ipc-')));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  fs.writeFileSync(path.join(root,'fixture.yaml'),'name: Synthetic\n');
  const runtimeId=randomUUID(),marker='private-ui-message-'+randomUUID();
  const project=path.resolve(__dirname,'../..');
  const run=(executable,script,env)=>runFixture(t,executable,[script,root,runtimeId,marker],{
    env:{...process.env,...env},
  }).catch(error=>{
    throw new Error(`${path.basename(script)}: ${error.stderr || error.message}`,{cause:error});
  });
  const {stderr}=await run(require('electron'),path.join(__dirname,'ui-diagnostics-ipc.fixture.cjs'),
    {ELECTRON_RUN_AS_NODE:''});
  for(const line of stderr.split('\n').filter(line=>line.startsWith('{')))assert.ok(!line.includes(marker));
  await run(path.join(project,'.venv/bin/python'),path.join(project,'tests/electron_ui_diagnostics_export.py'),
    {PYTHONPATH:path.join(project,'src')});
});

function start(options={}) {
  const output=[];
  initializeLogging({runtimeId:'fixture',scopeId:'a'.repeat(64),stderr:line=>output.push(JSON.parse(line)),...options});
  return {output,...fixture()};
}
test('runtime, rejected Error, non-Error rejection and Intro failure use bounded facts across the preload',()=>{
  const {renderer,output}=start(),page=renderer();
  const script=origin+'/static/ui/workspace.js';
  page.emit('error',new ErrorEvent({error:new TypeError('private token'),filename:script,lineno:20,colno:4}));
  Object.assign(page.window,{workspaceNavigation:{current:()=>'library'},
    allfoldAppearance:{current:{palette:'classic',resolvedMode:'light',reducedMotion:false}}});
  const rejection=new SyntaxError('private title');
  rejection.stack='private title\n    at parse (https://private.test/static/ui/workspace.js:94:8)\n    at parse ('+script+':22:6)';
  page.emit('unhandledrejection',{reason:rejection});
  page.emit('unhandledrejection',{reason:{name:'private',stack:'private',url:'https://private.test'}});
  page.emit('error',new ErrorEvent({error:'private',filename:origin+'/other/workspace.js',lineno:1}));
  page.emit('error',{target:{src:'https://private.test'}}); // Resource error
  page.window.allfoldUIDiagnostics.introFailure(new Error('private file'));
  assert.equal(output.length,5);
  assert.deepEqual(output.map(e=>[e.ui_category,e.ui_error_type,e.ui_script,e.ui_line,e.ui_column]),[
    ['runtime','TypeError','workspace.js',20,4],['unhandled_rejection','SyntaxError','workspace.js',22,6],
    ['unhandled_rejection','Unknown',undefined,undefined,undefined],['runtime','Unknown',undefined,undefined,undefined],
    ['intro_failure','Error',undefined,undefined,undefined],
  ]);
  assert.equal(output[0].ui_view,undefined);
  assert.deepEqual([output[1].ui_view,output[1].ui_layout,output[1].ui_palette,output[1].ui_mode,
    output[1].ui_reduced_motion,output[1].ui_viewport_width,output[1].ui_viewport_height],
    ['library','array','classic','light',false,1280,720]);
  for(const packet of page.packets)assert.ok(Object.values(packet).every(v=>typeof v==='boolean' || Number.isSafeInteger(v)));
  assert.doesNotMatch(JSON.stringify([...page.packets,...output]),/private|https?:|reason|stack/);
});

test('untrusted sender, unexpected data and absent local position do not manufacture log fields',()=>{
  const {renderer,output,ipcMain,contents,sender,dispose}=start(),page=renderer();
  const transport=(event,wire)=>ipcMain.emit('ui:exception',event,wire);
  const url=origin+'/static/ui/workspace.js';
  for(const filename of [origin+'/static/ui/not-shipped.js',origin+'/other/workspace.js',url+'?private',
    url+'#private','https://private.test/static/ui/workspace.js']){
    page.emit('error',new ErrorEvent({error:new Error('private'),filename,lineno:2,colno:4}));
  }
  const wire=page.packets[0];
  assert.equal(page.packets.length,1);assert.equal(output.length,1);assert.equal(output[0].ui_script,undefined);
  for(const bad of [{...sender,sender:{}},{...sender,senderFrame:{url:origin+'/'}}])transport(bad,{...wire,ui_error_type:2});
  for(const bad of ['https://other.test/','about:blank',origin+'/static/ui/index.html','http://user@127.0.0.1:18767/']){
    contents.mainFrame.url=bad;transport(sender,{...wire,ui_error_type:2});
  }
  contents.mainFrame.url=origin+'/';
  for(const bad of [{ui_script:'private/path.js'},{ui_error_type:900},{ui_line:2},{ui_mode:true},
    {scope_id:'a'.repeat(64)},{workflow_id:'private'},{level:'error'},{ui_viewport_width:32769},
    {ui_reduced_motion:'false'},{ui_column:0},{ui_palette:5,ui_layout:2},{ui_script:0,ui_line:1,ui_column:1000001}]){
    const forged={...wire,ui_error_type:2,...bad};
    transport(sender,forged);
    page.window.allfoldDesktop.reportUIException(forged);
  }
  assert.equal(page.packets.length,1,'forged reports must not cross preload IPC');
  assert.equal(output.length,1);assert.doesNotMatch(JSON.stringify(page.packets),/private|path\.js|workflow_id|scope_id/);
  dispose();transport(sender,{...wire,ui_error_type:2});assert.equal(output.length,1);
});

test('sandbox preload enforces the shared wire bounds, including required and linked fields',()=>{
  const {ui_exception_fields:fields}=require('../../src/allfold/diagnostic_schema.json');
  const {renderer}=start(),page=renderer(),base={ui_category:0,ui_error_type:0};
  const submit=(report,accepted)=>{
    const count=page.packets.length;
    page.window.allfoldDesktop.reportUIException(report);
    assert.equal(page.packets.length,count+Number(accepted),JSON.stringify(report));
  };
  for(const report of [{},{ui_category:0},{ui_error_type:0},{...base,ui_line:1},
    {...base,ui_column:1,ui_script:0},{...base,ui_layout:0}])submit(report,false);
  for(const [key,rule] of Object.entries(fields)){
    const bounds=rule.enum?[0,rule.enum.length-1]:[rule.minimum,rule.maximum];
    const valid=rule.type==='boolean'?[true,false]:bounds;
    const invalid=rule.type==='boolean'?[0,'false']:[bounds[0]-1,bounds[1]+1,0.5];
    for(const [values,accepted] of [[valid,true],[invalid,false]])for(const value of values){
      const report={...base,[key]:value};
      if(key==='ui_line' || key==='ui_column')report.ui_script=0;
      if(key==='ui_column')report.ui_line=1;
      if(key==='ui_layout')report.ui_view=fields.ui_view.enum.indexOf(fields.ui_layout.enum[value]==='list'?'workspace':'library');
      submit(report,accepted);
    }
  }
  for(const [view,viewName] of fields.ui_view.enum.entries()){
    for(const [layout,layoutName] of fields.ui_layout.enum.entries()){
      submit({...base,ui_view:view,ui_layout:layout},viewName==='library' || (viewName==='workspace' && layoutName==='list'));
    }
  }
});

test('Library Papers reports its shared LIST layout through the sandbox bridge',()=>{
  const {renderer,output}=start(),page=renderer({workspaceNavigation:{current:()=>'library'}},{libraryPapers:true});
  page.emit('error',new ErrorEvent({error:new TypeError('fixture'),filename:origin+'/static/ui/library-navigation.js'}));
  assert.equal(page.packets.length,1);
  assert.equal(output[0].ui_script,'library-navigation.js');
  assert.equal(output[0].ui_view,'library');
  assert.equal(output[0].ui_layout,'list');
});

test('a reloaded renderer cannot replenish the startup budget or repeat an earlier fingerprint',()=>{
  const {renderer,output}=start();
  const send=(page,i)=>page.emit('error',new ErrorEvent({error:new TypeError('private'),
    filename:origin+'/static/ui/workspace.js',lineno:i,colno:1}));
  const page=renderer();
  send(page,1);page.window.innerWidth=300;send(page,1);
  for(let i=2;i<=limit/2;i++)send(page,i);
  assert.equal(page.packets.length,limit/2);assert.equal(output.length,limit/2);
  const second=renderer();send(second,1);
  for(let i=1;i<limit*5;i++)send(second,i+1);
  assert.equal(second.packets.length,limit);assert.equal(output.length,limit);
  assert.deepEqual(output.map(e=>e.ui_line),Array.from({length:limit},(_,i)=>i+1));
});

test('failed delivery, unusable context and throwing stack getters preserve the original exception path',async()=>{
  const {renderer,output}=start();
  const page=renderer();
  Object.defineProperty(page.window,'allfoldAppearance',{get:()=>{throw Error('private environment');}});
  Object.defineProperty(page.window,'location',{get:()=>{throw Error('private location');}});
  const reason=new Error('private');
  Object.defineProperty(reason,'stack',{get(){throw Error('private stack');}});
  page.emit('unhandledrejection',{reason,preventDefault:()=>assert.fail('the collector must preserve default propagation')});
  assert.equal(output.length,1);assert.equal(output[0].ui_script,undefined);assert.equal(output[0].ui_palette,undefined);
  let calls=0;
  for(const deliver of [()=>{throw Error('private IPC');},()=>Promise.reject(Error('private IPC'))]){
    const failed=renderer({allfoldDesktop:{reportUIException(){calls++;return deliver();}}});
    failed.emit('error',new ErrorEvent({error:new TypeError()}));
  }
  const offline=renderer({allfoldDesktop:undefined});
  offline.emit('unhandledrejection',{reason});
  assert.equal(offline.window.allfoldUIDiagnostics,undefined);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls,2);
});

test('suppressed faults never reach the file writer or publish sink status, including after a disk failure',t=>{
  const root=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'allfold-ui-faults-')));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  let notifications=0;
  const {renderer,output}=start({root,onStatusChange:()=>notifications++}),page=renderer();
  const send=i=>page.emit('error',new ErrorEvent({error:new Error('private body'),
    filename:origin+'/static/ui/workspace.js',lineno:i,colno:1}));
  const spy=t.mock.method(fs,'writeFileSync');
  for(let i=1;i<limit;i++)send(i);
  assert.equal(spy.mock.callCount(),limit-1);
  spy.mock.mockImplementation(()=>{throw Error('private path');});
  send(limit);
  const writes=spy.mock.callCount(),status=diagnosticsStatus();
  assert.equal(writes,limit);assert.equal(notifications,1);assert.equal(status.write_failures,1);
  const reloaded=renderer();
  for(let i=limit;i<=limit*4;i++)reloaded.emit('error',new ErrorEvent({error:new Error('private'),
    filename:origin+'/static/ui/workspace.js',lineno:i,colno:1}));
  assert.equal(spy.mock.callCount(),writes);
  assert.equal(notifications,1);assert.deepEqual(diagnosticsStatus(),status);
  assert.equal(output.filter(e=>e.event==='ui_exception').length,limit);
  assert.doesNotMatch(JSON.stringify(output),/private/);
});


test('native event rotation uses its configured budgets and safely reopens with fewer retained files',t=>{
  const root=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'allfold-event-retention-')));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const scopeId='1'.repeat(64),options={root,scopeId,runtimeId:'fixture',stderr(){}};
  const native=createLogger({...options,maxBytes:1024,maxFiles:5});
  for(let index=0;index<32;index++)native.log('info','app_started',{request_id:`request_${index}`});
  const directory=path.join(root,'scopes',scopeId,'electron');
  const names=()=>fs.readdirSync(directory).filter(name=>name.endsWith('.jsonl'));
  assert.equal(names().length,5);
  assert.ok(names().every(name=>fs.statSync(path.join(directory,name)).size<=1024));
  assert.equal(native.readEvents().at(-1).request_id,'request_31');
  const reduced=createLogger({...options,maxBytes:1024,maxFiles:2});
  assert.equal(names().length,2);
  assert.equal(reduced.readEvents().at(-1).request_id,'request_31');
  assert.ok(reduced.status().incomplete);
  const expanded=createLogger({...options,maxBytes:2*1024*1024,maxFiles:6});
  assert.equal(expanded.status().max_file_bytes,2*1024*1024);
  assert.equal(expanded.status().max_files,6);
});
