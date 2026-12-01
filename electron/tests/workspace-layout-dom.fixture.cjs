'use strict';
// Real Chromium DOM, isolated HTTP responses; optional actual disk→HTTP Paper input.
const {app,BrowserWindow,ipcMain}=require('electron'),http=require('node:http'),fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const assert=require('node:assert/strict');
const {attachBusinessSocket}=require('./business-socket.fixture.cjs');
const gridOnly=process.argv.includes('--grid');
const roomOnly=process.argv.includes('--room');
const introFrames=process.argv.includes('--intro-frames');
const introFailure=process.argv.includes('--intro-failure');
const normalMotion=roomOnly || introFrames || introFailure || process.argv.includes('--inspection-replay'),styleOnly=process.argv.includes('--style');
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'allfold-layout-dom-'));
app.setPath('userData',temp);
if(!normalMotion)app.commandLine.appendSwitch('force-prefers-reduced-motion','reduce');
const ui=path.resolve(__dirname,'../../src/allfold/web/static/ui');
const journals=Array.from({length:24},(_,i)=>({name:'Synthetic Journal '+i,issn:`${String(i).padStart(4,'0')}-0000`,eissn:null,group:'Group '+i%4,labels:'Label '+i%3,access_service_id:i%2?'svc_fixture':null}));
const emptyJournal={key:'0012-0042',issn:'0012-0042',name:'Previously empty Journal',group:'Group 0',papers:[]};
const emptyJournalRow={name:emptyJournal.name,issn:emptyJournal.issn,eissn:null,group:emptyJournal.group,labels:'Label 0; Label 1; Only this Journal',access_service_id:null};
const cover_search={phase:'Idle',busy:false,supported:false};
const coverReads=[];
const covers={};
const settings={config_path:'/fixture/monitor.yaml',csrf_token:'fixture',issues:[],saved_workspace:'/fixture/workspace',values:{
  name:'Synthetic Monitor',keyword_expression:'causal',from_month:'2026-01',to_month:'2026-01',output_dir:'workspace',log_level:'INFO',
  monitor_revision_exists:'1',monitor_revision_digest:'fixture',library_revision_exists:'1',library_revision_digest:'fixture',
  institution_name:'',institution_idp_entity_id:'',
  provider_aliases:{},provider_order:['pubmed','openalex','europe_pmc','crossref','arxiv','biorxiv','medrxiv','wos'],enabled_providers:['pubmed','openalex'],
  library:{journals:[...journals,emptyJournalRow],groups:Array.from({length:20},(_,i)=>'Group '+i),
    custom_labels:['Label 0','Label 1','Label 2','Only this Journal'],access_services:[{id:'svc_fixture',name:'Synthetic Service',access_method:'manual',access_url:''}]},
}};
function librarySnapshot() {
  const {library,library_revision_exists,library_revision_digest}=settings.values;
  return {library,library_revision_exists,library_revision_digest,csrf_token:'fixture',covers,issues:[],
    journal_metadata:{[emptyJournal.key]:{publisher:'Synthetic Publisher',sources:[{source:'Fixture Registry',status:'Current',title:emptyJournal.name}]}}};
}
const conferenceDates=[
  {kind:'source-date',year:2026,month:10,provider:'openalex',record_id:'W123',publication_type:'conference'},
  {kind:'preprint',year:2022,month:4,provider:'arxiv',record_id:'2204.12345',version:'v1',
    version_family:'arxiv:2204.12345',publication_type:'preprint',first_version:true,source_label:'published',
    url:'https://arxiv.org/abs/2204.12345'},
];
const journalDates=[
  {kind:'published',year:2026,month:3,day:13,provider:'crossref',record_id:'10.5555/layout-1',publication_type:'journal',source_label:'published-print'},
  {kind:'published-online',year:2026,month:3,provider:'wos',record_id:'WOS:fixture',publication_type:'journal',source_label:'EA'},
  {kind:'accepted',year:2026,month:2,provider:'crossref',record_id:'10.5555/layout-1',publication_type:'journal'},
  {kind:'received',year:2025,month:12,day:31,provider:'pubmed',record_id:'12345',publication_type:'journal'},
];
const idleOccupancy=()=>({collection:false,download:false,local:null});
const collectionState=(values={})=>({status:'not_started',attempt:0,active:false,cleaning_up:false,
  retry_available:false,retry_reason:null,retry:{token:{metadata_generation:1,operation_generation:1}},...values});
const downloadState=(values={})=>({status:'not_started',attempt:0,active:false,available:false,
  qualification:{metadata_generation:1,operation_generation:1,body_generation:1},...values});
const paper=(i,status='candidate')=>({
  id:'paper-'+i,workspace_id:'fixture-library',revision:0,occupancy:idleOccupancy(),
  collection:collectionState(),download:downloadState(),body_present:status==='downloaded',title:'Synthetic Paper '+i,publication_date:'2026-10',
  ...(i===1?{journal:'Synthetic Journal',publication_type:'journal'}:{conference:'Synthetic Conference',publication_type:'conference'}),
  first_public_at:i===0?'2022-04':null,ordinary_dates:i===1?['2025-12-31','2026-02','2026-03-13']:['2026-10'],preprints:i===0?[{...conferenceDates[1],date:'2022-04'}]:[],metadata_present:true,excluded:status==='trash',identities:[{namespace:'openalex',value:'W123'}],identity_label:'openalex: W123',
  external_ids:{openalex:'W123',...(i===0?{}:{doi:'10.5555/layout-'+i})},indexed_terms:[{value:'statistics',kind:'topic',source:'openalex'}],
  sources:[{provider:'openalex',record_id:'W123',role:'discovery'}],
  abstract:('An isolated synthetic paragraph for reader scroll verification. '.repeat(12)+'\n\n').repeat(24),
  authors:['Synthetic Author'],discovered_at:'2026-10-01T00:00:00Z',status,
});
const records=journals.map((j,i)=>({key:j.issn,papers:[paper(i*2),paper(i*2+1)]}));
records.push(emptyJournal);
const extractedPapers=process.argv[2] && !normalMotion && !styleOnly && !gridOnly?JSON.parse(fs.readFileSync(process.argv[2],'utf8')).papers:[];
if(extractedPapers.length)records.at(-2).papers=extractedPapers.map(paper=>({...paper,workspace_id:'fixture-library'}));
const workspace={workspace_id:'fixture-library',revision:0,
  trash:{papers:[]},downloaded:{papers:[{paper:paper(100,'downloaded'),journal:records[0]},{paper:paper(101,'downloaded'),journal:records[1]}]}};
let observation=0;
function workspacePapers() {
  return [...records.flatMap(journal=>journal.papers.map(paper=>({paper,journal}))),...workspace.downloaded.papers,...workspace.trash.papers];
}
function projected({paper,journal},stamp) {
  const matched=paper.metadata_present && settings.values.library.journals.some(row=>(row.issn || row.eissn)===journal.key);
  return {admission:{workspace:true,native:true},...paper,observation:stamp,journal_key:matched?journal.key:null};
}
function paperEnvelope(item,extra={},entry=workspacePapers().find(({paper})=>paper===item)) {
  const stamp=++observation;
  return {workspace_id:workspace.workspace_id,revision:workspace.revision,observation:stamp,paper:projected(entry,stamp),...extra};
}
function workspaceSnapshot() {
  const stamp=++observation;
  const papers=workspacePapers().map(entry=>projected(entry,stamp));
  return {workspace_id:workspace.workspace_id,revision:workspace.revision,observation:stamp,initialized:true,csrf_token:'fixture',
    sources:settings.values.library.journals.map(row=>({key:row.issn || row.eissn,name:row.name})),papers,
    counts:Object.fromEntries([['candidates','candidate'],['downloaded','downloaded'],['trash','trash']]
      .map(([key,status])=>[key,papers.filter(paper=>paper.status===status).length]))};
}
const run={snapshot:{status:'IDLE',task_id:null,inputs:null,resources_released:true},current_result:null,
  latest_result:{availability:'not_found'},next_run:{available:false,message:'Offline fixture',inputs:null}};
let loginState={active:false,phase:'idle',resources_released:true,cancel_requested:false,finished_at:null,services:[]};
const mimes={'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json','.woff2':'font/woff2','.ttf':'font/ttf','.otf':'font/otf','.png':'image/png','.jpg':'image/jpeg','.webp':'image/webp','.mp4':'video/mp4'};
let initialWorkspaceFailures=2,rejectAutosave=false,holdWorkspaceResponse,holdPaperActionResponse,resolveInitialCAS,credentialState={ok:false,error:'cas_store_unreadable',configured:false,username:'',revision:'d'.repeat(64)};
const credentialWrites=[],apiRequests=[],apiMutations=[],rendererErrors=[];
const carsiResources=[
  {production:'First Catalog Product',url:'https://first.example/'},
  {production:'Matched Catalog Product',url:'https://matched.example/'},
];
let gokbUnavailable=false,holdGokbResponse,holdServiceAutosave,holdImportPreview,holdImportConfirm;
const collectionRetries=[],fieldWrites=[],bodyActions=[],paperQueries=[];
let holdFieldResponse,holdFieldRead,holdPaperBatchResponse,localRefreshFailure=false,retryAccessAvailable=false,failCoverDetailOnce=false,holdCoverDetail;
const artworkRequests=[];
let holdArtwork,roomCover;
const roomRequests=[];
const server=http.createServer((req,res)=>{
  const url=new URL(req.url,'http://fixture'),route=url.pathname;
  if(route.startsWith('/api/')){
    apiRequests.push(route);
    if(!['GET','HEAD'].includes(req.method))apiMutations.push(route);
  }
  if(route==='/api/business/bootstrap'){businessSocket.bootstrap(res);return;}
  if(req.method==='POST' && route.startsWith('/api/ui/library/') && req.headers['x-allfold-state-context']!==businessSocket.stamp()){
    res.writeHead(409,{'Content-Type':'application/json','X-Allfold-State-Context':businessSocket.stamp()});
    res.end(JSON.stringify({message:'Library context changed'}));return;
  }
  const cover=route.match(/^\/api\/ui\/library\/covers\/([^/]+)\/(detail|image)$/);
  if(cover){
    const [,id,type]=cover;
    if(type==='detail'){
      coverReads.push(id);
      if(failCoverDetailOnce){failCoverDetailOnce=false;res.writeHead(503);res.end('Synthetic transfer error');return;}
      const body=JSON.stringify({cover:covers[id]}),stamp=businessSocket.stamp();
      const send=()=>{res.writeHead(200,{'Content-Type':'application/json','X-Allfold-State-Context':stamp});res.end(body);};
      if(holdCoverDetail){const release=holdCoverDetail;holdCoverDetail=null;release(send);}else send();
    }else {
      if(id===emptyJournal.key && roomCover){
        res.writeHead(200,{'Content-Type':'image/png'});res.end(roomCover);return;
      }
      res.writeHead(200,{'Content-Type':'image/webp'});fs.createReadStream(path.join(ui,'assets/cases/white/array-clear.webp')).pipe(res);
    }
    return;
  }
  if(route==='/api/papers'){
    const ids=url.searchParams.getAll('paper_id'),stamp=++observation;
    paperQueries.push(ids);
    const items=new Map(workspacePapers().map(entry=>[entry.paper.id,entry]));
    const body=JSON.stringify({workspace_id:workspace.workspace_id,revision:workspace.revision,observation:stamp,
      papers:ids.filter(id=>items.has(id)).map(id=>projected(items.get(id),stamp)),missing:ids.filter(id=>!items.has(id))});
    const send=()=>{res.writeHead(200,{'Content-Type':'application/json'});res.end(body);};
    if(holdPaperBatchResponse){const release=holdPaperBatchResponse;holdPaperBatchResponse=null;release(send);}else send();
    return;
  }
  const action=route.match(/^\/api\/ui\/papers\/([^/]+)\/(reject|restore|unexclude|clear-metadata)$/);
  if(action){
    const [,id,kind]=action;
    const candidate=records.flatMap(journal=>journal.papers.map(paper=>({paper,journal}))).find(entry=>entry.paper.id===id);
    const entry=candidate || workspace.downloaded.papers.find(entry=>entry.paper.id===id) || workspace.trash.papers.find(entry=>entry.paper.id===id);
    if(!entry){res.writeHead(404);res.end('{}');return;}
    if(kind==='reject'){
      entry.journal.papers=entry.journal.papers.filter(paper=>paper.id!==id);
      workspace.downloaded.papers=workspace.downloaded.papers.filter(item=>item.paper.id!==id);
      entry.paper.excluded=true;entry.paper.status='trash';workspace.trash.papers.push(entry);
    }else if(kind==='clear-metadata'){
      Object.assign(entry.paper,{title:null,metadata_present:false,abstract:null,authors:[],ordinary_dates:[],preprints:[],first_public_at:null,sources:[],indexed_terms:[],publication_date:null,conference:null,journal:null});
    }else {
      workspace.trash.papers=workspace.trash.papers.filter(item=>item.paper.id!==id);
      entry.paper.excluded=false;entry.paper.status=entry.paper.body_present?'downloaded':entry.paper.metadata_present?'candidate':null;
      if(entry.paper.status==='candidate')entry.journal.papers.push(entry.paper);
      else if(entry.paper.status==='downloaded')workspace.downloaded.papers.push(entry);
    }
    workspace.revision++;entry.paper.revision++;
    const body=JSON.stringify(paperEnvelope(entry.paper,{},entry));
    const send=()=>{res.writeHead(200,{'Content-Type':'application/json'});res.end(body);};
    if(holdPaperActionResponse){const release=holdPaperActionResponse;holdPaperActionResponse=null;release(send);}else send();
    return;
  }
  const bodyAction=route.match(/^\/api\/papers\/([^/]+)\/body\/(download|cancel|open|locate|delete)$/);
  if(bodyAction){
    let text='';req.on('data',chunk=>{text+=chunk;});req.on('end',()=>{
      const body=JSON.parse(text),item=[...records.flatMap(journal=>journal.papers),...workspace.downloaded.papers.map(entry=>entry.paper),...workspace.trash.papers.map(entry=>entry.paper)].find(paper=>paper.id===bodyAction[1]);
      bodyActions.push({id:bodyAction[1],action:bodyAction[2],body});
      if(localRefreshFailure&&bodyAction[2]==='open'){
        res.writeHead(200,{'Content-Type':'application/json'});
        res.end(JSON.stringify({workspace_id:workspace.workspace_id,outcome:'opened',
          refresh_error:'PDF 已打开，但状态刷新失败；无需重复操作。'}));return;
      }
      if(bodyAction[2]==='download'){
        item.occupancy.download=true;
        item.download={...item.download,status:'running',attempt:1,task_id:'body-fixture-1',active:true,
          available:false,cancel_available:true,received_bytes:2048,total_bytes:null,progress_sequence:1,deadline_ms:Date.now()+30000};
      }
      else if(bodyAction[2]==='cancel')Object.assign(item.download,{cleaning_up:true,cancel_available:false});
      else if(bodyAction[2]==='delete'){item.body_present=false;item.download.qualification.body_generation++;}
      item.revision++;workspace.revision++;
      res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(paperEnvelope(item,{outcome:{open:'opened',locate:'locate_requested',delete:'deleted'}[bodyAction[2]] || 'accepted'})));
    });return;
  }
  const retry=route.match(/^\/api\/papers\/([^/]+)\/collection\/retry$/);
  if(retry){
    let text='';req.on('data',chunk=>{text+=chunk;});req.on('end',()=>{
      const body=JSON.parse(text),item=records.flatMap(journal=>journal.papers).find(paper=>paper.id===retry[1]);
      collectionRetries.push({id:retry[1],body});
      const valid=body.workspace_id===workspace.workspace_id && body.attempt===item.collection.attempt && body.token.metadata_generation===1 && body.token.operation_generation===1 &&
        Object.keys(body.token).sort().join(',')==='metadata_generation,operation_generation' && !Object.hasOwn(body,'revision');
      const accepted=valid && retryAccessAvailable;
      if(accepted){
        item.occupancy.collection=true;
        item.collection=collectionState({status:'running',active:true,attempt:body.attempt+1});
        item.revision++;workspace.revision++;
      }
      res.writeHead(accepted?200:409,{'Content-Type':'application/json'});res.end(JSON.stringify(accepted?
        paperEnvelope(item):
        {message:valid?'采集所需的访问条件不可用':'stale retry'}));
    });return;
  }
  const field=route.match(/^\/api\/papers\/([^/]+)\/(fields|fields\/reset|abstract\/input)$/);
  if(field){
    const item=[...records.flatMap(journal=>journal.papers),...workspace.downloaded.papers.map(entry=>entry.paper),...workspace.trash.papers.map(entry=>entry.paper)].find(paper=>paper.id===field[1]);
    const fields=()=>({workspace_id:workspace.workspace_id,snapshot_revision:workspace.revision,
      revision:JSON.stringify([item.abstract,item.authors,item.publication_date]),
      abstract:item.abstract,authors:item.authors,publication_date:item.publication_date});
    const send=value=>{res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(value));};
    if(field[2]==='fields'){
      const value=fields();
      if(holdFieldRead){const hold=holdFieldRead;holdFieldRead=null;hold(()=>send(value));}
      else send(value);
      return;
    }
    let text='';req.on('data',chunk=>{text+=chunk;});req.on('end',()=>{
      const body=JSON.parse(text),valid=body.revision===fields().revision;
      fieldWrites.push({id:item.id,action:field[2],valid,body});
      if(!valid){res.writeHead(409,{'Content-Type':'application/json'});res.end(JSON.stringify({message:'stale field revision'}));return;}
      if(field[2]==='fields/reset'){for(const name of body.fields)item[name]=name==='authors'?[]:null;}
      else item.abstract=body.abstract;
      item.revision++;workspace.revision++;
      const value=paperEnvelope(item,{saved:true,fields:fields()});
      const deliver=()=>send(value);
      if(holdFieldResponse){const hold=holdFieldResponse;holdFieldResponse=null;hold(deliver);}else deliver();
    });return;
  }
  if(route==='/api/ui/settings/credentials'){
    let text='';req.on('data',chunk=>{text+=chunk;});req.on('end',()=>{
      const value=JSON.parse(text);credentialWrites.push(value);
      const matches=value.expected_revision===credentialState.revision;
      if(matches){credentialState={ok:true,configured:true,username:value.username,revision:'f'.repeat(64)};businessSocket.change('credentials','login','run');}
      res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(matches?credentialState:{ok:false,error:'cas_revision_conflict'}));
    });return;
  }
  if(route==='/api/ui/settings/autosave'){
    let text='';
    req.on('data',chunk=>{text+=chunk;});
    req.on('end',()=>{
      const patch=JSON.parse(text);
      const send=data=>{res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify({...settings,...data}));};
      if(rejectAutosave){send({saved:false,outcome:'WRITE_FAILED',message:'Synthetic offline write'});return;}
      if(patch.changes.keyword_expression==='lea*'){
        send({saved:false,outcome:'INVALID_DRAFT',validation:{issues:[{field:'keyword_expression',message:'Prefix needs at least four characters'}]}});
        return;
      }
      if(Object.entries(patch.base).some(([key,value])=>settings.values[key]!==value)){
        send({saved:false,outcome:'REVISION_CONFLICT',message:'Synthetic revision conflict'});return;
      }
      const {library,...monitor}=patch.changes;
      for(const service of library?.access_services || []){
        const resource=service.access_method==='carsi' && carsiResources.find(row=>row.production===service.name);
        if(resource)service.access_url=resource.url;
      }
      const nextLibrary=library && {...settings.values.library,...library};
      const sourceList=value=>value.journals.map(({name,issn,eissn})=>[name,issn,eissn]).sort();
      const sourcesChanged=nextLibrary && JSON.stringify(sourceList(settings.values.library))!==JSON.stringify(sourceList(nextLibrary));
      const servicesChanged=nextLibrary && JSON.stringify(settings.values.library.access_services)!==JSON.stringify(nextLibrary.access_services);
      Object.assign(settings.values,monitor);
      if(Object.keys(monitor).length)settings.values.monitor_revision_digest+='x';
      if(library){
        settings.values.library=nextLibrary;settings.values.library_revision_digest+='x';
      }
      businessSocket.change('settings','run',...(library?['library']:[]),...(servicesChanged?['login','browser-services']:[]),
        ...(sourcesChanged?['workspace-structure']:[]));
      const finish=()=>send({saved:true,outcome:'SAVED'});
      if(library && holdServiceAutosave){
        const release=holdServiceAutosave;holdServiceAutosave=null;release(finish);
      }else setTimeout(finish,90);
    });
    return;
  }
  if(route==='/api/ui/library/import/preview'){
    const stamp=businessSocket.stamp(),release=holdImportPreview;holdImportPreview=null;
    req.resume();
    const send=()=>{
      res.writeHead(200,{'Content-Type':'application/json','X-Allfold-State-Context':stamp});
      res.end(JSON.stringify({import_filename:'fixture.md',import_payload:'fixture',import_proof:'fixture',
        import_plan:{changes:[],rows:[],services:[]}}));
    };
    if(release)release(send);else send();
    return;
  }
  if(route==='/api/ui/library/import/confirm' && holdImportConfirm){
    const stamp=businessSocket.stamp(),release=holdImportConfirm;holdImportConfirm=null;
    req.resume();
    release(()=>{
      res.writeHead(200,{'Content-Type':'application/json','X-Allfold-State-Context':stamp});
      res.end(JSON.stringify({...settings,saved:true,message:'Fixture import saved'}));
    });
    return;
  }
  if(route==='/api/ui/library/catalog'){
    res.writeHead(200,{'Content-Type':'application/json'});
    res.end(JSON.stringify({resources:carsiResources}));return;
  }
  if(route==='/api/ui/library/journals/search'){
    res.writeHead(200,{'Content-Type':'application/json'});
    res.end(JSON.stringify({candidates:[{name:'New Synthetic Journal',issn:'2222-2222',eissn:null,
      publisher:'Synthetic Publisher',sources:['Fixture Registry'],origin:'registry'}]}));return;
  }
  const journalService=route.match(/^\/api\/ui\/library\/journals\/([^/]+)\/(resolve|service)$/);
  if(journalService){
    const [,key,operation]=journalService;
    const send=(data,status=200)=>{res.writeHead(status,{'Content-Type':'application/json'});res.end(JSON.stringify(data));};
    if(operation==='resolve'){
      const candidate={resource:carsiResources[1],reliable:true,evidence:[]};
      const finish=()=>send(gokbUnavailable?{status:'unavailable',error:'Fixture GOKB is offline'}:
        {status:'unique',unique_candidate:candidate,candidates:[candidate],gokb:{journals:[]}});
      if(holdGokbResponse){const release=holdGokbResponse;holdGokbResponse=null;release(finish);}else finish();
      return;
    }
    void new Response(req,{headers:{'Content-Type':req.headers['content-type']}}).formData().then(form=>{
      const {library}=settings.values;
      const journal=library.journals.find(row=>row.issn===key);
      const resource=carsiResources.find(row=>row.production===form.get('selection_name'));
      if(!journal || !resource || form.get('selection_method')!=='carsi' || form.has('selection_url')){
        send({message:'Expected a normal CARSI selection'},409);return;
      }
      let service=library.access_services.find(row=>row.name===resource.production);
      if(!service){
        service={id:'svc_catalog_'+library.access_services.length,name:resource.production,
          access_method:'carsi',access_url:resource.url};
        library.access_services.push(service);
      }
      journal.access_service_id=service.id;settings.values.library_revision_digest+='x';
      businessSocket.change('settings','library','login','run','browser-services');
      send({...settings,saved:true});
    }).catch(error=>send({message:error.message},400));
    return;
  }
  if(route==='/api/ui/workspace' && initialWorkspaceFailures>0){
    initialWorkspaceFailures--;
    res.writeHead(503,{'Content-Type':'application/json'});
    res.end(JSON.stringify({message:'Fixture Workspace is temporarily busy'}));return;
  }
  if(route==='/api/ui/workspace' && holdWorkspaceResponse){
    const body=JSON.stringify(workspaceSnapshot()),release=holdWorkspaceResponse;holdWorkspaceResponse=null;
    release(()=>{res.writeHead(200,{'Content-Type':'application/json'});res.end(body);});return;
  }
  if(route.startsWith('/api/')){
    const data=route==='/api/ui/workspace'?workspaceSnapshot():route==='/api/ui/settings'?settings:route==='/api/ui/library'?librarySnapshot():
      route==='/api/ui/run'?run:route==='/api/ui/run-expression'?{error:null,expressions:Object.fromEntries(['pubmed','openalex','wos'].map(id=>[id,{expression:'causal',error:null}]))}:route==='/api/ui/library/covers/search'?cover_search:
      route==='/api/login/state'?loginState:route==='/api/history'?{records:[]}:
      route==='/api/ui/browser-services'?{services:settings.values.library.access_services}:{active:false,phase:'idle',navigation:null,can_cancel:false};
    res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(data));return;
  }
  const relative=route==='/'?'index.html':decodeURIComponent(route.replace(/^\/static\/ui\//,''));
  if(introFailure && relative==='startup-intro-app.js'){
    res.writeHead(200,{'Content-Type':'text/javascript'});
    res.end("window.fixtureIntroLoadFailed=true;throw new Error('Synthetic scene module failure');");
    return;
  }
  if(/^assets\/(cases|rail|room)\//.test(relative)){
    (relative.startsWith('assets/room/')?roomRequests:artworkRequests).push(relative);
    if(relative===holdArtwork?.path){
      const {resolve}=holdArtwork;holdArtwork=null;
      resolve((ok=true)=>{
        res.writeHead(200,{'Content-Type':mimes[path.extname(relative)],'Cache-Control':'no-store'});
        if(res.destroyed)return;
        if(ok)fs.createReadStream(path.join(ui,relative)).pipe(res);
        else res.end('unreadable fixture image');
      });
      return;
    }
  }
  const file=path.resolve(ui,relative);
  if(!file.startsWith(ui+path.sep) || !fs.existsSync(file)){res.writeHead(404);res.end();return;}
  const headers={'Content-Type':mimes[path.extname(file)] || 'application/octet-stream'};
  if(relative.startsWith('assets/cases/custom-masks/'))headers['Cache-Control']='no-store';
  res.writeHead(200,headers);fs.createReadStream(file).pipe(res);
});
let win;
const businessSocket=attachBusinessSocket(server);
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function js(code){
  // Electron may replace a renderer exception with a generic cross-process error.
  const result=await win.webContents.executeJavaScript(`(async()=>{try{return {ok:true,value:await (${code})};}catch(error){return {ok:false,error:String(error.stack || error)};}})()`);
  if(!result.ok)throw Error(result.error);return result.value;
}
async function capture(name,cdp){
  const directory=process.env.ALLFOLD_LAYOUT_SCREENSHOTS;
  if(!directory)return;
  await wait(50);
  const png=cdp?Buffer.from((await cdp.sendCommand('Page.captureScreenshot')).data,'base64'):(await win.webContents.capturePage()).toPNG();
  fs.mkdirSync(directory,{recursive:true});fs.writeFileSync(path.join(directory,name+'.png'),png);
}
async function ready(condition){
  for(let i=0;i<150;i++){if(await js(condition))return;await wait(50);}
  const actual=await js(`({width:innerWidth,height:innerHeight,workspace:window.workspaceNavigation?.current(),listMode:document.getElementById('list-view')?.dataset.sidebarMode,listWidth:document.getElementById('list-view')?.getBoundingClientRect().width,libraryMode:document.getElementById('s-library-page')?.dataset.sidebarMode})`);
  throw Error('UI readiness timeout: '+condition+'; native='+JSON.stringify(win.getBounds())+'; DOM='+JSON.stringify(actual));
}
async function size([width,height],condition){
  win.setSize(width,height);
  const [contentWidth,contentHeight]=win.getContentSize();
  await ready(`innerWidth===${contentWidth} && innerHeight===${contentHeight} && (${condition})`);
}
async function navigateInRenderer(view) {
  const section=['login','discover'].includes(view)?view:undefined;
  const page=section?'workflows':view;
  for(let attempt=0;attempt<150;attempt++){
    if(window.workspaceNavigation.go(page,{section,instant:true}))return;
    await new Promise(resolve=>setTimeout(resolve,50));
  }
  throw Error('Navigation did not reach '+view+' from '+window.workspaceNavigation.current());
}
async function navigate(view){await js(`(${navigateInRenderer.toString()})(${JSON.stringify(view)})`);}
async function reloadWorkspace() {
  const loaded=new Promise(resolve=>win.webContents.once('did-finish-load',resolve));
  win.reload();
  await loaded;
  await ready('window.uiWorkspace?.ready()');
}
function dragInRenderer(target,from,to) {
  // The hidden fixture has no system pointer. Chromium still handles the DOM events and geometry.
  target.setPointerCapture=()=>{};
  try {
    for(const [type,{x,y}] of [['pointerdown',from],['pointermove',to],['pointerup',to]]){
      target.dispatchEvent(new PointerEvent(type,{bubbles:true,cancelable:true,isPrimary:true,button:0,
        buttons:type==='pointerup'?0:1,pointerId:1,pointerType:'mouse',clientX:x,clientY:y}));
    }
  }finally{delete target.setPointerCapture;}
}
async function check(fn){return js(`(${fn.toString()})(${navigateInRenderer.toString()},${dragInRenderer.toString()})`);}
async function withChromiumInput(callback) {
  const debuggerSession=win.webContents.debugger;
  debuggerSession.attach('1.3');
  try{return await callback(debuggerSession);}
  finally{debuggerSession.detach();}
}
const inspector=id=>`#developer-inspector-${id}`;
const clickInspector=id=>js(`document.querySelector(${JSON.stringify(inspector(id))}).click()`);
const canHistory=action=>js(`!document.querySelector(${JSON.stringify(inspector(action))}).disabled`);
const visualInput=id=>`[data-visual-value="${id}"]`;
const visualValue=id=>`document.querySelector(${JSON.stringify(visualInput(id))}).value`;
const measurement=name=>`document.querySelector('[data-visual-measurement="${name}"]').value`;
const viewSize=selector=>`((box)=>Math.round(box.width*100)/100+' × '+Math.round(box.height*100)/100+' px')(document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect())`;
const replayButton="document.getElementById('developer-inspector-replay')";
const replaying="document.getElementById('library-array').classList.contains('inspection-replaying')";
const replayReady=`${replayButton} && !${replayButton}.hidden && !${replayButton}.disabled`;
const replayUnavailable=`${replayButton} && (${replayButton}.hidden || ${replayButton}.disabled)`;
const visualObservation=`({file:visualDebug.exportParameters(),status:visualDebug.status(),revision:visualDebug.revision,
  snapshot:localStorage.getItem('allfold.developer-snapshot'),preference:localStorage.getItem('allfold.workbench-layout')})`;
function measuredBounds(box) {
  return ['x','y','width','height'].map((key,i)=>['x','y','w','h'][i]+' '+Math.round(box[key]*100)/100).join(' · ');
}
async function verifyMeasuredBounds(key,selector) {
  await ready(`${measurement(key)}===(${measuredBounds})(document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect())`);
}
async function selectComponent(value) {
  await ready(`[...document.getElementById('developer-inspector-component').options].some(option=>option.value===${JSON.stringify(value)})`);
  await js(`(()=>{
    const select=document.getElementById('developer-inspector-component');
    select.value=${JSON.stringify(value)};select.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
}
async function highlightMatches(selector) {
  await ready(`(()=>{
    const highlight=document.getElementById('developer-inspector-highlight'),element=document.querySelector(${JSON.stringify(selector)});
    if(!element || !highlight || highlight.hidden || getComputedStyle(highlight).pointerEvents!=='none')return false;
    const actual=element.getBoundingClientRect(),boundary=highlight.getBoundingClientRect();
    const bounds=(${measuredBounds})(actual);
    return actual.width>0 && actual.height>0 && ['x','y','width','height'].every(key=>Math.abs(actual[key]-boundary[key])<1)
      && ${measurement('componentBounds')}===bounds;
  })()`);
}
async function verifyViewportAndContent(selector) {
  await js("document.getElementById('developer-inspector-measurements').open=true");
  await ready(`${measurement('viewport')}===innerWidth+' × '+innerHeight+' px' && ${measurement('content')}===${viewSize(selector)}`);
  assert.equal(await js(`parseFloat(${measurement('devicePixelRatio')})`),await js('devicePixelRatio'));
  const scale=await js('visualViewport?.scale');
  if(scale!==undefined)assert.equal(await js(`parseFloat(${measurement('visualViewportScale')})`),scale);
}
async function pointerPoint(selector) {
  return js(`(()=>{
    const target=document.querySelector(${JSON.stringify(selector)}),box=target.getBoundingClientRect();
    for(const row of [.5,.1,.9])for(const col of [.5,.1,.9]){
      const x=Math.round(box.left+col*box.width),y=Math.round(box.top+row*box.height);
      if(target.contains(document.elementFromPoint(x,y)))return {x,y};
    }
    throw Error('Control is not reachable: '+${JSON.stringify(selector)});
  })()`);
}
function mouse(cdp,type,{x,y},held=type!=='mouseReleased') {
  const button=type==='mouseMoved' && !held?'none':'left';
  return cdp.sendCommand('Input.dispatchMouseEvent',{type,x,y,button,buttons:held?1:0,clickCount:1});
}
async function realDrag(cdp,selector,move) {
  const start=await pointerPoint(selector);
  let point=start;
  // Enter the control before pressing and retain the left button in CDP moves.
  await mouse(cdp,'mouseMoved',start,false);
  await mouse(cdp,'mousePressed',start);
  try{
    await move(async (x,y)=>{
      point={x:start.x+x,y:start.y+y};
      await mouse(cdp,'mouseMoved',point);
    },start);
  }finally{await mouse(cdp,'mouseReleased',point);}
}
async function inspectorNumber(cdp,id,text) {
  await js(`(()=>{const input=document.querySelector(${JSON.stringify(visualInput(id))});input.focus();input.select();})()`);
  await cdp.sendCommand('Input.insertText',{text});
}
async function selectVisualFile(cdp,file) {
  const point=await pointerPoint(inspector('import'));
  let listener,timeout;
  const selected=new Promise((resolve,reject)=>{
    listener=(_event,method,params)=>{if(method==='Page.fileChooserOpened')resolve(params.backendNodeId);};
    cdp.on('message',listener);
    timeout=setTimeout(()=>reject(Error('Inspector did not open its local file chooser')),2000);
  });
  try{
    await mouse(cdp,'mousePressed',point);await mouse(cdp,'mouseReleased',point);
    const backendNodeId=await selected;
    assert.ok(backendNodeId,'File chooser did not identify a native input');
    await cdp.sendCommand('DOM.setFileInputFiles',{backendNodeId,files:[file]});
  }finally{clearTimeout(timeout);cdp.removeListener('message',listener);}
}

async function exportVisualFile(cdp,file) {
  const point=await pointerPoint(inspector('export')),session=win.webContents.session;
  let listener,timeout;
  const downloaded=new Promise((resolve,reject)=>{
    listener=(event,item,contents)=>{
      if(contents!==win.webContents || !item.getURL().startsWith('blob:') || item.getFilename()!==path.basename(file)){
        event.preventDefault();reject(Error('Visual export did not use the expected local Blob download'));return;
      }
      item.setSavePath(file);
      item.once('done',(_event,state)=>state==='completed'?resolve():reject(Error('Visual export '+state)));
    };
    session.once('will-download',listener);
    timeout=setTimeout(()=>reject(Error('Visual export did not produce a local file')),2000);
  });
  try{
    await mouse(cdp,'mousePressed',point);await mouse(cdp,'mouseReleased',point);
    await downloaded;
  }finally{clearTimeout(timeout);session.removeListener('will-download',listener);}
  return JSON.parse(fs.readFileSync(file,'utf8'));
}
async function verifyVisualExchange() {
  const sidebarId='workbench.sidebarPreferredWidth',alternate='array.maxSlots',positionId='array.positions.count';
  const sidebar=visualValue(sidebarId),overridden=id=>js(`window.visualDebug.hasOverride(${JSON.stringify(id)})`);
  const apply=patch=>js(`window.visualDebug.update(${JSON.stringify(patch)})`);
  const persistence=()=>js(`({snapshot:localStorage.getItem('allfold.developer-snapshot'),preference:localStorage.getItem('allfold.workbench-layout')})`);
  const bounds=()=>js("document.getElementById('list-view').getBoundingClientRect().toJSON()");
  const preview=`document.querySelector('${inspector('import-preview')}')`;
  const feedback=`document.querySelector('${inspector('feedback')}')`;
  const exportedFile=path.join(temp,'allfold-visual-parameters.json');
  const writeFixture=(name,record)=>{
    const file=path.join(temp,`${name}.json`);
    fs.writeFileSync(file,JSON.stringify(record));return file;
  };
  const requestCount=apiRequests.length,before=await persistence(),beforeBounds=await bounds();
  const lastSaved=JSON.parse(before.snapshot).overrides;
  await apply({[sidebarId]:320,'array.positions.ruler':null,'array.liftEndMs':740});
  await js(`(()=>{
    const group=document.querySelector('[data-visual-group="appearanceColors"]');
    group.open=true;
    const input=document.getElementById('visual-appearance.palette.classic.light.bg');
    const original=input.value;
    for(const color of ['#877766','#665544']){
      input.value=color;input.dispatchEvent(new Event('input',{bubbles:true}));
    }
    input.dispatchEvent(new Event('change',{bubbles:true}));
    if(window.allfoldAppearance.current.colors.bg!=='#665544')throw Error('Inspector color did not reach the current palette');
    document.getElementById('developer-inspector-undo').click();
    if(input.value!==original)throw Error('One Undo did not revert the complete color edit');
    document.getElementById('developer-inspector-redo').click();
    group.open=false;
  })()`);
  await withChromiumInput(async cdp=>{
    const dirty="document.getElementById('developer-inspector-status').dataset.dirty==='true'";
    assert.equal(await js(dirty),true);
    const undoBefore=await canHistory('undo'),redoBefore=await canHistory('redo');
    const arrayPosition=await js("window.visualDebug.values('array').positions.count");
    assert.ok(arrayPosition);
    const payload=await exportVisualFile(cdp,exportedFile);
    assert.deepEqual(Object.keys(payload).sort(),['baseline','changes','dirty','environment','overrides','schemaVersion']);
    assert.equal(payload.schemaVersion,2);assert.equal(payload.dirty,true);
    assert.equal(payload.overrides[sidebarId],320);
    assert.equal(payload.overrides['appearance.palette.classic.light.bg'],'#665544');
    assert.equal(payload.overrides['array.positions.ruler'],null);
    assert.deepEqual(payload.overrides[positionId],arrayPosition);
    assert.equal(payload.baseline.defaults[sidebarId],320);
    assert.ok(!Object.hasOwn(payload.changes,sidebarId) && !Object.hasOwn(payload.changes,'array.positions.ruler'));
    assert.deepEqual(payload.changes['array.liftEndMs'],{defaultValue:180,suggestedValue:740});
    assert.deepEqual(payload.changes['array.totalDurationMs'],{defaultValue:600,suggestedValue:741});
    const viewport=await js('({viewportWidth:innerWidth,viewportHeight:innerHeight,devicePixelRatio})');
    for(const [key,value] of Object.entries(viewport))assert.equal(payload.environment[key],value);
    const content=await js("document.getElementById('list-content').getBoundingClientRect().toJSON()");
    assert.equal(payload.environment.contentWidth,content.width);
    assert.equal(payload.environment.contentHeight,content.height);
    assert.deepEqual(await persistence(),before,'Export changed the last saved Snapshot or the ordinary Sidebar preference');
    assert.deepEqual([await canHistory('undo'),await canHistory('redo')],[undoBefore,redoBefore]);
    assert.equal(await js(sidebar),'320');assert.equal(await js(dirty),true);

    await apply({[sidebarId]:480,[alternate]:5});
    await cdp.sendCommand('Page.enable');
    await cdp.sendCommand('Page.setInterceptFileChooserDialog',{enabled:true});
    const choose=async file=>{await selectVisualFile(cdp,file);await ready(`!${preview}.hidden`);};
    await choose(exportedFile);
    const explanation=await js(`${preview}.textContent`);
    assert.ok(explanation.includes(sidebarId) && explanation.includes(alternate),'Import preview omitted a changed or removed override');
    assert.deepEqual(await bounds(),beforeBounds,'Import preview displaced LIST');
    assert.equal(await js(sidebar),'480','Preview changed the working Sidebar before confirmation');
    assert.deepEqual(await persistence(),before);
    await capture('inspector-import');
    await clickInspector('import-cancel');
    assert.equal(await js(sidebar),'480','Cancellation changed the working Sidebar');
    assert.equal(await overridden(alternate),true);

    await choose(exportedFile);
    await apply({[sidebarId]:500});
    if(!await js(`${preview}.hidden`))await clickInspector('import-confirm');
    assert.equal(await js(sidebar),'500','A stale confirmation overwrote a newer working value');
    await choose(exportedFile);
    await clickInspector('import-confirm');
    assert.equal(await js(sidebar),'320');
    assert.equal(await overridden(alternate),false,'Import merged instead of removing an override absent from the file');
    assert.deepEqual(await persistence(),before,'Import wrote to persistent state before Save');
    await clickInspector('undo');
    assert.equal(await js(sidebar),'500');assert.equal(await overridden(alternate),true);
    await clickInspector('redo');
    assert.equal(await js(sidebar),'320');assert.equal(await overridden(alternate),false);
    await clickInspector('save');
    const savedImport=await persistence();
    assert.deepEqual(JSON.parse(savedImport.snapshot).overrides,payload.overrides);
    assert.equal(savedImport.preference,before.preference);

    const empty=writeFixture('empty-visual-overrides',{schemaVersion:2,overrides:{}});
    await choose(empty);
    assert.ok((await js(`${preview}.textContent`)).includes(sidebarId),'Empty Import preview did not describe cleared overrides');
    await clickInspector('import-confirm');
    assert.equal(await js(sidebar),'340');assert.equal(await overridden(sidebarId),false);
    await clickInspector('undo');
    assert.equal(await js(sidebar),'320');
    const availableBefore=[await canHistory('undo'),await canHistory('redo')];
    const previousFeedback=await js(`${feedback}.textContent`);
    await selectVisualFile(cdp,writeFixture('invalid-visual-overrides',{schemaVersion:2,overrides:{[sidebarId]:99999}}));
    await ready(`${feedback}.textContent!==${JSON.stringify(previousFeedback)} && ${preview}.hidden`);
    assert.ok((await js(`${feedback}.textContent`)).includes(sidebarId),'Rejected Import did not identify the invalid visual parameter');
    assert.equal(await js(sidebar),'320');assert.deepEqual(await persistence(),savedImport);
    assert.deepEqual([await canHistory('undo'),await canHistory('redo')],availableBefore,'Rejected Import changed history');

    const old=writeFixture('older-visual-baseline',{
      schemaVersion:2,baseline:{...payload.baseline,defaults:{[sidebarId]:300}},
      overrides:{...lastSaved,'array.retiredFixtureId':1},
      changes:{[alternate]:{defaultValue:8,suggestedValue:7}},environment:{contentWidth:1,contentHeight:2,fixturePath:'/fixture/ignored'},
    });
    await choose(old);
    const oldExplanation=await js(`${preview}.textContent`);
    assert.ok(oldExplanation.includes('array.retiredFixtureId') && oldExplanation.includes('300'),'Skipped parameter or previous source default was missing from preview');
    await clickInspector('import-confirm');
    assert.equal(await overridden(alternate),false,'Untrusted change advice supplied an extra override');
    assert.equal(await js(sidebar),'440');
    await clickInspector('save');
    assert.deepEqual(JSON.parse((await persistence()).snapshot).overrides,lastSaved);
    assert.equal((await persistence()).preference,before.preference);
  });
  assert.equal(apiRequests.length,requestCount,'Visual exchange made a business request: '+apiRequests.slice(requestCount).join(', '));
}
const gridSelector='#s-journal-layout [data-layout=grid]',arraySelector='#s-journal-layout [data-layout=array]',
  roomSelector='#s-journal-layout [data-layout=room]';
const click=selector=>js('document.querySelector('+JSON.stringify(selector)+').click()');
const arrayReady="document.getElementById('library-array-status').hidden && document.getElementById('array').width>0 && document.getElementById('array').height>0";
const inspectionOpen="document.getElementById('library-array').dataset.inspection==='open' && !document.getElementById('journal-view').inert";
const librarySelection="document.getElementById('s-journal-file').dataset.journalKey";
const workspaceSelection="document.getElementById('paper-detail').dataset.paperId";
const workspaceReads=()=>apiRequests.filter(route=>route==='/api/ui/workspace').length;
const libraryReads=()=>apiRequests.filter(route=>route==='/api/ui/library').length;
const canvasSignature=`(()=>{
  const canvas=document.getElementById('array'),sample=document.createElement('canvas');
  sample.width=96;sample.height=64;
  const context=sample.getContext('2d',{willReadFrequently:true});
  context.drawImage(canvas,0,0,sample.width,sample.height);
  return context.getImageData(0,0,sample.width,sample.height).data.reduce((hash,value)=>(Math.imul(hash,31)+value)|0,0);
})()`;
async function chooseGridJournal(key) {
  await click(gridSelector);
  await ready(`document.querySelector('#s-journals [data-journal="${key}"]')`);
  await click(`#s-journals [data-journal="${key}"]`);
  await ready(`${librarySelection}===${JSON.stringify(key)}`);
}
async function verifyWorkspaceDirectory() {
  const cases=[['candidates','candidate'],['downloaded','downloaded'],['trash','trash']];
  const unmapped={key:null,papers:[]},added=[];
  const attach=(record,item)=>{
    if(item.status==='candidate')record.papers.push(item);
    else workspace[item.status].papers.push({paper:item,journal:record});
    added.push(item.id);
  };
  const ordered=()=>js("Array.from(document.querySelectorAll('#list-index [data-index-id]'),row=>row.dataset.indexId)");
  const filter=value=>js(`(()=>{
    const select=document.getElementById('list-source-filter');select.value=${JSON.stringify(value)};
    select.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  const a=paper('sort-a'),b=paper('sort-b');
  Object.assign(a,{title:'Zebra result',discovered_at:'2099-05-01',publication_date:'2099-02'});
  Object.assign(b,{title:'Birch result · A longitudinal study of regional journal archives and the preservation of research records',
    discovered_at:'2099-05-01',publication_date:'2099-02',
    sources:Array.from({length:32},(_,i)=>({provider:'fixture',role:'discovery',record_id:'source-'+i}))});
  attach(records[0],a);attach(records[1],b);records.push(unmapped);
  for(const [key,status] of cases){
    const item=paper('unassigned-'+key,status);
    if(status==='trash')Object.assign(item,{title:null,abstract:null,authors:[],ordinary_dates:[],metadata_present:false,identity_label:'doi: 10.5555/trash-id'});
    attach(unmapped,item);
  }
  attach(records[0],paper('trash-with-source','trash'));
  workspace.revision++;
  await js('window.uiWorkspace.refresh()');
  assert.deepEqual((await ordered()).slice(0,2),[b.id,a.id]);
  if(await js("document.getElementById('list-index-sidebar').hidden"))await click('#list-index-toggle');
  await click(`[data-index-id="${a.id}"]`);
  await ready(`${workspaceSelection}==='${a.id}'`);
  assert.match(await js("document.getElementById('paper-position').textContent"),/^02 \/ /);
  await check(()=>{
    const $=id=>document.getElementById(id),filter=$('list-source-filter');
    if(!filter.closest('#list-index-sidebar') || filter.closest('[data-sidebar-list]') ||
      $('list-content').querySelector('select'))throw Error('Source filter must sit above the Index rows');
    for(const [target,key] of [[$('paper-detail'),'ArrowLeft'],[filter,'ArrowDown']]){
      target.focus();
      if(!target.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true,cancelable:true})) ||
        document.activeElement!==target)throw Error('Paper navigation consumed a native key');
    }
  });
  assert.equal(await js(workspaceSelection),a.id);
  await withChromiumInput(async cdp=>{
    for(const [id,key,code,text,keyCode] of [[b.id,'Enter','Enter','\r',13],[a.id,' ','Space',' ',32]]){
      await js(`document.querySelector('[data-index-id="${id}"]').focus()`);
      const input={key,code,windowsVirtualKeyCode:keyCode};
      await cdp.sendCommand('Input.dispatchKeyEvent',{type:'keyDown',...input,text});
      await cdp.sendCommand('Input.dispatchKeyEvent',{type:'keyUp',...input});
      await ready(`${workspaceSelection}===${JSON.stringify(id)}`);
    }
  });
  const infoTrigger='[data-sidebar-trigger=info]';
  assert.ok(await js("document.getElementById('list-sidebar').hidden"),'Navigation opened Info');
  await click(infoTrigger);
  await click('#previous-paper');await ready(`${workspaceSelection}==='${b.id}'`);
  await check(()=>{
    const $=id=>document.getElementById(id),reader=$('paper-detail'),column=$('paper-reading-content');
    const info=$('paper-info'),bar=$('paper-action-bar'),viewport=info.closest('.sidebar-scroll');
    const order=['view-paper-title','paper-authors','paper-source','paper-dates','paper-abstract-heading','paper-abstract'];
    for(const [index,id] of order.entries()){
      const node=$(id);
      if(!column.contains(node) || (index && !(node.compareDocumentPosition($(order[index-1])) & Node.DOCUMENT_POSITION_PRECEDING)))
        throw Error('Reader field out of reading order: '+id);
      if(Math.abs(node.getBoundingClientRect().left-column.getBoundingClientRect().left)>1)
        throw Error('Reader field outside reading column: '+id);
    }
    if(!info.contains($('paper-date')) || info.closest('details') || $('paper-date').textContent!=='2099-02' ||
      !reader.contains(column) || column.clientWidth>720 || column.clientWidth>=reader.clientWidth)throw Error('Reader and Info layout');
    for(const id of ['previous-paper','next-paper','paper-position','reject-paper','restore-paper','paper-download','paper-download-cancel',
      'paper-collection-status','paper-download-status','paper-collection-retry','paper-locate','clear-paper-metadata','paper-delete-body']){
      if(!bar.contains($(id)))throw Error('Action outside the Action Bar: '+id);
    }
    const rect=bar.getBoundingClientRect();
    viewport.scrollTop=viewport.scrollHeight;
    reader.scrollTop=reader.scrollHeight;
    if(!viewport.scrollTop || !reader.scrollTop || viewport.getBoundingClientRect().bottom>rect.top+1 ||
      rect.top!==bar.getBoundingClientRect().top || rect.bottom>$('list-sidebar').getBoundingClientRect().bottom+1)
      throw Error('Scrolling evidence or text displaced the Paper Action Bar');
    reader.scrollTop=0;viewport.scrollTop=0;
  });
  await capture('ui05-reader-info');
  await click('#next-paper');await ready(`${workspaceSelection}==='${a.id}'`);
  await click(infoTrigger);

  a.title='Aardvark result';a.revision++;workspace.revision++;
  businessSocket.change({domain:'paper',resource:a.id});
  await ready(`document.querySelector('[data-index-id="${a.id}"]').title==='Aardvark result'`);
  assert.deepEqual((await ordered()).slice(0,2),[a.id,b.id]);
  b.publication_date='2099-03';b.revision++;workspace.revision++;
  businessSocket.change({domain:'paper',resource:b.id});
  await ready(`document.getElementById('list-index').firstElementChild.dataset.indexId==='${b.id}'`);
  assert.equal(await js(workspaceSelection),a.id,'Another Paper changed the selected Reader');

  for(const [key] of cases){
    await click('#list-'+key);
    const all=await ordered();
    assert.ok(all.includes('paper-unassigned-'+key) && all.some(id=>id!=='paper-unassigned-'+key));
    if(await js("document.getElementById('list-index-sidebar').hidden"))await click('#list-index-toggle');
    await click(`[data-index-id="${all[1]}"]`);
    await ready(`${workspaceSelection}===${JSON.stringify(all[1])}`);
    assert.equal(await js("document.getElementById('paper-position').textContent"),`02 / ${String(all.length).padStart(2,'0')}`);
    await capture('workspace-'+key);
    await filter(records[0].key);
    const known=await ordered();
    assert.ok(known.length>0 && !known.includes('paper-unassigned-'+key),key+' did not apply Journal filtering');
    await filter('unassigned');
    assert.deepEqual(await ordered(),['paper-unassigned-'+key]);
    if(key==='trash'){
      const label=await js("document.querySelector('[data-index-id=paper-unassigned-trash]').title");
      assert.equal(label,'doi: 10.5555/trash-id');
    }
    await filter(emptyJournal.key);
    assert.deepEqual(await ordered(),[]);
    assert.equal(await js("document.getElementById('list-source-filter').value"),emptyJournal.key);
    assert.ok(await js("document.getElementById('list-empty-state').getClientRects().length>0 && document.getElementById('list-reader').hidden"));
    assert.ok(await js("document.getElementById('paper-action-bar').hidden && document.getElementById('paper-info').hidden"));
    if(key==='candidates')await click('#list-index-toggle');
    await click('#list-clear-source');
    assert.deepEqual(await ordered(),all);
    if(key==='candidates'){
      assert.ok(await js("document.getElementById('list-index-sidebar').hidden && document.activeElement.id==='list-index-toggle'"));
    }else assert.equal(await js("document.activeElement.id"),'list-source-filter');
  }
  await filter(records[0].key);
  await click('#search-open');
  await js("Object.assign(document.getElementById('s-search'),{value:'Aardvark result'}).dispatchEvent(new Event('input'))");
  await click('#workspace-search-option-0');
  await ready(`${workspaceSelection}==='${a.id}' && document.getElementById('list-view').dataset.status==='candidates'`);

  records[0].papers=records[0].papers.filter(item=>item!==a);
  records[1].papers.push(a);a.revision++;workspace.revision++;
  businessSocket.change({domain:'paper',resource:a.id});
  await ready(`workspaceReader.entry('${a.id}').sourceKey==='${records[1].key}'`);
  assert.equal(await js(workspaceSelection),a.id,'Source reassignment displaced the current Paper');
  assert.ok((await ordered()).includes(a.id));
  for(const record of records)record.papers=record.papers.filter(item=>!added.includes(item.id));
  records.pop();
  for(const state of [workspace.downloaded,workspace.trash])state.papers=state.papers.filter(({paper})=>!added.includes(paper.id));
  workspace.revision++;
  businessSocket.change(...added.map(id=>({domain:'paper',resource:id})));
  await ready("!paperStore.get('paper-sort-a') && document.getElementById('list-reader').hidden");
  await filter('');
  await js("workspaceList.openPaper('paper-0')");
}
async function verifyLibraryManagement() {
  const chooseCategory=async(scope,id)=>{
    const trigger='[data-sidebar-trigger="'+scope+'"]';
    if(await js('document.querySelector('+JSON.stringify(trigger)+').getAttribute("aria-expanded")!=="true"'))await click(trigger);
    await click('#s-entities [data-entity="'+id+'"]');
  };
  const selectionCleared=`!${librarySelection} && !document.querySelector('#s-journals [data-current=true]') &&
    document.getElementById('s-journal-file').hidden && !document.getElementById('s-journal-file-empty').hidden`;
  if(await js("document.getElementById('journal-sidebar').hidden"))await click('[data-sidebar-trigger=file]');
  await chooseCategory('custom','label:Only this Journal');
  assert.ok(await js(selectionCleared),'Category filter silently selected a replacement Journal');
  const keys=await js("Array.from(document.querySelectorAll('#s-journals [data-journal]'),row=>row.dataset.journal)");
  assert.deepEqual(keys,[emptyJournal.key],'A multiply labelled Journal was not listed exactly once');
  await click(arraySelector);
  await ready(`${arrayReady} && document.querySelector('#journal-ticks [aria-current=true]')?.dataset.journal==='${emptyJournal.key}'`);
  assert.equal(await js("document.querySelectorAll('#journal-ticks [data-journal]').length"),1);
  assert.ok(await js(selectionCleared),'The ARRAY shelf cursor selected a Journal on its own');
  await check(async()=>{
    // Find the one actual case through the Canvas hit area at the current docked width.
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    const canvas=document.getElementById('array'),box=canvas.getBoundingClientRect();
    for(let y=box.top+8;y<box.bottom;y+=12)for(let x=box.left+8;x<box.right;x+=12){
      const position={clientX:x,clientY:y,bubbles:true};
      canvas.dispatchEvent(new PointerEvent('pointermove',position));
      if(canvas.style.cursor==='pointer'){canvas.dispatchEvent(new MouseEvent('click',position));return;}
    }
    throw Error('No selectable Journal on the single-Journal shelf');
  });
  assert.ok(await js(`${librarySelection}==='${emptyJournal.key}' && document.getElementById('library-array').dataset.inspection==='browse'`),
    'First click on the initial shelf cursor should select the Journal');
  await click('#open-journal-more');
  await ready(`${inspectionOpen} && ${librarySelection}==='${emptyJournal.key}'`);
  await click('#back');await ready("document.getElementById('journal-view').hidden");
  await click(gridSelector);
  await chooseCategory('subject','all');

  const key='2222-2222',record={key,papers:[]},item=paper('unfollow','downloaded');
  item.journal='New Synthetic Journal';item.conference=null;item.journal_issns=[key];
  workspace.downloaded.papers.push({paper:item,journal:record});workspace.revision++;
  businessSocket.change({domain:'paper',resource:item.id});
  await ready("workspaceReader.entry('paper-unfollow')?.sourceKey==='unassigned'");
  const attach=async()=>{
    await click('#s-add-journal');
    await js("document.getElementById('s-add-query').value='New Synthetic Journal'");
    await js("Array.from(document.querySelectorAll('#s-dialog-actions button')).find(button=>button.textContent==='Search').click()");
    await ready("document.querySelector('#s-add-results input[type=radio]')");
    await click('#s-add-results input[type=radio]');
    const pending=new Promise(resolve=>{holdServiceAutosave=resolve;});
    await click('#s-dialog-actions .s-primary');
    const release=await pending;
    const serviceButton="document.getElementById('s-journal-service-choice')";
    try{
      await js(`window.addedJournalServiceButton=${serviceButton}`);
      assert.ok(await js('addedJournalServiceButton?.disabled'),'Service choice was enabled before save');
    }finally{release();}
    await ready(`${librarySelection}==='${key}' && window.allfoldAutosave.status==='Saved'`);
    assert.ok(await js(`${serviceButton}===addedJournalServiceButton && !addedJournalServiceButton.disabled`),
      'Following a Journal did not enable Service choice in the existing Journal File');
    await ready(`workspaceReader.entry('paper-unfollow')?.sourceKey==='${key}'`);
  };
  await attach();
  await click(arraySelector);await ready(arrayReady);
  assert.equal(await js(librarySelection),key);
  await click(gridSelector);

  const changeGroup=name=>js(`(()=>{
    const select=document.getElementById('s-journal-group');select.value='group:'+ ${JSON.stringify(name)};
    select.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  rejectAutosave=true;
  await changeGroup('Group 1');
  await ready("window.allfoldAutosave.status==='Failed'");
  await click(arraySelector);
  assert.equal(await js(librarySelection),key);
  assert.equal(await js("document.getElementById('s-journal-group').value"),'group:Group 1','ARRAY discarded the retained Library draft');
  rejectAutosave=false;
  assert.equal(await js("window.allfoldAutosave.flush()"),true);
  await ready("window.allfoldAutosave.status==='Saved'");
  settings.values.library.custom_labels.push('Independent Label');
  settings.values.library_revision_digest+='external';
  await changeGroup('Group 2');
  await ready("window.allfoldAutosave.status==='Conflict'");
  assert.equal(await js("document.getElementById('s-journal-group').value"),'group:Group 2');
  await click('#s-autosave-reconcile');
  await ready("document.getElementById('s-dialog').open");
  const review=await js("document.getElementById('s-dialog-body').textContent");
  assert.match(review,/library\.journals/);
  assert.match(review,/library\.custom_labels/);
  await click('#s-dialog-actions .s-primary');
  await ready("window.allfoldAutosave.status==='Saved' && !document.getElementById('s-dialog').open");
  assert.equal(settings.values.library.journals.find(row=>row.issn===key).group,'Group 2');
  assert.ok(settings.values.library.custom_labels.includes('Independent Label'),'Reapply removed an independent saved Label');
  await chooseCategory('subject','group:Group 2');
  await chooseGridJournal(key);
  await changeGroup('Group 3');
  assert.ok(await js(selectionCleared),'An assignment outside the filter selected a replacement Journal');
  await ready("window.allfoldAutosave.status==='Saved'");
  await chooseCategory('subject','all');await chooseGridJournal(key);

  await click('#s-remove-journal');
  await click('#s-dialog-actions .s-primary');
  await ready(`!document.querySelector('#s-journals [data-journal="${key}"]') && window.allfoldAutosave.status==='Saved'`);
  assert.ok(await js(selectionCleared),'Unfollowing the current Journal selected a replacement Journal');
  await ready("workspaceReader.entry('paper-unfollow')?.sourceKey==='unassigned'");
  await navigate('workspace');
  assert.equal(await js("workspaceList.openPaper('paper-unfollow')"),true);
  assert.equal(await js("document.getElementById('list-view').dataset.status"),'downloaded');
  assert.equal(await js("document.getElementById('paper-source').textContent"),item.journal);
  assert.equal(await js("paperStore.get('paper-unfollow').body_present"),true);
  await navigate('library');
  await attach();
  await click('#s-remove-journal');
  await click('#s-dialog-actions .s-primary');
  await ready("window.allfoldAutosave.status==='Saved' && workspaceReader.entry('paper-unfollow')?.sourceKey==='unassigned'");
  workspace.downloaded.papers=workspace.downloaded.papers.filter(({paper})=>paper!==item);workspace.revision++;
  businessSocket.change({domain:'paper',resource:item.id});
  await ready("!paperStore.get('paper-unfollow')");
}
async function verifyArtworkRecovery() {
  assert.deepEqual(artworkRequests,[],'Workspace requested Library artwork at startup');
  const ids=await js("allfoldAppearance.selections.find(item=>item.name==='caseId').options.map(option=>option.value)");
  assert.equal(ids.length,12);
  for(const id of ids.filter(id=>id!=='custom')){
    const dir=path.join(ui,'assets/cases',id),meta=JSON.parse(fs.readFileSync(path.join(dir,'case.json'),'utf8'));
    assert.equal(meta.skin.name,id.toUpperCase());
    assert.equal(meta.inspect.length,60);
    const files=['hero.webp','array-clear.webp','array-frost.webp',...meta.inspect.map((_,i)=>`inspect-${String(i).padStart(2,'0')}.webp`)];
    for(const file of files)assert.ok(fs.statSync(path.join(dir,file)).size>0,`${id}/${file} is empty`);
  }
  const readsBefore=workspaceReads();
  await js("localStorage.setItem('allfold.ui.array-disabled','true')");
  const delayedImage=new Promise(resolve=>{holdArtwork={resolve,path:'assets/cases/white/array-frost.webp'};});
  await navigate('library');
  const failImage=await delayedImage;
  await navigate('workspace');
  assert.equal(await js("workspaceList.openPaper('paper-0')"),true);
  await ready(`${workspaceSelection}==='paper-0' && document.getElementById('paper-abstract').textContent.length>0`);
  failImage(false);
  await navigate('library');
  await ready("document.querySelector('#library-array-status button')");
  const delayedRetry=new Promise(resolve=>{holdArtwork={resolve,path:'assets/cases/white/array-frost.webp'};});
  await click('#library-array-status button');
  const releaseRetry=await delayedRetry;
  await click(gridSelector);
  releaseRetry();
  await ready("performance.getEntriesByType('resource').filter(entry=>entry.name.endsWith('/white/array-frost.webp')).length===2");
  await wait(120);
  await click(arraySelector);
  await ready(`${arrayReady} && ${canvasSignature}!==0 && !document.getElementById('open-journal-more').disabled`);
  const whiteCase=await js(canvasSignature);
  assert.equal(artworkRequests.filter(path=>path==='assets/cases/white/array-frost.webp').length,2);
  assert.equal(artworkRequests.filter(path=>path==='assets/cases/white/array-clear.webp').length,1);
  assert.ok(!artworkRequests.some(path=>path.includes('inspect-')),'ARRAY browse fetched Inspection frames');
  await capture('library-array-light');
  const staleImage=new Promise(resolve=>{holdArtwork={resolve,path:'assets/cases/glass/array-frost.webp'};});
  await js("allfoldAppearance.setPreference('caseId','glass')");
  const releaseGlass=await staleImage;
  await js("allfoldAppearance.setPreference('caseId','blackout')");
  // Resource readiness precedes the first Canvas frame for the new case.
  await ready(`${arrayReady} && ${canvasSignature}!==0 && ${canvasSignature}!==${whiteCase}`);
  const selectedCase=await js(canvasSignature);
  releaseGlass();
  await ready("performance.getEntriesByType('resource').some(entry=>entry.name.endsWith('/glass/array-frost.webp') && entry.responseEnd>0)");
  await wait(140);
  assert.equal(await js(canvasSignature),selectedCase,'Late artwork changed the displayed case');
  await capture('library-array-blackout');
  assert.equal(workspaceReads(),readsBefore,'Artwork failure or retry refreshed the Paper Workspace');
}
async function verifyStyle() {
  const click=selector=>js('document.querySelector('+JSON.stringify(selector)+').click()');
  const group=name=>js("document.getElementById('style-title-"+name+"').scrollIntoView({block:'start'})");
  const select=(name,value)=>js(`(()=>{const field=document.getElementById('style-'+${JSON.stringify(name)});
    field.value=${JSON.stringify(String(value))};field.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  const color=(mode,key,value)=>js(`(()=>{const field=document.querySelector('[data-custom-mode="${mode}"][data-custom-key="${key}"]');
    field.value=${JSON.stringify(value)};field.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  const reads=()=>apiRequests.filter(route=>route==='/api/ui/workspace').length;
  const workspaceReads=reads();
  await click('#search-open');
  await js("(()=>{const input=document.getElementById('s-search');input.value='>style';input.dispatchEvent(new Event('input'));})()");
  await click('#workspace-search-option-0');
  await ready("workspaceNavigation.current()==='style' && document.querySelector('#style-preview-case img')?.naturalWidth>0");
  assert.equal(await js("document.querySelectorAll('#style-content [data-case-id]').length"),12);
  assert.deepEqual(await js("Array.from(document.querySelectorAll('.style-section>h2'),node=>node.textContent)"),
    ['ARRAY CASE','ROOM CASE','COLOUR SCHEME','DISPLAY','PRESETS']);
  assert.equal(await js("document.querySelectorAll('#style-content .style-display select').length"),7);
  assert.equal(await js("document.querySelector('#style-view [data-sidebar],[data-style-group]')"),null);
  const before=await js("allfoldAppearance.preference('caseId')");
  await withChromiumInput(async cdp=>{
    await mouse(cdp,'mouseMoved',await pointerPoint('[data-case-id=blackout]'),false);
    await ready("document.querySelector('#style-preview-case img').dataset.caseImage==='blackout'");
    assert.equal(await js("allfoldAppearance.preference('caseId')"),before);
    assert.equal(await js("document.querySelector('#style-preview-presets img').dataset.caseImage"),before);
    await ready("document.querySelector('#style-preview-case img').naturalWidth>0");
    await js("document.querySelector('#style-preview-case img').src='data:image/webp,invalid'");
    const retry='#style-preview-case .style-image-error:not([hidden]) button';
    await ready(`document.querySelector(${JSON.stringify(retry)})`);
    const point=await pointerPoint(retry);
    await mouse(cdp,'mouseMoved',point,false);
    await mouse(cdp,'mousePressed',point);
    await mouse(cdp,'mouseReleased',point);
    await ready("document.querySelector('#style-preview-case img').naturalWidth>0 && document.querySelector('#style-preview-case img').src.includes('retry=1')");
    await js("document.querySelector('#style-preview-case img').src='data:image/webp,invalid'");
    await ready(`document.querySelector(${JSON.stringify(retry)})`);
    await js(`(()=>{
      const card=document.querySelector('[data-case-id=blackout]');
      card.focus();card.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true,cancelable:true}));
      if(document.activeElement!==document.querySelector(${JSON.stringify(retry)}))throw Error('Failed case preview Retry has no keyboard entry');
      document.activeElement.click();
    })()`);
    await ready("document.querySelector('#style-preview-case img').naturalWidth>0 && document.querySelector('#style-preview-case img').src.includes('retry=2')");
    await js("document.activeElement.blur()");
    assert.equal(await js("allfoldAppearance.preference('caseId')"),before,'Retry applied the previewed case');
  });
  await js("document.querySelector('[data-case-id=blackout]').closest('.style-group-body').dispatchEvent(new PointerEvent('pointerleave'))");
  await ready("document.querySelector('#style-preview-case img').dataset.caseImage!=='blackout'");
  await group('case');
  await capture('style-cases');
  await click('[data-case-id="blackout"]');await group('colour');await click('[data-palette="custom"]');
  await color('light','bg','#e8fbcc');await color('dark','bg','#301542');await color('dark','accent','#f7bb31');
  await select('mode','dark');
  assert.equal(await js("getComputedStyle(document.body).backgroundColor"),'rgb(48, 21, 66)');
  await capture('style-colour');
  await select('mode','system');await group('presets');
  await js("document.getElementById('style-preset-name').value='Test combination'");await click('#style-save-preset');
  await click('#style-restore-default');await group('colour');await click('[data-palette="custom"]');await color('dark','bg','#000101');
  await group('display');await select('uiTextSize',125);await select('arrayScale',80);await select('inspectionScale',130);
  await group('display');await capture('style-display');
  await group('presets');await click('#style-user-presets [data-preset-id]');await capture('style-presets');
  await navigate('library');await ready(arrayReady);
  const surface=await js("allfoldAppearance.current.colors.bg");
  const canvasCorner="Array.from(document.getElementById('array').getContext('2d').getImageData(0,0,1,1).data).slice(0,3).map(byte=>byte.toString(16).padStart(2,'0')).join('')";
  await ready(`${canvasCorner}==='${surface.slice(1)}'`);
  assert.equal(await js(canvasCorner),surface.slice(1));
  const scaled=await js(canvasSignature);
  await navigate('style');await group('display');await select('arrayScale',100);await navigate('library');
  await ready(`${canvasSignature}!==${scaled}`);
  await click('#open-journal-more');
  await ready(inspectionOpen);
  const expanded=await js(canvasSignature);
  await navigate('style');await group('display');await select('inspectionScale',100);await navigate('library');
  if(!await js(inspectionOpen))await click('#open-journal-more');
  await ready(`${inspectionOpen} && ${canvasSignature}!==${expanded}`);
  await capture('library-inspection-style');
  await navigate('style');await group('presets');await click('[data-delete-preset]');
  assert.equal(await js("document.querySelectorAll('#style-user-presets [data-preset-id]').length"),0);
  assert.equal(reads(),workspaceReads,'Style actions fetched the Workspace again');
  await reloadWorkspace();
  const restored=await js("['palette','mode','caseId','uiTextSize','custom'].map(key=>allfoldAppearance.preference(key))");
  assert.deepEqual(restored.slice(0,4),['custom','system','blackout',125]);
  assert.equal(restored[4].dark.bg,'#301542');assert.equal(restored[4].light.bg,'#e8fbcc');
}

async function verifyCustomCase() {
  await navigate('style');
  const customCard='[data-case-id="custom"]',apply='#style-case-apply';
  const current="allfoldAppearance.preference('customCase')";
  const isCustom="allfoldAppearance.preference('caseId')==='custom'";
  const hero="document.querySelector('#style-preview-case img[data-case-image=custom]')";
  const match=recipe=>`JSON.stringify(${current})===${JSON.stringify(JSON.stringify(recipe))}`;
  const edit=async recipe=>{
    await click(customCard);
    for(const [key,value] of Object.entries(recipe))await js(`(()=>{
      const field=document.getElementById('style-case-'+${JSON.stringify(key)});
      field.value=${JSON.stringify(value)};field.dispatchEvent(new Event('change',{bubbles:true}));
    })()`);
    await ready(`${hero}?.naturalWidth>0`);
  };
  const first={base:'#7fa37a',accent:'#e2722b',pattern:'blocks'};
  const second={base:'#b7372b',accent:'#84aecb',pattern:'band'};
  await edit(first);
  await js("document.getElementById('style-custom-case').scrollIntoView({block:'nearest'})");
  const failedMask=new Promise(resolve=>{holdArtwork={resolve,path:'assets/cases/custom-masks/array-clear-m1.webp'};});
  await click(apply);
  const releaseFailedMask=await failedMask;
  assert.equal(await js(isCustom),false,'An incomplete recipe replaced the applied case');
  releaseFailedMask(false);
  const retry='#style-custom-case .style-case-status button';
  await ready(`document.querySelector(${JSON.stringify(retry)})`);
  const busyShelf=new Promise(resolve=>{holdArtwork={resolve,path:'assets/cases/custom-masks/array-clear-m1.webp'};});
  await click(retry);
  const finishShelf=await busyShelf;
  try {
    await js(`Promise.all(allfoldAppearance.caseColors.slice(0,9).map(base=>
      caseArtwork.selection('custom',{base,accent:'#b7372b',pattern:'stripes'}).hero())).then(()=>true)`);
  } finally {finishShelf();}
  await ready(`${isCustom} && ${match(first)}`);
  await capture('ui03-custom-style');
  await js("document.getElementById('style-preset-name').value='Green blocks'");
  await click('#style-save-preset');

  const shade=await js(`(async()=>{
    const read=async url=>{
      const img=new Image();img.src=url;await img.decode();return img;
    };
    const data=image=>{
      const canvas=document.createElement('canvas');canvas.width=image.width;canvas.height=image.height;
      const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);
      return ctx.getImageData(0,0,canvas.width,canvas.height).data;
    };
    const [mask,pattern,...whites]=await Promise.all([
      read('assets/cases/custom-masks/array-clear-m1.webp'),read('assets/cases/custom-masks/array-clear-m2.webp'),
      read('assets/cases/white/array-clear.webp'),read('assets/cases/white/array-frost.webp'),
    ]);
    const {images}=await caseArtwork.selection('custom',${JSON.stringify(first)}).array();
    const m=data(mask),p=data(pattern);
    return images.map((image,frame)=>{
      const src=data(whites[frame]),out=data(image);
      const found={body:false,blocks:false,metal:false,edge:false},matches=(i,target)=>[0,1,2].every(c=>Math.abs(out[i+c]-target[c])<=5);
      for(let i=0;i<src.length;i+=4){
        if(src[i+3]!==out[i+3])throw Error('CUSTOM changed the WHITE alpha channel');
        if(src[i+3]>10 && src[i+3]<220)found.edge=true;
        if(src[i+3]<250 || src[i]<70)continue;
        const tinted=rgb=>rgb.map((x,c)=>Math.min(255,src[i+c]*x/(255*.92)));
        if(m[i]>248 && m[i+1]<6 && m[i+2]<6 && p[i+1]<6 && matches(i,tinted([127,163,122])))found.body=true;
        if(p[i+1]>248 && m[i+2]<6 && matches(i,tinted([226,114,43])))found.blocks=true;
        if(m[i+2]>248 && matches(i,[src[i],src[i+1],src[i+2]]))found.metal=true;
      }
      return found;
    });
  })()`);
  assert.deepEqual(shade,Array.from({length:2},()=>({body:true,blocks:true,metal:true,edge:true})));
  const inspections=()=>artworkRequests.filter(url=>url.includes('custom-masks/inspect-')).length;
  const before=inspections();
  await navigate('library');
  await ready(`${arrayReady} && ${canvasSignature}!==0`);
  assert.equal(inspections(),before,'CUSTOM Browse generated Inspection frames in advance');
  await capture('ui03-custom-frost');
  const frosted=await js(canvasSignature);
  await navigate('style');
  await click('#style-frost');
  await navigate('library');
  await ready(`${arrayReady} && ${canvasSignature}!==${frosted}`);
  await capture('ui03-custom-clear');
  const pendingInspection=new Promise(resolve=>{holdArtwork={resolve,path:'assets/cases/custom-masks/inspect-00-m1.webp'};});
  await js("document.getElementById('open-journal-more').focus(),document.getElementById('open-journal-more').click()");
  const releaseInspection=await pendingInspection;
  await js(`(()=>{
    const back=document.querySelector('#library-array-status button:last-child');
    back.focus();back.click();
  })()`);
  assert.equal(await js("document.activeElement.id"),'open-journal-more');
  assert.equal(await js("document.getElementById('journal-view').hidden"),true);
  releaseInspection();
  await click('#open-journal-more');
  await ready(inspectionOpen);
  assert.ok(inspections()>before);
  await capture('ui03-custom-inspection');
  await click('#back');

  await navigate('style');
  await edit(second);
  assert.equal(await js(match(first)),true,'Editing replaced the saved CUSTOM recipe');
  const staleMask=new Promise(resolve=>{holdArtwork={resolve,path:'assets/cases/custom-masks/array-clear-m1.webp'};});
  await click(apply);
  const releaseStale=await staleMask;
  await click('[data-case-id="white"]');
  releaseStale();
  await js(`caseArtwork.selection('custom',${JSON.stringify(second)}).array().then(()=>true)`);
  assert.equal(await js("allfoldAppearance.preference('caseId')"),'white','A stale CUSTOM task overrode a built-in case');
  await edit(second);await click(apply);
  await ready(`${isCustom} && ${match(second)}`);
  await click('#style-user-presets [data-preset-id]');
  await ready(`${isCustom} && ${match(first)}`);
  assert.equal(await js("allfoldAppearance.preference('frost')"),false,'Preset restored Frost');
  await reloadWorkspace();
  assert.ok(await js(`${isCustom} && ${match(first)}`));
  await navigate('style');
  await ready(`${hero}?.naturalWidth>0`);
  await click('[data-case-id="white"]');
  const pendingPreset=new Promise(resolve=>{holdArtwork={resolve,path:'assets/cases/custom-masks/array-clear-m2.webp'};});
  await click('#style-user-presets [data-preset-id]');
  const releasePreset=await pendingPreset;
  await click('[data-room-case="glass"]');
  assert.equal(await js("document.getElementById('style-preset-status').textContent"),'',
    'A pending combination still owned ROOM after a new ROOM choice');
  await click('[data-palette="field"]');
  releasePreset();
  await js(`caseArtwork.selection('custom',${JSON.stringify(first)}).array().then(()=>true)`);
  assert.deepEqual(await js("['caseId','palette','roomCase'].map(allfoldAppearance.preference)"),['white','field','glass'],
    'A delayed CUSTOM preset overwrote a newer appearance choice');
}

async function verifyInspectionReplay() {
  assert.equal(await js("matchMedia('(prefers-reduced-motion: reduce)').matches"),false);
  await chooseGridJournal(emptyJournal.key);
  await capture('library-grid');
  await click(arraySelector);
  await ready(`${librarySelection}===${JSON.stringify(emptyJournal.key)} && ${arrayReady}`);
  await click('#s-developer-mode');await click('#developer-inspector-open');
  assert.ok(await js(replayUnavailable),'Replay was executable from Browse');

  const delayedFrame=new Promise(resolve=>{holdArtwork={resolve,path:'assets/cases/blackout/inspect-59.webp'};});
  await wait(180);
  const browse=await js(canvasSignature);
  await js(`(()=>{
    const context=document.getElementById('array').getContext('2d'),draw=context.drawImage;
    context.drawImage=function(image,x,y,width,height){
      if(image.src?.endsWith('/blackout/array-clear.webp'))window.fixtureLiftSprite={x,y,width,height};
      return draw.apply(this,arguments);
    };
    document.querySelector('#journal-ticks button[aria-current=true]').dispatchEvent(
      new KeyboardEvent('keydown',{key:'End',bubbles:true,cancelable:true}));
    document.getElementById('open-journal-more').click();
  })()`);
  const releaseFrame=await delayedFrame;
  await ready("document.getElementById('library-array').dataset.inspection==='waiting'");
  const [sprite,width,height]=await js(`(()=>{
    const canvas=document.getElementById('array'),sprite=window.fixtureLiftSprite;
    delete canvas.getContext('2d').drawImage;
    delete window.fixtureLiftSprite;
    return [sprite,canvas.clientWidth,canvas.clientHeight];
  })()`);
  assert.ok(sprite,'The selected case never drew while waiting after a ruler jump');
  const {array:{cover},array_res:resolution}=JSON.parse(fs.readFileSync(path.join(ui,'assets/cases/blackout/case.json')));
  const xs=cover.map(([x])=>sprite.x+x*sprite.width/resolution[0]);
  const ys=cover.map(([,y])=>sprite.y+y*sprite.height/resolution[1]);
  assert.ok(Math.min(...xs)<width && Math.max(...xs)>0 && Math.min(...ys)<height && Math.max(...ys)>0,
    'A ruler jump left the lifted cover outside the Canvas');
  const lifted=await js(canvasSignature);
  assert.notEqual(lifted,browse,'Inspection did not lift before its final frame was available');
  const idleFrames=await js(`(async()=>{
    const schedule=window.requestAnimationFrame;
    let frames=0;
    window.requestAnimationFrame=callback=>{frames++;return schedule.call(window,callback);};
    try{await new Promise(resolve=>setTimeout(resolve,200));return frames;}
    finally{window.requestAnimationFrame=schedule;}
  })()`);
  assert.equal(idleFrames,0,'An idle lifted Inspection scheduled animation frames');
  assert.equal(await js(canvasSignature),lifted,'The case moved while Inspection frames were unavailable');
  assert.ok(await js(`!(${inspectionOpen}) && (${replayUnavailable}) && !document.getElementById('workspace-open').disabled`),
    'Inspection advanced or blocked Workspace while artwork was unavailable');
  assert.ok(await js(`document.querySelector('[data-visual-value="workbench.sidebarMode"]').checkVisibility() && !document.querySelector('[data-visual-value="workbench.sidebarMode"]').disabled`),
    'Workbench mode is unavailable while ARRAY artwork is loading');
  releaseFrame(false);
  const retryFrame='#library-array-status button[aria-label^=重新载入]';
  await ready(`document.querySelector(${JSON.stringify(retryFrame)})`);
  await click('#library-array-status button:last-child');
  await ready("document.getElementById('journal-view').hidden");
  await chooseGridJournal(emptyJournal.key);
  await click(arraySelector);
  await click('#open-journal-more');
  await ready(`document.querySelector(${JSON.stringify(retryFrame)})`);
  await click(retryFrame);
  await ready(`${inspectionOpen} && ${replayReady}`);
  await ready(`!document.getElementById('s-journal-file').hidden && ${librarySelection}===${JSON.stringify(emptyJournal.key)}`);
  await js(`(()=>{
    visualDebug.update({'workbench.sidebarMode':'overlay'});
    const panel=document.getElementById('journal-directory-sidebar');
    const control=panel.querySelector('[data-sidebar-close]');
    control.focus();control.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
    if(!panel.hidden || document.getElementById('journal-view').hidden ||
      document.activeElement.dataset.sidebarTrigger!=='subject')throw Error('Escape in the Directory did not leave Inspection in place');
    visualDebug.inherit('workbench.sidebarMode');
    document.activeElement.click();
  })()`);
  await ready(`${inspectionOpen} && ${replayReady}`);
  await capture('library-inspection');
  assert.ok(await js("!document.getElementById('library-view').querySelector('#paper-detail,.paper-row,#directory-position,[data-paper-id]')"),
    'Inspection mounted Paper content');

  const selected=(await js(librarySelection)),before=await js(visualObservation);
  const mutations=apiMutations.slice(),reads=workspaceReads(),libraryRequestCount=libraryReads();
  const settled=await js(canvasSignature);
  await clickInspector('replay');
  await ready(replaying);
  assert.ok(await js("!document.getElementById('developer-inspector-stop-replay').hidden && document.getElementById('array').inert"));
  assert.ok(await js("['undo','redo','import','defaults','revert'].every(action=>document.getElementById('developer-inspector-'+action).disabled)"));
  const sampled=[];
  for(let frame=0;frame<120 && await js(replaying);frame++){
    await wait(20);sampled.push(await js(canvasSignature));
  }
  assert.ok(new Set(sampled).size>5,'Normal Replay did not draw intermediate frames in both directions');
  await ready(`!${replaying} && (${inspectionOpen}) && (${replayReady})`);
  await ready(`${canvasSignature}===${settled}`);
  assert.equal(await js(librarySelection),selected);
  assert.deepEqual(await js(visualObservation),before,'Replay changed visual history or preferences');
  assert.deepEqual(apiMutations,mutations);
  assert.equal(workspaceReads(),reads);

  await clickInspector('replay');await ready(replaying);
  await clickInspector('stop-replay');await ready(`!${replaying} && (${replayReady})`);
  await js(`(()=>{
    const start=document.getElementById('developer-inspector-replay'),stop=document.getElementById('developer-inspector-stop-replay');
    start.focus();start.click();
    if(document.activeElement!==stop)throw Error('Replay start did not focus Stop');
    stop.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
    if(!stop.hidden || document.activeElement!==start)throw Error('Escape did not stop Replay and restore focus');
  })()`);
  await clickInspector('replay');await ready(replaying);
  await clickInspector('collapse');await ready(`!${replaying} && ${inspectionOpen}`);
  await clickInspector('collapse');await ready(replayReady);
  await js("window.allfoldWorkbench.show()");
  await ready("document.getElementById('developer-inspector-context').textContent==='Browser' && document.getElementById('developer-inspector-inspection').hidden");
  assert.ok(await js("document.querySelector('[data-visual-group=array]').hidden && !document.querySelector('[data-visual-group=workbench]').hidden"));
  await js("window.allfoldWorkbench.hide()");
  await ready(replayReady);

  const item=paper('inspection-arrival');
  emptyJournal.papers.push(item);workspace.revision++;
  businessSocket.change({domain:'paper',resource:item.id});
  await ready(`window.workspaceReader.entry('${item.id}')`);
  await clickInspector('replay');await ready(replaying);
  emptyJournal.papers.pop();workspace.revision++;
  businessSocket.change({domain:'paper',resource:item.id});
  await ready(`!paperStore.get('${item.id}')`);
  assert.ok(await js(replaying),'Removing the last Paper ended Journal Replay');
  await ready(`!${replaying} && (${inspectionOpen}) && ${librarySelection}===${JSON.stringify(selected)}`);
  assert.equal(libraryReads(),libraryRequestCount,'Paper updates fetched Library');
  await clickInspector('replay');await ready(replaying);
  await js("allfoldAppearance.setPreference('motion','reduce')");
  await ready(`!${replaying} && (${inspectionOpen}) && (${replayUnavailable})`);
  const light=await js(canvasSignature);
  await js("allfoldAppearance.setPreference('palette','field'),allfoldAppearance.setPreference('mode','dark')");
  await ready(`${canvasSignature}!==${light}`);
  await capture('library-inspection-dark');
  await click('#back');
  await ready("document.getElementById('journal-view').hidden");
  assert.equal(await js(librarySelection),selected,'Returning from Inspection displaced Journal File');
  await click(gridSelector);
  await ready(`document.querySelector('#s-journals [data-current=true]')?.dataset.journal===${JSON.stringify(selected)}`);
  assert.deepEqual(apiMutations,mutations);
}
async function verifyArrayScene(cdp) {
  await clickInspector('close');
  await js(`(()=>{
    allfoldAppearance.setPreference('motion','system');
    allfoldAppearance.setPreference('mode','light');
    visualDebug.update({'array.minSlots':2,'array.maxSlots':4});
    const groups=document.querySelector('#s-journal-scope [data-sidebar-trigger=subject]');
    if(groups.getAttribute('aria-expanded')!=='true')groups.click();
    const details=document.querySelector('#s-library-page [data-sidebar-trigger=file]');
    if(details.getAttribute('aria-expanded')==='true')details.click();
  })()`);
  const first=journals[0].issn;
  await chooseGridJournal(first);
  await click(arraySelector);
  const scene="libraryShelves.debug.measurementElements()?.scene";
  const composition=mode=>`${scene}?.sceneMode===${JSON.stringify(mode)}`;
  const shelf="document.getElementById('group-number').textContent";
  const hit="getComputedStyle(document.getElementById('array')).cursor==='pointer'";
  const key=name=>js(`document.getElementById('array').dispatchEvent(new KeyboardEvent('keydown',
    {bubbles:true,cancelable:true,key:${JSON.stringify(name)}}))`);
  const point=()=>js(`(()=>{
    const {sceneOrigin,sceneShelfSpacing}=${scene};
    const pair=text=>text.split(', ').map(Number);
    const [x,y]=pair(sceneOrigin),[dx,dy]=pair(sceneShelfSpacing);
    const box=document.getElementById('array').getBoundingClientRect();
    return {x:Math.round(box.left+x+dx+12),y:Math.round(box.top+y+dy-92)};
  })()`);
  const tap=async position=>{
    await mouse(cdp,'mousePressed',position);
    await mouse(cdp,'mouseReleased',position);
  };
  await ready(composition('Ordinary'));
  assert.match(await js(`${scene}.sceneOrigin`),/^\d+\.\d, \d+\.\d$/);
  await key('ArrowLeft');
  await ready(`${shelf}.startsWith('SHELF 02')`);
  // The inspected Journal can leave this shelf scrolled on a short pane.
  // Put its first slot at the front before probing the projected origin.
  const second=await js(`(()=>{
    const ticks=document.getElementById('journal-ticks');
    ticks.querySelector('[aria-current=true]').dispatchEvent(new KeyboardEvent('keydown',
      {bubbles:true,cancelable:true,key:'Home'}));
    return ticks.firstElementChild.dataset.journal;
  })()`);
  assert.equal(await js(librarySelection),second);
  await key('ArrowRight');
  await ready(`${librarySelection}===${JSON.stringify(first)}`);
  await wait(560);
  const normalPoint=await point(),beforeHover=await js(canvasSignature);
  await mouse(cdp,'mouseMoved',normalPoint,false);
  await ready(hit);
  await ready(`${canvasSignature}!==${beforeHover}`);
  await capture('ui03-array-ordinary');
  await tap(normalPoint);
  await ready(`${librarySelection}===${JSON.stringify(second)}`);
  assert.ok(await js("document.getElementById('journal-view').hidden"),'The first cross-shelf click inspected a local index');
  await wait(650);
  await tap(normalPoint);
  await ready(`${shelf}.startsWith('SHELF 03')`);

  await chooseGridJournal(first);
  await click(arraySelector);
  await js(`(()=>{
    const width=document.getElementById('array').clientWidth;
    const side=document.getElementById('journal-directory-sidebar').clientWidth;
    visualDebug.update({'array.height':Math.floor((width+side/2)/2)});
  })()`);
  await ready(composition('Ordinary'));
  await click('#journal-directory-sidebar [data-sidebar-close]');
  await ready(composition('Wide'));
  await capture('ui03-array-wide');
  const widePoint=await point(),windowBefore=await js(`${scene}.sceneShelves`);
  await mouse(cdp,'mouseMoved',widePoint,false);
  await ready(hit);
  await tap(widePoint);
  await ready(`${librarySelection}===${JSON.stringify(second)}`);
  assert.equal(await js(`${scene}.sceneShelves`),windowBefore,'Wide selection displaced a visible shelf');
  await wait(650);
  await tap(widePoint);
  await ready(inspectionOpen);
  await capture('ui03-inspection-wide');
  await key('Escape');
  await ready("document.getElementById('journal-view').hidden");
  assert.equal(await js(librarySelection),second);
  const total=Number((await js(shelf)).split(' / ')[1]),count=parseInt(windowBefore,10);
  for(let i=0;i<total;i++)await key('ArrowLeft');
  await ready(`${scene}.sceneShelves===${JSON.stringify(`${count} (${total-count+1}–${total})`)}`);
  await js("['height','maxSlots','minSlots'].forEach(name=>visualDebug.inherit('array.'+name))");
}
async function verifyLibraryContext() {
  const key=emptyJournal.key,stale='a'.repeat(64),current='b'.repeat(64);
  await chooseGridJournal(key);
  covers[key]={state:'Uploaded',width:600,height:600,sha256:stale};
  const pending=new Promise(resolve=>{holdCoverDetail=resolve;});
  businessSocket.change({domain:'library-cover-image',resource:key});
  const release=await pending;
  covers[key]={...covers[key],sha256:current};
  businessSocket.advanceContext();
  const detailsCover="document.querySelector('#s-journal-file .s-card-art img')?.src";
  try{
    await ready(`businessState.currentContext()==='fixture.1' && ${detailsCover}?.endsWith('${current}')`);
  }finally{release();}
  await wait(120);
  assert.ok(await js(`${detailsCover}.endsWith('${current}')`),'Previous context replaced the current cover');
  assert.equal(await js(librarySelection),key);

  async function selectImportFile() {
    await click('#s-files');await click('[data-file-action=import]');
    await js(`(()=>{
      const transfer=new DataTransfer();
      transfer.items.add(new File(['- Synthetic Journal'], 'fixture.md', {type:'text/markdown'}));
      document.getElementById('s-import-file').files=transfer.files;
    })()`);
  }
  await selectImportFile();
  const previewPending=new Promise(resolve=>{holdImportPreview=resolve;});
  await click('#s-dialog-actions .s-primary');
  const releasePreview=await previewPending;
  businessSocket.advanceContext();
  try{await ready("businessState.currentContext()==='fixture.2'");}finally{releasePreview();}
  await ready("document.getElementById('s-message').textContent.includes('Library 响应已过期') || !document.getElementById('s-file-preview').hidden");
  assert.ok(await js("document.getElementById('s-file-preview').hidden"),'Previous context opened an import preview');
  await click('#s-dialog-actions button:first-child');

  await selectImportFile();
  await click('#s-dialog-actions .s-primary');
  await ready("!document.getElementById('s-file-preview').hidden && !document.getElementById('s-dialog').open");
  const confirmationPending=new Promise(resolve=>{holdImportConfirm=resolve;});
  await click('#s-preview-actions .s-primary');
  const releaseConfirmation=await confirmationPending;
  businessSocket.disconnect();
  try{
    await ready("!businessState.connected()");
    await ready("businessState.connected()");
  }finally{releaseConfirmation();}
  await ready("document.getElementById('s-message').textContent.includes('Fixture import saved') || document.getElementById('s-message').textContent.includes('Library 响应已过期')");
  assert.ok(await js("document.getElementById('s-file-preview').hidden"),'Reconnect discarded the confirmed import receipt');
}

async function verifyRoom(cdp) {
  const measurementScene='libraryShelves.debug.measurementElements()?.scene';
  const roomPath=(scene,mode)=>`assets/room/${scene}/${mode}/`;
  const roomReady=(scene,mode)=>`${measurementScene}?.roomScene==='${scene}' &&
    ${measurementScene}?.roomMode==='${mode}' && ${measurementScene}?.roomVisibleDecorative>0 && ${arrayReady}`;
  const stage="document.getElementById('library-array')",canvas="document.getElementById('array')";
  const browse=`${stage}.dataset.inspection==='browse'`,waiting=`${stage}.dataset.inspection==='waiting'`;
  const key=name=>js(`${canvas}.dispatchEvent(new KeyboardEvent('keydown',{key:'${name}',bubbles:true,cancelable:true}))`);
  const wheel=(deltaX,deltaY,shiftKey=false)=>js(`${canvas}.dispatchEvent(new WheelEvent('wheel',
    {deltaX:${deltaX},deltaY:${deltaY},shiftKey:${shiftKey},bubbles:true,cancelable:true}))`);
  const shelf="document.getElementById('group-number').textContent";
  const prefer=(name,value)=>js(`allfoldAppearance.setPreference('${name}','${value}')`);
  const select=(name,value)=>js(`(()=>{
    const field=document.getElementById('style-${name}');
    field.value='${value}';field.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  const delayArtwork=name=>new Promise(resolve=>{holdArtwork={resolve,path:name};});
  const idle=()=>js(`(async()=>{
    const schedule=window.requestAnimationFrame;
    let frames=0;
    window.requestAnimationFrame=callback=>{frames++;return schedule.call(window,callback);};
    try{await new Promise(resolve=>setTimeout(resolve,220));return frames;}
    finally{window.requestAnimationFrame=schedule;}
  })()`);
  const materialRequest=(scene,mode,prefix)=>roomRequests.some(name=>name.startsWith(roomPath(scene,mode)+prefix));
  const drawn=(scene,mode,prefix)=>`Array.from(window.fixtureRoomDraws).some(name=>name.startsWith('${roomPath(scene,mode)+prefix}'))`;
  const expectScene=async(scene,mode)=>{await ready(roomReady(scene,mode));};
  const inspect=()=>click('#open-journal-more');
  // Points inside distinct resting silhouettes in the source projection at
  // 776 × 593. Apply the same cover-fit offset after changing the Sidebar.
  const point=(x,y)=>js(`(()=>{
    const box=${canvas}.getBoundingClientRect(),scale=Math.max(box.width/2560,box.height/1580)/(593/1580);
    return {x:box.left+box.width/2+(${x}-388)*scale,y:box.top+box.height/2+(${y}-296.5)*scale};
  })()`);
  const hover=async(x,y)=>{
    const target=await point(x,y);
    await mouse(cdp,'mouseMoved',target,false);
    await ready(`${canvas}.style.cursor==='pointer'`);
    return target;
  };
  const tap=async(x,y)=>{
    const target=await hover(x,y);
    await mouse(cdp,'mousePressed',target);
    await mouse(cdp,'mouseReleased',target);
  };

  assert.deepEqual(roomRequests,[],'Workspace loaded ROOM assets at start');
  await navigate('style');
  await js("document.getElementById('style-title-room').scrollIntoView({block:'start'})");
  await ready("document.querySelector('#style-preview-room img')?.naturalWidth>0");
  assert.deepEqual(await js("Array.from(document.querySelectorAll('[data-room-case]'),node=>node.dataset.roomCase)"),
    ['frost','glass','white','blackout']);
  await click('[data-room-case=white]');await select('roomLightWhite','l3');
  await select('mode','dark');
  await ready("document.querySelector('[data-room-case=white] img').src.includes('/white-l3/dark/preview.jpg')");
  await js("document.getElementById('style-preset-name').value='Room backlight'");
  await click('#style-save-preset');
  await click('[data-room-case=blackout]');await select('roomLightBlackout','l6');
  await click('#style-user-presets [data-preset-id]');
  assert.deepEqual(await js("['roomCase','roomLightWhite','roomLightBlackout','caseId'].map(allfoldAppearance.preference)"),
    ['white','l3','l6','white']);
  await click('#style-restore-default');
  assert.ok(roomRequests.length>0 && roomRequests.every(name=>name.endsWith('/preview.jpg')));

  await navigate('library');
  await click('#s-developer-mode');
  await js(`(()=>{
    window.fixtureRoomDraws=new Set();
    window.fixtureRoomFrames=0;
    const proto=CanvasRenderingContext2D.prototype,draw=proto.drawImage;
    proto.drawImage=function(image,...args){
      if(image instanceof HTMLImageElement){
        const name=new URL(image.src).pathname,offset=name.indexOf('assets/room/');
        if(name.includes('/covers/') && args.length===8)window.fixtureCanvasCrop=args.slice(0,4);
        if(offset>=0){
          window.fixtureRoomDraws.add(name.slice(offset));
          if(name.endsWith('/plate.jpg'))window.fixtureRoomFrames++;
        }
      }
      return draw.call(this,image,...args);
    };
    visualDebug.update({'array.minSlots':3,'array.maxSlots':6});
  })()`);
  await click(roomSelector);await expectScene('cream','light');
  assert.ok(!await js(librarySelection),'Opening ROOM selected a real Journal in Journal File');
  assert.ok(materialRequest('cream','light','rest-L'),'ROOM did not request distance artwork');
  await ready(drawn('cream','light','rest-L'));
  await ready(`${measurementScene}.roomVisibleJournals>0`);
  assert.equal(await js(`${canvas}.clientWidth===document.getElementById('library-center').clientWidth`),true);
  await wait(350);
  assert.equal(await idle(),0,'ROOM Browse did not settle');
  const originalShelves=await js(shelf),originalFrame=await js(canvasSignature);
  await js("visualDebug.update({'array.maxSlots':4})");
  await ready(`${shelf}!==${JSON.stringify(originalShelves)} && ${canvasSignature}!==${originalFrame}`);
  const resizedFrames=await js('window.fixtureRoomFrames');
  await js("visualDebug.update({'array.maxSlots':6})");
  await ready(`${shelf}===${JSON.stringify(originalShelves)} && window.fixtureRoomFrames>${resizedFrames}`);
  await key('ArrowRight');await ready(`${librarySelection}==='0004-0000'`);
  await key('ArrowUp');await ready(`${shelf}.startsWith('SHELF 02')`);
  const upper=await js(librarySelection);
  await wheel(0,110);await ready(`${librarySelection}!==${JSON.stringify(upper)}`);
  await wait(170);await wheel(0,110,true);await ready(`${shelf}.startsWith('SHELF 03')`);
  await wait(170);await wheel(-110,0);await ready(`${shelf}.startsWith('SHELF 02')`);
  await click(gridSelector);
  assert.equal(await js("document.querySelector('#s-journals [data-current=true]')?.dataset.journal"),await js(librarySelection));
  await chooseGridJournal(emptyJournal.key);
  await click(roomSelector);await expectScene('cream','light');
  await key('ArrowLeft');await ready(`${librarySelection}==='0020-0000'`);
  await wait(600);
  await tap(267,356);
  await ready(`${librarySelection}==='${emptyJournal.key}' && ${browse}`);
  await wait(560);
  await tap(258,322);assert.ok(await js(browse),'An empty endpoint opened Inspection');
  const beforeHover=await js(canvasSignature);
  await hover(445,244);
  await ready(`${canvasSignature}!==${beforeHover}`);
  await tap(445,244);assert.equal(await js(librarySelection),emptyJournal.key,'Fill-only shelf changed Journal selection');
  const narrow=await js(`${canvas}.clientWidth`);
  await click('#journal-directory-sidebar [data-sidebar-close]');
  await ready(`${canvas}.clientWidth>=${narrow+279}`);
  await wait(120);
  await tap(423,304);
  assert.ok(await js(`${shelf}.startsWith('SHELF 03') && ${browse}`),
    `Cross-shelf click chose ${await js(librarySelection)} on ${await js(shelf)}`);
  await click('#s-library-page [data-sidebar-trigger=subject]');
  await chooseGridJournal(emptyJournal.key);
  await click(roomSelector);await expectScene('cream','light');
  await mouse(cdp,'mouseMoved',{x:10,y:10},false);
  await wait(450);
  const placeholder=await js(canvasSignature);
  roomCover=Buffer.from(await js(`(()=>{
    const canvas=document.createElement('canvas');canvas.width=720;canvas.height=548;
    const ctx=canvas.getContext('2d');
    ctx.fillStyle='#dbceb0'; ctx.fillRect(0,0,720,548);
    ctx.fillStyle='#233e4c'; ctx.fillRect(86,20,532,508);
    ctx.fillStyle='#a6baaf'; ctx.fillRect(86,110,532,190);
    ctx.fillStyle='#243b4a';ctx.font='44px sans-serif';ctx.fillText('FIELD NOTES',125,213);
    ctx.fillStyle='#eee8d9';ctx.font='24px sans-serif';ctx.fillText('Journal of Synthetic Studies',125,432);
    return canvas.toDataURL().split(',')[1];
  })()`),'base64');
  covers[emptyJournal.key]={state:'Uploaded',width:720,height:548,
    crop:{x:96,y:20,size:508},sha256:'a'.repeat(64),revision:'fixture-crop'};
  businessSocket.change({domain:'library-cover-image',resource:emptyJournal.key});
  await ready(`${canvasSignature}!==${placeholder}`);
  await capture('ui04-frost-light');
  const original=await js(canvasSignature),framesBefore=roomRequests.filter(name=>name.includes('inspect-')).length;
  assert.equal(framesBefore,0,'ROOM Browse loaded Inspection');
  const held=delayArtwork(roomPath('cream','light')+'inspect-00.webp');
  await js(`${canvas}.focus()`);
  await key('Enter');const release=await held;
  await ready(waiting);
  assert.notEqual(await js(canvasSignature),original,'Press did not raise the selected case');
  assert.equal(await idle(),0,'The pressed ROOM scene kept drawing while its front was delayed');
  release(false);
  await ready("document.querySelector('#library-array-status').textContent.includes('载入失败')");
  await capture('ui04-room-press');
  await click('#library-array-status button');
  await ready(inspectionOpen);
  await capture('ui04-room-inspection');
  const inspectionCrop=await js('window.fixtureCanvasCrop');
  assert.equal(await js(librarySelection),emptyJournal.key);
  assert.deepEqual(roomRequests.filter(name=>name.includes('inspect-')),Array(2).fill(roomPath('cream','light')+'inspect-00.webp'));
  assert.ok(!artworkRequests.some(name=>name.includes('inspect-')),'ROOM Inspection loaded ARRAY frames');

  await clickInspector('open');await ready(replayReady);
  await js("document.getElementById('developer-inspector-measurements').open=true");
  await ready(`${measurement('roomScene')}==='cream' && ${measurement('roomMode')}==='light'`);
  assert.equal(await js(measurement('canvas')),await js(viewSize('#library-center')));
  const editRoomNumber=(name,value)=>js(`(()=>{
    const field=document.querySelector('[data-visual-value="room.${name}"]');
    field.value='${value}';field.dispatchEvent(new Event('input',{bubbles:true}));field.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  await editRoomNumber('waveHeight',2.8);
  assert.equal(await js("visualDebug.values('room').waveHeight"),2.8);
  await editRoomNumber('pressMs',260);
  assert.equal(await js("visualDebug.values('room').pressMs"),260);
  await clickInspector('undo');assert.equal(await js("visualDebug.values('room').pressMs"),180);
  await clickInspector('redo');await clickInspector('save');
  assert.equal(await js("JSON.parse(localStorage.getItem('allfold.developer-snapshot')).overrides['room.pressMs']"),260);
  const settled=await js(canvasSignature);
  await clickInspector('replay');await ready(replaying);
  await ready(`${canvasSignature}!==${settled}`);
  await capture('ui04-room-replay');
  await ready(`!(${replaying}) && ${inspectionOpen}`);
  assert.equal(await js(librarySelection),emptyJournal.key);
  await clickInspector('close');
  await js("document.getElementById('back').focus()");
  await key('Escape');await ready(browse);
  assert.ok(await js(`document.activeElement===${canvas}`),'Return did not restore Canvas focus');

  const stale=delayArtwork(roomPath('glass','light')+'plate.jpg');
  await prefer('roomCase','glass');const releaseStale=await stale;
  const absent=delayArtwork(roomPath('white-l2','light')+'node-0_4-front.webp');
  await prefer('roomCase','white');
  const failSample=await absent;failSample(false);
  await ready("document.getElementById('library-array-status').textContent.includes('部分 ROOM')");
  assert.equal(await js(`${measurementScene}.roomScene`),'white-l2');
  await click('#library-array-status button');await expectScene('white-l2','light');
  releaseStale();
  await ready(`${measurementScene}?.roomScene==='white-l2'`);
  assert.ok(materialRequest('white-l2','light','node-'),'WHITE did not request position samples');
  await ready(drawn('white-l2','light','node-'));
  await wait(500);await capture('ui04-white-toplight');
  const topLight=await js(canvasSignature);
  await prefer('roomLightWhite','l3');await expectScene('white-l3','light');
  await ready(drawn('white-l3','light','node-'));
  await wait(500);
  assert.notEqual(await js(canvasSignature),topLight);
  await capture('ui04-white-backlight');
  await prefer('mode','dark');await expectScene('white-l3','dark');
  await wait(500);await capture('ui04-white-backlight-dark');

  await prefer('roomCase','glass');await expectScene('glass','dark');
  assert.ok(materialRequest('glass','dark','rest-L'),'GLASS did not request distance artwork');
  await ready(drawn('glass','dark','rest-L'));

  await prefer('motion','reduce');await prefer('roomCase','blackout');await expectScene('blackout-l1','dark');
  assert.ok(materialRequest('blackout-l1','dark','node-'),'BLACKOUT did not request position samples');
  await ready(drawn('blackout-l1','dark','node-'));
  const pending=delayArtwork(roomPath('blackout-l1','dark')+'inspect-00.webp');
  await inspect();const releaseFront=await pending;
  await ready(waiting);assert.equal(await js(inspectionOpen),false);
  await click(gridSelector);releaseFront();
  assert.equal(await js(librarySelection),emptyJournal.key);
  await click(roomSelector);await expectScene('blackout-l1','dark');
  assert.ok(await js(browse),'Late Inspection took over a re-entered ROOM');
  await inspect();await ready(inspectionOpen);
  await click('#back');await ready(browse);
  const emptyGroup=await js("Array.from(document.querySelectorAll('#s-entities button')).find(button=>button.textContent.includes('Group 4'))?.dataset.entity");
  await click(`#s-entities button[data-entity="${emptyGroup}"]`);
  await ready("!document.getElementById('array-empty').hidden");
  assert.ok(!await js(librarySelection));
  await click('#s-entities button[data-entity="all"]');
  await chooseGridJournal(emptyJournal.key);
  await click(arraySelector);await ready(arrayReady);
  assert.equal(await js(librarySelection),emptyJournal.key);
  assert.ok(!roomRequests.some(name=>name.includes('/rhine/')));

  const addedGroups=Array.from({length:40},(_,index)=>'Distant Group '+(index+1));
  const addedJournals=addedGroups.flatMap((group,index)=>Array.from({length:6},(_,slot)=>({
    name:`Remote Shelf Journal ${index+1} · ${slot+1}`,issn:`${4100+index}-000${slot}`,
    eissn:null,group,labels:'',access_service_id:null,
  })));
  settings.values.library.groups.push(...addedGroups);
  settings.values.library.journals.push(...addedJournals);
  await reloadWorkspace();
  assert.equal(await js("Boolean(document.getElementById('startup-intro'))"),false);
  assert.equal(await js("performance.getEntriesByType('resource').some(r=>r.name.endsWith('/startup-intro-app.js'))"),false);
  await prefer('motion','system');await prefer('mode','light');await prefer('roomCase','glass');
  await navigate('library');await click(roomSelector);await expectScene('glass','light');
  const distant=addedJournals.at(-1);
  const distantFront=delayArtwork(roomPath('glass','light')+'inspect-00.webp');
  await click('#search-open');
  await js(`(async()=>{
    const query=document.getElementById('s-search');
    query.value=${JSON.stringify(distant.name)};query.dispatchEvent(new Event('input'));
    document.getElementById('workspace-search-option-0').click();
    await Promise.resolve();
    const stage=${canvas},ctx=stage.getContext('2d'),fill=ctx.fillText;
    ctx.fillText=function(text,...args){
      if(text===${JSON.stringify('ISSN '+distant.issn)})window.fixtureDistantPlate=true;
      return fill.call(this,text,...args);
    };
    stage.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));
  })()`);
  const releaseDistant=await distantFront;
  try{
    await ready(`${waiting} && ${librarySelection}==='${distant.issn}'`);
    assert.ok(await js('window.fixtureDistantPlate'),'Press started with its selected Journal outside the room');
  }finally{releaseDistant();}
  await ready(inspectionOpen);
  await chooseGridJournal(emptyJournal.key);
  if(await js("document.getElementById('journal-sidebar').hidden"))await click('[data-sidebar-trigger=file]');
  await ready("document.querySelector('#s-file-cover img')?.naturalWidth===720 && document.querySelector('#s-journals [data-current=true] img')?.naturalWidth===720");
  const crops=await check(()=>{
    function sourceRect(img){
      const frame=img.parentElement,viewport=frame.getBoundingClientRect(),box=img.getBoundingClientRect();
      const style=getComputedStyle(frame),left=parseFloat(style.borderLeftWidth),top=parseFloat(style.borderTopWidth);
      const width=viewport.width-left-parseFloat(style.borderRightWidth),height=viewport.height-top-parseFloat(style.borderBottomWidth);
      return [viewport.x+left-box.x,viewport.y+top-box.y,width,height].map(n=>Math.round(n*img.naturalWidth/box.width));
    }
    return ['#s-file-cover img','#s-journals [data-current=true] img'].map(selector=>sourceRect(document.querySelector(selector)));
  });
  for(const crop of [inspectionCrop,...crops])assert.deepEqual(crop,[96,20,508,508],'File, GRID and Inspection must use the saved original-pixel square');
  await capture('ui05-journal-file',cdp);
  await js("document.querySelector('#s-journals [data-current=true] img').src='data:image/png;base64,AA=='");
  await ready("document.querySelector('#s-journals [data-current=true] .s-grid-placeholder')?.textContent===document.getElementById('s-file-title').textContent");
  assert.equal(await js("document.querySelector('#s-file-cover img').naturalWidth"),720,'A GRID image failure affected Journal File');
  await click('[data-cover=crop]');
  await ready("document.getElementById('s-crop-image')?.cropper && !document.getElementById('s-crop-zoom').disabled");
  assert.deepEqual(await js(`(()=>{
    const img=document.getElementById('s-crop-image'),data=img.cropper.getData(true);
    return [img.naturalWidth,img.naturalHeight,data.x,data.y,data.width,data.height];
  })()`),[720,548,96,20,508,508]);
  await click('#s-dialog-actions button:first-child');
}

app.whenReady().then(async()=>{
  try {
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    let firstCAS=true;ipcMain.handle('layout:cas-status',()=>{
      if(!firstCAS)return credentialState;
      firstCAS=false;return new Promise(resolve=>{resolveInitialCAS=()=>resolve(credentialState);});
    });
    win=new BrowserWindow({width:1200,height:800,show:false,webPreferences:{sandbox:true,contextIsolation:true,backgroundThrottling:false,partition:'layout-test',preload:path.join(__dirname,'workspace-layout-preload.fixture.cjs')}});
    win.webContents.on('console-message',event=>{if(event.level==='error'){rendererErrors.push(event.message);console.error('RENDERER',event.message,event.lineNumber,event.sourceId);}});
    const url=`http://127.0.0.1:${server.address().port}/`;
    if(introFailure){
      initialWorkspaceFailures=0;firstCAS=false;
      const held=new Promise(resolve=>{holdWorkspaceResponse=resolve;});
      await win.loadURL('about:blank');
      await withChromiumInput(async cdp=>{
        await cdp.sendCommand('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'no-preference'}]});
        await win.loadURL(url);
        await ready("window.fixtureIntroLoadFailed && !document.querySelector('#startup-intro')");
        assert.equal(await js("document.getElementById('load-status').checkVisibility()"),true);
        (await held)();
        await ready("window.uiWorkspace.ready() && !document.getElementById('list-candidates').disabled");
        await navigate('settings');
      });
      assert.deepEqual(rendererErrors,[]);
      console.log('INTRO FAILURE RECOVERY PASS');return;
    }
    if(introFrames){
      initialWorkspaceFailures=0;firstCAS=false;
      await win.loadURL(url);await ready('window.uiWorkspace?.ready()');
      await js("document.querySelector('#startup-intro > button')?.click()");
      await require('./startup-intro-frames.fixture.cjs')(win);
      assert.deepEqual(rendererErrors,[]);
      console.log('INTRO FRAMES PASS');return;
    }
    if(gridOnly){
      initialWorkspaceFailures=0;firstCAS=false;
      const list=settings.values.library.journals;
      list[3].group='';
      for(const j of list){j.eissn??='';j.access_service_id??='';}
      await win.loadURL(url);await ready("window.uiWorkspace?.ready()");
      await navigate('library');await click(gridSelector);
      await require('./library-grid-geometry.fixture.cjs')({js,click,ready,capture,settings});
      const holdNextLibrarySave=()=>new Promise(resolve=>{holdServiceAutosave=resolve;});
      await require('./library-grid-dom.fixture.cjs')({js,click,ready,capture,settings,apiMutations,holdNextLibrarySave});
      assert.deepEqual(rendererErrors,[]);
      console.log('GRID DOM PASS');return;
    }
    if(roomOnly){
      initialWorkspaceFailures=0;firstCAS=false;
      await win.loadURL('about:blank');
      await withChromiumInput(async cdp=>{
        await cdp.sendCommand('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'no-preference'}]});
        await win.loadURL(url);await ready("window.uiWorkspace?.ready() && !document.getElementById('list-candidates').disabled");
        // Workspace can finish while the real, independently loaded scene is still playing.
        await ready("document.querySelector('#startup-intro:modal > div')?.firstElementChild");
        await click('#startup-intro > button');
        assert.equal(await js("allfoldUIPreferences.skipStartupIntro()"),false);
        await navigate('settings');
        await click('#s-skip-startup-intro');
        assert.equal(await js("allfoldUIPreferences.skipStartupIntro()"),true);
        await verifyRoom(cdp);
      });
      assert.deepEqual(rendererErrors,[]);
      console.log('ROOM DOM PASS');return;
    }
    if(styleOnly){
      firstCAS=false;initialWorkspaceFailures=0;
      await win.loadURL(url);await ready('window.uiWorkspace?.ready()');
      assert.equal(await js("Boolean(document.getElementById('startup-intro'))"),false);
      assert.equal(await js("performance.getEntriesByType('resource').some(r=>r.name.endsWith('/startup-intro-app.js'))"),false);
      await verifyStyle();
      await verifyCustomCase();
      assert.deepEqual(rendererErrors,[]);
      console.log('STYLE DOM PASS');return;
    }
    if(normalMotion){
      console.log('INSPECTION REPLAY DOM · load normal-motion workspace');
      await win.loadURL('about:blank');
      await withChromiumInput(async cdp=>{
        await cdp.sendCommand('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'no-preference'}]});
        initialWorkspaceFailures=0;firstCAS=false;
        await win.loadURL(url);
        await ready("window.uiWorkspace?.ready() && !document.getElementById('list-candidates').disabled");
        await click('#startup-intro > button');
        await verifyArtworkRecovery();
        await verifyInspectionReplay();
        await verifyArrayScene(cdp);
        await verifyLibraryContext();
        await js("allfoldAppearance.setPreference('motion','system')");
        await navigate('library');
        await check(()=>{
          const title=document.getElementById('s-journals-title');
          title.textContent='Long Journal title '.repeat(40);
          if(title.scrollWidth<=title.clientWidth)throw Error('Journal fixture has no title overflow');
          const original=requestAnimationFrame;
          let next;
          try{
            // Deliver just the hover callbacks synchronously while the title changes width.
            window.requestAnimationFrame=callback=>{next=callback;return 0;};
            title.dispatchEvent(new PointerEvent('pointerenter'));
            next(0);
            title.textContent='A';
            if(title.scrollWidth!==title.clientWidth)throw Error('Short title still overflows');
            const step=next;next=null;step(500);
            if(next || title.scrollLeft)throw Error('Journal hover kept scrolling a shortened title');
          }finally{
            window.requestAnimationFrame=original;
            title.dispatchEvent(new PointerEvent('pointerleave'));
          }
        });
      });
      if(rendererErrors.length)throw Error('Renderer errors: '+rendererErrors.join(' | '));
      console.log('INSPECTION REPLAY DOM PASS');
      return;
    }
    await win.loadURL(url);
    await ready("!window.uiWorkspace?.ready() && document.getElementById('load-status').textContent.includes('读取失败')");
    await navigate('library');
    await chooseGridJournal(emptyJournal.key);
    assert.equal(await js("document.getElementById('snapshot-label').getClientRects().length"),0,'Library exposed Workspace Paper counts');
    const cardCount=await js("document.querySelectorAll('#s-journals [data-journal]').length");
    assert.equal(cardCount,journals.length+1,'Library omitted the followed Journal with zero Papers');
    assert.equal(await js("document.getElementById('s-journal-file').querySelector('h2').textContent"),emptyJournal.name);
    assert.match(await js("document.getElementById('s-journal-publication').textContent"),/Synthetic Publisher.*Fixture Registry/);
    assert.equal(await js("window.uiWorkspace.ready()"),false,'The Library fixture already had a Paper snapshot');
    await navigate('workspace');
    await js("window.dispatchEvent(new Event('focus'))");
    await ready("window.uiWorkspace?.ready() && !document.getElementById('list-candidates').disabled");
    await js("document.getElementById('message-close').click()");
    await verifyWorkspaceDirectory();
    for(const actual of extractedPapers) {
      await navigate('workspace');
      await js(`window.workspaceList.openPaper(${JSON.stringify(actual.id)})`);
      await ready(`document.getElementById('paper-detail').dataset.paperId===${JSON.stringify(actual.id)} && document.getElementById('paper-abstract').classList.contains('paragraph-layout')`);
      await js(`(()=>{
        const root=document.getElementById('paper-abstract'),reader=document.getElementById('paper-detail');
        const expected=${JSON.stringify(actual.abstract)},selection=getSelection(),range=document.createRange();
        range.selectNodeContents(root);selection.removeAllRanges();selection.addRange(range);
        const transfer=new DataTransfer(),event=new ClipboardEvent('copy',{bubbles:true,cancelable:true,clipboardData:transfer});
        root.dispatchEvent(event);
        if(transfer.getData('text/plain')!==expected)throw Error('DTO/disk/HTTP Reader copy changed structured text');
        window.chainReader=reader;window.chainAbstract=root;window.chainParent=reader.parentElement;
        reader.scrollTop=Math.min(120,reader.scrollHeight-reader.clientHeight);window.chainScroll=reader.scrollTop;
      })()`);
      // A same-Paper ordinary-date increment must keep the actual text and Reader.
      const displayed=records.at(-2).papers.find(paper=>paper.id===actual.id);
      displayed.ordinary_dates=[...displayed.ordinary_dates,'2099-12-31'];displayed.revision++;workspace.revision++;
      businessSocket.change({domain:'paper',resource:actual.id});
      await ready(`paperStore.get(${JSON.stringify(actual.id)})?.ordinary_dates.includes('2099-12-31')`);
      await js(`(()=>{
        const reader=document.getElementById('paper-detail'),root=document.getElementById('paper-abstract');
        if(reader!==chainReader || reader.parentElement!==chainParent || root!==chainAbstract || reader.scrollTop!==chainScroll)throw Error('incremental date refresh changed Reader/position');
        const transfer=new DataTransfer();root.dispatchEvent(new ClipboardEvent('copy',{bubbles:true,cancelable:true,clipboardData:transfer}));
        if(transfer.getData('text/plain')!==${JSON.stringify(actual.abstract)})throw Error('incremental refresh lost original selection');
        if(${actual.abstract.length}>1000 && chainScroll<=0)throw Error('long provider abstract did not provide a real scroll check');
      })()`);
    }
    if(extractedPapers.length){
      const longPaper=extractedPapers.reduce((longest,paper)=>paper.abstract.length>longest.abstract.length?paper:longest);
      await js(`window.workspaceList.openPaper(${JSON.stringify(longPaper.id)})`);
      await ready("document.querySelector('#paper-abstract .paragraph-line')!==null");
      // An arbitrary line in the second half may be too close to the end to
      // reach the viewport edge. Measure the same source character after reflow.
      async function selectReadingAnchor(){
        const reader=document.getElementById('paper-detail'),abstract=document.getElementById('paper-abstract');
        const bounds=()=>reader.getBoundingClientRect().top;
        const target=bounds()+(reader.scrollHeight-reader.clientHeight)/2-reader.scrollTop;
        const lines=()=>[...abstract.querySelectorAll('.paragraph-line')];
        const line=lines().find(node=>node.getBoundingClientRect().top>=target);
        reader.scrollTop+=line.getBoundingClientRect().top-bounds();
        await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
        if(Math.abs(line.getBoundingClientRect().top-bounds())>1 || !reader.scrollTop)
          throw Error('Reader fixture did not reach its source anchor');
        const range=document.createRange(),selection=getSelection(),offset=Number(line.dataset.sourceStart);
        range.selectNodeContents(line);selection.removeAllRanges();selection.addRange(range);
        const text=range.toString();
        const top=()=>{
          const current=lines().find(node=>Number(node.dataset.sourceStart)<=offset && offset<Number(node.dataset.sourceEnd));
          const index=offset-Number(current.dataset.sourceStart),character=document.createRange();
          character.setStart(current.firstChild,index);character.setEnd(current.firstChild,index+1);
          return character.getBoundingClientRect().top-bounds();
        };
        const before=top();
        return {reader,abstract,check(){
          if(!selection.rangeCount || selection.getRangeAt(0).toString()!==text)throw Error('Reflow lost the selected source text');
          const after=top();
          if(Math.abs(after-before)>1)throw Error('Reflow lost the reading anchor: '+before+' → '+after);
        }};
      }
      const checkReading=fn=>js(`(${fn.toString()})(${selectReadingAnchor.toString()},${navigateInRenderer.toString()})`);
      await click('#s-developer-mode');
      await clickInspector('open');
      await checkReading(async selectAnchor=>{
        const $=id=>document.getElementById(id),column=$('paper-reading-content');
        const field=document.querySelector('[data-visual-value="reader.maxWidth"]'),initial=column.clientWidth;
        const nextFrame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
        field.closest('details').open=true;
        const anchor=await selectAnchor();
        field.value='400';field.dispatchEvent(new Event('input',{bubbles:true}));field.dispatchEvent(new Event('change',{bubbles:true}));
        await nextFrame();
        if(initial<=400 || column.clientWidth!==400)throw Error('Inspector width did not reach the reading column');
        anchor.check();
        $('s-developer-mode').click();
        await nextFrame();
        if(column.clientWidth!==initial || $('paper-detail')!==anchor.reader)
          throw Error('Leaving Developer Mode did not restore Reader width and identity');
        anchor.check();
        // Restore the empty developer working set for the independent history checks below.
        $('s-developer-mode').click();visualDebug.undo();$('developer-inspector-close').click();$('s-developer-mode').click();
        getSelection().removeAllRanges();
      });
      await checkReading(async (selectAnchor,navigate)=>{
        const $=id=>document.getElementById(id),anchor=await selectAnchor(),{reader,abstract}=anchor;
        const id=reader.dataset.paperId,parent=reader.parentElement;
        const abstractSize=parseFloat(getComputedStyle(abstract).fontSize);
        const controlSize=getComputedStyle($('next-paper')).fontSize;
        const palette=getComputedStyle(document.body).backgroundColor;
        await navigate('style');
        const select=(name,value)=>{
          const field=$('style-'+name);field.value=value;field.dispatchEvent(new Event('change',{bubbles:true}));
        };
        document.querySelector('[data-palette="front"]').click();select('mode','dark');
        for(const [name,value] of [['uiFont','system-sans'],['readingFont','system-sans'],['abstractSize','125'],['uiTextSize','125']])select(name,value);
        if(getComputedStyle(document.body).backgroundColor===palette)throw Error('Changing palette and mode left the surface unchanged');
        await navigate('workspace');
        await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
        anchor.check();
        if(reader!==$('paper-detail') || reader.parentElement!==parent || reader.dataset.paperId!==id)
          throw Error('Appearance change lost Reader identity');
        if(parseFloat(getComputedStyle(abstract).fontSize)!==abstractSize*1.25 || parseFloat(getComputedStyle($('next-paper')).fontSize)!==parseFloat(controlSize)*1.25 ||
          !getComputedStyle(abstract).fontFamily.includes('system-ui'))throw Error('Reading font and abstract size did not reach the shared Reader independently');
        for(const name of ['palette','mode','uiFont','readingFont','abstractSize','uiTextSize']){
          const definition=allfoldAppearance.selections.find(item=>item.name===name);
          allfoldAppearance.setPreference(name,definition.defaultValue);
        }
      });
    }
    if(extractedPapers.length)await js("getSelection().removeAllRanges(),window.workspaceList.openPaper('paper-0')");
    await check(async navigate=>{
      if(document.getElementById('list-source-stream'))throw Error('Retired source field remains');
      await navigate('library');
      if(document.getElementById('s-source-kind'))throw Error('Retired source category remains');
      if(document.getElementById('s-add-journal').textContent!=='+ JOURNAL')throw Error('Journal add control missing');
    });
    const updatedCoverKey=journals[1].issn;
    await chooseGridJournal(updatedCoverKey);
    const coverWorkspaceReads=workspaceReads();
    const heldCover=new Promise(resolve=>{holdCoverDetail=resolve;});
    covers[updatedCoverKey]={state:'Uploaded',width:600,height:600,sha256:'f'.repeat(64)};
    failCoverDetailOnce=true;
    businessSocket.change({domain:'library-cover-image',resource:updatedCoverKey});
    const releaseCover=await heldCover;
    await chooseGridJournal(emptyJournal.key);
    releaseCover();
    await ready(`document.querySelector('#s-journals [data-journal="${updatedCoverKey}"] img')?.naturalWidth>0`);
    assert.equal(await js(librarySelection),emptyJournal.key,'Late cover refreshed the wrong Journal');
    await chooseGridJournal(updatedCoverKey);
    await ready("document.querySelector('#s-journal-file .s-card-art img')?.naturalWidth>0");
    if(coverReads.length!==2 || coverReads.some(key=>key!==updatedCoverKey) || workspaceReads()!==coverWorkspaceReads)
      throw Error('Cover invalidation queried unrelated covers or refreshed the Workspace');
    const newCover='a'.repeat(64);
    if(await js("document.getElementById('journal-sidebar').hidden"))await click('[data-sidebar-trigger=file]');
    await check(()=>{
      const picker=document.getElementById('s-journal-labels');picker.open=true;
      window.focusedLabel=picker.querySelector('input');focusedLabel.focus();
    });
    covers[updatedCoverKey]={...covers[updatedCoverKey],sha256:newCover};
    businessSocket.change('library-cover-image');
    await ready(`document.querySelector('#s-journal-file .s-card-art img')?.src.endsWith('${newCover}') &&
      document.querySelector('#s-journals [data-journal="${updatedCoverKey}"] img')?.src.endsWith('${newCover}')`);
    assert.equal(coverReads.length,2,'Replacing the asset root read covers individually');
    assert.equal(workspaceReads(),coverWorkspaceReads,'Replacing the asset root refreshed the Workspace');
    assert.ok(await js("document.getElementById('s-journal-labels').open && document.activeElement===focusedLabel"),
      'Cover refresh replaced the active Label editor');
    await js("document.getElementById('s-journal-labels').open=false");

    await verifyLibraryManagement();
    await ready("window.workspaceRun.available()");
    const firstWorkspaceResponse=new Promise(resolve=>{holdWorkspaceResponse=resolve;});
    settings.values.library.journals[0].name='Earlier saved source name';
    businessSocket.change('library','workspace-structure');
    const releaseWorkspace=await firstWorkspaceResponse;
    settings.values.library.journals[0].name='Synthetic Journal 0';
    businessSocket.change('library','workspace-structure');
    releaseWorkspace();
    await ready("window.workspaceRun.available() && window.workspaceReader.entry('paper-0')?.sourceName==='Synthetic Journal 0'");
    await navigate('workspace');
    await js("workspaceList.openPaper('paper-0')");
    await check(async navigate=>{
      await navigate('discover');
      const field=document.querySelector('[data-monitor="expression"]');field.value='lea*';field.dispatchEvent(new Event('input',{bubbles:true}));
    });
    await ready("document.querySelector('[data-monitor=expression]').getAttribute('aria-invalid')==='true' && document.activeElement.dataset.monitor==='expression' && workspaceNavigation.current()==='workflows'");
    await check(()=>{
      const field=document.querySelector('[data-monitor="expression"]');field.value='causal';field.dispatchEvent(new Event('input',{bubbles:true}));
    });
    await ready("window.allfoldAutosave.status==='Saved'");
    await check(()=>{
      if(document.querySelector('.s-validation-error') || document.querySelector('[data-monitor="expression"]').getAttribute('aria-invalid')==='true' || document.getElementById('s-message').textContent.includes('Prefix needs'))throw Error('Saved expression retains obsolete validation errors');
    });
    await check(async navigate=>{
      await navigate('login');
      document.getElementById('login-access').open=true;
      for(const [field,value] of [['username','new-fixture-user'],['password','synthetic-complete-replacement']]){
        const input=document.getElementById('s-cas-'+field);input.value=value;input.dispatchEvent(new Event('input',{bubbles:true}));
      }
    });
    resolveInitialCAS();await ready("!document.getElementById('s-cas-status').hidden");
    await check(()=>{
      if(document.getElementById('s-cas-username').value!=='new-fixture-user' || document.getElementById('s-cas-password').value!=='synthetic-complete-replacement')throw Error('late credential status discarded newer input');
      if(!document.getElementById('s-cas-status').textContent.includes('无法读取或解密'))throw Error('unreadable credential status reported usable');
    });
    credentialState={...credentialState,revision:'e'.repeat(64)};
    await js("[...document.querySelectorAll('#s-institution-auth button')].find(button=>button.textContent==='Re-read credential status').click()");
    await ready("document.getElementById('s-cas-status').textContent.includes('未提交输入保留')");
    await check(()=>{
      if(document.getElementById('s-cas-username').value!=='new-fixture-user' || document.getElementById('s-cas-password').value!=='synthetic-complete-replacement')throw Error('credential re-read discarded typed replacement');
      document.getElementById('s-cas-save').click();document.querySelector('#s-dialog-actions .s-primary').click();
    });
    await ready("!document.getElementById('s-dialog').open");
    if(credentialWrites.length!==1 || credentialWrites[0].expected_revision!=='e'.repeat(64))throw Error('unreadable credential status did not retain the displayed revision');
    await check(()=>{
      if(document.getElementById('s-cas-password').value==='synthetic-complete-replacement')throw Error('confirmed credential replacement left plaintext input');
      const raw=localStorage.getItem('allfold.library-settings-draft:/fixture/monitor.yaml') || '';
      if(raw.includes('synthetic-complete-replacement') || raw.includes('new-fixture-user'))throw Error('credential input entered ordinary recovery storage');
      document.getElementById('login-access').open=false;
      document.getElementById('paper-detail').scrollTop=0;
    });
    await navigate('workspace');
    await capture('paper-identity');
    // Resetting a date changes Reader fields and preserves the selected row and text.
    const originalPublicationDate=records[0].papers[1].publication_date;
    await js(`(()=>{window.workspaceList.openPaper('paper-1');const toggle=document.getElementById('s-developer-mode');toggle.checked=true;toggle.dispatchEvent(new Event('change'));})()`);
    await ready("!document.querySelector('[data-paper-reset=publication_date]').disabled");
    await js(`(()=>{
      window.dateRow=document.querySelector('[data-index-id="paper-1"]');
      window.dateReader=document.getElementById('paper-detail');window.dateAbstract=document.getElementById('paper-abstract');
      dateReader.scrollTop=160;window.dateScroll=dateReader.scrollTop;
      const range=document.createRange();range.selectNodeContents(dateAbstract);getSelection().removeAllRanges();getSelection().addRange(range);
      const reset=document.querySelector('[data-paper-reset=publication_date]');reset.checked=true;reset.dispatchEvent(new Event('change',{bubbles:true}));
    })()`);
    await ready("!document.getElementById('paper-reset-fields').disabled");
    const fieldWorkspaceReads=apiRequests.filter(route=>route==='/api/ui/workspace').length;
    await js("document.getElementById('paper-reset-fields').click()");
    await ready("window.paperStore.get('paper-1').publication_date===null && !window.workspaceReader.busy()");
    if(apiRequests.filter(route=>route==='/api/ui/workspace').length!==fieldWorkspaceReads)throw Error('Fields Reset reread the Workspace');
    await js(`(()=>{
      const row=document.querySelector('[data-index-id="paper-1"]');
      if(row!==dateRow || document.getElementById('paper-detail')!==dateReader ||
        document.getElementById('paper-abstract')!==dateAbstract || dateReader.scrollTop!==dateScroll || !getSelection().toString())throw Error('Date reset remounted Reader/list or lost reading position/selection');
      if(document.getElementById('paper-date').textContent!=='Unknown')throw Error('Date reset left stale Reader metadata');
      getSelection().removeAllRanges();
    })()`);
    records[0].papers[1].publication_date=originalPublicationDate;records[0].papers[1].revision++;workspace.revision++;
    businessSocket.change({domain:'paper',resource:'paper-1'});
    await ready("window.paperStore.get('paper-1').publication_date==='2026-10'");
    await js(`(()=>{if(dateRow!==document.querySelector('[data-index-id=paper-1]') || document.getElementById('paper-date').textContent!=='2026-10')throw Error('Background date did not update the selected Paper');const toggle=document.getElementById('s-developer-mode');toggle.checked=false;toggle.dispatchEvent(new Event('change'));window.workspaceList.openPaper('paper-0');})()`);
    // Same membership/revision increments retain actual Reader DOM, selection and Sidebar expansion.
    await js(`(()=>{
      const $=id=>document.getElementById(id);window.wf08Index=$('list-index').firstElementChild;
      window.wf08Reader=$('paper-detail');window.wf08Abstract=$('paper-abstract');
      window.wf08InfoHidden=$('list-sidebar').hidden;$('paper-detail').scrollTop=160;window.wf08Scroll=$('paper-detail').scrollTop;
      const range=document.createRange();range.selectNodeContents($('paper-abstract'));getSelection().removeAllRanges();getSelection().addRange(range);
    })()`);
    Object.assign(records[0].papers[0],{revision:1,occupancy:{...idleOccupancy(),collection:true},collection:collectionState({status:'queued',attempt:1,active:true})});
    workspace.revision++;
    await js('window.uiWorkspace.refresh()');
    await js(`(()=>{
      const $=id=>document.getElementById(id);
      if($('list-index').firstElementChild!==wf08Index || $('paper-detail')!==wf08Reader || $('paper-abstract')!==wf08Abstract ||
        $('paper-detail').scrollTop!==wf08Scroll || $('list-sidebar').hidden!==wf08InfoHidden || !getSelection().toString())throw Error('collection state refresh rebuilt reading state');
      if($('paper-collection-status').textContent!=='等待采集')throw Error('queued collection was displayed as terminal cleanup');
      getSelection().removeAllRanges();
    })()`);
    Object.assign(records[0].papers[0],{collection:collectionState({status:'running',attempt:1,active:true})});
    records[0].papers[0].revision++;workspace.revision++;
    await js('window.uiWorkspace.refresh()');
    await js(`(()=>{if(document.getElementById('paper-collection-status').textContent!=='正在采集')throw Error('running collection was displayed as terminal cleanup');})()`);
    // Discovery adds a Paper to the current Index and its source without replacing unchanged nodes.
    await js(`(()=>{
      window.stableDiscoveryPaper=paperStore.get('paper-0');
      window.stableDiscoveryRow=document.querySelector('[data-index-id="paper-0"]');
      window.stableDiscoveryReader=document.getElementById('paper-detail');
      const root=document.getElementById('paper-abstract');window.stableDiscoveryBody=root.firstChild;
    })()`);
    const discoveryWorkspaceReads=apiRequests.filter(route=>route==='/api/ui/workspace').length;
    const discovered=paper('first-discovery');
    emptyJournal.papers.push(discovered);workspace.revision++;
    businessSocket.change({domain:'paper',resource:discovered.id});
    await ready(`window.workspaceReader.entry('${discovered.id}')?.sourceKey==='${emptyJournal.key}'`);
    await check(()=>{
      const row=document.querySelector('[data-index-id="paper-0"]');
      const replaced=[
        paperStore.get('paper-0')!==stableDiscoveryPaper && 'Paper',row!==stableDiscoveryRow && 'Index row',
        document.getElementById('paper-detail')!==stableDiscoveryReader && 'Reader',
        document.getElementById('paper-abstract').firstChild!==stableDiscoveryBody && 'abstract text',
      ].filter(Boolean);
      if(replaced.length)throw Error('Discovery replaced unchanged nodes: '+replaced.join(', '));
      if(document.getElementById('paper-detail').dataset.paperId!=='paper-0')
        throw Error('Discovery changed the selected Paper');
    });
    if(apiRequests.filter(route=>route==='/api/ui/workspace').length!==discoveryWorkspaceReads ||
       paperQueries.at(-1).join(',')!==discovered.id)
      throw Error('First discovery queried unrelated Papers or the Workspace');
    emptyJournal.papers.pop();discovered.revision++;workspace.revision++;
    records[0].papers.push(discovered);
    businessSocket.change({domain:'paper',resource:discovered.id});
    await ready(`window.workspaceReader.entry('${discovered.id}')?.sourceKey==='${records[0].key}'`);
    assert.equal(await js(`workspaceReader.ids('candidates','${emptyJournal.key}').length`),0,'Reassignment kept the Paper in the old source filter');
    records[0].papers.pop();workspace.revision++;
    businessSocket.change({domain:'paper',resource:discovered.id});
    await ready(`!paperStore.get('${discovered.id}') && !document.querySelector('[data-index-id="${discovered.id}"]')`);

    const progressWorkspaceReads=workspaceReads();
    const paperBatchHeld=new Promise(resolve=>{holdPaperBatchResponse=resolve;});
    businessSocket.change({domain:'paper',resource:'paper-0'});
    const deliverPaperBatch=await paperBatchHeld;
    try {
      await js(`(()=>{if(!window.workspaceRun.available() || window.uiRun.active())throw Error('Paper query occupied foreground Run controls');})()`);
      Object.assign(records[0].papers[0],{occupancy:idleOccupancy(),collection:collectionState({status:'completed',attempt:1})});
      businessSocket.change({domain:'paper',resource:'paper-0'});
    }finally{deliverPaperBatch();}
    await ready("document.getElementById('paper-collection-status').textContent==='采集完成'");
    await js("window.dispatchEvent(new Event('focus'))");
    if(workspaceReads()!==progressWorkspaceReads)
      throw Error('Paper invalidation or healthy focus reread the Workspace');
    await js(`(()=>{if(document.getElementById('paper-collection-status').textContent!=='采集完成' || !document.getElementById('paper-collection-retry').hidden)throw Error('empty completed collection still loads or retries');})()`);
    await capture('wf08-collection-completed');
    // Collection is finished: public Download drives resource invalidations,
    // while Reader, Reject and unrelated Run navigation stay available.
    const bodyPaper=records[0].papers[0];
    if(await js("document.getElementById('list-sidebar').hidden"))await click('[data-sidebar-trigger=info]');
    bodyPaper.download={status:'not_started',active:false,available:true,cancel_available:false,attempt:0,
      qualification:{metadata_generation:1,operation_generation:1,body_generation:1}};
    bodyPaper.body_present=false;bodyPaper.revision++;workspace.revision++;
    await js('window.uiWorkspace.refresh()');
    Object.assign(bodyPaper.download,{status:'failed',reason:'storage-error'});
    await js('window.uiWorkspace.refresh()');
    await js(`(()=>{if(document.getElementById('paper-download').disabled || !document.getElementById('paper-download-cancel').hidden ||
      !document.getElementById('paper-download-status').textContent.includes('数据库'))throw Error('Ended storage failure retained Download busy state');})()`);
    await js("document.getElementById('paper-detail').scrollTop=0");
    await capture('stage3-download-storage-error');
    Object.assign(bodyPaper.download,{reason:'access-blocked',source_observations:[{pdf_stage:'P1',pdf_rule:'R002',pdf_reason:'access-blocked',subsequent_attempted:true}]});
    await js('window.uiWorkspace.refresh()');
    await js(`(()=>{const status=document.getElementById('paper-download-status').textContent;if(!status.includes('当前来源访问受阻') || !status.includes('已尝试后续来源'))throw Error('Source failure or actual continuation is missing');})()`);
    Object.assign(bodyPaper.download,{reason:'service-unprepared',source_observations:[{pdf_stage:'P4',pdf_rule:'R060',pdf_reason:'service-unprepared',service_id:'svc_'+'1'.repeat(32),subsequent_attempted:true}]});
    await js('window.uiWorkspace.refresh()');
    await js(`(()=>{const status=document.getElementById('paper-download-status');if(!status.textContent.includes('尚未 Prepare') || !status.title.includes('svc_'))throw Error('Missing scoped access reason');})()`);
    bodyPaper.body_present=true;bodyPaper.download.status='completed';bodyPaper.download.warning='下载已结束，但临时文件清理失败。';
    await js('window.uiWorkspace.refresh()');
    await js(`(()=>{const status=document.getElementById('paper-download-status');if(status.hidden || !status.textContent.startsWith('下载成功') || !status.title.includes('尚未 Prepare') || !status.textContent.includes('临时文件清理失败'))throw Error('Later success lost earlier source evidence or cleanup warning');})()`);
    bodyPaper.body_present=false;bodyPaper.download.status='failed';bodyPaper.download.warning=null;
    bodyPaper.download.reason=null;
    bodyPaper.download.source_observations=[];
    await js('window.uiWorkspace.refresh()');
    const bodyWorkspaceReads=apiRequests.filter(route=>route==='/api/ui/workspace').length;
    await js("document.getElementById('paper-download').click()");
    await ready("!window.workspaceReader.busy() && document.getElementById('paper-download-status').textContent.includes('2 KB')");
    if(bodyActions.length!==1 || Object.keys(bodyActions[0].body).sort().join(',')!=='csrf_token,qualification,workspace_id' || bodyActions[0].body.qualification.attempt!==0)throw Error('Download request supplied network/file capabilities');
    await js(`(()=>{if(document.getElementById('reject-paper').disabled || !window.workspaceRun.available())throw Error('Download locked unrelated reader or Run controls');})()`);
    const bodyBatchHeld=new Promise(resolve=>{holdPaperBatchResponse=resolve;});
    businessSocket.change({domain:'paper',resource:bodyPaper.id});
    const deliverBodyBatch=await bodyBatchHeld;
    try {
      bodyPaper.download.received_bytes=4096;bodyPaper.download.progress_sequence++;
      businessSocket.change({domain:'paper',resource:bodyPaper.id});
    }finally{deliverBodyBatch();}
    await ready("document.getElementById('paper-download-status').textContent.includes('4 KB')");
    if(apiRequests.filter(route=>route==='/api/ui/workspace').length!==bodyWorkspaceReads)
      throw Error('Download byte progress reread the Workspace');
    await js("document.getElementById('paper-detail').scrollTop=0");
    await capture('wf10-download-progress');
    await check(()=>{
      const reader=document.getElementById('paper-detail'),range=document.createRange();
      range.selectNodeContents(document.getElementById('paper-abstract').firstChild);
      getSelection().removeAllRanges();getSelection().addRange(range);
      window.wf10SelectedText=range.toString();reader.scrollTop=160;window.wf10BodyScroll=reader.scrollTop;
    });
    records[0].papers=records[0].papers.filter(item=>item.id!==bodyPaper.id);
    Object.assign(bodyPaper,{status:'downloaded',body_present:true,occupancy:idleOccupancy(),
      download:{...bodyPaper.download,status:'completed',active:false,cancel_available:false,pdf_source:'P3',fallback_used:false,
        qualification:{metadata_generation:1,operation_generation:1,body_generation:2}}});
    workspace.downloaded.papers.push({paper:bodyPaper,journal:records[0]});bodyPaper.revision++;workspace.revision++;
    businessSocket.change({domain:'paper',resource:bodyPaper.id});
    await ready("document.getElementById('list-view').dataset.status==='downloaded'");
    await js(`(()=>{
      const $=id=>document.getElementById(id);
      if($('list-view').dataset.status!=='downloaded' || $('view-paper-title').textContent!=='Synthetic Paper 0' ||
        $('paper-detail')!==wf08Reader || $('paper-detail').scrollTop!==wf10BodyScroll || !wf10SelectedText ||
        getSelection().getRangeAt(0).toString()!==wf10SelectedText || $('paper-download').textContent!=='打开 PDF' || !$('paper-download-cancel').hidden)
        throw Error('Completed body did not preserve the same Reader in Downloaded');
      getSelection().removeAllRanges();
    })()`);
    await js("document.getElementById('paper-detail').scrollTop=0");
    await capture('wf10-download-completed');
    const nativeAvailabilityReads=apiRequests.filter(route=>route==='/api/ui/workspace').length;
    bodyPaper.admission={workspace:true,native:false};
    businessSocket.change('paper-availability');
    await ready("document.getElementById('paper-download').disabled && document.getElementById('paper-locate').disabled && !document.getElementById('reject-paper').disabled");
    bodyPaper.admission={workspace:true,native:true};
    businessSocket.change('paper-availability');
    await ready("!document.getElementById('paper-download').disabled && !document.getElementById('paper-locate').disabled");
    if(apiRequests.filter(route=>route==='/api/ui/workspace').length!==nativeAvailabilityReads)
      throw Error('Native operation admission reread the Workspace');
    await js("document.getElementById('paper-locate').click()");
    await ready("!document.getElementById('paper-locate').disabled");
    if(bodyActions.at(-1)?.action!=='locate' || Object.keys(bodyActions.at(-1).body).sort().join(',')!=='body_generation,csrf_token,workspace_id' || bodyActions.at(-1).body.body_generation!==2)
      throw Error('Locate did not carry only the current body qualification');
    localRefreshFailure=true;
    await js("document.getElementById('paper-download').click()");
    await ready("!document.getElementById('paper-download').disabled");
    if(bodyActions.at(-1)?.action!=='open')throw Error('Existing body did not use explicit local open');
    await ready("document.getElementById('app-notice-summary').textContent.includes('PDF 已打开')");
    await capture('stage3-open-refresh-error');
    localRefreshFailure=false;
    const localCount=bodyActions.length;
    await js('window.uiWorkspace.refresh()');
    if(bodyActions.length!==localCount)throw Error('Refresh repeated the successful shell action');
    await js('window.allfoldUI.notice(\'\')');
    const beforeLocal=structuredClone(bodyPaper);
    workspace.downloaded.papers=workspace.downloaded.papers.filter(entry=>entry.paper.id!==bodyPaper.id);
    Object.assign(bodyPaper,{title:null,abstract:null,notes:null,authors:[],ordinary_dates:[],preprints:[],
      publication_date:null,first_public_at:null,sources:[],indexed_terms:[],author_keywords:[],journal_issns:[],
      journal:null,conference:null,publication_type:null,
      metadata_present:false,excluded:true,status:'trash',occupancy:{...idleOccupancy(),local:'read'}});
    workspace.trash.papers.push({paper:bodyPaper,journal:records[0]});bodyPaper.revision++;workspace.revision++;
    await js('window.uiWorkspace.refresh()');
    await js(`(()=>{const $=id=>document.getElementById(id);
      if($('paper-locate').hidden || $('paper-download').disabled || $('paper-delete-body').hidden || !$('paper-delete-body').disabled)
        throw Error('Identity-only Trash local actions or actual cleanup gate missing');})()`);
    bodyPaper.occupancy=idleOccupancy();bodyPaper.revision++;workspace.revision++;
    await js('window.uiWorkspace.refresh()');
    await capture('wf10-local-body-trash');
    await js("document.getElementById('paper-delete-body').click()");
    await ready("['paper-download','paper-download-cancel','paper-locate','paper-delete-body'].every(id=>document.getElementById(id).hidden)");
    if(bodyActions.at(-1)?.action!=='delete' || bodyActions.at(-1).body.body_generation!==2 || bodyPaper.download.qualification.body_generation!==3)
      throw Error('Trash deletion did not address the captured body generation');
    await click('#list-sidebar [data-sidebar-close]');
    // Restore the controlled fixture for the remaining independent UI scenarios.
    workspace.trash.papers=workspace.trash.papers.filter(entry=>entry.paper.id!==bodyPaper.id);
    Object.assign(bodyPaper,beforeLocal,{revision:bodyPaper.revision+1});
    workspace.downloaded.papers=workspace.downloaded.papers.filter(entry=>entry.paper.id!==bodyPaper.id);
    Object.assign(bodyPaper,{status:'candidate',body_present:false,download:downloadState({available:true})});
    records[0].papers.unshift(bodyPaper);workspace.revision++;
    await js("window.uiWorkspace.refresh().then(()=>window.workspaceList.openPaper('paper-0'))");

    // Background fields/status cannot replace an open Abstract draft or a pending save.
    const originalAbstract=records[0].papers[0].abstract,originalDates=[...records[0].papers[0].ordinary_dates];
    records[0].papers[0].abstract=null;records[0].papers[0].revision++;workspace.revision++;
    await js(`window.uiWorkspace.refresh().then(()=>{const toggle=document.getElementById('s-developer-mode');toggle.checked=true;toggle.dispatchEvent(new Event('change'));})`);
    await ready("!document.getElementById('paper-abstract-input').disabled");
    assert.ok(await js(`(()=>{
      const abstract=document.getElementById('paper-abstract');
      return abstract.textContent==='Unknown' && !abstract.childElementCount && abstract.offsetHeight<2*parseFloat(getComputedStyle(abstract).lineHeight);
    })()`),'Missing abstract must display one line of normal text');
    const originalInputDate=records[0].papers[0].publication_date;
    Object.assign(records[0].papers[0],{abstract:'Background supplied Abstract',publication_date:'2027-03'});
    records[0].papers[0].revision++;workspace.revision++;
    await js('window.uiWorkspace.refresh()');
    await ready("document.getElementById('paper-abstract').textContent.includes('Background supplied Abstract') && document.getElementById('paper-abstract-input').disabled && !document.querySelector('[data-paper-reset=abstract]').disabled");
    await js(`(()=>{for(const name of ['abstract','publication_date']){const input=document.querySelector('[data-paper-reset="'+name+'"]');input.checked=true;input.dispatchEvent(new Event('change',{bubbles:true}));}})()`);
    await ready("!document.getElementById('paper-reset-fields').disabled");
    await js("document.getElementById('paper-reset-fields').click()");
    await ready("window.paperStore.get('paper-0').abstract===null && !window.workspaceReader.busy()");
    if(fieldWrites.at(-1)?.id!=='paper-0' || fieldWrites.at(-1)?.action!=='fields/reset' || !fieldWrites.at(-1)?.valid ||
      records[0].papers[0].publication_date!==null)throw Error('Idle field tools sent an obsolete revision after background fields changed');
    records[0].papers[0].publication_date=originalInputDate;records[0].papers[0].revision++;workspace.revision++;
    await js('window.uiWorkspace.refresh()');
    await ready("!document.getElementById('paper-abstract-input').disabled");
    const reconnectFields=new Promise(resolve=>{holdFieldRead=resolve;});
    businessSocket.disconnect();
    await ready("!businessState.connected()");
    const releaseFieldRead=await reconnectFields;
    try{
      businessSocket.overflow();
      await ready("businessState.connected() && !document.getElementById('paper-abstract-input').disabled");
    }finally{releaseFieldRead();}
    await js(`(()=>{document.getElementById('paper-abstract-input').click();const input=document.getElementById('paper-input-text');input.value='Unsubmitted WF08 draft';input.dispatchEvent(new Event('input'));window.wf08Draft=input;})()`);
    businessSocket.disconnect();
    await ready("!businessState.connected()");
    records[0].papers[0].ordinary_dates.push('2098-01-01');records[0].papers[0].revision++;workspace.revision++;
    await ready("businessState.connected() && paperStore.get('paper-0').ordinary_dates.includes('2098-01-01')");
    await js(`(()=>{const input=document.getElementById('paper-input-text');if(input!==wf08Draft || input.value!=='Unsubmitted WF08 draft' || !document.getElementById('paper-tools-dialog').open)throw Error('background increment replaced local draft');})()`);
    let deliverField;
    const fieldHeld=new Promise(resolve=>{holdFieldResponse=send=>{deliverField=send;resolve();};});
    await js("document.getElementById('paper-dialog-save').click()");await fieldHeld;
    await js('window.uiWorkspace.refresh()');
    await js(`(()=>{if(document.getElementById('paper-input-text').value!=='Unsubmitted WF08 draft' || !document.getElementById('paper-tools-dialog').open)throw Error('status/snapshot disrupted pending save');})()`);
    deliverField();
    await ready("!document.getElementById('paper-tools-dialog').open && document.getElementById('paper-abstract').textContent.includes('Unsubmitted WF08 draft')");
    records[0].papers[0].abstract=originalAbstract;records[0].papers[0].ordinary_dates=originalDates;records[0].papers[0].revision++;workspace.revision++;
    await js("window.uiWorkspace.refresh().then(()=>{const toggle=document.getElementById('s-developer-mode');toggle.checked=false;toggle.dispatchEvent(new Event('change'));})");
    records[0].papers[0].revision++;workspace.revision++;
    Object.assign(records[0].papers[0],{occupancy:{...idleOccupancy(),collection:true},
      collection:collectionState({status:'failed',attempt:1,active:true,cleaning_up:true})});
    await js('window.uiWorkspace.refresh()');
    await js(`(()=>{if(!document.getElementById('paper-collection-retry').disabled || !document.getElementById('paper-collection-status').textContent.includes('清理'))throw Error('Retry was available before cleanup');})()`);
    const retryRevision=++records[0].papers[0].revision;workspace.revision++;
    Object.assign(records[0].papers[0],{occupancy:idleOccupancy(),
      collection:collectionState({status:'failed',attempt:1,retry_available:true,reason:'storage-error'})});
    await js('window.uiWorkspace.refresh()');
    await ready("!document.getElementById('paper-collection-retry').disabled");
    await js("document.getElementById('paper-collection-retry').click()");
    await ready("document.getElementById('app-notice-summary').textContent.includes('访问条件不可用')");
    // Prepare changes command admission while the read-only Retry button stays available.
    const preparedWorkspaceRevision=workspace.revision;
    const loginWorkflow='wf08-prepare-retry';
    loginState={active:true,phase:'preparing',workflow_id:loginWorkflow,resources_released:false,cancel_requested:false,finished_at:null,services:[
      {id:'svc_fixture',name:'Synthetic Service',access_method:'manual',access_url:'',
        preparation:{status:'Preparing',workflow_id:loginWorkflow}}]};
    businessSocket.change('login');
    await navigate('login');
    await ready("!document.getElementById('login-cancel').hidden");
    await ready("window.workspaceRun.available()");
    retryAccessAvailable=true;
    loginState={...loginState,active:false,phase:'completed',resources_released:true,finished_at:new Date().toISOString(),services:loginState.services.map(service=>
      ({...service,preparation:{...service.preparation,status:'Opened'}}))};
    businessSocket.change('login','run','paper-availability');
    await ready("document.getElementById('login-status').textContent.includes('1 / 1 Services opened')");
    await navigate('workspace');
    await ready("!document.getElementById('paper-collection-retry').disabled");
    await js(`(()=>{if(!document.getElementById('paper-collection-status').textContent.includes('数据库'))throw Error('Storage failure was hidden as running');})()`);
    if(workspace.revision!==preparedWorkspaceRevision || records[0].papers[0].revision!==retryRevision)throw Error('Prepare qualification refresh changed content revisions');
    await capture('wf08-retry-ready');
    await js("document.getElementById('paper-collection-retry').click()");
    await ready("document.getElementById('paper-collection-status').textContent==='正在采集' && !window.workspaceReader.busy()");
    if(collectionRetries.length!==2 || collectionRetries[1].id!=='paper-0' || Object.hasOwn(collectionRetries[1].body,'revision') || Object.keys(collectionRetries[1].body.token).length!==2 ||
      collectionRetries[1].body.workspace_id!==workspace.workspace_id || collectionRetries[1].body.attempt!==1 ||
      JSON.stringify(collectionRetries[0].body)!==JSON.stringify(collectionRetries[1].body))throw Error('Retry did not dispatch the captured Paper qualification');
    records[0].papers[0].revision++;workspace.revision++;
    Object.assign(records[0].papers[0],{occupancy:idleOccupancy(),collection:collectionState({status:'completed',attempt:2})});
    // The resource invalidation is independent of the foreground Run.
    businessSocket.change({domain:'paper',resource:'paper-0'});
    await ready("document.getElementById('paper-collection-status').textContent==='采集完成' && document.getElementById('paper-collection-retry').hidden");
    await check(()=>{
      const $=id=>document.getElementById(id);
      if($('list-api-completion-open') || $('api-completion-dialog') || $('api-completion-open') || $('paper-preprint-lookup'))throw Error('Retired action UI is still present');
      if($('list-sidebar').hidden)document.querySelector('#list-view [data-sidebar-trigger=info]').click();
      window.workspaceList.openPaper('paper-1');
      window.workspaceList.openPaper('paper-0');
      document.querySelector('#list-sidebar [data-sidebar-close]').click();
    });
    await ready("window.workspaceRun.available()");
    await check(async navigate=>{
      const $=id=>document.getElementById(id),assert=(ok,message)=>{if(!ok)throw Error(message);},sleep=ms=>new Promise(r=>setTimeout(r,ms));
      assert([...$('paper-dates').querySelectorAll('dt')].map(node=>node.textContent).join('|')==='Dates|Preprint','Reader date labels differ');
      assert([...$('paper-dates').querySelectorAll('dd')].map(node=>node.textContent).join('|')==='2026-10|2022-04','conference date entered the journal dates or First public was lost');
      const evidence=$('paper-date-evidence');
      assert(evidence.closest('#list-sidebar') && evidence.children[0].textContent.includes('2022-04 · arxiv'),'raw evidence is absent from Info or out of order');
      assert(evidence.querySelector('a').href==='https://arxiv.org/abs/2204.12345' && evidence.textContent.includes('Family arxiv:2204.12345'),'First public source link or version facts missing');
      assert($('paper-source').textContent==='Synthetic Conference','conference source was lost');
      assert($('paper-identifiers').textContent==='openalex: W123','Paper direct identity was changed');
      assert($('paper-indexed-terms').textContent.includes('topic · openalex'),'indexed term type/source was lost');
      assert($('paper-doi').textContent==='DOI unavailable' && !$('paper-doi').hasAttribute('href'),'DOI-free paper acquired a DOI link');
      const index=$('list-index-sidebar'),trigger=$('list-index-toggle'),info=$('list-sidebar');
      const tool=document.querySelector('[data-sidebar-trigger=info]'),content=$('list-content');
      window.layoutReader=$('paper-detail');window.layoutParent=layoutReader.parentElement;
      const escape=node=>node.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
      assert(!index.hidden && info.hidden,'Workspace default expansion');
      const docked=content.clientWidth;
      trigger.click();
      assert(index.hidden && content.clientWidth>docked,'Closing the Index did not free space');
      trigger.focus();
      trigger.dispatchEvent(new PointerEvent('pointerenter',{pointerType:'mouse'}));
      await sleep(180);
      assert(index.hidden,'Hover or focus opened the Index');
      trigger.click();
      trigger.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true,cancelable:true}));
      assert(document.activeElement===$('list-index').children[0],'arrow entry did not focus the first Index item');
      for(let i=0;i<2;i++)document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true,cancelable:true}));
      assert(!index.hidden && document.activeElement===$('list-index').children[2],'Index arrows did not keep list focus');
      assert(layoutReader.dataset.paperId==='paper-0','focus navigation changed Paper selection');
      const row=$('list-index').children[1];row.click();
      assert(layoutReader.dataset.paperId===row.dataset.indexId && !index.hidden && info.hidden,'Index selection changed Sidebar expansion');
      window.workspaceList.openPaper('paper-0');tool.click();layoutReader.scrollTop=240;
      const both=content.clientWidth;
      assert(!info.hidden && both<docked,'Info did not dock');
      content.focus();escape(content);index.dispatchEvent(new PointerEvent('pointerleave'));
      assert(!index.hidden && !info.hidden && content.clientWidth===both,'Docked Sidebars changed after focus, Escape or pointer leave');
      assert(layoutReader=== $('paper-detail') && layoutReader.parentElement===layoutParent && layoutReader.scrollTop===240,'layout remounted or scrolled Reader');
      const before=JSON.stringify(localStorage.getItem('allfold.workbench-layout'));
      $('s-developer-mode').click();visualDebug.update({'workbench.sidebarMode':'overlay'});
      assert(!index.hidden && !info.hidden && content.clientWidth>both,'Overlay did not preserve expansion and release layout space');
      row.dispatchEvent(new MouseEvent('click',{bubbles:true,detail:1}));
      assert(!index.hidden && info.hidden,'A click inside Index should close only overlays outside the target');
      row.focus();escape(row);
      assert(index.hidden && document.activeElement===trigger,'Overlay Escape did not restore the active trigger');
      trigger.click();row.focus();
      row.addEventListener('keydown',event=>event.preventDefault(),{once:true});
      escape(row);
      assert(!index.hidden,'An internally handled Escape closed Index');
      const readerTitle=$('view-paper-title');
      readerTitle.focus();readerTitle.dispatchEvent(new MouseEvent('click',{bubbles:true,detail:1}));
      assert(index.hidden && document.activeElement===readerTitle,'Outside pointer display stole Reader focus');
      visualDebug.undo();$('s-developer-mode').click();
      assert($('list-view').dataset.sidebarMode==='docked' && JSON.stringify(localStorage.getItem('allfold.workbench-layout'))===before,'Developer mode changed ordinary preferences');
      trigger.click();tool.click();
      $('list-index').scrollTop=200;trigger.click();
      $('list-downloaded').click();assert($('list-view').dataset.status==='downloaded','Downloaded entry did not switch the LIST classification');
      $('list-candidates').click();
      assert(index.hidden && !info.hidden,'Changing Paper state changed Docked expansion');
      trigger.click();
      assert($('list-index').scrollTop===200,'Candidate Index lost its scroll across a folded status change');
      assert(!$('list-info-empty').hidden,'Open Info did not show the unselected state');
      window.workspaceList.openPaper('paper-0');layoutReader.scrollTop=180;
    });
    await capture('workspace-docked');
    await navigate('library');
    await ready("!document.getElementById('s-library-page').hidden");
    await click(gridSelector);
    await check(async navigate=>{
      const $=id=>document.getElementById(id),assert=(ok,message)=>{if(!ok)throw Error(message);};
      const directory=$('journal-directory-sidebar'),details=$('journal-sidebar');
      const group=document.querySelector('[data-sidebar-trigger=subject]'),service=document.querySelector('[data-sidebar-trigger=access]');
      if(group.getAttribute('aria-expanded')!=='true')group.click();
      if(!details.hidden)document.querySelector('#journal-sidebar [data-sidebar-close]').click();
      const cards=()=>$('s-journals').querySelectorAll('[data-journal]');
      const directoryRow=$('s-entities').firstElementChild,otherCard=cards()[2];
      const refresh=workspaceSearch.refresh;
      let searches=0;
      workspaceSearch.refresh=()=>{searches++;refresh();};
      try{cards()[1].click();cards()[0].click();}finally{workspaceSearch.refresh=refresh;}
      assert(directoryRow===$('s-entities').firstElementChild && otherCard===cards()[2] && !searches &&
        cards()[0].dataset.current==='true' && $('s-journal-file').dataset.journalKey===cards()[0].dataset.journal,
        'Pure selection rebuilt the directory, GRID or search, or failed to select the Journal');
      assert(details.hidden,'Journal selection opened a folded Journal File');
      document.querySelector('[data-sidebar-trigger=file]').click();
      const detail=$('s-journal-file'),original=detail.querySelector('select');
      const serviceField=$('s-journal-service'),firstCard=cards()[0],originalService=serviceField.value;
      serviceField.value=originalService?'':'svc_fixture';
      serviceField.dispatchEvent(new Event('change',{bubbles:true}));
      assert(directoryRow===$('s-entities').firstElementChild && firstCard===cards()[0] &&
        otherCard===cards()[2] && serviceField.value!==originalService,'Service assignment rebuilt an unrelated Group or GRID card');
      $('s-undo').click();
      assert(serviceField.value===originalService && firstCard===cards()[0],'Undo replaced the unchanged GRID');
      await navigate('workspace');await navigate('library');
      $('s-entities').scrollTop=120;
      const searchScroll=$('s-entities').scrollTop,match=cards()[1];
      $('search-open').click();$('s-search').value=match.dataset.journal;
      $('s-search').dispatchEvent(new Event('input'));
      [...$('workspace-search-results').children].find(row=>row.querySelector('strong').textContent===match.getAttribute('title')).click();
      await Promise.resolve();
      assert(searchScroll>0 && $('s-entities').scrollTop===searchScroll && detail.dataset.journalKey===match.dataset.journal,
        'Quick Open changed Group scroll '+searchScroll+' → '+$('s-entities').scrollTop+' or missed Journal '+match.dataset.journal+' (selected '+detail.dataset.journalKey+')');
      firstCard.click();
      document.querySelector('#s-journal-layout [data-layout=array]').click();
      assert(detail.querySelector('select')===original && !details.hidden,'ARRAY rebuilt or closed Journal File');
      document.querySelector('#s-journal-layout [data-layout=grid]').click();
      const title=$('s-journals-title').textContent;
      group.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true,cancelable:true}));
      for(let i=0;i<2;i++)document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true,cancelable:true}));
      assert(!directory.hidden && document.activeElement===$('s-entities').children[2] && $('s-journals-title').textContent===title,'Directory arrows applied a filter or closed the panel');
      $('s-entities').scrollTop=160;const directoryScroll=$('s-entities').scrollTop;
      assert(directoryScroll>0,'Group directory fixture does not scroll');
      service.click();
      assert(!directory.hidden && $('journal-directory-title').textContent==='SERVICE','Switching category did not keep the Directory open');
      assert(firstCard===cards()[0] && otherCard===cards()[2],'Switching equivalent All filters rebuilt GRID');
      group.click();
      assert($('s-entities').scrollTop===directoryScroll,'Category round trip lost Directory scroll');
      $('s-entities').scrollTop=0;
      $('s-entities').scrollTop=directoryScroll/2;
      const foldedScroll=$('s-entities').scrollTop;
      group.click();service.click();group.click();
      assert($('s-entities').scrollTop===foldedScroll,'Switching a folded Directory lost the current scroll');
      service.click();

      const transfer=new DataTransfer(),row=cards()[0],target=$('s-entities').children[2];
      row.dispatchEvent(new DragEvent('dragstart',{bubbles:true,dataTransfer:transfer}));
      target.dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:transfer}));
      target.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:transfer}));
      row.dispatchEvent(new DragEvent('dragend',{bubbles:true,dataTransfer:transfer}));
      assert($('s-journal-service').value==='svc_fixture' && !directory.hidden,'Drop did not assign Service or closed Directory');
      $('s-entities').children[2].click();$('s-edit-entity').click();
      assert(directory.contains($('s-entity-detail')) && !directory.hidden && !details.hidden,'Category selection changed Docked expansion');
      const input=$('s-entity-detail').querySelector('[data-service-field=url]');
      input.value='https://synthetic.test/draft';input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();
      allfoldAppearance.setPreference('palette','matcha');
      allfoldAppearance.setPreference('uiFont','system-sans');
      if(input!==$('s-entity-detail').querySelector('[data-service-field=url]') || document.activeElement!==input ||
        input.value!=='https://synthetic.test/draft')throw Error('Appearance change displaced the live Service draft');
      for(const name of ['palette','uiFont'])allfoldAppearance.setPreference(name,allfoldAppearance.selections.find(item=>item.name===name).defaultValue);
      await navigate('style');await navigate('library');
      assert(!directory.hidden && !details.hidden && input===$('s-entity-detail').querySelector('[data-service-field=url]') &&
        input.value==='https://synthetic.test/draft','Page round trip discarded Docked state or the Service draft');
      input.focus();window.layoutDraft=input;
    });
    await capture('library-grid-docked');
    const windowSize=win.getSize(),beforeResize=win.getContentSize();
    await size([windowSize[0]-40,windowSize[1]-20],"workspaceNavigation.current()==='library'");
    assert.notDeepEqual(win.getContentSize(),beforeResize,'Fixture resize did not change Content dimensions');
    await check((_navigate,drag)=>{
      const $=id=>document.getElementById(id),input=$('s-entity-detail').querySelector('[data-service-field=url]');
      if(input!==window.layoutDraft || input.value!=='https://synthetic.test/draft' || document.activeElement!==input)throw Error('resize lost Service draft/focus');
      if($('s-library-page').dataset.sidebarMode!=='docked')throw Error('Resize changed the selected mode');
      document.querySelector('#journal-directory-sidebar .sidebar-resize').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true,cancelable:true}));
      if(JSON.parse(localStorage.getItem('allfold.workbench-layout')).flyoutPreferredWidth!==300)throw Error('Left Sidebar keyboard resize did not persist its preference');
      const resize=document.querySelector('#journal-sidebar .sidebar-resize');
      const growSidebar=()=>resize.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowLeft',bubbles:true,cancelable:true}));
      const preference=()=>JSON.parse(localStorage.getItem('allfold.workbench-layout'))?.sidebarPreferredWidth;
      growSidebar();
      if(!document.getElementById('s-journal-file').dataset.journalKey)throw Error('Sidebar sizing lost Journal File');
      if(preference()!==340)throw Error('Ordinary Sidebar sizing did not persist its preferred width');
      $('s-developer-mode').checked=true;$('s-developer-mode').dispatchEvent(new Event('change'));
      const panel=$('developer-inspector'),launcher=$('developer-inspector-open'),titlebar=$('developer-inspector-titlebar');
      const target=document.querySelector('[data-visual-value="workbench.sidebarPreferredWidth"]');
      const content=$('s-library-page').querySelector('.workspace-content');
      const before=JSON.stringify(content.getBoundingClientRect());
      const sameBounds=()=>JSON.stringify(content.getBoundingClientRect())===before;
      launcher.click();
      if(panel.hidden || !target.getClientRects().length || content.closest('[inert]') || !sameBounds())throw Error('Opening Inspector displaced or blocked Library content');
      if(document.querySelector('#layout-debug, #array-debug, #layout-save, #debug-save'))throw Error('Replaced footer debug controls remain mounted');
      $('developer-inspector-collapse').click();
      if(target.getClientRects().length || !sameBounds())throw Error('Collapsing Inspector did not preserve content bounds');
      $('developer-inspector-collapse').click();
      const start=titlebar.getBoundingClientRect();
      drag(titlebar,{x:start.x+10,y:start.y+10},{x:innerWidth-10,y:innerHeight-10});
      const moved=titlebar.getBoundingClientRect();
      if((moved.x===start.x && moved.y===start.y) || !sameBounds())throw Error('Moving Inspector did not preserve content bounds');
      $('developer-inspector-close').click();
      if(!panel.hidden || launcher.hidden || !sameBounds())throw Error('Hidden Inspector displaced content or lost the opener');
      launcher.click();
    });
    const sidebarId='workbench.sidebarPreferredWidth',sidebarValue=visualValue(sidebarId);
    const modeId='workbench.sidebarMode',modeValue=visualValue(modeId);
    const setMode=mode=>js(`(()=>{const input=document.querySelector(${JSON.stringify(visualInput(modeId))});input.value=${JSON.stringify(mode)};
      input.dispatchEvent(new Event('change',{bubbles:true}));})()`);
    assert.equal(await js(modeValue),'docked');
    assert.equal(await canHistory('undo'),false,'Ordinary Sidebar resizing entered Developer history');
    await withChromiumInput(async cdp=>{
      await inspectorNumber(cdp,sidebarId,'400');
      await ready("document.querySelector('#journal-sidebar .sidebar-resize').getAttribute('aria-valuenow')==='400'");
      await inspectorNumber(cdp,sidebarId,'420');
      await ready("document.querySelector('#journal-sidebar .sidebar-resize').getAttribute('aria-valuenow')==='420'");
      await check(()=>{
        const input=document.querySelector('[data-visual-value="workbench.sidebarPreferredWidth"]');
        input.blur();input.dispatchEvent(new Event('change'));input.dispatchEvent(new Event('blur'));
      });
      await clickInspector('undo');
      assert.equal(await js(sidebarValue),'340','One Undo did not restore the Sidebar before a continuous number edit');
      assert.equal(await canHistory('undo'),false,'Duplicate change/blur created an extra operation');
      await clickInspector('redo');
      assert.equal(await js(sidebarValue),'420');
    });
    await js("document.getElementById('developer-inspector-measurements').open=true");
    await ready(`${measurement('rightSidebarWidth')}==='420 px'`);
    await verifyMeasuredBounds('journalFileBounds','#journal-sidebar .sidebar-scroll');
    await check(()=>{
      const $=id=>document.getElementById(id),panel=$('developer-inspector'),launcher=$('developer-inspector-open');
      const target=document.querySelector('[data-visual-value="workbench.sidebarPreferredWidth"]');
      const resize=document.querySelector('#journal-sidebar .sidebar-resize');
      const growSidebar=()=>resize.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowLeft',bubbles:true,cancelable:true}));
      const preference=()=>JSON.parse(localStorage.getItem('allfold.workbench-layout'))?.sidebarPreferredWidth;
      const setWidth=value=>{target.value=String(value);target.dispatchEvent(new Event('input'));target.dispatchEvent(new Event('change'));};
      const measure=name=>document.querySelector(`[data-visual-measurement="${name}"]`).textContent;
      if(resize.getAttribute('aria-valuenow')!=='420' || measure('rightSidebarWidth')!=='420 px')throw Error('Inspector width did not update the mounted Sidebar');
      growSidebar();
      if(target.value!=='440' || preference()!==340 || !$('developer-inspector-status').textContent.includes('Unsaved'))throw Error('Developer Sidebar sizing did not update Inspector or changed ordinary preference');
      $('developer-inspector-save').click();
      $('developer-inspector-undo').click();
      if(target.value!=='420' || !$('developer-inspector-status').textContent.includes('Unsaved'))throw Error('Save cleared Undo or used the wrong dirty baseline');
      $('developer-inspector-redo').click();
      if(target.value!=='440' || $('developer-inspector-status').textContent!=='Saved')throw Error('Redo did not restore the saved keyboard change');
      $('developer-inspector-defaults').click();
      if(target.value!=='320' || preference()!==340)throw Error('Defaults did not preview the source width independently of user preference');
      $('developer-inspector-inherit-sidebar').click();
      if(target.value!=='340')throw Error('Inheritance did not restore the ordinary preferred width');
      $('developer-inspector-revert').click();
      if(target.value!=='440')throw Error('Revert did not restore the saved developer width');
      setWidth(560);
      $('s-developer-mode').click();
      if(!panel.hidden || !launcher.hidden || resize.getAttribute('aria-valuenow')!=='340')throw Error('Developer Mode off still applies the development width');
      $('s-developer-mode').click();
      if(panel.hidden)launcher.click();
      if(target.value!=='560' || !$('developer-inspector-status').textContent.includes('Unsaved'))throw Error('Reopening Developer Mode lost working width or dirty status');
      const input=$('s-entity-detail').querySelector('[data-service-field=url]');
      if(input && input.value!=='https://synthetic.test/draft')throw Error('Inspector changes lost the Service draft');
    });
    await clickInspector('edit');
    await selectComponent('rightSidebar');
    await highlightMatches('#journal-sidebar');
    await withChromiumInput(async cdp=>{
      const toggleMode="document.getElementById('s-developer-mode').click()";
      const startTarget=Number(await js(sidebarValue));
      const finalWidth=String(startTarget-40);
      await realDrag(cdp,'#journal-sidebar .sidebar-resize',async move=>{
        await move(20,0);await ready(`${sidebarValue}==='${startTarget-20}'`);
        await move(40,0);await ready(`${sidebarValue}==='${finalWidth}'`);
        await js(toggleMode);
      });
      await js(toggleMode);
      assert.equal(await js(sidebarValue),finalWidth,'Mode switch lost the last accepted Sidebar drag value');
      await clickInspector('undo');
      assert.equal(await js(sidebarValue),'560','A Sidebar drag interrupted by mode switch did not settle as one history entry');
      await clickInspector('redo');
      assert.equal(await js(sidebarValue),finalWidth);
      await clickInspector('undo');
      assert.equal(await js("JSON.parse(localStorage.getItem('allfold.workbench-layout')).sidebarPreferredWidth"),340,'Interrupted developer drag changed the normal Sidebar preference');
    });
    await clickInspector('revert');
    await check(async navigate=>{
      await navigate('workspace');
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      const $=id=>document.getElementById(id);
      const abstract=$('paper-abstract');
      window.layoutReader=$('paper-detail');window.layoutParent=layoutReader.parentElement;
      window.layoutPaper=layoutReader.dataset.paperId;
      const anchor=abstract.textContent.indexOf('\n\n')+2;
      if(!layoutPaper || anchor<2 || !abstract.clientWidth)throw Error('Reader fixture requires a visible second paragraph');
      // Keep the source character fixed as the line count and scroll offset change.
      window.layoutAnchorTop=()=>{
        const text=document.createTreeWalker(abstract,NodeFilter.SHOW_TEXT);
        let remaining=anchor;
        for(let node=text.nextNode();node;node=text.nextNode()){
          if(remaining>=node.length){remaining-=node.length;continue;}
          const range=document.createRange();
          range.setStart(node,remaining);range.setEnd(node,remaining+1);
          return range.getBoundingClientRect().top-layoutReader.getBoundingClientRect().top;
        }
        throw Error('Reader anchor disappeared');
      };
      layoutReader.scrollTop+=layoutAnchorTop()-3;
      window.layoutPosition=layoutAnchorTop();
      if(layoutReader.scrollTop<=0 || Math.abs(layoutPosition-3)>1)throw Error('Could not position the Reader at the source anchor');
    });
    const beforeObserving=await js(visualObservation);
    const listContentBounds=await js("document.getElementById('list-content').getBoundingClientRect().toJSON()");
    await verifyViewportAndContent('#list-content');
    await clickInspector('edit');
    await selectComponent('rightSidebar');
    await highlightMatches('#list-sidebar');
    await ready(`${measurement('sidebarMode')}==='docked' && Math.abs(parseFloat(${measurement('rightSidebarWidth')})-document.getElementById('list-sidebar').getBoundingClientRect().width)<0.01`);
    await verifyMeasuredBounds('paperActionBarBounds','#paper-action-bar');
    await ready(`Math.abs(parseFloat(${measurement('readerContentWidth')})-document.getElementById('paper-reading-content').getBoundingClientRect().width)<0.01`);
    assert.deepEqual(await js("document.getElementById('list-content').getBoundingClientRect().toJSON()"),listContentBounds,'Observing the Sidebar moved the main content');
    assert.deepEqual(await js(visualObservation),beforeObserving,'Component observation changed visual history or preferences');
    await capture('list-developer');
    await check(async()=>{
      const status=document.getElementById('paper-collection-status'),scroll=layoutReader.scrollTop;
      status.style.paddingBlockEnd='12px';
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      const moved=layoutAnchorTop();
      if(layoutReader.scrollTop!==scroll || Math.abs(moved-layoutPosition)>1)throw Error('Action Bar status moved the reading anchor');
      window.layoutPosition=moved;
    });
    await setMode('overlay');
    await ready(`${modeValue}==='overlay' && ${measurement('sidebarMode')}==='overlay'`);
    await verifyViewportAndContent('#list-content');
    await highlightMatches('#list-sidebar');
    await capture('workspace-overlay-inspector');
    await check(async()=>{
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      const reader=document.getElementById('paper-detail'),inspector=document.getElementById('developer-inspector');
      if(reader!==window.layoutReader || reader.parentElement!==layoutParent || reader.dataset.paperId!==layoutPaper ||
        Math.abs(layoutAnchorTop()-layoutPosition)>1 || inspector.hidden)throw Error('Overlay mode displaced the Reader anchor: '+layoutPosition+' → '+layoutAnchorTop());
      document.getElementById('paper-collection-status').style.removeProperty('padding-block-end');
    });
    await withChromiumInput(async cdp=>{
      await realDrag(cdp,'#list-index-sidebar .sidebar-resize',async move=>{await move(20,0);});
      assert.equal(await js("document.getElementById('list-sidebar').hidden"),false,'Resizing the left Overlay closed the right one');
    });
    await ready(`${visualValue('workbench.flyoutPreferredWidth')}==='320'`);
    await clickInspector('undo');
    await ready(`${visualValue('workbench.flyoutPreferredWidth')}==='300'`);
    await clickInspector('undo');
    await ready(`${modeValue}==='docked'`);
    await clickInspector('redo');
    await ready(`${modeValue}==='overlay'`);
    await setMode('docked');
    const beforeObservingResize=await js(visualObservation);
    await js("document.querySelector('#list-sidebar [data-sidebar-close]').click()");
    await ready(`document.getElementById('developer-inspector-highlight').hidden && ${measurement('rightSidebarWidth')}==='Closed'`);
    assert.equal(await js("Array.from(document.getElementById('developer-inspector-component').options).some(option=>option.value==='rightSidebar')"),false,'Closed Sidebar remained selectable');
    await js("document.querySelector('[data-sidebar-trigger=info]').click()");
    await selectComponent('leftSidebar');
    await highlightMatches('#list-index-sidebar');
    assert.match(await js(measurement('componentOverflow')),/Scroll y \d+ px/,'Normal Index scroll did not appear as geometry');
    await js("document.querySelector('#list-index-sidebar [data-sidebar-close]').click()");
    await ready(`document.getElementById('developer-inspector-highlight').hidden && ${measurement('leftSidebarWidth')}==='Closed'`);
    await clickInspector('preview');
    await size(windowSize,"document.getElementById('list-view').dataset.sidebarMode==='docked'");
    assert.deepEqual(await js(visualObservation),beforeObservingResize,'Resize and observation changed visual history or preferences');
    await clickInspector('revert');
    await check(async navigate=>{
      const $=id=>document.getElementById(id);await navigate('settings');
      if($('s-settings').clientHeight<100)throw Error('Settings lost its parent height');
      for(const [key,min,max,label] of [['managedPageGlobalLimit','4','64','Managed pages total'],['managedPageServiceLimit','3','16','Pages per Service']]) {
        const input=document.querySelector(`[data-monitor="${key}"]`);
        if(!input || input.min!==min || input.max!==max || !input.closest('label').textContent.includes(label) || input.getBoundingClientRect().height===0)throw Error('Physical Browser page limits are not visible with their actual ranges');
      }
      if(document.querySelector('[data-monitor="pdfConcurrency"]'))throw Error('Inactive PDF controls must stay hidden');
      if($('s-save') || document.querySelector('.header-browse #s-save'))throw Error('ordinary global SAVE remains');
      if($('s-settings').querySelector('[data-monitor="name"], [data-monitor="displayName"], #s-institution'))throw Error('Settings contains task-owned fields');
      if($('s-settings').querySelector('.navigation-rail').getBoundingClientRect().width<36)throw Error('Settings navigation rail missing');
      const settings=$('s-settings'),main=settings.querySelector('.workspace-content'),system=$('settings-system-sidebar');
      const closed=main.clientWidth,tool=settings.querySelector('[data-sidebar-trigger]');
      if(system.hidden)tool.click();
      if(main.clientWidth>=closed || settings.querySelector('[data-sidebar=left]'))throw Error('Settings layout allocated the wrong components');
      main.focus();main.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
      if(system.hidden)throw Error('Escape closed Docked Settings System');
      window.visualDebug.update({'workbench.sidebarMode':'overlay'});
      if(system.hidden || main.clientWidth!==closed)throw Error('Overlay Settings System shrank the content');
      main.dispatchEvent(new MouseEvent('click',{bubbles:true,detail:1}));
      if(!system.hidden)throw Error('Outside pointer did not dismiss Settings System');
      window.visualDebug.inherit('workbench.sidebarMode');
      await navigate('discover');
      if($('workflows-page').querySelector('[data-sidebar],#workflow-nav') || !$('login-main').getClientRects().length ||
          !$('s-run').getClientRects().length)throw Error('Workflows sections do not share the continuous page');
      if($('s-providers').children.length!==8)throw Error('Provider selection is missing');
      $('s-providers').querySelector('[data-provider=crossref]').click();
      if(!document.querySelector('[data-monitor=crossrefMailto]').getClientRects().length ||
          !document.querySelector('[data-run-start]').getClientRects().length ||
          !$('s-run-records').getClientRects().length)throw Error('Provider selection displaced Discover controls or results');
      $('s-providers').querySelector('[data-provider=wos]').click();$('s-wos-access').click();
      if(document.activeElement.id!=='login-heading')throw Error('Open Login did not focus the Login section');
    });
    await navigate('library');
    await js(`(()=>{
      const groups=document.querySelector('[data-sidebar-trigger=subject]');
      if(groups.getAttribute('aria-expanded')!=='true')groups.click();
      document.querySelector('#s-entities [data-entity=all]').click();
    })()`);
    await chooseGridJournal(emptyJournal.key);
    await verifyViewportAndContent('#s-library-page .workspace-content');
    await ready(`(()=>{
      const grid=document.querySelector('.s-grid-viewport'),cover=grid.querySelector('.s-card-art');
      return !document.querySelector('[data-visual-group=grid]').hidden &&
        ${measurement('gridViewport')}===grid.clientWidth+' × '+grid.clientHeight+' px' &&
        ${measurement('gridTarget')}==='24' && Number(${measurement('gridColumns')})>0 &&
        Math.abs(parseFloat(${measurement('gridCover')})-cover.getBoundingClientRect().width)<.01 &&
        Number(${measurement('gridVisible')})>0;
    })()`);
    await click(arraySelector);
    await ready(arrayReady);
    await verifyViewportAndContent('#s-library-page .workspace-content');
    await ready(`${measurement('stage')}===${viewSize('#library-array')} && ${measurement('canvas')}===${viewSize('#array')}`);
    const canvasFollowsContent=`(()=>{
      const canvas=document.getElementById('array'),rect=canvas.getBoundingClientRect();
      const center=document.getElementById('library-center').getBoundingClientRect();
      return Math.abs(rect.width-center.width)<1 && Math.abs(rect.height-center.height)<1 &&
        canvas.width===Math.round(rect.width*devicePixelRatio) && canvas.height===Math.round(rect.height*devicePixelRatio);
    })()`;
    assert.ok(await js(canvasFollowsContent),'Canvas dimensions did not match Library Content at normal zoom');
    const [nativeRatio,viewportWidth]=await js('[devicePixelRatio,innerWidth]');
    try{
      win.webContents.setZoomFactor(Math.max(1.25,2.25/nativeRatio));
      await ready('devicePixelRatio>2');
      await ready(canvasFollowsContent);
    }finally{win.webContents.setZoomFactor(1);}
    await ready(`innerWidth===${viewportWidth} && (${canvasFollowsContent})`);
    const arraySelectorState=await js(librarySelection);
    const dockedArrayWidth=await js("document.getElementById('array').getBoundingClientRect().width");
    await setMode('overlay');
    await ready(`${modeValue}==='overlay' && document.getElementById('array').getBoundingClientRect().width>${dockedArrayWidth} && (${canvasFollowsContent})`);
    assert.equal(await js(librarySelection),arraySelectorState,'ARRAY lost Journal selection when mode changed');
    await capture('library-array-overlay');
    await setMode('docked');
    await ready(`document.getElementById('array').getBoundingClientRect().width===${dockedArrayWidth} && (${canvasFollowsContent})`);
    await capture('library-array-docked');
    const beforeArrayTuning=apiMutations.length,arrayWorkspaceReads=workspaceReads();
    const heightId='array.height',height=visualValue(heightId);
    const stageHeight="Math.round(document.getElementById('library-array').getBoundingClientRect().height)";
    const autoHeight=await js(stageHeight);
    await clickInspector('edit');
    await selectComponent('stage');
    await highlightMatches('#library-array');
    let savedArrayHeight;
    await withChromiumInput(async cdp=>{
      await realDrag(cdp,'#debug-bottom',async move=>{
        await move(0,-18);
        await ready(`${stageHeight}<${autoHeight}`);
        await move(0,-36);
      });
      await ready(`${stageHeight}<${autoHeight-18}`);
      savedArrayHeight=await js(stageHeight);
      await clickInspector('undo');
      await ready(`${height}==='Auto' && ${stageHeight}===${autoHeight}`);
      await clickInspector('redo');
      await ready(`${stageHeight}===${savedArrayHeight}`);
      await js("visualDebug.update({'array.minSlots':1})");
      const slotsId='array.maxSlots',shelf="document.getElementById('group-number').textContent";
      const before=await js(shelf);
      await js(`document.querySelector(${JSON.stringify(visualInput(slotsId))}).scrollIntoView({block:'nearest'})`);
      await inspectorNumber(cdp,slotsId,'1');
      assert.equal(await js(shelf),before,'ARRAY reallocated shelves during a continuous edit');
      await js(`document.querySelector(${JSON.stringify(visualInput(slotsId))}).blur()`);
      await ready(`${shelf}!==${JSON.stringify(before)}`);
      await clickInspector('undo');
      await ready(`${shelf}===${JSON.stringify(before)}`);
    });
    await selectComponent('count');
    await highlightMatches('.selection-count');
    await check((_navigate,drag)=>{
      const widget=document.querySelector('.array-widget-handle[data-widget="count"]'),point=widget.getBoundingClientRect();
      drag(widget,{x:point.x+5,y:point.y+5},{x:point.x+25,y:point.y-15});
    });
    await ready(`${visualValue('array.positions.count')}!=='Auto'`);
    await clickInspector('save');
    await clickInspector('preview');
    await click('#open-journal-more');
    await ready(`${inspectionOpen} && (${replayUnavailable})`);
    assert.match(await js("document.getElementById('developer-inspector-replay-status').textContent"),/reduced motion/i);
    await click('#back');
    await ready("document.getElementById('journal-view').hidden");
    await click(gridSelector);
    await navigate('workspace');
    assert.equal(await js("document.getElementById('selected-view').getBoundingClientRect().height"),await js("document.getElementById('allfold-pane').getBoundingClientRect().height"),'ARRAY height affected Workspace');
    if(apiMutations.length!==beforeArrayTuning)throw Error('ARRAY visual actions sent a business write');
    if(workspaceReads()!==arrayWorkspaceReads)throw Error('ARRAY visual actions reread Workspace');
    await verifyVisualExchange();
    await navigate('discover');
    await capture('workflows-discover');
    await js("document.querySelector('#s-providers [data-provider=crossref]').click(),document.getElementById('s-provider-heading').scrollIntoView({block:'start'})");
    await capture('workflows-provider');
    const integratedSummary={availability:'available',provider:'integrated',status:'incomplete',
      outcome:'COMPLETED_WITH_ERRORS',coverage_status:'partial',created_papers:2,existing_papers:1,
      finished_at:'2026-11-07T01:00:00Z',resolved_date_range:{from_date:'2026-01-01',to_date:'2026-03-31'},
      journals:[],statistics:{integrated_candidates:3,integrated_deduplicated:3,conflicts:1,identity_targets:2,identity_requests:3,collection_admitted:2,collection_registration_failed:1},
      issues:[{category:'discovery',severity:'error',message:'pubmed / Synthetic Journal: request failed'}],
      details:{provider_runs:[
        {provider:'openalex',source:'Synthetic Journal',status:'complete',candidates:3,retained:3,limitations:[]},
        {provider:'pubmed',source:'Synthetic Journal',status:'failed',candidates:0,retained:0,limitations:['request failed']}]}};
    run.latest_result=integratedSummary;
    await js("window.uiRunPage.refresh()");
    await check(()=>{
      const root=document.querySelector('#s-run-records .s-run-record');
      root.querySelector('details').open=true;
      const text=root.innerText;
      for(const expected of ['完成，检索不完整','2 new papers','1 already saved','Provider Details','Candidates','Distinct Papers','Paper collection','Identity targets','Identity HTTP requests','Collection admitted','Registration failed','Identity conflicts','openalex','pubmed','request failed','检索'])if(!text.includes(expected))throw Error('Missing Integrated result: '+expected);
      if(/Source Resolution|OpenAlex records/.test(text) || root.querySelector('.s-run-coverage'))throw Error('Obsolete OpenAlex result surface');
      const content=document.getElementById('workflows-content');
      if(content.scrollWidth>content.clientWidth+1)throw Error('Run result overflows constrained content');
    });
    await js("document.getElementById('s-run-records').scrollIntoView({block:'start'})");
    await capture('run-results-partial');
    await js("document.querySelector('#s-run-records .s-run-provider-details').scrollIntoView({block:'start'})");
    await capture('run-results-partial-details');
    for(const [status,retrieval,outcome] of [
      ['completed','complete','COMPLETED'],['completed','empty','COMPLETED'],
      ['failed','failed','FAILED'],['cancelled','cancelled','CANCELLED'],
      ['capture_issues','complete','COMPLETED_WITH_ERRORS'],
      ['completed_with_notices','complete','COMPLETED_WITH_WARNINGS']]){
      const hasHits=['complete','partial'].includes(retrieval);
      run.latest_result={...integratedSummary,status,outcome,coverage_status:retrieval,
        created_papers:hasHits?2:0,existing_papers:hasHits?1:0,
        statistics:{integrated_candidates:hasHits?6:0,integrated_deduplicated:hasHits?3:0},
        issues:status==='capture_issues'?[{category:'write',severity:'error',message:'Synthetic Paper creation failed'}]:
          status==='completed_with_notices'?[{category:'snapshot_write',severity:'warning',message:'Synthetic snapshot unavailable'}]:[],
        details:{provider_runs:integratedSummary.details.provider_runs.map(row=>({...row,
          status:retrieval,candidates:hasHits?3:0,retained:hasHits?3:0,limitations:[]}))}};
      await js('window.uiRunPage.refresh()');
      const rendered=await js("document.querySelector('#s-run-records [data-result-status]').dataset.resultStatus");
      if(rendered!==status)throw Error('Run terminal status changed: '+status+' / '+rendered);
    }
    run.current_result={...integratedSummary,outcome:'COMPLETED_WITH_ERRORS',finished_at:'2026-11-29T12:00:00Z',
      journals:[{key:'0006-341X',name:'Synthetic WoS Journal',status:'hint',records:2,
        identifiers:[{issn:'0006-341X',status:'local_not_listed',records:null}]}],
      statistics:{...integratedSummary.statistics,returned_records:2,eligible_records:1,unmatched_journal_records:1},
      details:{...integratedSummary.details,query_finished:false,search_total:3,
        provider_runs:[{provider:'wos',source:'Synthetic WoS Journal',status:'partial',candidates:3,
          retained:2,created:1,existing:1,limitations:['batch_count_mismatch']},...integratedSummary.details.provider_runs],
        batches:[{first:1,last:3,expected:3,exported:2,eligible:1,complete:false,issues:['batch_count_mismatch']}],
        date_warnings:[{record_number:1,doi:'10.5555/wos',reasons:['PD_PY_year_conflict']}]},
      issues:[{category:'snapshot_write',severity:'warning',message:'Synthetic result not saved'}]};
    await js("window.uiRunPage.refresh().then(()=>{document.querySelector('#s-providers [data-provider=wos]').click();})");
    await check(()=>{
      const records=document.getElementById('s-run-records');
      const root=records.querySelector('[data-run-record=current]');
      root.querySelector('.s-run-provider-details').open=true;
      root.querySelector('.s-run-journals details').open=true;
      const text=root.innerText;
      for(const expected of ['Journal Coverage','Synthetic WoS Journal','Export batches','Export 1–3','导出记录数与预期不一致','Publication date hints','出版日期与出版年份不一致','最近结果未保存','Unmatched Journal records','wos','openalex','pubmed'])if(!text.includes(expected))throw Error('Missing unified WoS result: '+expected);
      if(records.querySelectorAll('.s-run-record').length!==2)throw Error('The unsaved Run must appear beside its separate saved predecessor');
    });
    await js("document.getElementById('s-run-records').scrollIntoView({block:'start'})");
    await capture('run-results-wos');
    await js("document.querySelector('#s-run-records .s-run-provider-details').scrollIntoView({block:'start'})");
    await capture('run-results-wos-details');
    run.current_result=null;
    run.latest_result={availability:'unsupported',error:'旧版运行记录，请重新运行生成结果。'};
    await js("window.uiRunPage.refresh()");
    await check(()=>{
      const rows=document.querySelectorAll('#s-run-records .s-run-record');
      if(!rows[0].innerText.includes('旧版运行记录，请重新运行生成结果。'))throw Error('Missing old Integrated rerun prompt');
      if(rows.length!==1)throw Error('Unsupported unified snapshot must not restore a separate legacy result');
    });
    await js("document.getElementById('s-run-records').scrollIntoView({block:'start'})");
    await capture('run-results-unsupported');
    await navigate('settings');
    await capture('settings');
    await ready("window.workspaceRun.available()");
    const pendingWorkspaceSnapshot=new Promise(resolve=>{holdWorkspaceResponse=resolve;});
    businessSocket.change('workspace-structure');
    const releasePendingWorkspace=await pendingWorkspaceSnapshot;
    try{await navigate('library');}finally{releasePendingWorkspace();}
    await navigate('login');
    await js("document.getElementById('login-access').open=true");
    await check(async navigate=>{
      const $=id=>document.getElementById(id);
      if(!$('login-access-settings').contains($('s-institution')))throw Error('Login did not mount the existing Institution controls');
      const institution=document.querySelector('#login-access-settings [data-monitor="institutionName"]');
      if(!institution || institution.getBoundingClientRect().width<120)throw Error('Institution input not operable');
      for(const key of ['productTenant','galeLocation','institutionResource']) {
        if(!$('login-access-settings').querySelector(`[data-monitor="${key}"]`)?.getClientRects().length)
          throw Error('Institution parameter is unavailable: '+key);
      }
    });
    await capture('workflows-login-access');
    await clickInspector('edit');
    await verifyViewportAndContent('#workflows-content');
    await selectComponent('content');
    await highlightMatches('#workflows-content');
    assert.equal(await js("Array.from(document.getElementById('developer-inspector-component').options,option=>option.value).join('|')"),'|content','Workflows reported nonexistent layout components');
    await clickInspector('preview');

    await check(async navigate=>{
      const $=id=>document.getElementById(id),assert=(ok,message)=>{if(!ok)throw Error(message);};
      await navigate('discover');
      if(document.querySelectorAll('[data-discovery-provider]').length!==3)throw Error('Integrated Provider choices missing');
      if(!document.querySelector('[data-provider="pubmed"]') || !document.querySelector('[data-monitor="pubmedKey"]'))throw Error('PubMed provider or optional credential missing');
      if(document.querySelector('[data-discovery-provider="europe_pmc"]'))throw Error('Europe PMC must remain completion-only');
      if(!document.querySelector('[data-discovery-provider="pubmed"]').checked || !document.querySelector('[data-discovery-provider="openalex"]').checked)throw Error('PubMed/OpenAlex Discovery defaults missing');
      const starts=[...document.querySelectorAll('#s-run [data-run-start]')].filter(node=>!node.hidden && node.getClientRects().length);
      if(starts.length!==1)throw Error('Run must expose one unified selected-source action');
      if(document.querySelector('[data-discovery-provider="wos"]').checked)throw Error('WoS must not become enabled automatically');
      const input=document.querySelector('#s-run [data-monitor="name"]');input.focus();input.value='First autosave';input.dispatchEvent(new Event('input',{bubbles:true}));
      const pending=window.allfoldAutosave.flush();await new Promise(resolve=>setTimeout(resolve,20));
      input.value='Newer autosave';input.dispatchEvent(new Event('input',{bubbles:true}));
      await navigate('settings');await navigate('discover');
      assert(input.value==='Newer autosave','workspace navigation overwrote newer input');
      assert(await pending,'autosave flush failed');assert(input.value==='Newer autosave','late response overwrote newer input');
      assert(await window.allfoldAutosave.flush(),'final autosave did not settle');assert(window.allfoldAutosave.status==='Saved','settled autosave not Saved');
      await navigate('workspace');
    });
    await check(async navigate=>{
      const $=id=>document.getElementById(id),assert=(ok,message)=>{if(!ok)throw Error(message);};
      await navigate('library');
      document.querySelector('#s-journals [data-journal]').click();
      const journalId=document.querySelector('#s-journals [data-current=true]').dataset.journal;
      const settle=async()=>assert(await window.allfoldAutosave.flush(),'Journal autosave failed');
      const verify=async field=>{
        const state=await window.allfoldUI.request('/api/ui/settings');
        return state.values.library.journals.find(journal=>(journal.issn || journal.eissn)===journalId)[field];
      };
      const service=$('s-journal-service');service.value='svc_fixture';service.dispatchEvent(new Event('change',{bubbles:true}));await settle();
      $('s-journal-group').value='group:Group 3';$('s-journal-group').dispatchEvent(new Event('change',{bubbles:true}));await settle();
      assert(await verify('group')==='Group 3','Journal association after autosave was lost');
      $('s-journal-service').value='';$('s-journal-service').dispatchEvent(new Event('change',{bubbles:true}));await settle();
      assert(!await verify('access_service_id'),'repeated Journal Service edit did not persist');
      const access=document.querySelector('[data-sidebar-trigger=access]');
      if(access.getAttribute('aria-expanded')!=='true')access.click();
      document.querySelector('#s-entities [data-entity=svc_fixture]').click();$('s-edit-entity').click();
      const url=document.querySelector('[data-service-field=url]');
      for(const value of ['https://example.test/first','https://example.test/second']){
        url.value=value;url.dispatchEvent(new Event('input',{bubbles:true}));await settle();
        assert(document.querySelector('[data-service-field=url]')===url,'ordinary save remounted the Service editor');
        assert((await window.allfoldUI.request('/api/ui/settings')).values.library.access_services[0].access_url===value,'repeated Service URL edit did not persist');
      }
      $('s-new-entity').click();
    });
    await ready("document.getElementById('s-dialog').open && !!document.getElementById('s-new-service-catalog')");
    const serviceAutosave=new Promise(resolve=>{holdServiceAutosave=resolve;});
    await check(()=>{
      const $=id=>document.getElementById(id),assert=(ok,message)=>{if(!ok)throw Error(message);};
      const resources=$('s-new-service-catalog');
      assert([...resources.options].some(item=>item.value==='First Catalog Product'),'New Service did not show the CARSI directory');
      assert($('s-new-service-url').closest('label').hidden,'CARSI creation offered a free-form URL');
      resources.value='First Catalog Product';
      $('s-dialog-actions').lastElementChild.click();
    });
    const finishServiceAutosave=await serviceAutosave;
    await ready("!document.getElementById('s-dialog').open");
    await js("document.getElementById('s-new-entity').click()");
    await ready("document.getElementById('s-dialog').open && !!document.getElementById('s-new-service-catalog')");
    finishServiceAutosave();
    await ready("window.allfoldAutosave.status==='Saved'");
    await js("document.getElementById('s-new-service-catalog').value='Matched Catalog Product',document.querySelector('#s-dialog-actions .s-primary').click()");
    await ready("!document.getElementById('s-dialog').open && window.allfoldAutosave.status==='Saved'");
    if(!carsiResources.every(resource=>settings.values.library.access_services.some(service=>
      service.name===resource.production && service.access_url===resource.url)))throw Error('Autosave normalization lost a concurrent New Service action');
    await ready("document.querySelector('[data-service-field=url]')?.readOnly");
    await navigate('library');
    await js("document.querySelector('#s-entities [data-entity=all]').click()");
    await js("document.querySelector('#s-journals [data-journal]').click()");
    const chosenJournal=await js("document.querySelector('#s-journals [data-current=true]').dataset.journal");
    const openService="Array.from(document.querySelectorAll('#s-journal-file button')).find(button=>button.textContent==='Discover / choose Service').click()";
    const discover="Array.from(document.querySelectorAll('#s-dialog-actions button')).find(button=>button.textContent==='Discover GOKB').click()";
    const saveService="document.querySelector('#s-dialog-actions .s-primary').click()";
    const queryCount=()=>apiRequests.filter(route=>route===`/api/ui/library/journals/${chosenJournal}/resolve`).length;
    await js(openService);
    await ready("document.getElementById('s-dialog').open && !!document.getElementById('s-resource-catalog')");
    await js(discover);
    await ready("document.getElementById('s-resource-catalog').value==='Matched Catalog Product'");
    await js(saveService);
    await ready("!document.getElementById('s-dialog').open && document.getElementById('s-journal-service').selectedOptions[0]?.textContent==='Matched Catalog Product'");
    if(queryCount()!==1)throw Error('Saving the discovered selection repeated the GOKB query');
    const inFlightGokb=new Promise(resolve=>{holdGokbResponse=resolve;});
    await js(openService);
    await ready("document.getElementById('s-dialog').open && !!document.getElementById('s-resource-catalog')");
    await js(discover);
    const finishGokb=await inFlightGokb;
    await js("document.getElementById('s-resource-catalog').value='First Catalog Product'");
    finishGokb();
    await ready("!document.getElementById('s-resource-evidence').hidden");
    if(await js("document.getElementById('s-resource-catalog').value")!=='First Catalog Product')
      throw Error('GOKB replaced the choice made while it was querying');
    await js("document.querySelector('#s-dialog-actions button').click()");
    await ready("!document.getElementById('s-dialog').open");
    gokbUnavailable=true;
    await js(openService);
    await ready("document.getElementById('s-dialog').open && !!document.getElementById('s-resource-catalog')");
    await js(discover);
    await ready("document.getElementById('s-resource-status').textContent==='Fixture GOKB is offline'");
    await js("document.getElementById('s-resource-catalog').value='First Catalog Product'");
    await js(saveService);
    await ready("!document.getElementById('s-dialog').open && document.getElementById('s-journal-service').selectedOptions[0]?.textContent==='First Catalog Product'");
    if(queryCount()!==3)throw Error('Manual CARSI selection repeated the failed GOKB query');
    await navigate('workspace');
    rejectAutosave=true;
    await check(async()=>{
      const input=document.querySelector('[data-monitor="name"]');input.value='Recover ordinary draft';input.dispatchEvent(new Event('input',{bubbles:true}));
      const secret=document.querySelector('[data-monitor="openalexKey"]');secret.value='synthetic-secret-not-for-recovery';secret.dispatchEvent(new Event('input',{bubbles:true}));
      const workspace=document.querySelector('[data-monitor="workspace"]');workspace.value='unsaved-high-impact-path';workspace.dispatchEvent(new Event('input',{bubbles:true}));
      const raw=localStorage.getItem('allfold.library-settings-draft:/fixture/monitor.yaml');
      if(!raw || raw.includes('synthetic-secret') || raw.includes('unsaved-high-impact-path'))throw Error('recovery contains explicit secret or Workspace change');
    });
    await win.webContents.executeJavaScript('void 0',true);
    win.webContents.once('will-prevent-unload',event=>event.preventDefault());
    await win.webContents.reload();
    await ready("window.allfoldAutosave && document.querySelector('[data-monitor=name]').value==='Recover ordinary draft'");
    await check(()=>{
      if(document.querySelector('[data-monitor="openalexKey"]').value==='synthetic-secret-not-for-recovery')throw Error('secret restored from ordinary draft');
      if(document.querySelector('[data-monitor="workspace"]').value!=='workspace')throw Error('unconfirmed Workspace restored');
      if(!window.allfoldAutosave.dirty || window.allfoldAutosave.status==='Saved')throw Error('restored unsaved draft reported Saved');
    });
    rejectAutosave=false;
    await check(async()=>{if(!await window.allfoldAutosave.flush())throw Error('recovered draft did not save');});
    await ready("window.uiWorkspace?.ready() && !document.getElementById('list-candidates').disabled");
    await navigate('workspace');
    await js("document.querySelector('#list-view [data-sidebar-trigger=info]').click()");
    await js(`(()=>{
      const $=id=>document.getElementById(id),panel=$('developer-inspector');
      if(!window.visualDebug.enabled || window.visualDebug.values('array').height!==${savedArrayHeight})throw Error('Reload restored an unsaved Array height or lost Developer Mode');
      if(panel.hidden)$('developer-inspector-open').click();
      if(document.querySelector('[data-visual-value="workbench.sidebarPreferredWidth"]').value!=='440' || $('developer-inspector-status').textContent!=='Saved')throw Error('Reload lost the saved visual snapshot');
      if(!$('developer-inspector-undo').disabled || !$('developer-inspector-redo').disabled)throw Error('Reload retained history from the previous session');
      $('run-view').show();
    })()`);
    const inspectorSuspended="document.getElementById('developer-inspector').hidden && document.getElementById('developer-inspector-open').disabled";
    await ready(inspectorSuspended);
    await js("document.getElementById('run-view').close()");
    await ready("!document.getElementById('developer-inspector').hidden");
    await js("document.getElementById('history-dialog').showModal()");
    await ready(inspectorSuspended);
    await js("document.getElementById('history-dialog').close()");
    await ready("!document.getElementById('developer-inspector').hidden");
    // Browser is a separate full view; this fixture has no native page Session.
    await verifyViewportAndContent('#list-content');
    await js(`window.beforeBrowserMeasurements=[${measurement('content')},${measurement('sidebarMode')},${measurement('rightSidebarWidth')}]`);
    await js("window.allfoldWorkbench.show()");
    await ready("!document.getElementById('developer-inspector').hidden && document.getElementById('developer-inspector-context').textContent==='Browser'");
    await verifyViewportAndContent('#browser-pane .workspace-content');
    await ready(`${measurement('leftSidebarWidth')}==='300 px' && document.querySelector('[data-visual-measurement=rightSidebarWidth]').parentElement.hidden`);
    await js("window.allfoldWorkbench.hide()");
    await ready("!document.getElementById('developer-inspector').hidden");
    await ready(`[${measurement('content')},${measurement('sidebarMode')},${measurement('rightSidebarWidth')}].every((value,index)=>value===beforeBrowserMeasurements[index])`);
    await navigate('workspace');
    await js("window.workspaceList.openPaper('paper-1')");
    await ready("document.getElementById('paper-detail').dataset.paperId==='paper-1'");
    await check(()=>{
      const dates=[...document.querySelectorAll('#paper-dates dd')].map(node=>node.textContent).join('|');
      if(dates!=='2025-12-31 · 2026-02 · 2026-03-13|—')throw Error('Reader ordinary dates differ: '+dates);
      if(document.querySelector('[data-enrich]') || document.getElementById('keep-paper') || document.querySelector('[data-workflow="kept"]'))throw Error('Retired business action remains executable');
    });
    await ready("!document.getElementById('reject-paper').disabled");
    const pendingReject=new Promise(resolve=>{holdPaperActionResponse=resolve;});
    await js("document.getElementById('reject-paper').click()");
    const releaseReject=await pendingReject;
    await js("allfoldUI.request('/api/papers/paper-1/fields')");
    releaseReject();
    await ready("!window.workspaceReader.ids('candidates').includes('paper-1') && window.workspaceReader.ids('trash').includes('paper-1')");
    await js("document.getElementById('list-trash').click()");
    await ready("document.getElementById('paper-detail').dataset.paperId==='paper-1' && !document.getElementById('restore-paper').disabled");
    await js("document.getElementById('restore-paper').click()");
    await ready("window.workspaceReader.ids('candidates','0000-0000').includes('paper-1') && !window.workspaceReader.ids('trash').includes('paper-1')");
    await js("document.getElementById('list-candidates').click(),window.workspaceList.openPaper('paper-0')");
    await ready("document.getElementById('paper-detail').dataset.paperId==='paper-0' && !document.getElementById('reject-paper').disabled");
    await js("document.getElementById('reject-paper').click()");
    await ready("window.workspaceReader.ids('trash').includes('paper-0')");
    await js("document.getElementById('list-trash').click(),window.workspaceList.openPaper('paper-0')");
    await ready("!document.getElementById('clear-paper-metadata').disabled");
    await js("document.getElementById('clear-paper-metadata').click()");
    await ready("document.getElementById('view-paper-title').textContent==='openalex: W123' && document.getElementById('paper-dev-tools').hidden");
    await check(()=>{
      if(document.getElementById('paper-source').textContent!=='Unknown')throw Error('Missing bibliography displayed a Workspace filter value');
      if(document.getElementById('paper-date-evidence').children.length || [...document.querySelectorAll('#paper-dates dd')].some(node=>node.textContent!=='—'))throw Error('Cleared metadata reappeared');
    });
    for(const id of ['paper-8','paper-9']){
      await js(`document.getElementById('list-candidates').click(),window.workspaceList.openPaper('${id}')`);
      await ready(`document.getElementById('paper-detail').dataset.paperId==='${id}' && !document.getElementById('reject-paper').disabled`);
      await js("document.getElementById('reject-paper').click()");
      await ready(`window.workspaceReader.ids('trash').includes('${id}')`);
    }
    await navigate('library');
    await chooseGridJournal('0004-0000');
    assert.equal(await js(librarySelection),'0004-0000','Processing the last Candidate hid its followed Journal');
    await navigate('workspace');
    await js("window.uiWorkspace.refresh()");
    await js("document.getElementById('list-trash').click(),window.workspaceList.openPaper('paper-9')");
    await ready("document.getElementById('paper-detail').dataset.paperId==='paper-9' && !document.getElementById('restore-paper').disabled");
    await js("document.getElementById('restore-paper').click()");
    await ready("window.workspaceReader.ids('candidates','0004-0000').includes('paper-9')");
    await ready(`${workspaceSelection}==='paper-9' && window.workspaceReader.entry('paper-9').sourceKey==='0004-0000'`);
    await ready("!document.getElementById('reject-paper').disabled");
    await js("document.getElementById('reject-paper').click()");
    await ready("window.workspaceReader.ids('trash').includes('paper-9')");
    await js("document.getElementById('list-trash').click(),window.workspaceList.openPaper('paper-9')");
    await ready("!document.getElementById('clear-paper-metadata').disabled");
    await js("document.getElementById('clear-paper-metadata').click()");
    await ready("window.workspaceReader.ids('trash').includes('paper-9') && window.workspaceReader.entry('paper-9').paper.metadata_present===false");
    assert.equal(await js("window.workspaceReader.entry('paper-9').sourceKey"),'unassigned','Clearing metadata retained the former source match');
    if(apiRequests.some(route=>route.includes('/preprint-lookup/')))throw Error('Reader lifecycle called a retired query API');
    if(rendererErrors.length)throw Error('Renderer errors: '+rendererErrors.join(' | '));
    console.log('LAYOUT DOM PASS');
  }catch(error){console.error(error.stack);process.exitCode=1;}
  finally {ipcMain.removeHandler('layout:cas-status');win?.destroy();businessSocket.disconnect();server.close();fs.rmSync(temp,{recursive:true,force:true});app.exit(process.exitCode || 0);}
});
