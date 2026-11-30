'use strict';

// Style edits ordinary preferences; the Inspector resolves its own overrides.
(()=>{
  const $=id=>document.getElementById(id);
  const appearance=window.allfoldAppearance,page=$('style-view'),content=$('style-content');
  const definition=name=>appearance.selections.find(parameter=>parameter.name===name);
  const preference=name=>appearance.preference(name);
  const labelOf=(name,value)=>definition(name).options.find(option=>option.value===value).label;
  const modes=['light','dark'];
  const colorNames={bg:'Background',fg:'Foreground',accent:'Accent'};
  const sections=new Map(),previewAttempts=new Map();
  let displayField='uiFont';
  function element(tag,className,text){
    const node=document.createElement(tag);
    if(className)node.className=className;
    if(text!==undefined)node.textContent=text;
    return node;
  }
  function button(text,className) {
    const node=element('button',className,text);
    node.type='button';
    return node;
  }
  function prefSelect(name){
    const parameter=definition(name),label=element('label','style-field',parameter.label),select=element('select');
    select.id='style-'+name;
    for(const option of parameter.options)select.add(new Option(option.label,String(option.value)));
    select.addEventListener('change',()=>{
      appearance.setPreference(name,parameter.options[select.selectedIndex].value);
    });
    label.append(select);
    return label;
  }
  function imageURL(caseId){
    const attempt=previewAttempts.get(caseId);
    return 'assets/cases/'+caseId+'/hero.webp'+(attempt?'?retry='+attempt:'');
  }
  function imageFor(caseId,lazy=false){
    const image=element('img');
    image.alt='';image.decoding='async';if(lazy)image.loading='lazy';
    image.dataset.caseImage=caseId;
    image.src=imageURL(caseId);
    return image;
  }
  function casePreview(caseId,className,count=1,source=null){
    const stage=element('div',className),hero=imageFor(caseId);
    const failed=element('div','style-image-error'),again=button('Retry','style-action');
    failed.hidden=true;
    hero.addEventListener('error',()=>{failed.hidden=false;});
    hero.addEventListener('load',()=>{
      const returnFocus=document.activeElement===again;
      failed.hidden=true;
      if(returnFocus)source?.focus({preventScroll:true});
    });
    again.addEventListener('click',()=>{
      previewAttempts.set(caseId,(previewAttempts.get(caseId) ?? 0)+1);
      const src=imageURL(caseId);
      for(const image of page.querySelectorAll('img[data-case-image]'))if(image.dataset.caseImage===caseId)image.src=src;
    });
    failed.append(element('span','','Preview unavailable'),again);
    stage.append(hero);
    for(let index=1;index<count;index++)stage.append(imageFor(caseId));
    stage.append(failed);
    return stage;
  }
  function paletteSample(colors,mode,large){
    const sample=element('span','style-palette-sample');
    for(const key of ['bg','fg','accent','line-faint','fg-soft'])sample.style.setProperty('--sample-'+key,colors[key]);
    if(large)sample.append(element('span','style-sample-mode',mode==='light'?'Light':'Dark'));
    const bars=element('span','style-sample-lines');
    bars.append(element('i'),element('i'),element('i'));
    sample.append(bars);
    return sample;
  }
  function palettePair(palette,custom,large=false){
    const pair=element('span','style-palette-pair');
    pair.setAttribute('aria-hidden','true');
    for(const mode of modes)pair.append(paletteSample(appearance.paletteColors(palette,mode,custom),mode,large));
    return pair;
  }
  function presetSurface(node,preset,mode){
    const colors=appearance.paletteColors(preset.palette,mode,preset.custom);
    node.style.backgroundColor=colors.bg;
    node.style.borderBottom='4px solid '+colors.accent;
  }
  function card(name,key,id,art){
    const tile=button('','style-card');
    tile.dataset[key]=id;
    const artwork=element('span','style-card-art');
    artwork.append(art);
    tile.append(artwork,element('span','style-card-name',name));
    return tile;
  }
  function customEditor(){
    const editor=element('div','style-custom');editor.id='style-custom';
    for(const mode of modes){
      const branch=element('fieldset');
      branch.append(element('legend','',mode==='light'?'Custom Light':'Custom Dark'));
      for(const [key,name] of Object.entries(colorNames)){
        const label=element('label','style-color-field'),input=element('input');
        input.type='color';input.dataset.customMode=mode;input.dataset.customKey=key;
        input.addEventListener('input',()=>appearance.setCustomColor(mode,key,input.value));
        label.append(element('span','',name),input,element('span','style-hex'));
        branch.append(label);
      }
      editor.append(branch);
    }
    return editor;
  }
  function presetCards(items,user){
    const grid=element('div','style-grid');
    for(const preset of items){
      const tile=card(preset.name,'presetId',preset.id,imageFor(preset.caseId,true)),wrap=element('div','style-preset-card');
      wrap.append(tile);
      if(user){
        const remove=button('×','style-delete');
        remove.setAttribute('aria-label','Delete '+preset.name);
        remove.title='Delete '+preset.name;remove.dataset.deletePreset=preset.id;
        wrap.append(remove);
      }
      grid.append(wrap);
    }
    return grid;
  }
  function renderUserPresets(){
    const list=$('style-user-presets'),presets=appearance.userPresets;
    const ids=JSON.stringify(presets.map(preset=>preset.id));
    if(list.dataset.ids===ids)return;
    list.dataset.ids=ids;list.replaceChildren();
    if(presets.length)list.append(element('h3','','Saved'),presetCards(presets,true));
  }
  function presetControls(options){
    const form=element('form','style-save'),name=element('input'),save=button('Save current','style-action');
    name.id='style-preset-name';name.required=true;name.placeholder='Preset name';name.setAttribute('aria-label','Preset name');
    save.type='submit';save.id='style-save-preset';form.append(name,save);
    form.addEventListener('submit',event=>{
      event.preventDefault();
      if(!name.value.trim()){name.focus();return;}
      appearance.savePreset(name.value.trim());name.value='';
    });
    const saved=element('section');saved.id='style-user-presets';
    const restore=button('Restore default combination','style-action');restore.id='style-restore-default';
    restore.addEventListener('click',()=>appearance.restoreDefaultPreset());
    options.append(form,saved,element('h3','','Built-in'),presetCards(appearance.builtinPresets,false),restore);
  }
  function mountSection(key,title){
    const section=element('section','style-section'),heading=element('h2','',title);
    heading.id='style-title-'+key;section.setAttribute('aria-labelledby',heading.id);
    const body=element('div','style-group-body'),options=element('div','style-options'),preview=element('div','style-preview');
    preview.id='style-preview-'+key;
    const group={key,options,preview,hoverCard:null,previewKey:''};
    sections.set(key,group);
    if(key==='case' || key==='colour'){
      const cases=key==='case',grid=element('div','style-grid');
      if(!cases)options.append(prefSelect('mode'));
      for(const {value,label} of definition(cases?'caseId':'palette').options){
        grid.append(card(label,cases?'caseId':'palette',value,cases?imageFor(value,true):palettePair(value)));
      }
      options.append(grid);
      if(!cases)options.append(customEditor());
    }else if(key==='presets')presetControls(options);
    else{
      const controls=element('div','style-display');
      for(const name of ['uiFont','readingFont','uiTextSize','abstractSize','arrayScale','inspectionScale','motion'])
        controls.append(prefSelect(name));
      options.append(controls);
    }
    body.append(options,preview);section.append(heading,body);content.append(section);
    options.addEventListener('click',event=>{
      const target=event.target.closest('button');
      if(!target)return;
      if(target.dataset.caseId)appearance.setPreference('caseId',target.dataset.caseId);
      if(target.dataset.palette)appearance.setPreference('palette',target.dataset.palette);
      if(target.dataset.presetId)appearance.applyPreset(target.dataset.presetId);
      if(target.dataset.deletePreset){
        group.hoverCard=null;appearance.deletePreset(target.dataset.deletePreset);$('style-preset-name').focus();
      }
    });
    const retry=()=>preview.querySelector('.style-image-error:not([hidden]) button');
    body.addEventListener('pointerover',event=>{
      const tile=event.target.closest('.style-card');
      if(tile!==group.hoverCard && (tile || !retry())){group.hoverCard=tile;renderPreview(group);}
    });
    body.addEventListener('pointerleave',()=>{group.hoverCard=null;renderPreview(group);});
    options.addEventListener('keydown',event=>{
      if(event.key!=='ArrowRight' || !event.target.matches('.style-card') || event.defaultPrevented)return;
      const button=retry();
      if(button){event.preventDefault();button.focus({preventScroll:true});}
    });
    options.addEventListener('focusin',event=>{
      group.hoverCard=null;
      if(key==='display' && event.target.tagName==='SELECT')displayField=event.target.id.slice(6);
      renderPreview(group);
    });
    options.addEventListener('focusout',()=>queueMicrotask(()=>{if(!page.hidden)renderPreview(group);}));
  }
  function matches(preset){
    if(preference('caseId')!==preset.caseId || preference('palette')!==preset.palette ||
        (preset.mode && preference('mode')!==preset.mode))return false;
    const custom=preference('custom');
    return !preset.custom || modes.every(mode=>Object.keys(colorNames).every(key=>custom[mode][key]===preset.custom[mode][key]));
  }
  function renderPreview(group){
    const {key:section,options,preview,hoverCard}=group;
    if(preview.contains(document.activeElement))return;
    const focused=document.activeElement?.closest('.style-card');
    const tile=options.contains(hoverCard)?hoverCard:options.contains(focused)?focused:null;
    const presets=section==='presets'?[...appearance.userPresets,...appearance.builtinPresets]:[];
    const preset=presets.find(item=>item.id===tile?.dataset.presetId) || presets.find(matches);
    const caseId=tile?.dataset.caseId || preset?.caseId || preference('caseId');
    const palette=tile?.dataset.palette || preset?.palette || preference('palette');
    const mode=appearance.resolveMode(preset?.mode || preference('mode'));
    const custom=preset?.custom || preference('custom');
    const scalePreview=section==='display' && ['arrayScale','inspectionScale'].includes(displayField);
    const key=JSON.stringify({
      case:[caseId],colour:[palette,custom],display:[displayField,scalePreview && [caseId,preference(displayField)]],
      presets:[caseId,palette,mode,custom,preset?.id],
    }[section]);
    if(group.previewKey===key)return;
    group.previewKey=key;preview.replaceChildren();
    if(section==='colour'){
      preview.append(palettePair(palette,custom,true),element('h3','style-preview-name',labelOf('palette',palette)));
    }else if(scalePreview){
      const shelf=displayField==='arrayScale',sample=casePreview(caseId,shelf?'style-scale-shelf':'style-scale-inspection',shelf?5:1);
      sample.style.setProperty('--sample-scale',preference(displayField)/100);
      preview.append(sample,element('h3','style-preview-name',definition(displayField).label+' · '+preference(displayField)+'%'));
    }else if(section==='display'){
      const sample=element('div','style-type-sample');
      sample.append(element('strong','','Journal'),element('span','','Abstract'),element('p','','Reading typography · 阅读字体'));
      preview.append(sample);
    }else{
      const stage=casePreview(caseId,'style-hero',1,tile);
      if(section==='presets')presetSurface(stage,{palette,custom},mode);
      preview.append(stage,element('h3','style-preview-name',preset?.name || labelOf('caseId',caseId)));
      if(section==='presets')preview.append(element('p','style-preset-summary',[
        labelOf('palette',palette),labelOf('caseId',caseId),labelOf('mode',preset?.mode || preference('mode')),
      ].join(' · ')));
    }
  }
  function sync(){
    if(page.hidden)return;
    renderUserPresets();
    for(const select of content.querySelectorAll('select'))select.value=String(preference(select.id.slice(6)));
    const custom=preference('custom');
    $('style-custom').hidden=preference('palette')!=='custom';
    for(const input of $('style-custom').querySelectorAll('input[type=color]')){
      const value=custom[input.dataset.customMode][input.dataset.customKey];
      input.value=value;input.nextElementSibling.textContent=value;
    }
    const presets=new Map([...appearance.builtinPresets,...appearance.userPresets].map(p=>[p.id,p]));
    for(const tile of content.querySelectorAll('.style-card')){
      const {palette,caseId,presetId}=tile.dataset;
      const preset=presets.get(presetId);
      const active=preset?matches(preset):palette?palette===preference('palette'):caseId===preference('caseId');
      tile.setAttribute('aria-pressed',String(active));
      if(palette==='custom')tile.firstElementChild.replaceChildren(palettePair(palette,custom));
      if(preset)presetSurface(tile.firstElementChild,preset,appearance.resolveMode(preset.mode || preference('mode')));
    }
    $('style-status').textContent=[appearance.storageError,appearance.current.hasActiveOverrides?'Inspector overrides active':''].filter(Boolean).join(' · ');
    for(const group of sections.values())renderPreview(group);
  }
  appearance.subscribe(sync);
  window.allfoldLayout.create({root:page});
  window.workspaceNavigation.register('style',{
    enter(){
      if(!sections.size){
        for(const [key,title] of [['case','ARRAY CASE'],['colour','COLOUR SCHEME'],['display','DISPLAY'],['presets','PRESETS']])
          mountSection(key,title);
      }
      sync();
    },
    leave(){for(const group of sections.values())group.hoverCard=null;},
  });
})();
