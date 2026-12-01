'use strict';

// Presentation state shared by the Inspector and its existing component controls.
window.visualDebug=(()=>{
  const layout=window.allfoldLayoutModel,appearance=window.allfoldAppearance;
  const developerModeKey='allfold.developer-mode';
  const snapshotKey='allfold.developer-snapshot',snapshotVersion=2;
  const schemaVersion=2,maxExchangeBytes=64*1024;
  const layoutKey='allfold.workbench-layout';
  const widthNames=Object.values(layout.sidebarWidths);
  const liftId='array.liftEndMs',totalId='array.totalDurationMs';
  const minSlotsId='array.minSlots',maxSlotsId='array.maxSlots';
  const workbenchLabels={railWidth:'Rail preferred width',flyoutPreferredWidth:'Left Sidebar preferred width',sidebarPreferredWidth:'Right Sidebar preferred width',sidebarMode:'Sidebar mode'};
  const workbenchParameter=([name,defaultValue])=>{
    const parameter={id:'workbench.'+name,name,label:workbenchLabels[name],defaultValue};
    if(name==='sidebarMode')return Object.freeze({...parameter,type:'enum',options:layout.modes});
    const [min,max]=layout.limits[name];
    return Object.freeze({...parameter,type:'number',unit:'px',min,max,step:1});
  };
  const numberFor=domain=>(name,label,defaultValue,unit,min,max,step=1)=>Object.freeze({
    id:domain+'.'+name,name,label,defaultValue,type:'number',unit,min,max,step,
  });
  const number=numberFor('array'),roomNumber=numberFor('room'),readerNumber=numberFor('reader'),gridNumber=numberFor('grid');
  const dimension=(name,label)=>Object.freeze({
    id:'array.'+name,name,label,defaultValue:null,type:'dimension',unit:'px',min:0,
  });
  const position=(name,label)=>Object.freeze({
    id:'array.positions.'+name,name,label,defaultValue:null,type:'position',unit:'relative',min:0,max:1,
  });
  const group=(label,parameters)=>Object.freeze({label,parameters:Object.freeze(parameters)});
  const groups=Object.freeze({
    workbench:group('Workbench Layout',Object.entries(layout.defaults).map(workbenchParameter)),
    reader:group('Paper Reader',[
      readerNumber('maxWidth','Maximum reading width',720,'px',320,1440),
      readerNumber('gutter','Horizontal margin',24,'px',0,80),
    ]),
    appearance:group('Appearance',appearance.selections.filter(({name})=>!name.startsWith('room'))),
    appearanceColors:group('Palette colors',appearance.colorParameters),
    grid:group('GRID',[
      gridNumber('gap','Cover spacing',16,'px',0,64),
      gridNumber('inset','Side margins',24,'px',0,80),
      gridNumber('sectionGap','Section spacing',24,'px',0,96),
    ]),
    shelves:group('Shelf capacity',[
      number('minSlots','Minimum shelf slots',10,'',1,120),
      number('maxSlots','Maximum shelf slots',30,'',1,120),
    ]),
    array:group('ARRAY',[
      dimension('height','Height'),
      number('caseScale','Base case scale',.54,'×',.2,1.2,.01),
      number('casePitch','Case spacing',1,'',.5,2.5,.05),
      number('shelfPitch','Shelf spacing',4.7,'',2,10,.1),
      number('originX','Ordinary origin X',.37,'',.15,.85,.01),
      number('originBottom','Ordinary origin bottom',87,'px',40,250),
      number('selectedLift','Selected lift',1.35,'',0,4,.05),
      number('shoulderLift','Neighbour lift',1.1,'',0,3,.05),
      number('hoverLift','Hover lift',.5,'',0,2,.05),
      number('inspectionLift','Inspection lift',2.2,'',0,5,.05),
      number('inspectionZoom','Inspection zoom',2.05,'×',1,3,.05),
      number('liftEndMs','Lift end',180,'ms',50,1000),
      number('totalDurationMs','Total duration',600,'ms',51,3000),
    ]),
    arrayPositions:group('ARRAY positions',[
      position('count','Count'),position('ruler','Ruler'),position('group','Group'),
      position('inspectionHeading','Inspection heading'),position('inspectionBack','Inspection back'),
    ]),
    room:group('ROOM',[
      ...appearance.selections.filter(({name})=>name.startsWith('room')),
      roomNumber('waveHeight','Wave height',2.4,'',0,6,.05),
      roomNumber('waveAlong','Along-shelf radius',7,'',.5,20,.1),
      roomNumber('waveAcross','Across-shelf radius',1.3,'',.1,5,.05),
      roomNumber('selectedLift','Selected lift',1.6,'',0,4,.05),
      roomNumber('hoverLift','Hover lift',.6,'',0,2,.05),
      roomNumber('inspectionLift','Inspection lift',.7,'',0,3,.05),
      roomNumber('pressMs','Press duration',180,'ms',50,1000),
      roomNumber('fadeMs','Fade duration',220,'ms',50,2000),
    ]),
  });
  const parameters=Object.values(groups).flatMap(({parameters})=>parameters);
  const layoutParameters=parameters.filter(parameter=>!parameter.id.startsWith('appearance.'));
  const definitions=new Map(parameters.map(parameter=>[parameter.id,parameter]));
  const subscribers={workbench:new Set(),reader:new Set(),array:new Set(),room:new Set(),grid:new Set(),status:new Set()};
  let importPreviews=new WeakMap();
  let enabled=false,working={},saved={},effective;
  const widthPreferences={},savedWidths={},widthSaveErrors=new Set();
  let snapshotError='',preferenceError='';
  const historyLimit=100,undoStack=[],redoStack=[];
  let revision=0,pending=null,continuousOwners=new WeakSet();

  function validate(parameter,value) {
    const {id,name,type,min,max,step}=parameter;
    if(id.startsWith('appearance.'))return appearance.validate(parameter,value);
    if(id.startsWith('workbench.'))return layout.validateTarget(name,value);
    if(type==='dimension'){
      if(value===null || (Number.isFinite(value) && value>min))return value;
    }else if(type==='position'){
      if(value===null)return null;
      if(Number.isFinite(value?.x) && Number.isFinite(value?.y)){
        const clamp=coordinate=>Math.max(min,Math.min(max,coordinate));
        return Object.freeze({x:clamp(value.x),y:clamp(value.y)});
      }
    }else if(Number.isFinite(value) && value>=min && value<=max){
      const steps=(value-min)/step;
      if(Math.abs(steps-Math.round(steps))<1e-8)return value;
    }
  }
  function sameValue(a,b) {
    if(a===b)return true;
    return Boolean(a && b && typeof a==='object' && typeof b==='object' && a.x===b.x && a.y===b.y);
  }
  function inspectionTiming(overrides) {
    const lift=overrides[liftId]??definitions.get(liftId).defaultValue;
    const total=overrides[totalId]??definitions.get(totalId).defaultValue;
    return {lift,total};
  }
  function shelfLimits(overrides) {
    return [minSlotsId,maxSlotsId].map(id=>overrides[id]??definitions.get(id).defaultValue);
  }
  function shelvesValid(overrides) {
    const [min,max]=shelfLimits(overrides);
    return min<=max;
  }
  function constrainArray(overrides) {
    const {lift,total}=inspectionTiming(overrides);
    if(total<=lift)overrides[totalId]=lift+1;
    const [min,max]=shelfLimits(overrides);
    if(min>max){
      if(Object.hasOwn(overrides,minSlotsId))overrides[minSlotsId]=max;
      else overrides[maxSlotsId]=min;
    }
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
  function exportParameters(measurements={}) {
    finish();
    const defaults={},changes={},environment={};
    for(const [id,suggestedValue] of Object.entries(working)){
      const {defaultValue}=definitions.get(id);
      defaults[id]=defaultValue;
      if(!sameValue(defaultValue,suggestedValue))changes[id]={defaultValue,suggestedValue};
    }
    for(const key of ['viewportWidth','viewportHeight','devicePixelRatio','visualViewportScale','contentWidth','contentHeight']){
      const value=measurements[key];
      if(Number.isFinite(value) && value>0)environment[key]=value;
    }
    return {
      schemaVersion,baseline:{applicationVersion:null,buildId:null,defaults},
      overrides:{...working},changes,environment,dirty:status().dirty,
    };
  }
  const isRecord=value=>value!==null && typeof value==='object' && !Array.isArray(value);
  const isPosition=value=>isRecord(value) && Object.keys(value).length===2 &&
    Object.hasOwn(value,'x') && Object.hasOwn(value,'y') && Number.isFinite(value.x) && Number.isFinite(value.y);
  const baselineIdentity=value=>typeof value==='string' && /^[A-Za-z0-9][A-Za-z0-9._+-]{0,79}$/.test(value)?value:null;

  function previewImport(text) {
    if(typeof text!=='string')throw Error('Select a JSON visual parameters file.');
    if(text.length>maxExchangeBytes || new TextEncoder().encode(text).byteLength>maxExchangeBytes)
      throw Error('Visual parameters file exceeds 64 KiB.');
    let file;
    try{file=JSON.parse(text);}
    catch{throw Error('Visual parameters file contains invalid JSON.');}
    if(!isRecord(file))throw Error('Visual parameters file must be a JSON object.');
    if(file.schemaVersion!==schemaVersion)throw Error('Unsupported visual parameters schemaVersion.');
    if(!isRecord(file.overrides))throw Error('Visual parameters overrides must be a JSON object.');

    const overrides={},applied=[],skipped=[];
    for(const [id,value] of Object.entries(file.overrides)){
      const parameter=definitions.get(id);
      if(!parameter){skipped.push(id);continue;}
      const normalized=validate(parameter,value);
      if(normalized===undefined || (parameter.type!=='color' && !sameValue(value,normalized)) ||
        (parameter.type==='position' && value!==null && !isPosition(value))){
        throw Error(`Invalid value for ${id}. Use the current type, range and step.`);
      }
      overrides[id]=normalized;
      applied.push({id,value:normalized});
    }
    const {lift,total}=inspectionTiming(overrides);
    if(total<=lift)throw Error(`${totalId} must be greater than ${liftId}.`);
    if(!shelvesValid(overrides))throw Error(`${minSlotsId} must be at most ${maxSlotsId}.`);
    const removed=Object.entries(working).filter(([id])=>!Object.hasOwn(overrides,id)).map(([id,value])=>({id,value}));

    const baseline=isRecord(file.baseline)?file.baseline:{};
    const baselineChanges=[];
    if(isRecord(baseline.defaults)){
      for(const parameter of parameters){
        const {id,type,defaultValue:currentDefault}=parameter;
        const supplied=baseline.defaults[id];
        const choice=type==='enum' || type==='color';
        const exportedDefault=choice?validate(parameter,supplied):supplied;
        const comparable=choice?exportedDefault!==undefined:
          (type!=='number' && exportedDefault===null) || (type==='position'?isPosition(exportedDefault):Number.isFinite(exportedDefault));
        if(comparable && !sameValue(exportedDefault,currentDefault))baselineChanges.push({id,exportedDefault,currentDefault});
      }
    }
    const preview={applied,removed,skipped,baselineChanges,baseline:{
      applicationVersion:baselineIdentity(baseline.applicationVersion),buildId:baselineIdentity(baseline.buildId),
    }};
    importPreviews.set(preview,{overrides,revision});
    return preview;
  }
  function applyImport(preview) {
    const candidate=importPreviews.get(preview);
    if(!enabled || !candidate || candidate.revision!==revision)return false;
    importPreviews.delete(preview);
    return replaceOverrides(candidate.overrides);
  }
  function resolve() {
    const values={workbench:{},reader:{},array:{positions:{}},room:{},grid:{}},overrides=enabled?working:{};
    for(const {id,name,type,defaultValue} of layoutParameters){
      const domain=id.split('.')[0];
      const inherited=domain==='workbench'?(widthPreferences[name]??defaultValue):defaultValue;
      const value=Object.hasOwn(overrides,id)?overrides[id]:inherited;
      if(type==='position')values.array.positions[name]=value;
      else values[domain][name]=value;
    }
    Object.freeze(values.array.positions);
    for(const domain of Object.values(values))Object.freeze(domain);
    return values;
  }
  function resolvedValue(values,parameter) {
    if(parameter.type==='position')return values.array.positions[parameter.name];
    return values[parameter.id.split('.')[0]][parameter.name];
  }
  function status() {
    const pendingChange=pending && changedIds(pending.before,working).length>0;
    return {
      dirty:changedIds(working,saved).length>0,
      canUndo:undoStack.length>0 || Boolean(pendingChange),
      canRedo:redoStack.length>0 && !pendingChange,
      error:[snapshotError,preferenceError,widthSaveErrors.size?'Sidebar 偏好保存失败':''].filter(Boolean).join(' · '),
    };
  }
  function publishStatus() {
    for(const callback of subscribers.status)callback(status());
  }
  function publish(touched,phase) {
    const next=resolve(),changed=new Set();
    for(const parameter of layoutParameters)
      if(!sameValue(resolvedValue(effective,parameter),resolvedValue(next,parameter)))changed.add(parameter.id);
    const ids=[...new Set([...touched,...changed])];
    effective=next;
    if(touched.some(id=>id.startsWith('appearance.')))appearance.setOverrides(enabled?working:{});
    for(const name of Object.keys(effective)){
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
  }
  function load() {
    try{enabled=localStorage.getItem(developerModeKey)==='true';}catch{}
    const widths=readRecord(layoutKey);
    for(const name of widthNames){
      const value=layout.validateTarget(name,widths.value?.[name]);
      if(value!==undefined)widthPreferences[name]=savedWidths[name]=value;
    }
    if(widths.unavailable)preferenceError='无法读取 Sidebar 偏好';
    const snapshot=readRecord(snapshotKey);
    if(snapshot.unavailable){snapshotError='无法读取开发快照';return;}
    if(!snapshot.present)return;
    const record=snapshot.value;
    if(record?.version===1){
      try{localStorage.removeItem(snapshotKey);}catch{snapshotError='无法清除旧开发快照';}
      return;
    }
    if(record?.version!==snapshotVersion || !isRecord(record.overrides)){
      snapshotError='开发快照格式无效';
      return;
    }
    working=saved=constrainArray(validateOverrides(record.overrides));
  }
  load();
  effective=resolve();
  if(enabled)appearance.setOverrides(working);

  function changedIds(before,after) {
    return before===after?[]:parameters.flatMap(({id})=>sameValue(before[id],after[id])?[]:[id]);
  }
  function setWorking(next) {
    const ids=changedIds(working,next);
    if(ids.length){working=next;revision++;}
    return ids;
  }
  function remember(before) {
    undoStack.push(before);
    if(undoStack.length>historyLimit)undoStack.shift();
    redoStack.length=0;
  }
  function begin() {
    if(!enabled)return;
    const owner={};
    continuousOwners.add(owner);
    return owner;
  }
  function commitPending() {
    if(!pending)return [];
    const {owner,before,ids}=pending;
    pending=null;
    continuousOwners.delete(owner);
    if(changedIds(before,working).length)remember(before);
    return [...ids];
  }
  function endOperations() {
    continuousOwners=new WeakSet();
    return commitPending();
  }
  function finish(ids,owner) {
    if(ids!==undefined){
      continuousOwners.delete(owner);
      if(!pending || pending.owner!==owner || (owner===undefined && !ids.some(id=>pending.ids.has(id))))return;
    }
    const touched=ids===undefined?endOperations():commitPending();
    if(touched.length)publish(touched,'finish');
  }
  function replaceOverrides(next) {
    if(!enabled)return false;
    const touched=endOperations();
    const before=working,ids=setWorking(next);
    if(ids.length)remember(before);
    if(touched.length || ids.length)publish([...touched,...ids],'finish');
    return true;
  }
  function moveHistory(from,to) {
    if(!enabled)return false;
    const touched=endOperations();
    const next=from.pop();
    if(next)to.push(working);
    const ids=next?setWorking(next):[];
    if(touched.length || ids.length)publish([...touched,...ids],'finish');
    return Boolean(next);
  }
  function update(patch,phase='finish',owner) {
    if(!enabled || !patch || typeof patch!=='object')return false;
    const ids=Object.keys(patch);
    const overrides=validateOverrides(patch);
    if(ids.some(id=>!Object.hasOwn(overrides,id)))return false;
    if(phase==='input' && owner!==undefined && !continuousOwners.has(owner))return false;
    let next={...working,...overrides};
    if(!shelvesValid(next))return false;
    next=constrainArray(next);
    if(!changedIds(working,next).length)return true;
    if(phase!=='input')return replaceOverrides(next);
    if(pending && pending.owner!==owner){
      publish(commitPending(),'finish');
      if(!enabled || (owner!==undefined && !continuousOwners.has(owner)))return false;
      next={...working,...overrides};
      if(!shelvesValid(next))return false;
      next=constrainArray(next);
    }
    const before=working,touched=setWorking(next);
    if(!touched.length)return true;
    pending??={owner,before,ids:new Set()};
    for(const id of touched)pending.ids.add(id);
    publish(touched,'input');
    return true;
  }
  function persistSidebarWidth(name) {
    if(!Object.hasOwn(widthPreferences,name))return;
    const value=widthPreferences[name];
    try{
      localStorage.setItem(layoutKey,JSON.stringify({...savedWidths,[name]:value}));
      savedWidths[name]=value;
      preferenceError='';widthSaveErrors.delete(name);
    }catch{widthSaveErrors.add(name);}
  }
  function finishSidebarPreference(name) {
    persistSidebarWidth(name);publishStatus();
  }
  function setSidebarPreference(name,value,phase='finish') {
    if(enabled || !widthNames.includes(name))return false;
    const preferred=layout.validateTarget(name,value);
    if(preferred===undefined)return false;
    widthPreferences[name]=preferred;
    if(phase==='finish')persistSidebarWidth(name);
    publish(['workbench.'+name],phase);
    return true;
  }
  return Object.freeze({
    maxExchangeBytes,exportParameters,previewImport,applyImport,
    developerModeKey,groups,status,update,setSidebarPreference,finishSidebarPreference,begin,finish,
    undo:()=>moveHistory(undoStack,redoStack),
    redo:()=>moveHistory(redoStack,undoStack),
    get revision(){return revision;},
    get enabled(){return enabled;},
    setEnabled(next) {
      if(enabled===next)return;
      importPreviews=new WeakMap();
      const touched=endOperations();
      enabled=next;
      publish([...touched,...Object.keys(working)],'finish');
    },
    values:group=>group==='appearance'?appearance.current:effective[group],
    minimum(id){
      if(id===totalId)return effective.array.liftEndMs+1;
      if(id===maxSlotsId)return effective.array.minSlots;
      return definitions.get(id)?.min;
    },
    maximum:id=>id===minSlotsId?effective.array.maxSlots:definitions.get(id)?.max,
    hasOverride:id=>Object.hasOwn(working,id),
    subscribe(group,callback) {
      if(group==='appearance')return appearance.subscribe(callback);
      subscribers[group].add(callback);
      return ()=>subscribers[group].delete(callback);
    },
    save() {
      if(!enabled)return false;
      try{writeSnapshot(working);saved=working;snapshotError='';}
      catch{snapshotError='开发快照保存失败';}
      publishStatus();
      return !snapshotError;
    },
    revert() {
      replaceOverrides(saved);
    },
    defaults() {
      if(!enabled)return;
      update(Object.fromEntries(parameters.map(({id,defaultValue})=>[id,defaultValue])));
    },
    inherit(id) {
      if(!enabled || !Object.hasOwn(working,id))return;
      const inherited={...working};
      delete inherited[id];
      if(id===totalId){
        const {lift,total}=inspectionTiming(inherited);
        if(lift>=total)inherited[liftId]=total-1;
      }
      replaceOverrides(constrainArray(inherited));
    },
  });
})();
