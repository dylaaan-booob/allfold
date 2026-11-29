'use strict';
(() => {
  const visual=window.visualDebug,layout=window.allfoldLayout;
  const $=id=>document.getElementById(`developer-inspector${id?`-${id}`:''}`);
  const panel=$(),launcher=$('open'),titlebar=$('titlebar'),body=$('body');
  const collapse=$('collapse'),preview=$('preview'),edit=$('edit'),status=$('status');
  const undo=$('undo'),redo=$('redo'),save=$('save'),revert=$('revert'),defaults=$('defaults');
  const exportButton=$('export'),importButton=$('import'),fileInput=$('import-file');
  const feedback=$('feedback'),importPreview=$('import-preview'),importConfirm=$('import-confirm');
  const groups=new Map(),measurements=new Map();
  let shown=false,editingLayout=false,drag=null,typing=null,numberEdit=null,sidebarInherit;
  let presentation,importRequest=null;

  for(const [key,group] of Object.entries(visual.groups)){
    const details=document.createElement('details'),summary=document.createElement('summary');
    details.open=true;details.dataset.visualGroup=key;
    summary.textContent=group.label;details.append(summary);
    const fields=new Map();
    for(const parameter of group.parameters){
      const row=document.createElement('div'),label=document.createElement('label'),valueBox=document.createElement('div');
      const field=document.createElement(parameter.type==='number'?'input':'output');
      row.className='inspector-field';field.dataset.visualValue=parameter.id;
      field.id=`visual-${parameter.id}`;label.htmlFor=field.id;label.textContent=parameter.label;
      valueBox.append(field);row.append(label,valueBox);details.append(row);
      fields.set(parameter,field);
      if(parameter.type==='number'){
        field.type='number';field.inputMode='numeric';field.step=parameter.step;
        if(parameter.max!==undefined)field.max=parameter.max;
        if(parameter.unit){const unit=document.createElement('span');unit.textContent=parameter.unit;valueBox.append(unit);}
        field.addEventListener('input',()=>{
          if(!canEditField(field,details) || !Number.isFinite(field.valueAsNumber))return;
          if(numberEdit?.field!==field){
            finishNumber();
            numberEdit={field,key,id:parameter.id,owner:visual.begin()};
          }
          typing=field;
          try{visual.update({[parameter.id]:field.valueAsNumber},'input',numberEdit.owner);}
          finally{typing=null;}
        });
        const finish=()=>{
          if(numberEdit?.field===field)finishNumber();
          syncValues(key);
        };
        field.addEventListener('change',finish);field.addEventListener('blur',finish);
        field.addEventListener('keydown',event=>{
          if(!canEditField(field,details) || !['ArrowUp','ArrowDown'].includes(event.key))return;
          event.preventDefault();
          finishNumber();
          const previous=field.value;
          if(event.key==='ArrowUp')field.stepUp();else field.stepDown();
          if(field.value!==previous)visual.update({[parameter.id]:field.valueAsNumber});
          syncValues(key);
        });
      }
      if(parameter.id==='workbench.sidebarPreferredWidth'){
        sidebarInherit=document.createElement('button');sidebarInherit.type='button';sidebarInherit.id='developer-inspector-inherit-sidebar';
        sidebarInherit.textContent='Inherit';sidebarInherit.title='Use the normal Sidebar preference';
        sidebarInherit.setAttribute('aria-label','Inherit normal Sidebar preference');
        sidebarInherit.addEventListener('click',()=>{
          if(!details.hidden && details.open)runAction(()=>visual.inherit(parameter.id));
        });
        valueBox.append(sidebarInherit);
      }
    }
    details.addEventListener('toggle',()=>{
      if(!details.open && numberEdit?.key===key)finishNumber();
    });
    groups.set(key,{details,fields});$('groups').append(details);
  }
  for(const [name,labelText] of [['sidebarEffectiveWidth','Sidebar effective'],['contentWidth','Content width'],['sidebarMode','Sidebar mode']]){
    const row=document.createElement('div'),label=document.createElement('label'),output=document.createElement('output');
    row.className='inspector-field';output.id=`visual-${name}`;output.dataset.visualMeasurement=name;
    label.htmlFor=output.id;label.textContent=labelText;
    row.append(label,output);groups.get('workbench').details.append(row);measurements.set(name,output);
  }

  function finishNumber(){
    if(!numberEdit)return;
    const {key,id,owner}=numberEdit;
    numberEdit=null;
    visual.finish([id],owner);
    syncValues(key);
  }
  const overlayActive=()=>document.body.dataset.workbench==='browser' || Boolean(document.querySelector('dialog:modal,#run-view[open]'));
  const inArchive=()=>['selected','journal'].includes(archiveDebug.view);
  const canUse=()=>visual.enabled && shown && !body.hidden && !overlayActive();
  const canApply=()=>canUse() && (!inArchive() || archiveDebug.editable);
  function canEditField(field,details){
    return canApply() && !field.disabled && details.open && !details.hidden && importPreview.hidden;
  }
  function syncValues(key){
    const values=visual.values(key==='workbench'?'workbench':'archive');
    for(const [parameter,field] of groups.get(key).fields){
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
  function syncMeasurements(){
    const geometry=layout.geometry();
    for(const [name,output] of measurements){
      const value=geometry?.[name];
      const display=value==null?'Unavailable':typeof value==='number'?`${Math.round(value)} px`:value;
      if(output.value!==display)output.value=display;
    }
  }
  function syncPresentation(){
    const enabled=visual.enabled;
    const blocked=overlayActive();
    const archiveView=archiveDebug.view;
    const archive=inArchive();
    const view=window.workspaceNavigation.current();
    const context=archive?(archiveView==='journal'?'Archive · Journal':'Archive · Browse'):
      ({workspace:'ARRAY',login:'Login',run:'Discover',journals:'Journals',settings:'Settings'})[view];
    const next=[enabled,blocked,shown,view,archiveView,archiveDebug.editable,editingLayout].join('|');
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
    $('modes').hidden=!archive;
    groups.get('workbench').details.hidden=archive;
    for(const key of ['archive','archivePositions'])groups.get(key).details.hidden=!archive;
    for(const field of groups.get('archive').fields.values())if(field.tagName==='INPUT')field.disabled=!archiveDebug.editable;
    preview.setAttribute('aria-pressed',String(!editingLayout));edit.setAttribute('aria-pressed',String(editingLayout));
    if(changed){
      finishNumber();
      if(importRequest)endImport('Import canceled because the Inspector context changed.');
    }
    archiveDebug.setEditing(enabled && !blocked && editingLayout);
    syncStatus();
  }
  function syncStatus(){
    if(importRequest && importRequest.revision!==visual.revision)
      endImport('Import canceled because working overrides changed.');
    const {dirty,error,canUndo,canRedo}=visual.status();
    const blocked=!canApply();
    sidebarInherit.disabled=blocked || !visual.hasOverride('workbench.sidebarPreferredWidth');
    undo.disabled=blocked || !canUndo;redo.disabled=blocked || !canRedo;
    revert.disabled=defaults.disabled=blocked;
    importButton.disabled=blocked || importRequest!==null;
    importConfirm.disabled=blocked || !importRequest?.preview;
    save.disabled=exportButton.disabled=!canUse();
    status.dataset.dirty=String(dirty);
    status.textContent=error?(dirty?`Unsaved changes · ${error}`:error):dirty?'Unsaved changes':'Saved';
  }
  function runAction(action,allowed=canApply){
    if(!allowed() || !importPreview.hidden)return;
    finishNumber();
    if(!allowed())return;
    feedback.textContent='';
    action();
  }
  function exportParameters(){
    const exchange=visual.exportParameters({
      viewportWidth:window.innerWidth,viewportHeight:window.innerHeight,devicePixelRatio:window.devicePixelRatio,
      visualViewportScale:window.visualViewport?.scale,
    });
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
      finishNumber();
      if(importRequest)endImport();
    }
    syncStatus();
    collapse.textContent=body.hidden?'+':'−';
    collapse.setAttribute('aria-expanded',String(!body.hidden));
    collapse.setAttribute('aria-label',body.hidden?'Expand Inspector':'Collapse Inspector');
  });
  preview.addEventListener('click',()=>{editingLayout=false;syncPresentation();});
  edit.addEventListener('click',()=>{editingLayout=true;syncPresentation();});
  undo.addEventListener('click',()=>runAction(visual.undo));
  redo.addEventListener('click',()=>runAction(visual.redo));
  save.addEventListener('click',()=>runAction(visual.save,canUse));
  revert.addEventListener('click',()=>runAction(visual.revert));
  defaults.addEventListener('click',()=>runAction(visual.defaults));
  exportButton.addEventListener('click',()=>runAction(exportParameters,canUse));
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
    if(numberEdit && event.target!==numberEdit.field)finishNumber();
  },true);
  for(const surface of [panel,launcher])surface.addEventListener('keydown',event=>{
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

  visual.subscribe('workbench',()=>syncValues('workbench'));
  visual.subscribe('archive',()=>{syncValues('archive');syncValues('archivePositions');});
  visual.subscribe('status',syncStatus);
  layout.subscribe(syncMeasurements);
  for(const type of ['workspace-navigation-state','developer-mode-change','archive-editability-change'])window.addEventListener(type,syncPresentation);
  new MutationObserver(syncPresentation).observe(document.body,{attributes:true,attributeFilter:['data-workbench']});
  new MutationObserver(records=>{
    if(records.some(({target})=>target.tagName==='DIALOG'))syncPresentation();
  }).observe(document.body,{subtree:true,attributes:true,attributeFilter:['open']});
  for(const key of groups.keys())syncValues(key);
  syncStatus();syncMeasurements();syncPresentation();
})();
