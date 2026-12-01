'use strict';
(() => {
  const visual=window.visualDebug,layout=window.allfoldLayout,{replay:inspectionReplay,debug:arrayDebug}=libraryShelves;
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
  let measurementContext,measurementFrame,measuredGrid,observed=new Set(),selectedComponent='',componentOptions='';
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
          if(canEditField(field,details))visual.update({[parameter.id]:parameter.options[field.selectedIndex]?.value});
          syncValues(key);
        });
      }
      if(parameter.type==='number' || parameter.type==='color'){
        field.type=parameter.type;
        if(parameter.type==='number'){
          field.inputMode=parameter.step<1?'decimal':'numeric';field.step=parameter.step;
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
  measurementRows({leftRailWidth:'Left rail',rightRailWidth:'Right rail',leftSidebarWidth:'Left Sidebar',
    rightSidebarWidth:'Right Sidebar',sidebarMode:'Sidebar mode',readerContentWidth:'Reader content width',
    journalFileBounds:'Journal File viewport (CSS px)',paperActionBarBounds:'Paper Action Bar (CSS px)'},'workbench');
  measurementRows({stage:'Stage',canvas:'Canvas (CSS size)'},'shelves');
  measurementRows({sceneMode:'Composition',sceneScale:'Case scale',
    sceneOrigin:'Origin (CSS px)',sceneShelves:'Shelves in view',sceneSlots:'Selected shelf slots in view',
    sceneCaseSpacing:'Case offset (CSS px)',sceneShelfSpacing:'Shelf offset (CSS px)'},'array');
  measurementRows({roomScene:'Scene',roomMode:'Resource mode',roomScale:'Scene scale',
    roomVisibleJournals:'Visible Journals',roomVisibleDecorative:'Visible empty cases'},'room');
  measurementRows({gridViewport:'GRID viewport',gridTarget:'Target density',gridColumns:'Columns',
    gridCover:'Cover side',gridVisible:'Covers in viewport (including partial)'},'grid');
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
  const inShelves=()=>!layout.browserVisible() && arrayDebug.view!=='none';
  const inArray=()=>inShelves() && arrayDebug.scene==='array';
  const inRoom=()=>inShelves() && arrayDebug.scene==='room';
  const gridViewport=()=>layout.measurementElements()?.content?.querySelector('#s-journals:not([hidden]) .s-grid-viewport');
  const canUse=()=>visual.enabled && shown && !body.hidden && !layout.modalActive();
  const canApply=()=>canUse() && !inspectionReplay.status().active;
  function canEditField(field,details){
    return canApply() && !field.disabled && !field.closest('.inspector-field').hidden && details.open && !details.hidden && importPreview.hidden;
  }
  function syncValues(key){
    const appearance=window.allfoldAppearance;
    const values=visual.values(key==='arrayPositions' || key==='shelves'?'array':key);
    for(const [parameter,field] of groups.get(key).fields){
      if(parameter.type==='enum' || parameter.type==='color'){
        if(parameter.name.startsWith('roomLight'))
          field.closest('.inspector-field').hidden=parameter.name!==appearance.roomLightField(appearance.current.roomCase);
        if(parameter.type==='color'){
          const {palette,resolvedMode}=appearance.current;
          const row=field.closest('.inspector-field');
          row.hidden=parameter.palette!==palette || parameter.mode!==resolvedMode;
          if(row.hidden)continue;
        }
        const value=String(key==='workbench'?values[parameter.name]:appearance.parameterValue(parameter));
        if(field!==typing && field.value!==value)field.value=value;
        continue;
      }
      const value=parameter.type==='position'?values.positions[parameter.name]:values[parameter.name];
      if(parameter.type==='number'){
        const minimum=String(visual.minimum(parameter.id));
        if(field.min!==minimum)field.min=minimum;
        const maximum=String(visual.maximum(parameter.id)??'');
        if(field.max!==maximum)field.max=maximum;
        if(field!==typing && String(value)!==field.value)field.value=value;
      }else if(value===null)field.value='Auto';
      else if(parameter.type==='position')field.value=`${(100*value.x).toFixed(1)}%, ${(100*value.y).toFixed(1)}%`;
      else field.value=`${value} ${parameter.unit}`;
    }
  }
  const measurementElements=()=>{
    const host=layout.measurementElements();
    return inShelves()?{...host,...arrayDebug.measurementElements()}:host;
  };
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
  const bounds=box=>`x ${rounded(box.x)} · y ${rounded(box.y)} · w ${rounded(box.width)} · h ${rounded(box.height)}`;
  const canMeasure=()=>canUse() && measurementPanel.open && !measurementPanel.hidden && importPreview.hidden;
  function scheduleMeasurements(){
    if(measurementFrame===undefined && canMeasure())measurementFrame=requestAnimationFrame(syncMeasurements);
  }
  function observeMeasurements(next){
    for(const node of observed)if(!next.has(node))measurementResize.unobserve(node);
    for(const node of next)if(!observed.has(node))measurementResize.observe(node);
    observed=next;
  }
  function observeGridScroll(grid){
    if(measuredGrid===grid)return;
    measuredGrid?.removeEventListener('scroll',scheduleMeasurements);
    measuredGrid=grid;
    grid?.addEventListener('scroll',scheduleMeasurements,{passive:true});
  }
  function syncMeasurementsActivity(){
    const context=inShelves()?arrayDebug.scene+' '+arrayDebug.view:layout.measurementElements()?.root;
    if(context!==measurementContext){
      measurementContext=context;selectedComponent='';highlight.hidden=true;
      observeMeasurements(new Set());
    }
    measurementPanel.hidden=inspectionReplay.status().active;
    if(!editingLayout)highlight.hidden=true;
    if(canMeasure()){scheduleMeasurements();return;}
    observeGridScroll(null);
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
    const shelves=inShelves(),elements=measurementElements()??{},nodes=new Set(),boxes=new Map();
    const read=node=>{
      if(!node)return null;
      nodes.add(node);
      if(!boxes.has(node))boxes.set(node,layoutBox(node));
      return boxes.get(node);
    };
    const content=read(elements.content),{viewportWidth,viewportHeight,devicePixelRatio,visualViewportScale}=viewport();
    const values={viewport:size({width:viewportWidth,height:viewportHeight}),devicePixelRatio,visualViewportScale,content:size(content)};
    const reading=read(elements.content?.querySelector('#paper-reading-content'));
    if(reading)values.readerContentWidth=px(reading.width);
    const actionBar=read(elements.rightSidebar?.querySelector('#paper-action-bar'));
    if(actionBar)values.paperActionBarBounds=bounds(actionBar);
    const file=elements.rightSidebar?.querySelector('#s-journal-file');
    const fileViewport=read(file) && read(file.closest('.sidebar-scroll'));
    if(fileViewport)values.journalFileBounds=bounds(fileViewport);
    if(shelves){
      Object.assign(values,{stage:size(read(elements.stage)),canvas:size(read(elements.canvas))},elements.scene);
    }
    const grid=gridViewport(),gridBox=read(grid);
    observeGridScroll(gridBox?grid:null);
    if(gridBox){
      const covers=grid.querySelectorAll('.s-journal-card .s-card-art');
      const cover=read(covers[0]);
      const top=gridBox.top+grid.clientTop,bottom=top+grid.clientHeight;
      let visible=0;
      for(const element of covers){
        const box=element.getBoundingClientRect();
        if(box.bottom>top && box.top<bottom)visible++;
      }
      Object.assign(values,{gridViewport:size({width:grid.clientWidth,height:grid.clientHeight}),
        gridTarget:window.allfoldAppearance.current.gridDensity,gridColumns:grid.dataset.columns,
        gridCover:cover?px(cover.width):undefined,gridVisible:visible});
    }
    for(const side of ['left','right']){
      const rail=read(elements[side+'Rail']),sidebar=elements[side+'Sidebar'];
      if(rail)values[side+'RailWidth']=px(rail.width);
      if(sidebar){
        const box=read(sidebar);
        values[side+'SidebarWidth']=box?px(box.width):'Closed';
        values.sidebarMode=elements.root.dataset.sidebarMode;
      }
    }
    componentPicker.parentElement.hidden=!editingLayout;
    if(editingLayout)Object.assign(values,syncComponentMeasurement(elements,read));
    for(const [name,{output,context}] of measurements){
      output.parentElement.hidden=context==='component'?!editingLayout:
        (context==='shelves' && !shelves) || (context==='array' && !inArray()) ||
        (context==='room' && !inRoom()) || (context==='grid' && !gridBox) ||
        (context==='workbench' && values[name]===undefined);
      const value=String(values[name]??'Unavailable');
      if(output.value!==value)output.value=value;
    }
    observeMeasurements(nodes);
  }
  function syncComponentMeasurement(elements,read){
    const {root,stage,content,leftRail,rightRail,leftSidebar,rightSidebar,widgets}=elements;
    const components=[['leftRail','Left rail',leftRail],['rightRail','Right rail',rightRail],
      ['leftSidebar','Left Sidebar',leftSidebar],['rightSidebar','Right Sidebar',rightSidebar],
      ['stage','Stage',stage],['content','Content',content],['canvas','Canvas',elements.canvas]];
    for(const {name,label} of visual.groups.arrayPositions.parameters){
      const widget=widgets?.[name];
      if(widget)components.push([name,label,widget]);
    }
    const choices=components.filter(([, ,node])=>read(node));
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
    const container=read(widgets?.[choice]?elements.widgetContainer:choice==='stage'?null:root);
    const scrollNode=node.querySelector('.sidebar-scroll,[data-sidebar-list]');
    const scroll=read(scrollNode)?scrollNode:node;
    if(scroll!==node)read(scroll.firstElementChild);
    Object.assign(highlight.style,{left:`${box.x}px`,top:`${box.y}px`,width:`${box.width}px`,height:`${box.height}px`});
    return {componentBounds:bounds(box),
      componentOverflow:measureOverflow(scroll,box,container)};
  }
  function syncPresentation(){
    const enabled=visual.enabled;
    const blocked=layout.modalActive();
    const arrayView=arrayDebug.view;
    const shelves=inShelves(),scene=arrayDebug.scene;
    const view=layout.browserVisible()?'browser':window.workspaceNavigation.current();
    const context=shelves?`${scene.toUpperCase()} · ${arrayView==='journal'?'Journal':'Browse'}`:
      ({workspace:'LIST',workflows:'Workflows',library:'Library',style:'Style',settings:'Settings',browser:'Browser'})[view];
    const next=[enabled,blocked,shown,view,scene,arrayView,arrayDebug.editable,editingLayout].join('|');
    const changed=next!==presentation;
    presentation=next;
    document.documentElement.classList.toggle('developer-mode',enabled);
    launcher.hidden=!enabled;launcher.disabled=blocked;
    const hide=!enabled || blocked || !shown;
    if(panel.hidden!==hide)panel.hidden=hide;
    if(panel.hidden && drag){
      if(titlebar.hasPointerCapture(drag.id))titlebar.releasePointerCapture(drag.id);
      drag=null;
    }
    launcher.setAttribute('aria-expanded',String(!panel.hidden));
    $('context').textContent=context;
    groups.get('reader').details.hidden=view!=='workspace';
    groups.get('grid').details.hidden=!gridViewport();
    for(const key of ['array','arrayPositions'])groups.get(key).details.hidden=!inArray();
    groups.get('shelves').details.hidden=!shelves;
    groups.get('room').details.hidden=!inRoom();
    preview.setAttribute('aria-pressed',String(!editingLayout));edit.setAttribute('aria-pressed',String(editingLayout));
    if(changed){
      finishContinuous();
      if(importRequest)endImport('Import canceled because the Inspector context changed.');
    }
    syncStatus();
    syncMeasurementsActivity();
  }
  function syncReplayControls(){
    const visible=canUse() && inShelves() && arrayDebug.view==='journal' && !importRequest;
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
    for(const [key,available] of [['array',inArray()],['shelves',inShelves()],['room',inRoom()]]){
      for(const [parameter,field] of groups.get(key).fields)
        field.disabled=!available || active || (!parameter.id.startsWith('appearance.') && !arrayDebug.editable);
    }
    arrayDebug.setEditing(canUse() && inArray() && editingLayout && arrayDebug.editable && !active);
  }
  function syncStatus(){
    if(importRequest && importRequest.revision!==visual.revision)
      endImport('Import canceled because working overrides changed.');
    syncReplayControls();
    const {dirty,error,canUndo,canRedo}=visual.status();
    const blocked=!canApply();
    for(const [id,button] of inheritButtons){
      const sceneParameter=id.startsWith('array.') || id.startsWith('room.');
      button.disabled=blocked || (sceneParameter && !arrayDebug.editable) || !visual.hasOverride(id);
    }
    for(const key of ['appearance','appearanceColors'])
      for(const field of groups.get(key).fields.values())field.disabled=blocked;
    undo.disabled=blocked || !canUndo;redo.disabled=blocked || !canRedo;
    revert.disabled=defaults.disabled=blocked;
    importButton.disabled=blocked || importRequest!==null;
    importConfirm.disabled=blocked || !importRequest?.preview;
    save.disabled=exportButton.disabled=blocked;
    status.dataset.dirty=String(dirty);
    status.textContent=error?(dirty?`Unsaved changes · ${error}`:error):dirty?'Unsaved changes':'Saved';
  }
  function runAction(action){
    if(!canApply() || !importPreview.hidden)return;
    finishContinuous();
    if(!canApply())return;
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
  save.addEventListener('click',()=>runAction(visual.save));
  revert.addEventListener('click',()=>runAction(visual.revert));
  defaults.addEventListener('click',()=>runAction(visual.defaults));
  exportButton.addEventListener('click',()=>runAction(exportParameters));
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

  visual.subscribe('appearance',()=>{syncValues('appearance');syncValues('appearanceColors');syncValues('room');});
  visual.subscribe('workbench',()=>syncValues('workbench'));
  visual.subscribe('reader',()=>syncValues('reader'));
  visual.subscribe('grid',()=>syncValues('grid'));
  visual.subscribe('array',()=>{syncValues('shelves');syncValues('array');syncValues('arrayPositions');scheduleMeasurements();});
  visual.subscribe('room',()=>{syncValues('room');scheduleMeasurements();});
  visual.subscribe('status',syncStatus);
  inspectionReplay.subscribe(()=>{
    syncStatus();
    syncMeasurementsActivity();
  });
  layout.subscribe(scheduleMeasurements);
  for(const type of ['resize','array-layout-change','grid-layout-change'])
    window.addEventListener(type,scheduleMeasurements);
  window.visualViewport?.addEventListener('resize',scheduleMeasurements);
  for(const type of ['workspace-navigation-state','workbench-overlay-change','developer-mode-change','array-editability-change'])
    window.addEventListener(type,syncPresentation);
  for(const key of groups.keys())syncValues(key);
  syncStatus();syncPresentation();
})();
