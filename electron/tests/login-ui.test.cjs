'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {taskUI}=require('./task-ui-fixture.cjs');

test('Login loads its saved Services when Settings Access becomes visible',async()=>{
  const ui=await taskUI('login.js',{request:async()=>({active:false,services:[]})});
  ui.setPage('settings');
  ui.get('login-main').hidden=true;
  await ui.window.emit('workspace-navigation-state');
  assert.deepEqual(ui.calls,[]);

  ui.get('login-main').hidden=false;
  await ui.window.emit('workspace-navigation-state');
  assert.deepEqual(ui.calls,[['/api/login/state',undefined]]);
});

test('Login starts explicitly and directs the waiting user to the Browser group',async()=>{
  const idle={active:false,phase:'idle',services:[{
    id:'manual-a',name:'Manual A',access_method:'manual',access_url:'https://example.test/',preparation:{status:'Not prepared'},
  }]};
  const running={...idle,active:true,phase:'preparing',workflow_id:'login-a',services:[{
    ...idle.services[0],preparation:{status:'Preparing',waiting_for_user:true,page_id:9,workflow_id:'login-a',task_id:'manual-task'},
  }]};
  let snapshot=idle;
  const ui=await taskUI('login.js',{page:'settings',request:async route=>{
    if(route.endsWith('/start'))snapshot=running;
    if(route.endsWith('/cancel'))snapshot={...idle,phase:'canceled',workflow_id:'login-a'};
    return snapshot;
  }});
  await ui.get('login-start').emit('click');
  assert.deepEqual([...ui.calls.find(([path])=>path==='/api/login/start')[1].service_ids],['manual-a']);
  const current=ui.get('login-services').children[0];
  assert.ok(current.children.some(node=>node.textContent==='请在 Browser 的对应分组完成验证'));
  assert.ok(!current.children.some(node=>node.textContent==='查看任务页面'));
  await ui.get('login-cancel').emit('click');
  assert.equal(ui.calls.find(([path])=>path==='/api/login/cancel')?.[1].workflow_id,'login-a');
});

test('Prepare sends one selected batch of Direct and CARSI Services',async()=>{
  const services=['one','two','three'].map((id,index)=>({id,name:id,access_method:index===1?'manual':'carsi',
    preparation:{status:'Failed'}}));
  const state={active:false,phase:'completed',workflow_id:'previous',services};
  const ui=await taskUI('login.js',{page:'settings',request:async()=>state});
  const checkbox=ui.get('login-services').children[0].children[0].children[0];
  checkbox.checked=false;await checkbox.emit('change');
  await ui.get('login-start').emit('click');
  const calls=ui.calls.filter(([route])=>route==='/api/login/start');
  assert.deepEqual([...calls[0][1].service_ids],['two','three']);
});

test('Login progress counts the current batch and leaves previously opened Services out',async()=>{
  const services=[
    {id:'selected',name:'Selected',access_method:'carsi',preparation:{status:'Not prepared'}},
    {id:'previous',name:'Previously opened',access_method:'carsi',
      preparation:{status:'Opened',workflow_id:'earlier'}},
    {id:'manual',name:'Manual',access_method:'manual',preparation:{status:'Opened',workflow_id:'earlier'}},
  ];
  const idle={active:false,phase:'completed',workflow_id:'earlier',services};
  const running={active:true,phase:'preparing',workflow_id:'current',services:[
    {...services[0],preparation:{status:'Preparing',workflow_id:'current',waiting_for_user:true}},
    ...services.slice(1),
  ]};
  let snapshot=idle;
  const ui=await taskUI('login.js',{page:'settings',request:async route=>{
    if(route.endsWith('/start'))snapshot=running;
    return snapshot;
  }});
  for(const row of ui.get('login-services').children.slice(1)){
    const checkbox=row.children[0].children[0];
    checkbox.checked=false;await checkbox.emit('change');
  }
  await ui.get('login-start').emit('click');
  assert.equal(ui.get('login-status').textContent,'正在准备 Services · 0 / 1 Services opened');
});

test('Login follows page loss and Browser availability after Prepare has released',async()=>{
  const service={id:'service-a',name:'Service A',access_method:'carsi',preparation:{status:'Opened',workflow_id:'login-a'}};
  let state={active:false,phase:'completed',workflow_id:'login-a',supported:true,admission_open:true,services:[service]};
  const ui=await taskUI('login.js',{page:'settings',request:async()=>state});
  assert.match(ui.get('login-status').textContent,/1 \/ 1 Services opened/);
  const reads=ui.calls.length;await ui.tick();assert.equal(ui.calls.length,reads);
  state={...state,supported:false,services:[{...service,preparation:{...service.preparation,status:'Needs attention'}}]};
  await ui.changed('login');
  assert.equal(ui.get('login-start').disabled,true);
  assert.match(ui.get('login-status').textContent,/0 \/ 1 Services opened.*Browser 连接暂不可用/);
  state={...state,supported:true,admission_open:true};await ui.changed('login');
  assert.equal(ui.get('login-start').disabled,false);
});

test('Login reads the active task after an ambiguous start response without replaying',async()=>{
  const idle={active:false,phase:'idle',services:[{id:'service-a',name:'Service A',access_method:'carsi'}]};
  let state=idle;
  const ui=await taskUI('login.js',{page:'settings',request:async route=>{
    if(route.endsWith('/start')){
      state={...idle,active:true,phase:'preparing',workflow_id:'login-a'};
      throw Error('Response lost');
    }
    return state;
  }});
  await ui.get('login-start').emit('click');
  assert.equal(ui.calls.filter(([route])=>route.endsWith('/start')).length,1);
  assert.equal(ui.calls.filter(([route])=>route.endsWith('/state')).length,2);
  assert.equal(ui.get('login-start').disabled,true);
  assert.equal(ui.get('login-cancel').hidden,false);
});
