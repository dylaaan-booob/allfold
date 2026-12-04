'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {createLogger}=require('../src/shared/logging.cjs');
function fixture(t,options={}) {
  const root=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'allfold-logs-test-')));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const output=[];
  return {root,output,logger:createLogger({root,runtimeId:'runtime_test',scopeId:'a'.repeat(64),stderr:line=>output.push(JSON.parse(line)),...options})};
}
test('persistent events strictly validate safe fields and retain important states at every detail level',t=>{
  const {logger,output}=fixture(t,{level:'error'});
  logger.log('info','task_finished',{request_id:'request_1',action:'prepare_service',workflow_id:'workflow_1',stage:'navigation',code:'http_error',status:403,outcome:'failed',
    host:'secret.example',reason:'password=SECRET',translator:'SECRET',translator_id:'SECRET',first_doi:'10.5555/SECRET',body:'SECRET',headers:{Authorization:'SECRET'},net_error:'ERR_FAILED SECRET'});
  const events=logger.readEvents();assert.equal(events.length,1);assert.equal(output.length,1);
  assert.equal('schema_version' in events[0],false);assert.equal(events[0].source,'electron');assert.equal(events[0].scope_id,'a'.repeat(64));
  assert.equal(events[0].outcome,'failed');assert.equal(events[0].stage,'navigation');assert.equal(events[0].workflow_id,'workflow_1');
  assert.doesNotMatch(JSON.stringify(events),/SECRET|secret.example|Authorization|first_doi|translator/);
});
test('async request contexts stay distinct and strict event schemas drop unsupported events',async t=>{
  const {logger}=fixture(t);const {withLogContext}=require('../src/shared/logging.cjs');
  await Promise.all(['alpha','beta'].map(id=>withLogContext({request_id:id,workflow_id:'workflow_'+id,action:'prepare_service'},async()=>{
    await new Promise(resolve=>setTimeout(resolve,id==='alpha'?5:0));logger.log('info','task_finished',{outcome:'failed'});
  })));
  logger.log('error','SECRET',{code:'failed'});
  assert.deepEqual(logger.readEvents().map(e=>[e.request_id,e.workflow_id]),[['beta','workflow_beta'],['alpha','workflow_alpha']]);
});
test('manual Service page observations retain descriptive role without URLs',t=>{
  const {logger}=fixture(t);
  logger.log('info','page_associated',{page_id:3,role:'manual-service',service_id:'svc_'+'1'.repeat(32),url:'https://private.test/token'});
  const [event]=logger.readEvents();assert.equal(event.role,'manual-service');assert.equal(event.page_id,3);
  assert.equal(event.url,undefined);
});
test('ScienceDirect Reader diagnostics retain route and candidate counts without URLs or context keys',t=>{
  const {logger}=fixture(t);
  const {readerDiagnosticFields}=require('../src/browser/pdf-clues.cjs');
  const article='https://www.sciencedirect.com/science/article/pii/S1234567812345678';
  const reader={rule_id:'R024',identifier:'S1234567812345678',url:article+'/pdfft'};
  const landing={landing_url:article+'?signature=private-signature',candidates:[]};
  const navigation={url:landing.landing_url,context_changed:false,context_key:'private-key'};
  logger.log('info','task_finished',{request_id:'plain_reader',action:'extract_paper_pdf_clues',
    ...readerDiagnosticFields(reader,{pdf_clues:landing,reader_result:navigation})});
  logger.log('info','task_finished',{request_id:'download_reader',action:'extract_paper_pdf_clues',
    ...readerDiagnosticFields({...reader,url:reader.url+'?download=true'},
      {pdf_clues:{landing_url:'https://pdf.sciencedirectassets.com/1-s2.0-'+reader.identifier+'/main.pdf?signature=private-current',candidates:[{}]}},
      {method:'POST',lastGetURL:'https://pdf.sciencedirectassets.com/1-s2.0-'+reader.identifier+'/main.pdf?signature=private-before'})});
  const normalizedEntry=reader.url.replace('sciencedirect.com','sciencedirect.com:443')+'#private-fragment';
  logger.log('info','task_finished',{request_id:'equivalent_reader',action:'extract_paper_pdf_clues',
    ...readerDiagnosticFields({...reader,url:normalizedEntry},
      {pdf_clues:{landing_url:reader.url,candidates:[]},reader_result:{...navigation,url:reader.url}},
      {method:'GET',lastGetURL:normalizedEntry})});
  const [plain,download,equivalent]=logger.readEvents();
  assert.equal(plain.reader_entry,'plain');
  assert.equal(plain.reader_landing,'article');
  assert.equal(plain.reader_pdf_candidates,0);
  assert.equal(plain.reader_request_changed,true);
  assert.equal(plain.reader_context_changed,false);
  assert.equal(download.reader_entry,'download');
  assert.equal(download.reader_landing,'other-origin');
  assert.equal(download.reader_pdf_candidates,1);
  assert.equal(download.reader_request_changed,undefined);
  assert.equal(download.reader_last_method,'post');
  assert.equal(download.reader_last_get_relation,'same-path');
  assert.equal(download.reader_target_asset,true);
  assert.equal(equivalent.reader_landing,'reader');
  assert.equal(equivalent.reader_request_changed,false);
  assert.equal(equivalent.reader_last_get_relation,'exact');
  assert.equal(equivalent.reader_target_asset,false);
  assert.doesNotMatch(JSON.stringify([plain,download,equivalent]),/private-|sciencedirect(?:assets)?\.com|S1234567812345678/);
});
test('bounded rotation persists incompleteness across restart and files are private',t=>{
  const {logger,root}=fixture(t,{maxBytes:512,maxFiles:2});
  for(let i=0;i<12;i++)logger.log('info','manual_wait',{request_id:'request_'+i,waiting:!!(i%2)});
  const directory=path.join(root,'scopes','a'.repeat(64),'electron');
  const events=fs.readdirSync(directory).filter(name=>name.endsWith('.jsonl'));
  assert.equal(events.length,2);for(const name of events){const stat=fs.statSync(path.join(directory,name));assert.ok(stat.size<=512);assert.equal(stat.mode&0o777,0o600);}
  assert.equal(fs.statSync(directory).mode&0o777,0o700);assert.ok(logger.status().rotations>0);assert.equal(logger.status().incomplete,true);
  const reopened=createLogger({root,runtimeId:'restart',scopeId:'a'.repeat(64),stderr(){},maxBytes:512,maxFiles:2});
  assert.ok(reopened.status().rotations>0);assert.equal(reopened.readEvents().at(-1).request_id,'request_11');
});
test('reset survives elapsed time, remains one use and writer records new events',t=>{
  const {logger}=fixture(t);const scope_id='a'.repeat(64);
  logger.log('info','manual_wait',{waiting:true});
  const expected=logger.reset({operation:'preview',scope_id});assert.equal(expected.available,true);
  const now=Date.now();t.mock.method(Date,'now',()=>now+90*24*60*60*1000);
  const result=logger.reset({operation:'reset',scope_id,expected});assert.equal(result.success,true);
  assert.equal(logger.reset({operation:'reset',scope_id,expected}).success,false);
  logger.log('info','manual_wait',{waiting:false});assert.equal(logger.readEvents().length,1);assert.equal(logger.readEvents()[0].waiting,false);
});
test('reset refuses changed files and symlink/replaced directories never receive subsequent writes',t=>{
  const {logger,root,output}=fixture(t),scope_id='a'.repeat(64),directory=path.join(root,'scopes',scope_id,'electron');
  logger.log('info','manual_wait',{waiting:true});const expected=logger.reset({operation:'preview',scope_id});
  logger.log('info','manual_wait',{waiting:false});assert.equal(logger.reset({operation:'reset',scope_id,expected}).success,false);
  const moved=path.join(root,'detached');fs.renameSync(directory,moved);fs.mkdirSync(directory,{mode:0o700});
  const old=fs.readFileSync(path.join(moved,'events.0.jsonl'),'utf8');logger.log('error','bridge_disconnected');
  assert.equal(fs.readFileSync(path.join(moved,'events.0.jsonl'),'utf8'),old);assert.deepEqual(fs.readdirSync(directory),[]);
  assert.equal(logger.status().available,false);assert.equal(logger.status().incomplete,true);assert.equal(output.at(-1).event,'diagnostic_write_failed');
  fs.rmSync(directory,{recursive:true});fs.symlinkSync(moved,directory);
  const rejected=createLogger({root,runtimeId:'restart',scopeId:scope_id,stderr(){}});assert.equal(rejected.status().available,false);
});
test('disk exhaustion falls back to stderr, reports incompleteness and never throws into a caller',t=>{
  const {logger,output}=fixture(t);
  t.mock.method(fs,'writeFileSync',()=>{throw Object.assign(Error('secret path'),{code:'ENOSPC'});});
  assert.doesNotThrow(()=>logger.log('error','bridge_disconnected'));
  assert.equal(logger.status().write_failures,1);assert.equal(logger.status().incomplete,true);
  assert.equal(output[0].event,'bridge_disconnected');assert.equal(output[1].event,'diagnostic_write_failed');
  assert.doesNotMatch(JSON.stringify(output),/secret path|ENOSPC/);
});
test('partial reset reports retained files and a restart does not claim complete retention',t=>{
  const {logger,root}=fixture(t),scope_id='a'.repeat(64);logger.log('info','manual_wait',{waiting:true});
  const expected=logger.reset({operation:'preview',scope_id}),unlink=fs.unlinkSync;
  const mocked=t.mock.method(fs,'unlinkSync',function(file){if(file.endsWith('events.0.jsonl'))throw Object.assign(Error('blocked'),{code:'EACCES'});return unlink.call(fs,file);});
  const result=logger.reset({operation:'reset',scope_id,expected});mocked.mock.restore();
  assert.equal(result.success,false);assert.equal(result.partial,true);assert.equal(result.deleted,1);assert.equal(result.failed,1);
  const reopened=createLogger({root,runtimeId:'restart',scopeId:scope_id,stderr(){}});
  assert.equal(reopened.status().incomplete,true);assert.equal(reopened.readEvents().length,1);
});
test('saved Python level vocabulary controls optional details without dropping native final results',t=>{
  const {logger}=fixture(t);logger.setLevel('WARNING');
  logger.log('info','task_progress',{request_id:'one',stage:'navigation'});
  logger.log('info','task_finished',{request_id:'one',action:'prepare_service',outcome:'failed'});
  assert.equal(logger.readEvents().length,1);assert.equal(logger.readEvents()[0].event,'task_finished');assert.equal(logger.status().incomplete,false);
});
test('body stream terminal survives strict diagnostics and retains transport versus body distinction',t=>{
  const {logger}=fixture(t);
  logger.log('info','task_finished',{request_id:'body_request',task_id:'body_attempt',
    action:'stream_paper_body',outcome:'stream_complete',workspace_root:'/private/managed',
    stream_partition_cookie_count:2,stream_request_ms:4,stream_response_ms:12,stream_first_byte_ms:15,stream_closed_ms:80,
    output:{file:[1,2]},url:'https://publisher.example/body?token=SECRET'});
  const events=logger.readEvents();assert.equal(events.length,1);
  assert.equal(events[0].action,'stream_paper_body');assert.equal(events[0].outcome,'stream_complete');
  assert.equal(events[0].stream_partition_cookie_count,2);
  assert.deepEqual(['stream_request_ms','stream_response_ms','stream_first_byte_ms','stream_closed_ms'].map(key=>events[0][key]),[4,12,15,80]);
  assert.doesNotMatch(JSON.stringify(events),/SECRET|managed|token|output|downloaded/);
});
test('current native body ownership survives while retired save events are refused',t=>{
  const {logger}=fixture(t);
  for(const event of ['zotero_request_failed','attachment_bypass','attachment_failed','attachment_failure',
    'attachment_http','attachment_inventory','attachment_request_failed','metadata_selected'])logger.log('error',event);
  logger.log('info','task_finished',{request_id:'body_request',workflow_id:'collection_one',
    task_id:'body_attempt',parent_task_id:'paper_task',action:'native_paper_body',role:'article',
    page_id:17,source_page_id:9,outcome:'native_complete',attachment_phase:'desktop_attachment',
    attachment_count:1,pdf_attachment_count:1,metadata_source:'web',method:'saveItems'});
  const events=logger.readEvents();assert.equal(events.length,1);
  const [event]=events;
  assert.equal(event.request_id,'body_request');assert.equal(event.workflow_id,'collection_one');
  assert.equal(event.task_id,'body_attempt');assert.equal(event.parent_task_id,'paper_task');
  assert.equal(event.role,'article');assert.equal(event.page_id,17);assert.equal(event.source_page_id,9);
  assert.equal(event.outcome,'native_complete');
  for(const key of ['attachment_phase','attachment_count','pdf_attachment_count','metadata_source','method'])assert.equal(event[key],undefined);
});

test('page challenge diagnostics need no business request and discard private protocol data',t=>{
  const {logger}=fixture(t);
  logger.log('info','page_access',{page_id:7,access_state:'waiting',challenge_type:'cloudflare',code:'checkbox_not_found',
    challenge_id:'a'.repeat(32),url:'https://private.example/token',cookie:'private',html:'<form>private</form>'});
  const [event]=logger.readEvents();
  assert.equal(event.page_id,7);assert.equal(event.request_id,undefined);assert.equal(event.code,'checkbox_not_found');
  assert.equal(event.access_state,'waiting');assert.equal(event.challenge_type,'cloudflare');
  assert.equal(JSON.stringify(event).includes('private'),false);assert.equal(event.challenge_id,undefined);
});
