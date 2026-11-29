'use strict';

// Presentation state shared by the Inspector and its existing component controls.
window.visualDebug=(()=>{
  const layout=window.allfoldLayoutModel;
  const developerModeKey='inbox-rhine.developer-mode';
  const snapshotKey='allfold.developer-snapshot',snapshotVersion=1;
  const layoutKey='allfold.workbench-layout',legacyArchiveKey='inbox-rhine.archive-debug';
  const sidebarId='workbench.sidebarPreferredWidth',liftId='archive.liftEndMs',totalId='archive.totalDurationMs';
  const workbenchLabels={railWidth:'Rail width',flyoutPreferredWidth:'Flyout preferred width',sidebarPreferredWidth:'Sidebar preferred width'};
  const number=(name,label,defaultValue,unit,min,max)=>Object.freeze({
    id:'archive.'+name,name,label,defaultValue,type:'number',unit,min,max,step:1,
  });
  const dimension=(name,label)=>Object.freeze({
    id:'archive.'+name,name,label,defaultValue:null,type:'dimension',unit:'px',min:0,
  });
  const position=(name,label)=>Object.freeze({
    id:'archive.positions.'+name,name,label,defaultValue:null,type:'position',unit:'relative',min:0,max:1,
  });
  const group=(label,parameters)=>Object.freeze({label,parameters:Object.freeze(parameters)});
  const groups=Object.freeze({
    workbench:group('Workbench Layout',Object.entries(layout.defaults).map(([name,defaultValue])=>Object.freeze({
      id:'workbench.'+name,name,label:workbenchLabels[name],defaultValue,type:'number',unit:'px',
      min:layout.limits[name][0],max:layout.limits[name][1],step:1,
    }))),
    archive:group('Archive',[
      number('shelfCapacity','Slots per shelf',15,'',1),
      dimension('paneWidth','Pane width'),dimension('readerPaneWidth','Reader pane width'),dimension('height','Height'),
      number('liftEndMs','Lift end',180,'ms',50,1000),
      number('totalDurationMs','Total duration',600,'ms',51,3000),
      number('panelShift','Panel shift',12,'px',0,80),
    ]),
    archivePositions:group('Archive positions',[
      position('count','Count'),position('ruler','Ruler'),position('group','Group'),
      position('inspectionHeading','Inspection heading'),position('inspectionBack','Inspection back'),
      position('inspectionActions','Inspection actions'),
    ]),
  });
  const parameters=Object.values(groups).flatMap(({parameters})=>parameters);
  const definitions=new Map(parameters.map(parameter=>[parameter.id,parameter]));
  const subscribers={workbench:new Set(),archive:new Set(),status:new Set()};
  let enabled=false,sidebarPreference,working={},saved={},effective,preserveLegacyLayout=false;
  let snapshotError='',preferenceError='';

  function validate(parameter,value) {
    const {id,name,type,min,max}=parameter;
    if(id.startsWith('workbench.'))return layout.validateTarget(name,value);
    if(type==='dimension'){
      if(value===null || (Number.isFinite(value) && value>min))return value;
    }else if(type==='position'){
      if(value===null)return null;
      if(Number.isFinite(value?.x) && Number.isFinite(value?.y)){
        const clamp=coordinate=>Math.max(min,Math.min(max,coordinate));
        return Object.freeze({x:clamp(value.x),y:clamp(value.y)});
      }
    }else if(Number.isSafeInteger(value) && value>=min && (max===undefined || value<=max))return value;
  }
  function sameValue(a,b) {
    if(a===b)return true;
    return Boolean(a && b && typeof a==='object' && typeof b==='object' && a.x===b.x && a.y===b.y);
  }
  function constrainTiming(overrides) {
    const lift=overrides[liftId]??definitions.get(liftId).defaultValue;
    const total=overrides[totalId]??definitions.get(totalId).defaultValue;
    if(total<=lift)overrides[totalId]=lift+1;
    return overrides;
  }
  function validateOverrides(record) {
    const overrides={};
    for(const parameter of parameters){
      const normalized=validate(parameter,record?.[parameter.id]);
      if(normalized!==undefined)overrides[parameter.id]=normalized;
    }
    return overrides;
  }
  function resolve() {
    const workbench={},archive={positions:{}},overrides=enabled?working:{};
    for(const {id,name,type,defaultValue} of parameters){
      const inherited=id===sidebarId?(sidebarPreference??defaultValue):defaultValue;
      const value=Object.hasOwn(overrides,id)?overrides[id]:inherited;
      if(id.startsWith('workbench.'))workbench[name]=value;
      else if(type==='position')archive.positions[name]=value;
      else archive[name]=value;
    }
    Object.freeze(archive.positions);
    return {workbench:Object.freeze(workbench),archive:Object.freeze(archive)};
  }
  function resolvedValue(values,parameter) {
    if(parameter.id.startsWith('workbench.'))return values.workbench[parameter.name];
    if(parameter.type==='position')return values.archive.positions[parameter.name];
    return values.archive[parameter.name];
  }
  function status() {
    return {
      dirty:parameters.some(({id})=>!sameValue(working[id],saved[id])),
      error:[snapshotError,preferenceError].filter(Boolean).join(' · '),
    };
  }
  function publishStatus() {
    for(const callback of subscribers.status)callback(status());
  }
  function publish(touched,phase) {
    const next=resolve(),changed=new Set();
    for(const parameter of parameters)
      if(!sameValue(resolvedValue(effective,parameter),resolvedValue(next,parameter)))changed.add(parameter.id);
    const ids=[...new Set([...touched,...changed])];
    effective=next;
    for(const name of ['workbench','archive']){
      const relevant=ids.filter(id=>id.startsWith(name+'.'));
      if(!relevant.length)continue;
      const event={ids:relevant,phase,changed:relevant.some(id=>changed.has(id))};
      for(const callback of subscribers[name])callback(event);
    }
    publishStatus();
  }

  function readRecord(key) {
    let raw;
    try{raw=localStorage.getItem(key);}
    catch{return {unavailable:true};}
    if(raw===null)return {};
    try{return {present:true,value:JSON.parse(raw)};}
    catch{return {present:true};}
  }
  function writeSnapshot(overrides) {
    localStorage.setItem(snapshotKey,JSON.stringify({version:snapshotVersion,overrides}));
    preserveLegacyLayout=false;
  }
  function migrate(layoutRecord,archiveRecord) {
    const legacy={};
    for(const parameter of parameters){
      const {id,name,type}=parameter;
      if(id===sidebarId)continue;
      if(id.startsWith('workbench.'))legacy[id]=layoutRecord?.[name];
      else if(type==='position')legacy[id]=archiveRecord?.positions?.[name];
      else legacy[id]=archiveRecord?.[name];
    }
    const migrated=constrainTiming(validateOverrides(legacy));
    for(const {id,defaultValue} of parameters)if(sameValue(migrated[id],defaultValue))delete migrated[id];
    return migrated;
  }
  function load() {
    try{enabled=localStorage.getItem(developerModeKey)==='true';}catch{}
    const legacyLayout=readRecord(layoutKey);
    sidebarPreference=layout.validateTarget('sidebarPreferredWidth',legacyLayout.value?.sidebarPreferredWidth);
    if(legacyLayout.unavailable)preferenceError='无法读取 Sidebar 偏好';
    const snapshot=readRecord(snapshotKey);
    preserveLegacyLayout=!snapshot.present && Boolean(legacyLayout.present || legacyLayout.unavailable);
    if(snapshot.unavailable){snapshotError='无法读取开发快照';return;}
    if(snapshot.present){
      const record=snapshot.value;
      if(record?.version!==snapshotVersion || !record.overrides || typeof record.overrides!=='object' || Array.isArray(record.overrides)){
        snapshotError='开发快照格式无效';
        return;
      }
      working=saved=constrainTiming(validateOverrides(record.overrides));
      return;
    }
    const legacyArchive=readRecord(legacyArchiveKey);
    working=migrate(legacyLayout.value,legacyArchive.value);
    if(legacyLayout.unavailable || legacyArchive.unavailable){snapshotError='旧版开发参数未持久化';return;}
    if(!legacyLayout.present && !legacyArchive.present)return;
    try{writeSnapshot(working);saved=working;}
    catch{snapshotError='旧版开发参数未持久化';}
  }
  load();
  effective=resolve();

  function update(patch,phase='finish') {
    if(!enabled || !patch || typeof patch!=='object')return false;
    const ids=Object.keys(patch);
    const overrides=validateOverrides(patch);
    if(ids.some(id=>!Object.hasOwn(overrides,id)))return false;
    working=constrainTiming({...working,...overrides});
    publish(ids,phase);
    return true;
  }
  function setSidebarPreference(value,phase='finish') {
    const preferred=validate(definitions.get(sidebarId),value);
    if(enabled || preferred===undefined)return false;
    sidebarPreference=preferred;
    if(phase==='finish'){
      const legacy=preserveLegacyLayout?readRecord(layoutKey):{};
      preferenceError='Sidebar 偏好保存失败';
      // Preserve pending migration fields even when the original read failed.
      if(!legacy.unavailable){
        const {value}=legacy;
        const retained=value && typeof value==='object' && !Array.isArray(value)?value:{};
        try{
          localStorage.setItem(layoutKey,JSON.stringify({...retained,sidebarPreferredWidth:preferred}));
          preferenceError='';
        }catch{}
      }
    }
    publish([sidebarId],phase);
    return true;
  }
  return Object.freeze({
    developerModeKey,groups,status,update,setSidebarPreference,
    get enabled(){return enabled;},
    setEnabled(next) {
      if(enabled===next)return;
      enabled=next;
      publish(Object.keys(working),'finish');
    },
    values:group=>effective[group],
    minimum:id=>id===totalId?effective.archive.liftEndMs+1:definitions.get(id)?.min,
    hasOverride:id=>Object.hasOwn(working,id),
    subscribe(group,callback) {
      subscribers[group].add(callback);
      return ()=>subscribers[group].delete(callback);
    },
    finish(ids) {
      if(enabled)publish(ids.filter(id=>definitions.has(id)),'finish');
    },
    save() {
      if(!enabled)return false;
      try{writeSnapshot(working);saved=working;snapshotError='';}
      catch{snapshotError='开发快照保存失败';}
      publishStatus();
      return !snapshotError;
    },
    revert() {
      if(!enabled)return;
      const touched=[...Object.keys(working),...Object.keys(saved)];
      working=saved;
      publish(touched,'finish');
    },
    defaults() {
      if(!enabled)return;
      update(Object.fromEntries(parameters.map(({id,defaultValue})=>[id,defaultValue])));
    },
    inherit(id) {
      if(!enabled || id!==sidebarId || !Object.hasOwn(working,id))return;
      const inherited={...working};
      delete inherited[id];
      working=inherited;
      publish([id],'finish');
    },
  });
})();
