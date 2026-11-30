'use strict';
(() => {
  const visual=window.visualDebug,layout=window.allfoldLayout,inspectionReplay=window.arrayInspectionReplay;
  const $=id=>document.getElementById(`developer-inspector${id?`-${id}`:''}`);
  const panel=$(),launcher=$('open'),titlebar=$('titlebar'),body=$('body');
  const collapse=$('collapse'),preview=$('preview'),edit=$('edit'),status=$('status');
  const undo=$('undo'),redo=$('redo'),save=$('save'),revert=$('revert'),defaults=$('defaults');
  const exportButton=$('export'),importButton=$('import'),fileInput=$('import-file');
  const feedback=$('feedback'),importPreview=$('import-preview'),importConfirm=$('import-confirm');
  const replayPanel=$('inspection'),replay=$('replay'),stopReplay=$('stop-replay'),replayStatus=$('replay-status');
  const groups=new Map(),measurements=new Map(),inheritButtons=new Map();
  const measurementPanel=document.createElement('details'),measurementHeading=document.createElement('summary');
  const componentPicker=document.createElement('select'),highlight=document.createElement('div');
  const measurementResize=new ResizeObserver(scheduleMeasurements);
  let measurementContext,measurementFrame,observed=new Set(),selectedComponent='',componentOptions='';
  let shown=false,editingLayout=false,drag=null,typing=null,continuousEdit=null;
  let presentation,importRequest=null;

  for(const [key,group] of Object.entries(visual.groups)){
    const details=document.createElement('details'),summary=document.createElement('summary');
    details.open=!key.startsWith('appearance');details.dataset.visualGroup=key;
    summary.textContent=group.label;details.append(summary);
    const fields=new Map();
    for(const parameter of group.parameters){
      const row=document.createElement('div'),label=document.createElement('label'),valueBox=document.createElement('div');
      const tag={number:'input',color:'input',enum:'select'}[parameter.type]??'output';
      const field=document.createElement(tag);
      row.className='inspector-field';field.dataset.visualValue=parameter.id;
      field.id=`visual-${parameter.id}`;label.htmlFor=field.id;label.textContent=parameter.label;
      valueBox.append(field);row.append(label,valueBox);details.append(row);
      fields.set(parameter,field);
      if(parameter.type==='enum'){
        for(const {value,label} of parameter.options)field.append(new Option(label,String(value)));
        field.addEventListener('change',()=>{
          if(canEditField(field,details))visual.update({[parameter.id]:parameter.options[field.selectedIndex].value});
        });
      }
      if(parameter.type==='number' || parameter.type==='color'){
        field.type=parameter.type;
        if(parameter.type==='number'){
          field.inputMode='numeric';field.step=parameter.step;
          if(parameter.max!==undefined)field.max=parameter.max;
          if(parameter.unit){const unit=document.createElement('span');unit.textContent=parameter.unit;valueBox.append(unit);}
          field.addEventListener('keydown',event=>{
            if(!canEditField(field,details) || !['ArrowUp','ArrowDown'].includes(event.key))return;
            event.preventDefault();
            finishContinuous();
            const previous=field.value;
            if(event.key==='ArrowUp')field.stepUp();else field.stepDown();
            if(field.value!==previous)visual.update({[parameter.id]:field.valueAsNumber});
            syncValues(key);
          });
        }
        function applyInput(){
          const value=parameter.type==='color'?field.value:field.valueAsNumber;
          if(!canEditField(field,details) || (parameter.type==='number' && !Number.isFinite(value)))return;
          if(continuousEdit?.field!==field){
            finishContinuous();
            continuousEdit={field,key,id:parameter.id,owner:visual.begin()};
          }
          typing=field;
          try{visual.update({[parameter.id]:value},'input',continuousEdit.owner);}
          finally{typing=null;}
        }
        field.addEventListener('input',applyInput);
        const finish=()=>{
          if(continuousEdit?.field===field)finishContinuous();
          syncValues(key);
        };
        field.addEventListener('change',()=>{
          if(parameter.type==='color')applyInput();
          finish();
        });
        field.addEventListener('blur',finish);
      }
      const inherit=document.createElement('button');
      inherit.type='button';inherit.dataset.visualInherit=parameter.id;
      if(parameter.id==='workbench.sidebarPreferredWidth')inherit.id='developer-inspector-inherit-sidebar';
      inherit.textContent='Inherit';inherit.setAttribute('aria-label','Inherit '+parameter.label);
      inherit.addEventListener('click',()=>{
        if(!row.hidden && !details.hidden && details.open)runAction(()=>visual.inherit(parameter.id));
      });
      inheritButtons.set(parameter.id,inherit);valueBox.append(inherit);
    }
    details.addEventListener('toggle',()=>{
      if(!details.open && continuousEdit?.key===key)finishContinuous();
    });
    groups.set(key,{details,fields});$('groups').append(details);
  }
  function measurementRow(labelText,field){
    const row=document.createElement('div'),label=document.createElement('label');
    row.className='inspector-field';label.htmlFor=field.id;label.textContent=labelText;
    row.append(label,field);measurementPanel.append(row);
  }
  function measurementRows(fields,context=''){
    for(const [name,label] of Object.entries(fields)){
      const output=document.createElement('output');
      output.id=`visual-${name}`;output.dataset.visualMeasurement=name;
      measurementRow(label,output);measurements.set(name,{output,context});
    }
  }
  measurementPanel.id='developer-inspector-measurements';
  measurementHeading.textContent='Measurements';measurementPanel.append(measurementHeading);
  measurementRows({viewport:'Viewport',devicePixelRatio:'DPR',visualViewportScale:'Visual viewport scale',content:'Content'});
  measurementRows({railWidth:'Rail effective',flyoutWidth:'Flyout',sidebarEffectiveWidth:'Sidebar effective',sidebarMode:'Sidebar mode'},'workbench');
  measurementRows({stage:'Stage',paneWidth:'Pane effective',readerPaneWidth:'Reader pane effective',canvas:'Canvas (CSS size)'},'array');
  componentPicker.id='developer-inspector-component';componentPicker.append(new Option('None',''));
  measurementRow('Component',componentPicker);
  measurementRows({componentBounds:'Viewport bounds (CSS px)',componentOverflow:'Overflow'},'component');
  $('groups').prepend(measurementPanel);
  highlight.id='developer-inspector-highlight';highlight.hidden=true;highlight.setAttribute('aria-hidden','true');
  document.body.append(highlight);

  function finishContinuous(){
    if(!continuousEdit)return;
    const {key,id,owner}=continuousEdit;
    continuousEdit=null;
    visual.finish([id],owner);
    syncValues(key);
  }
  const inArray=()=>['selected','journal'].includes(arrayDebug.view);
  const canUse=()=>visual.enabled && shown && !body.hidden && !layout.overlayActive();
  const canApply=()=>canUse() && !inspectionReplay.status().active && (!inArray() || arrayDebug.editable);
  const canSaveOrExport=()=>canUse() && !inspectionReplay.status().active;
  function canEditField(field,details){
    return canApply() && !field.disabled && !field.closest('.inspector-field').hidden && details.open && !details.hidden && importPreview.hidden;
  }
  function syncValues(key){
    const appearance=window.allfoldAppearance;
    const values=visual.values(key==='workbench'?'workbench':'array');
    for(const [parameter,field] of groups.get(key).fields){
      if(parameter.type==='enum' || parameter.type==='color'){
        if(parameter.type==='color'){
          const {palette,resolvedMode}=appearance.current;
          const row=field.closest('.inspector-field');
          row.hidden=parameter.palette!==palette || parameter.mode!==resolvedMode;
          if(row.hidden)continue;
        }
        const value=String(appearance.parameterValue(parameter));
        if(field!==typing && field.value!==value)field.value=value;
        continue;
      }
      const value=parameter.type==='position'?values.positions[parameter.name]:values[parameter.name];
      if(parameter.type==='number'){
        const minimum=String(visual.minimum(parameter.id));
        if(field.min!==minimum)field.min=minimum;
        if(field!==typing && String(value)!==field.value)field.value=value;
      }else if(value===null)field.value='Auto';
      else if(parameter.type==='position')field.value=`${(100*value.x).toFixed(1)}%, ${(100*value.y).toFixed(1)}%`;
      else field.value=`${value} ${parameter.unit}`;
    }
  }
  const measurementElements=()=>inArray()?arrayDebug.measurementElements():layout.measurementElements();
  const viewport=()=>({viewportWidth:window.innerWidth,viewportHeight:window.innerHeight,
    devicePixelRatio:window.devicePixelRatio,visualViewportScale:window.visualViewport?.scale});
  function layoutBox(node){
    if(!node?.checkVisibility({opacityProperty:true,visibilityProperty:true}))return null;
    const box=node.getBoundingClientRect();
    return box.width>0 && box.height>0?box:null;
  }
  function measurementEnvironment(){
    const content=layoutBox(measurementElements()?.content);
    return {...viewport(),...(content?{contentWidth:content.width,contentHeight:content.height}:{})};
  }
  const rounded=value=>Math.round(value*100)/100;
  const px=value=>`${rounded(value)} px`;
  const size=box=>box && `${rounded(box.width)} × ${rounded(box.height)} px`;
  const canMeasure=()=>canUse() && measurementPanel.open && !measurementPanel.hidden && importPreview.hidden;
  function scheduleMeasurements(){
    if(measurementFrame===undefined && canMeasure())measurementFrame=requestAnimationFrame(syncMeasurements);
  }
  function observeMeasurements(next){
    for(const node of observed)if(!next.has(node))measurementResize.unobserve(node);
    for(const node of next)if(!observed.has(node))measurementResize.observe(node);
    observed=next;
  }
  function syncMeasurementsActivity(){
    const context=inArray()?arrayDebug.view:window.workspaceNavigation.current();
    if(context!==measurementContext){
      measurementContext=context;selectedComponent='';highlight.hidden=true;
      observeMeasurements(new Set());
    }
    measurementPanel.hidden=inspectionReplay.status().active;
    if(!editingLayout)highlight.hidden=true;
    if(canMeasure()){scheduleMeasurements();return;}
    if(measurementFrame!==undefined){cancelAnimationFrame(measurementFrame);measurementFrame=undefined;}
    measurementResize.disconnect();observed.clear();highlight.hidden=true;
  }
  function measureOverflow(node,box,container){
    const style=getComputedStyle(node),values=[];
    for(const [axis,overflow,value] of [['x',style.overflowX,node.scrollWidth-node.clientWidth],['y',style.overflowY,node.scrollHeight-node.clientHeight]]){
      if(value<=0)continue;
      const label={auto:'Scroll',scroll:'Scroll',hidden:'Clipped',clip:'Clipped'}[overflow]??'Overflow';
      values.push(`${label} ${axis} ${px(value)}`);
    }
    if(container && (box.left<container.left-.5 || box.top<container.top-.5 || box.right>container.right+.5 || box.bottom>container.bottom+.5))
      values.push('Outside container');
    return values.join(' · ') || 'None';
  }
  function syncMeasurements(){
    measurementFrame=undefined;
    if(!canMeasure())return;
    const array=inArray(),elements=measurementElements()??{},nodes=new Set(),boxes=new Map();
    const read=node=>{
      if(!node)return null;
      nodes.add(node);
      if(!boxes.has(node))boxes.set(node,layoutBox(node));
      return boxes.get(node);
    };
    const content=read(elements.content),{viewportWidth,viewportHeight,devicePixelRatio,visualViewportScale}=viewport();
    const values={viewport:size({width:viewportWidth,height:viewportHeight}),devicePixelRatio,visualViewportScale,content:size(content)};
    if(array){
      const pane=read(elements.pane),readerPane=read(elements.readerPane);
      Object.assign(values,{stage:size(read(elements.stage)),paneWidth:pane?px(pane.width):'Closed',
        readerPaneWidth:readerPane?px(readerPane.width):'Closed',canvas:size(read(elements.canvas))});
    }else if(elements.root){
      const rail=read(elements.rail)??read(elements.toolRail),flyout=read(elements.flyout);
      const sidebar=read(elements.sidebar),geometry=layout.geometry();
      Object.assign(values,{railWidth:rail && px(rail.width),sidebarEffectiveWidth:sidebar?px(sidebar.width):'Closed',
        sidebarMode:geometry?.sidebarMode});
      if(elements.flyout)values.flyoutWidth=flyout?`${px(flyout.width)} shown`:
        geometry?`Closed · ${px(geometry.flyoutEffectiveWidth)} available`:'Closed';
    }
    componentPicker.parentElement.hidden=!editingLayout;
    if(editingLayout)Object.assign(values,syncComponentMeasurement(elements,read));
    for(const [name,{output,context}] of measurements){
      output.parentElement.hidden=context==='component'?!editingLayout:context!=='' && context!==(array?'array':'workbench');
      const value=String(values[name]??'Unavailable');
      if(output.value!==value)output.value=value;
    }
    observeMeasurements(nodes);
  }
  function syncComponentMeasurement(elements,read){
    const {root,stage,pane,readerPane,content,rail,toolRail,flyout,sidebar,widgets}=elements;
    const components=[['rail','Navigation Rail',rail],['toolRail','Tool Rail',toolRail],['flyout','Flyout when open',flyout],['sidebar','Sidebar',sidebar],['stage','Stage',stage],
      ['content','Content',content],['pane','Pane',pane],['readerPane','Reader pane',readerPane]];
    for(const {name,label} of visual.groups.arrayPositions.parameters){
      const widget=widgets?.[name];
      if(widget)components.push([name,label,widget]);
    }
    // Select the Flyout before opening it, so its normal focus dismissal stays intact.
    const choices=components.filter(([id, ,node])=>id==='flyout'?node:read(node));
    const options=choices.map(([id])=>id).join('|');
    if(options!==componentOptions){
      componentOptions=options;
      componentPicker.replaceChildren(new Option('None',''),...choices.map(([id,label])=>new Option(label,id)));
    }
    if(!choices.some(([id])=>id===selectedComponent))selectedComponent='';
    const choice=selectedComponent;
    componentPicker.value=choice;
    const node=choices.find(([id])=>id===choice)?.[2];
    const box=read(node);
    highlight.hidden=!box;
    if(!box)return {};
    const container=read(widgets?.[choice]?content:choice==='stage'?null:root);
    const scrollNode=choice==='sidebar'?sidebar.querySelector('.sidebar-scroll:not([hidden])'):
      choice==='readerPane'?readerPane.querySelector('#paper-detail'):choice==='flyout'?flyout.querySelector('[data-flyout-list]'):null;
    const scroll=read(scrollNode)?scrollNode:node;
    if(choice==='readerPane')read(scroll.querySelector('#paper-abstract'));
    if(choice==='pane')read(scroll.querySelector('#paper-lists'));
    if(choice==='sidebar')read(scroll.firstElementChild);
    Object.assign(highlight.style,{left:`${box.x}px`,top:`${box.y}px`,width:`${box.width}px`,height:`${box.height}px`});
    return {componentBounds:`x ${rounded(box.x)} · y ${rounded(box.y)} · w ${rounded(box.width)} · h ${rounded(box.height)}`,
      componentOverflow:measureOverflow(scroll,box,container)};
  }
  function syncPresentation(){
    const enabled=visual.enabled;
    const blocked=layout.overlayActive();
    const arrayView=arrayDebug.view;
    const array=inArray();
    const view=window.workspaceNavigation.current();
    const context=array?(arrayView==='journal'?'ARRAY · Journal':'ARRAY · Browse'):
      ({workspace:'LIST',login:'Login',run:'Discover',journals:'Journals',style:'Style',settings:'Settings'})[view];
    const next=[enabled,blocked,shown,view,arrayView,arrayDebug.editable,editingLayout].join('|');
    const changed=next!==presentation;
    presentation=next;
    document.documentElement.classList.toggle('developer-mode',enabled);
    launcher.hidden=!enabled;launcher.disabled=blocked;
    panel.hidden=!enabled || blocked || !shown;
    if(panel.hidden && drag){
      if(titlebar.hasPointerCapture(drag.id))titlebar.releasePointerCapture(drag.id);
      drag=null;
    }
    launcher.setAttribute('aria-expanded',String(!panel.hidden));
    $('context').textContent=context;
    groups.get('workbench').details.hidden=array;
    for(const key of ['array','arrayPositions'])groups.get(key).details.hidden=!array;
    preview.setAttribute('aria-pressed',String(!editingLayout));edit.setAttribute('aria-pressed',String(editingLayout));
    if(changed){
      finishContinuous();
      if(importRequest)endImport('Import canceled because the Inspector context changed.');
    }
    syncStatus();
    syncMeasurementsActivity();
  }
  function syncReplayControls(){
    const visible=canUse() && arrayDebug.view==='journal' && !importRequest;
    inspectionReplay.setInspectorAvailable(visible);
    const {active,available,reason}=inspectionReplay.status();
    const focus=document.activeElement;
    replayPanel.hidden=!visible;
    replay.hidden=active;replay.disabled=!available;
    stopReplay.hidden=!active;
    const message=active?'Development preview':reason || '';
    if(replayStatus.textContent!==message)replayStatus.textContent=message;
    if(visible && active && focus===replay)stopReplay.focus({preventScroll:true});
    if(visible && !active && focus===stopReplay)(available?replay:preview).focus({preventScroll:true});
    for(const field of groups.get('array').fields.values())if(field.tagName==='INPUT')field.disabled=!arrayDebug.editable || active;
    arrayDebug.setEditing(visual.enabled && !layout.overlayActive() && editingLayout && !active);
  }
  function syncStatus(){
    if(importRequest && importRequest.revision!==visual.revision)
      endImport('Import canceled because working overrides changed.');
    syncReplayControls();
    const {dirty,error,canUndo,canRedo}=visual.status();
    const blocked=!canApply();
    for(const [id,button] of inheritButtons)button.disabled=blocked || !visual.hasOverride(id);
    for(const key of ['appearance','appearanceColors'])
      for(const field of groups.get(key).fields.values())field.disabled=blocked;
    undo.disabled=blocked || !canUndo;redo.disabled=blocked || !canRedo;
    revert.disabled=defaults.disabled=blocked;
    importButton.disabled=blocked || importRequest!==null;
    importConfirm.disabled=blocked || !importRequest?.preview;
    save.disabled=exportButton.disabled=!canSaveOrExport();
    status.dataset.dirty=String(dirty);
    status.textContent=error?(dirty?`Unsaved changes · ${error}`:error):dirty?'Unsaved changes':'Saved';
  }
  function runAction(action,allowed=canApply){
    if(!allowed() || !importPreview.hidden)return;
    finishContinuous();
    if(!allowed())return;
    feedback.textContent='';
    action();
  }
  function exportParameters(){
    const exchange=visual.exportParameters(measurementEnvironment());
    const blob=new Blob([JSON.stringify(exchange,null,2)+'\n'],{type:'application/json'});
    const url=URL.createObjectURL(blob),link=document.createElement('a');
    link.href=url;link.download='allfold-visual-parameters.json';
    document.body.append(link);link.click();link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
    feedback.textContent=exchange.dirty?'Export includes unsaved changes.':'Export uses the saved overrides.';
  }
  function currentImport(request){
    return request===importRequest && request.revision===visual.revision && canApply();
  }
  function endImport(message='',restoreFocus=false){
    importRequest=null;
    fileInput.value='';
    importPreview.hidden=$('import-actions').hidden=true;
    $('controls').hidden=false;
    $('import-differences').replaceChildren();
    $('import-summary').textContent='';
    feedback.textContent=message;
    syncStatus();
    syncMeasurementsActivity();
    if(restoreFocus && !importButton.disabled)importButton.focus({preventScroll:true});
  }
  function showImport(result){
    const {applied,removed,skipped,baselineChanges,baseline}=result;
    const format=value=>JSON.stringify(value);
    const list=$('import-differences');
    for(const [label,items] of [
      ['Apply',applied.map(({id,value})=>`${id} = ${format(value)}`)],
      ['Remove',removed.map(({id,value})=>`${id} = ${format(value)}`)],
      ['Skip unknown',skipped],
      ['Changed source defaults',baselineChanges.map(({id,exportedDefault,currentDefault})=>`${id}: ${format(exportedDefault)} → ${format(currentDefault)}`)],
    ]){
      if(!items.length)continue;
      const title=document.createElement('dt');title.textContent=label;list.append(title);
      for(const text of items){
        const item=document.createElement('dd');item.textContent=text;list.append(item);
      }
    }
    const source=[baseline.applicationVersion,baseline.buildId].filter(Boolean).join(' · ');
    const effect=applied.length?'Replace all working overrides.':'The result has no overrides. All parameters will inherit.';
    $('import-summary').textContent=source?`${effect} Exported from ${source}.`:effect;
    importPreview.hidden=$('import-actions').hidden=false;
    $('controls').hidden=true;
    syncStatus();
    syncMeasurementsActivity();
    $('import-title').focus({preventScroll:true});
    $('groups').scrollTop=0;
  }
  function toggleShown(){
    shown=!shown;syncPresentation();
  }
  launcher.addEventListener('click',toggleShown);
  $('close').addEventListener('click',()=>{toggleShown();launcher.focus({preventScroll:true});});
  collapse.addEventListener('click',()=>{
    body.hidden=!body.hidden;
    if(body.hidden){
      finishContinuous();
      if(importRequest)endImport();
    }
    syncPresentation();
    collapse.textContent=body.hidden?'+':'−';
    collapse.setAttribute('aria-expanded',String(!body.hidden));
    collapse.setAttribute('aria-label',body.hidden?'Expand Inspector':'Collapse Inspector');
  });
  preview.addEventListener('click',()=>{editingLayout=false;syncPresentation();});
  edit.addEventListener('click',()=>{editingLayout=true;measurementPanel.open=true;syncPresentation();});
  measurementPanel.addEventListener('toggle',syncMeasurementsActivity);
  componentPicker.addEventListener('change',()=>{selectedComponent=componentPicker.value;scheduleMeasurements();});
  replay.addEventListener('click',()=>{
    if(!canApply() || importRequest)return;
    finishContinuous();
    inspectionReplay.start();
  });
  stopReplay.addEventListener('click',()=>inspectionReplay.stop());
  undo.addEventListener('click',()=>runAction(visual.undo));
  redo.addEventListener('click',()=>runAction(visual.redo));
  save.addEventListener('click',()=>runAction(visual.save,canSaveOrExport));
  revert.addEventListener('click',()=>runAction(visual.revert));
  defaults.addEventListener('click',()=>runAction(visual.defaults));
  exportButton.addEventListener('click',()=>runAction(exportParameters,canSaveOrExport));
  importButton.addEventListener('click',()=>{
    if(!canApply() || importRequest)return;
    feedback.textContent='';
    importRequest={revision:visual.revision};
    syncStatus();
    fileInput.click();
  });
  fileInput.addEventListener('cancel',()=>{if(importRequest)endImport('',true);});
  fileInput.addEventListener('change',async()=>{
    const request=importRequest,file=fileInput.files[0];
    if(!request)return;
    if(!currentImport(request) || !file){endImport();return;}
    if(file.size>visual.maxExchangeBytes){endImport('Visual parameter file is too large.',true);return;}
    let text;
    try{text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());}
    catch{if(currentImport(request))endImport('Could not read the JSON file as UTF-8.',true);return;}
    if(!currentImport(request))return;
    try{request.preview=visual.previewImport(text);}
    catch(error){endImport(error.message,true);return;}
    showImport(request.preview);
  });
  importConfirm.addEventListener('click',()=>{
    const request=importRequest;
    if(!request?.preview || !currentImport(request)){endImport('Import preview has expired.',true);return;}
    endImport();
    const applied=visual.applyImport(request.preview);
    feedback.textContent=applied?'Import applied.':'Import preview has expired.';
    importButton.focus({preventScroll:true});
  });
  $('import-cancel').addEventListener('click',()=>endImport('',true));
  document.addEventListener('pointerdown',event=>{
    if(continuousEdit && event.target!==continuousEdit.field)finishContinuous();
  },true);
  for(const surface of [panel,launcher])surface.addEventListener('keydown',event=>{
    if(event.key==='Escape' && inspectionReplay.status().active){
      event.preventDefault();
      inspectionReplay.stop();
    }
    if(event.key.startsWith('Arrow') || event.key==='Escape')event.stopPropagation();
  });

  titlebar.addEventListener('pointerdown',event=>{
    if(event.button!==0 || drag || event.target.closest('button'))return;
    event.preventDefault();
    const box=panel.getBoundingClientRect();
    drag={id:event.pointerId,x:event.clientX-box.left,y:event.clientY-box.top};
    titlebar.setPointerCapture(event.pointerId);
  });
  titlebar.addEventListener('pointermove',event=>{
    if(drag?.id!==event.pointerId)return;
    panel.style.setProperty('--inspector-x',`${event.clientX-drag.x}px`);
    panel.style.setProperty('--inspector-y',`${event.clientY-drag.y}px`);
  });
  for(const type of ['pointerup','pointercancel','lostpointercapture'])titlebar.addEventListener(type,event=>{
    if(drag?.id===event.pointerId)drag=null;
  });

  visual.subscribe('appearance',()=>{syncValues('appearance');syncValues('appearanceColors');});
  visual.subscribe('workbench',()=>syncValues('workbench'));
  visual.subscribe('array',()=>{syncValues('array');syncValues('arrayPositions');scheduleMeasurements();});
  visual.subscribe('status',syncStatus);
  inspectionReplay.subscribe(()=>{
    syncStatus();
    syncMeasurementsActivity();
  });
  layout.subscribe(scheduleMeasurements);
  for(const type of ['resize','workspace-ready','array-layout-change','paper-reading-state','workspace-data-changed'])
    window.addEventListener(type,scheduleMeasurements);
  window.visualViewport?.addEventListener('resize',scheduleMeasurements);
  for(const type of ['workspace-navigation-state','workbench-overlay-change','developer-mode-change','array-editability-change'])
    window.addEventListener(type,syncPresentation);
  for(const key of groups.keys())syncValues(key);
  syncStatus();syncPresentation();
})();
