'use strict';
(() => {
  const visual=window.visualDebug,layout=window.allfoldLayout;
  const $=id=>document.getElementById(`developer-inspector${id?`-${id}`:''}`);
  const panel=$(),launcher=$('open'),titlebar=$('titlebar'),body=$('body');
  const collapse=$('collapse'),preview=$('preview'),edit=$('edit'),status=$('status');
  const revert=$('revert'),defaults=$('defaults');
  const groups=new Map(),measurements=new Map();
  let shown=false,editingLayout=false,drag=null,typing=null,sidebarInherit;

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
        let pending=false;
        field.addEventListener('input',()=>{
          if(field.disabled || !Number.isFinite(field.valueAsNumber))return;
          typing=field;
          try{pending=visual.update({[parameter.id]:field.valueAsNumber},'input') || pending;}
          finally{typing=null;}
        });
        const finish=()=>{
          if(pending){pending=false;visual.finish([parameter.id]);}
          syncValues(key);
        };
        field.addEventListener('change',finish);field.addEventListener('blur',finish);
      }
      if(parameter.id==='workbench.sidebarPreferredWidth'){
        sidebarInherit=document.createElement('button');sidebarInherit.type='button';sidebarInherit.id='developer-inspector-inherit-sidebar';
        sidebarInherit.textContent='Inherit';sidebarInherit.title='Use the normal Sidebar preference';
        sidebarInherit.setAttribute('aria-label','Inherit normal Sidebar preference');
        sidebarInherit.addEventListener('click',()=>visual.inherit(parameter.id));
        valueBox.append(sidebarInherit);
      }
    }
    groups.set(key,{details,fields});$('groups').append(details);
  }
  for(const [name,labelText] of [['sidebarEffectiveWidth','Sidebar effective'],['contentWidth','Content width'],['sidebarMode','Sidebar mode']]){
    const row=document.createElement('div'),label=document.createElement('label'),output=document.createElement('output');
    row.className='inspector-field';output.id=`visual-${name}`;output.dataset.visualMeasurement=name;
    label.htmlFor=output.id;label.textContent=labelText;
    row.append(label,output);groups.get('workbench').details.append(row);measurements.set(name,output);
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
    const blocked=document.body.dataset.workbench==='browser' || Boolean(document.querySelector('dialog:modal,#run-view[open]'));
    const archiveView=archiveDebug.view;
    const inArchive=archiveView==='selected' || archiveView==='journal';
    const view=window.workspaceNavigation.current();
    const context=inArchive?(archiveView==='journal'?'Archive · Journal':'Archive · Browse'):
      ({workspace:'ARRAY',login:'Login',run:'Discover',journals:'Journals',settings:'Settings'})[view];
    document.documentElement.classList.toggle('developer-mode',enabled);
    launcher.hidden=!enabled;launcher.disabled=blocked;
    panel.hidden=!enabled || blocked || !shown;
    if(panel.hidden && drag){
      if(titlebar.hasPointerCapture(drag.id))titlebar.releasePointerCapture(drag.id);
      drag=null;
    }
    launcher.setAttribute('aria-expanded',String(!panel.hidden));
    $('context').textContent=context;
    $('modes').hidden=!inArchive;
    groups.get('workbench').details.hidden=inArchive;
    for(const key of ['archive','archivePositions'])groups.get(key).details.hidden=!inArchive;
    for(const field of groups.get('archive').fields.values())if(field.tagName==='INPUT')field.disabled=!archiveDebug.editable;
    revert.disabled=defaults.disabled=inArchive && !archiveDebug.editable;
    preview.setAttribute('aria-pressed',String(!editingLayout));edit.setAttribute('aria-pressed',String(editingLayout));
    archiveDebug.setEditing(enabled && !blocked && editingLayout);
  }
  function syncStatus(){
    const {dirty,error}=visual.status();
    sidebarInherit.disabled=!visual.hasOverride('workbench.sidebarPreferredWidth');
    status.dataset.dirty=String(dirty);
    status.textContent=error?(dirty?`Unsaved changes · ${error}`:error):dirty?'Unsaved changes':'Saved';
  }
  function toggleShown(){
    shown=!shown;syncPresentation();
  }
  launcher.addEventListener('click',toggleShown);
  $('close').addEventListener('click',()=>{toggleShown();launcher.focus({preventScroll:true});});
  collapse.addEventListener('click',()=>{
    body.hidden=!body.hidden;
    collapse.textContent=body.hidden?'+':'−';
    collapse.setAttribute('aria-expanded',String(!body.hidden));
    collapse.setAttribute('aria-label',body.hidden?'Expand Inspector':'Collapse Inspector');
  });
  preview.addEventListener('click',()=>{editingLayout=false;syncPresentation();});
  edit.addEventListener('click',()=>{editingLayout=true;syncPresentation();});
  $('save').addEventListener('click',()=>visual.save());
  revert.addEventListener('click',()=>visual.revert());
  defaults.addEventListener('click',()=>visual.defaults());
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
