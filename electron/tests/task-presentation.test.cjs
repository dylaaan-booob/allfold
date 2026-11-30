'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {taskUI}=require('./task-ui-fixture.cjs');
const runEndpoint='/api/ui/run';
function runData(status='RUNNING',browser=false,{id='run-1',released=status!=='RUNNING',started=Date.now(),inactivity=null}={}) {
  return {snapshot:{status,task_id:status==='IDLE'?null:id,browser_active:browser,waiting_for_user:browser,
    started_at:new Date(started).toISOString(),finished_at:status==='FINISHED'?new Date(started+4000).toISOString():null,
    cancel_requested:false,resources_released:released,inputs:null},
    progress:{stage_label:'Retrieving papers',inactivity_deadline_at:inactivity,announcement_message:'Waiting for source'},
    current_result:null,latest_result:{availability:'not_found'},next_run:{available:released,message:null,inputs:null}};
}
function runTransport(initial=runData('IDLE')) {
  let snapshot=initial,next=runData();
  return {get state(){return snapshot;},set state(value){snapshot=value;},set next(value){next=value;},
    async request(path,body){if(path===runEndpoint && body)snapshot=next;return snapshot;}};
}
test('an early Run snapshot presents inline when the Discover controls mount',async()=>{
  const server=runTransport(runData()),ui=await taskUI('run.js',{ready:false,request:server.request});
  const page=ui.window.uiRunPage;
  delete ui.window.uiRunPage;
  ui.setReady(true);
  await ui.window.emit('workspace-ready');
  assert.equal(ui.window.uiRun.active(),false);
  ui.window.uiRunPage=page;
  await ui.window.emit('workspace-navigation-state');
  assert.equal(ui.window.uiRun.active(),true);
  assert.equal(ui.get('run-inline').parentElement,ui.get('s-run-inline-host'));
  assert.equal(ui.get('run-cancel').hidden,false);
  assert.equal(ui.calls.some(([url,body])=>url===runEndpoint && body),false);
});
for(const browser of [false,true])test(`unified Run cancels the same parent task with browser=${browser}`,async()=>{
  const server=runTransport();server.next=runData('RUNNING',browser);
  const ui=await taskUI('run.js',{request:server.request});
  await ui.window.uiRun.start();await ui.settle();
  assert.equal(ui.get('run-cancel').textContent,'取消 Run');
  await ui.get('run-cancel').emit('click');
  assert.deepEqual(JSON.parse(JSON.stringify(ui.calls.filter(([url])=>url===runEndpoint+'/cancel').map(([,body])=>body))),[{task_id:'run-1'}]);
});
test('inline Run uses notifications and completes once when resources settle separately',async()=>{
  const server=runTransport(),ui=await taskUI('run.js',{request:server.request});
  await ui.window.uiRun.start();await ui.settle();
  assert.equal(ui.get('run-view').open,false);
  assert.equal(ui.stats().visuals,0);
  assert.match(ui.get('run-inline').textContent || ui.get('run-stage').textContent,/Retrieving/);
  const requests=ui.calls.length;
  ui.advanceClock(6000);await ui.tick();assert.equal(ui.calls.length,requests);
  ui.setPage('journals');server.state=runData('FINISHED',false,{released:false});await ui.changed('run');
  assert.equal(ui.window.uiRun.active(),false);assert.equal(ui.stats().prepares,1);
  assert.equal(ui.page(),'journals');assert.equal(ui.stats().opens,0);
  server.state=runData('FINISHED');await ui.changed('run');await ui.changed('run');
  assert.equal(ui.stats().prepares,1);
  assert.equal(ui.calls.filter(([path])=>path==='report').length,1);
  assert.equal(ui.window.businessState.peek('run').next_run.available,true);
});
test('fullscreen Run restores the cached task once its Workspace owner is ready',async()=>{
  const server=runTransport(runData('RUNNING',true));
  const ui=await taskUI('run.js',{inline:false,ready:false,page:'workspace',request:server.request});
  assert.equal(ui.window.uiRun.active(),false);assert.equal(ui.get('run-view').open,false);
  ui.setReady(true);
  ui.window.dispatchEvent({type:'workspace-ready'});await ui.settle();
  assert.equal(ui.window.uiRun.active(),true);assert.equal(ui.page(),'run');assert.equal(ui.get('run-view').open,true);
  assert.equal(ui.calls.filter(([url])=>url===runEndpoint).length,1);
});
test('restored inline Run browser stage opens its existing task page and cancels with the restored task identity',async()=>{
  const server=runTransport(runData('RUNNING',true));
  const ui=await taskUI('run.js',{request:server.request});
  assert.equal(ui.get('run-view').open,false);assert.equal(ui.stats().visuals,0);
  const button=ui.get('run-status-area').children.find(node=>node.textContent==='查看任务页面');
  assert.equal(button.hidden,false);await button.emit('click');
  assert.deepEqual(JSON.parse(JSON.stringify(ui.presentations)),[{workflowId:'run-1'}]);
  await ui.get('run-cancel').emit('click');
  assert.deepEqual(JSON.parse(JSON.stringify(ui.calls.find(([path])=>path.endsWith('/cancel'))[1])),{task_id:'run-1'});
  assert.equal(ui.calls.filter(([path,body])=>path==='/api/ui/run-wos' && body).length,0);
});
test('display preference changes apply on the next Run and do not cancel the current task',async()=>{
  const server=runTransport(),ui=await taskUI('run.js',{request:server.request,reduced:true});
  await ui.window.uiRun.start();ui.setInline(false);
  ui.window.dispatchEvent({type:'ui-preferences-changed',detail:{name:'fullscreenDisabled',value:false}});
  await ui.tick();assert.equal(ui.get('run-view').open,false);assert.equal(ui.window.uiRun.active(),true);
  server.state=runData('FINISHED');await ui.changed('run');server.next=runData('RUNNING',false,{id:'run-2'});
  await ui.window.uiRun.start();await ui.settle();
  assert.equal(ui.get('run-view').open,true);assert.equal(ui.stats().visuals,1);
});
test('Run waits for autosave and refuses to start when the draft is still pending',async()=>{
  const server=runTransport(),ui=await taskUI('run.js',{request:server.request});
  let settleSave;ui.window.allfoldAutosave={flush:()=>new Promise(resolve=>{settleSave=resolve;})};
  const first=ui.window.uiRun.start();await ui.settle();
  assert.equal(ui.calls.filter(([path,body])=>path===runEndpoint && body).length,0);
  settleSave(false);await first;
  assert.equal(ui.calls.filter(([path,body])=>path===runEndpoint && body).length,0);
  ui.window.allfoldAutosave.flush=async()=>true;
  await ui.window.uiRun.start();
  assert.equal(ui.calls.filter(([path,body])=>path===runEndpoint && body).length,1);
});
test('Run updates elapsed and inactivity locally, and accepts fresh progress after a business reconnect',async()=>{
  const started=Date.now(),inactivity=new Date(started+2000).toISOString();
  const server=runTransport(runData('RUNNING',false,{started,inactivity}));
  const ui=await taskUI('run.js',{request:server.request});
  const initial=ui.get('run-elapsed').textContent,reads=ui.calls.length;
  ui.advanceClock(3000);await ui.tick();
  assert.notEqual(ui.get('run-elapsed').textContent,initial);
  assert.match(ui.get('run-description').textContent,/No recent activity/);
  assert.equal(ui.calls.length,reads);
  ui.window.dispatchEvent({type:'business-connection',detail:{connected:false}});
  assert.match(ui.get('run-description').textContent,/重连/);assert.equal(ui.window.uiRun.active(),true);
  server.state=runData('RUNNING',false,{started,inactivity:new Date(started+5000).toISOString()});
  ui.window.dispatchEvent({type:'business-connection',detail:{connected:true}});
  await ui.changed('run');
  assert.doesNotMatch(ui.get('run-description').textContent,/No recent activity|重连/);
});
test('effective reduced motion settles fullscreen Run visuals while the task clock continues',async()=>{
  const server=runTransport(runData('RUNNING'));
  const ui=await taskUI('run.js',{inline:false,request:server.request});
  assert.equal(ui.stats().visuals,1);
  ui.setReducedMotion(true);
  assert.equal(ui.stats().visualStops,1);
  const elapsed=ui.get('run-elapsed').textContent;
  ui.advanceClock(2000);await ui.tick();
  assert.notEqual(ui.get('run-elapsed').textContent,elapsed);
  assert.equal(ui.window.uiRun.active(),true);
});
test('a delayed Start acknowledgement never replaces a newer Run snapshot',async()=>{
  let state=runData('IDLE'),reply;
  const ui=await taskUI('run.js',{request:async(path,body)=>body?new Promise(resolve=>{reply=resolve;}):state});
  const started=ui.window.uiRun.start();await ui.settle();
  state=runData('RUNNING',true,{id:'newer'});await ui.changed('run');
  reply(runData('FINISHED',false,{id:'older'}));await started;
  assert.equal(ui.window.uiRun.active(),true);assert.equal(ui.stats().prepares,0);
  const button=ui.get('run-status-area').children.find(node=>node.textContent==='查看任务页面');
  await button.emit('click');
  assert.equal(ui.presentations[0].workflowId,'newer');
  assert.equal(ui.calls.filter(([path,body])=>path===runEndpoint && body).length,1);
});
test('a Workspace context change retires the old Run presentation without a completion handoff',async()=>{
  const server=runTransport(runData('RUNNING',true));
  const ui=await taskUI('run.js',{inline:false,request:server.request});
  assert.equal(ui.get('run-view').open,true);
  ui.clearContext();
  assert.equal(ui.get('run-view').open,false);
  assert.equal(ui.window.uiRun.active(),false);
  server.state=runData('IDLE');await ui.changed('run');
  assert.equal(ui.stats().prepares,0);
});
