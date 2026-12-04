'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {taskUI}=require('./task-ui-fixture.cjs');

test('History reads while open on changes and uses the existing snapshot for filtering',async()=>{
  const record=(task_id,service_id,outcome)=>({kind:'prepare',task_id,outcome,details:{service_id}});
  let snapshot={records:[record('one','svc_a','running'),record('two','svc_b','opened')]};
  const ui=await taskUI('history.js',{request:async()=>snapshot});
  assert.equal(ui.calls.length,0);
  await ui.get('history-open').emit('click');
  assert.match(ui.get('history-records').innerHTML,/one/);
  ui.get('history-service-filter').value='svc_b';await ui.get('history-service-filter').emit('change');
  assert.doesNotMatch(ui.get('history-records').innerHTML,/data-history-task="one"/);
  assert.match(ui.get('history-records').innerHTML,/data-history-task="two"/);
  await ui.tick();assert.equal(ui.calls.length,1);
  snapshot={records:[...snapshot.records,record('three','svc_b','opened')]};await ui.changed('history');
  assert.match(ui.get('history-records').innerHTML,/data-history-task="three"/);
  assert.equal(ui.get('history-service-filter').value,'svc_b');
  await ui.get('history-close').emit('click');
  snapshot={records:[record('four','svc_b','opened')]};await ui.changed('history');
  assert.equal(ui.calls.length,2);
  await ui.get('history-open').emit('click');
  assert.match(ui.get('history-records').innerHTML,/data-history-task="four"/);
  await ui.get('history-refresh').emit('click');assert.equal(ui.calls.length,4);
});

test('History does not restore retired Import or active Enrich projections',async()=>{
 const {renderHistoryRecord,filterHistoryRecords}=await import('../../frontend/ui/history-view.js');
 const retired=['import','kept','enrich','run'].map(kind=>({kind,task_id:kind,details:{zotero_keys:{parent_key:'PRIVATE'}}}));
 assert.deepEqual(retired.map(renderHistoryRecord),['','','','']);assert.deepEqual(filterHistoryRecords(retired,''),[]);
});

test('History distinguishes opened evidence from access confirmation',async()=>{
  const {renderHistoryRecord}=await import('../../frontend/ui/history-view.js');
  const prep=renderHistoryRecord({kind:'prepare',task_id:'prep_1',outcome:'opened',statistics:{opened:1},
    details:{results:[{service_id:'svc_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',outcome:'opened',reason:'target_opened',
      recovery:[{recovery_action:'resource_reentry',count:1,outcome:'recovered'}]}]}});
  assert.match(prep,/已打开/);assert.match(prep,/不代表订阅或下载已验证/);
  assert.match(prep,/重新访问 CARSI 资源 ×1 已恢复/);
});

test('history escapes record identity and only renders reviewed business fields',async()=>{
  const {renderHistoryRecord,historyIntegrityMessage}=await import('../../frontend/ui/history-view.js');
  const html=renderHistoryRecord({kind:'preprint',task_id:'<script>bad</script>',outcome:'completed',
    details:{saved_fields:['abstract','authors'],message:'PRIVATE_SENTINEL'},statistics:{arbitrary_secret:77}});
  assert.doesNotMatch(html,/<script>|PRIVATE_SENTINEL|arbitrary_secret/);
  assert.match(html,/摘要/);assert.match(html,/作者/);
  assert.match(historyIntegrityMessage({rotated_files:1,native:{status_known:true,incomplete:false}}),/不完整/);
});

test('saved Preprint history stays filterable and only offers diagnostic export',async()=>{
  const {renderHistoryRecord,filterHistoryRecords}=await import('../../frontend/ui/history-view.js');
  const record={kind:'preprint',task_id:'saved-preprint',outcome:'completed',details:{service_id:'svc_a'}};
  assert.deepEqual(filterHistoryRecords([record],''),[record]);
  assert.deepEqual(filterHistoryRecords([record],'svc_a'),[record]);
  const html=renderHistoryRecord(record);
  assert.match(html,/Preprint/);assert.match(html,/data-history-export="saved-preprint"/);
  assert.equal((html.match(/<button/g) || []).length,1);
});

test('diagnostic download carries CSRF and does not turn JSON errors into ZIP downloads',async()=>{
  const {requestDiagnosticBundle}=await import('../../frontend/ui/history-view.js');
  let request;
  const zip=await requestDiagnosticBundle('task_1','csrf_1',async(path,options)=>{
    request={path,options};return new Response('zip',{headers:{'Content-Type':'application/zip'}});
  });
  assert.equal(await zip.text(),'zip');assert.equal(request.path,'/api/diagnostics/export');
  assert.deepEqual(JSON.parse(request.options.body),{csrf_token:'csrf_1',task_id:'task_1'});
  await assert.rejects(requestDiagnosticBundle(null,'csrf_1',async()=>new Response(
    JSON.stringify({message:'Task no longer retained'}),{status:409,headers:{'Content-Type':'application/json'}})),/Task no longer retained/);
});

test('reset scope descriptions have separate deletion boundaries',async()=>{
  const {resetImpact}=await import('../../frontend/ui/history-view.js');
  assert.match(resetImpact('workspace',{workspace:'/synthetic/workspace'}),/Paper/);
  assert.match(resetImpact('workspace',{workspace:'/synthetic/workspace'}),/日志保留/);
  assert.match(resetImpact('logs',{history_records:3}),/3/);
  assert.match(resetImpact('logs',{history_records:3}),/Workspace/);
  assert.doesNotMatch(resetImpact('logs',{history_records:3}),/输入|Type RESET/);
});

test('history filters by execution Service and exposes stable Paper identities and bounded Service totals',async()=>{
  const {filterHistoryRecords,renderHistoryRecord}=await import('../../frontend/ui/history-view.js');
  const a={kind:'prepare',task_id:'a',outcome:'partial',details:{batch_scope:'all',service_statistics:[
    {service_id:'svc_a',total:105,created:100}],results:[
    {paper_id:'paper-a',service_id:'svc_a',parent_outcome:'confirmed',pdf_outcome:'unverified',outcome:'confirmed'}]}};
  const b={kind:'prepare',task_id:'b',details:{batch_scope:'service',service_id:'svc_b'}};
  assert.deepEqual(filterHistoryRecords([a,b],'svc_a'),[a]);
  assert.deepEqual(filterHistoryRecords([a,b],'svc_b'),[b]);
  assert.equal(filterHistoryRecords([a,b],'').length,2);
  const html=renderHistoryRecord(a);
  assert.match(html,/All Services/);assert.match(html,/svc_a/);assert.match(html,/paper-a/);
  assert.match(html,/105/);assert.match(html,/新增 Paper 100/);
});
