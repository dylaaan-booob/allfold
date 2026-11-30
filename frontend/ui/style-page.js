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
  const imageRecipes=new WeakMap(),imageRequests=new WeakMap();
  let caseEditor,caseDraft,caseAction;
  const lazyHeroes=new IntersectionObserver(entries=>{
    for(const {target,isIntersecting} of entries)if(isIntersecting){
      lazyHeroes.unobserve(target);loadHero(target);
    }
  },{root:content,rootMargin:'160px'});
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
    select.dataset.appearance=name;
    for(const option of parameter.options)select.add(new Option(option.label,String(option.value)));
    select.addEventListener('change',()=>{
      appearance.setPreference(name,parameter.options[select.selectedIndex].value);
    });
    label.append(select);
    return label;
  }
  function loadHero(image) {
    const id=image.dataset.caseImage,source=caseArtwork.selection(id,imageRecipes.get(image));
    const hero=source.hero(previewAttempts.get(id));
    if(typeof hero==='string'){image.src=hero;return;}
    const token={};
    imageRequests.set(image,token);
    const current=()=>image.isConnected && imageRequests.get(image)===token;
    hero.then(blob=>{
      if(!current())return;
      const url=URL.createObjectURL(blob);
      image.src=url;
      const release=()=>URL.revokeObjectURL(url);
      image.decode().then(release,release);
    },()=>{if(current())image.dispatchEvent(new Event('error'));});
  }
  function imageFor(caseId,lazy=false,recipe=preference('customCase')){
    const image=element('img');
    image.alt='';image.decoding='async';if(lazy)image.loading='lazy';
    image.dataset.caseImage=caseId;
    if(caseId==='custom'){
      imageRecipes.set(image,recipe);
      if(lazy)lazyHeroes.observe(image);
      else loadHero(image);
    }else loadHero(image);
    return image;
  }
  function casePreview(caseId,className,count=1,source=null,recipe=preference('customCase')){
    const stage=element('div',className),hero=imageFor(caseId,false,recipe);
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
      for(const image of page.querySelectorAll('img[data-case-image]'))
        if(image.dataset.caseImage===caseId && (caseId!=='custom' || appearance.sameRecipe(recipe,imageRecipes.get(image))))
          loadHero(image);
    });
    failed.append(element('span','','Preview unavailable'),again);
    stage.append(hero);
    for(let index=1;index<count;index++)stage.append(imageFor(caseId,false,recipe));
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
  function cancelCaseAction(){
    caseAction?.status.replaceChildren();
    caseAction=null;
  }
  function applyCustomCase(recipe,status,apply,preset=null) {
    cancelCaseAction();
    const keys=preset?['caseId','customCase','palette','mode','custom']:['caseId','customCase'];
    if(preset?.roomCase){
      keys.push('roomCase');
      const light=appearance.roomLightField(preference('roomCase'));
      if(light)keys.push(light);
    }
    const previous=keys.map(preference);
    const action={status,preset,current:()=>keys.every((key,index)=>preference(key)===previous[index])};
    caseAction=action;
    status.textContent='Preparing CUSTOM…';
    const source=caseArtwork.selection('custom',recipe);
    Promise.all([source.hero(),source.array()]).then(()=>{
      if(caseAction!==action)return;
      cancelCaseAction();
      if(action.current())apply();
    },()=>{
      if(caseAction!==action)return;
      const retry=button('Retry','style-action');
      retry.addEventListener('click',()=>applyCustomCase(recipe,status,apply,preset));
      status.replaceChildren('Custom case unavailable. ',retry);
    });
  }
  function customCaseEditor(group){
    const editor=element('fieldset','style-custom-case');
    editor.id='style-custom-case';editor.hidden=true;
    const tile=group.options.querySelector('[data-case-id=custom]');
    tile.setAttribute('aria-controls',editor.id);
    tile.setAttribute('aria-expanded','false');
    editor.append(element('legend','','CUSTOM'));
    const status=element('div','style-case-status');
    status.setAttribute('role','status');
    const fields=new Map();
    const spec=[
      ['base','Base colour',appearance.caseColors.map(color=>[color,color.toUpperCase()])],
      ['accent','Accent colour',appearance.caseColors.map(color=>[color,color.toUpperCase()])],
      ['pattern','Pattern',Object.entries(appearance.casePatterns)],
    ];
    for(const [key,name,choices] of spec){
      const label=element('label','style-field',name),select=element('select');
      select.id='style-case-'+key;
      for(const [value,text] of choices)select.add(new Option(text,value));
      fields.set(key,select);
      select.addEventListener('change',()=>{
        cancelCaseAction();
        caseDraft={...caseDraft,[key]:select.value};
        if(key!=='pattern')select.style.setProperty('--case-swatch',select.value);
        renderPreview(group);
      });
      label.append(select);editor.append(label);
    }
    const apply=button('Apply CUSTOM','style-action');
    apply.id='style-case-apply';
    apply.addEventListener('click',()=>{
      const recipe=caseDraft;
      applyCustomCase(recipe,status,()=>appearance.setCustomCase(recipe));
    });
    editor.append(apply,status);
    return {
      editor,
      open(){
        if(!editor.hidden)return;
        caseDraft=preference('customCase');
        editor.hidden=false;
        tile.setAttribute('aria-expanded','true');
        for(const [key,select] of fields){
          select.value=caseDraft[key];
          if(key!=='pattern')select.style.setProperty('--case-swatch',select.value);
        }
        renderPreview(group);
      },
      close(){
        editor.hidden=true;caseDraft=null;
        tile.setAttribute('aria-expanded','false');
        renderPreview(group);
      },
    };
  }
  function presetCards(items,user){
    const grid=element('div','style-grid');
    for(const preset of items){
      const tile=card(preset.name,'presetId',preset.id,imageFor(preset.caseId,true,preset.customCase)),wrap=element('div','style-preset-card');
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
    for(const image of list.querySelectorAll('img'))lazyHeroes.unobserve(image);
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
    restore.addEventListener('click',()=>{
      cancelCaseAction();caseEditor.close();appearance.restoreDefaultPreset();
    });
    const status=element('div','style-case-status');
    status.id='style-preset-status';status.setAttribute('role','status');
    options.append(form,saved,element('h3','','Built-in'),presetCards(appearance.builtinPresets,false),restore,status);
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
      if(cases){
        caseEditor=customCaseEditor(group);
        options.append(caseEditor.editor);
      }else options.append(customEditor());
    }else if(key==='room'){
      const grid=element('div','style-grid');
      for(const {value,label} of definition('roomCase').options){
        const image=element('img');
        image.alt='';image.loading='lazy';image.decoding='async';
        grid.append(card(label,'roomCase',value,image));
      }
      options.append(grid,prefSelect('roomLightWhite'),prefSelect('roomLightBlackout'));
    }else if(key==='presets')presetControls(options);
    else{
      const controls=element('div','style-display');
      for(const name of ['uiFont','readingFont','uiTextSize','abstractSize','arrayScale','inspectionScale','motion'])
        controls.append(prefSelect(name));
      const label=element('label','style-field','Frost'),input=element('input');
      input.type='checkbox';input.id='style-frost';input.setAttribute('role','switch');
      input.addEventListener('change',()=>appearance.setPreference('frost',input.checked));
      label.append(input);controls.append(label);
      options.append(controls);
    }
    body.append(options,preview);section.append(heading,body);content.append(section);
    options.addEventListener('click',event=>{
      const target=event.target.closest('button');
      if(!target)return;
      if(target.dataset.caseId){
        cancelCaseAction();
        if(target.dataset.caseId==='custom')caseEditor.open();
        else {caseEditor.close();appearance.setPreference('caseId',target.dataset.caseId);}
      }
      if(target.dataset.roomCase)appearance.setPreference('roomCase',target.dataset.roomCase);
      if(target.dataset.palette){
        if(caseAction?.preset)cancelCaseAction();
        appearance.setPreference('palette',target.dataset.palette);
      }
      if(target.dataset.presetId){
        cancelCaseAction();caseEditor.close();
        const id=target.dataset.presetId;
        const preset=appearance.userPresets.find(item=>item.id===id);
        if(preset?.customCase)applyCustomCase(preset.customCase,$('style-preset-status'),()=>appearance.applyPreset(id),preset);
        else appearance.applyPreset(id);
      }
      if(target.dataset.deletePreset){
        cancelCaseAction();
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
    if(preset.customCase && !appearance.sameRecipe(preset.customCase,preference('customCase')))return false;
    if(preset.roomCase && (preference('roomCase')!==preset.roomCase || ordinaryRoomLight(preset.roomCase)!==preset.roomLight))return false;
    const custom=preference('custom');
    return !preset.custom || modes.every(mode=>Object.keys(colorNames).every(key=>custom[mode][key]===preset.custom[mode][key]));
  }
  const ordinaryRoomLight=material=>preference(appearance.roomLightField(material))??null;
  const roomPreview=material=>roomArtwork.preview(
    appearance.roomScene(material,ordinaryRoomLight(material)),appearance.current.resolvedMode);
  function renderRoomPreview(preview,url,tile){
    const stage=element('div','style-room-preview'),image=element('img');
    image.alt='';image.decoding='async';image.loading='lazy';
    const failed=element('div','style-image-error'),retry=button('Retry','style-action');
    failed.hidden=true;
    let attempt=0;
    image.addEventListener('error',()=>{failed.hidden=false;});
    image.addEventListener('load',()=>{
      if(document.activeElement===retry)tile?.focus({preventScroll:true});
      failed.hidden=true;
    });
    retry.addEventListener('click',()=>{image.src=url+'?retry='+(++attempt);});
    failed.append(element('span','','Preview unavailable'),retry);
    image.src=url;stage.append(image,failed);preview.append(stage);
  }
  function renderPreview(group){
    const {key:section,options,preview,hoverCard}=group;
    if(preview.contains(document.activeElement))return;
    const focused=document.activeElement?.closest('.style-card');
    const tile=options.contains(hoverCard)?hoverCard:options.contains(focused)?focused:null;
    if(section==='room'){
      const material=tile?.dataset.roomCase || preference('roomCase'),url=roomPreview(material);
      if(group.previewKey===url)return;
      group.previewKey=url;preview.replaceChildren();
      renderRoomPreview(preview,url,tile ?? options.querySelector('[aria-pressed=true]'));
      return;
    }
    const presets=section==='presets'?[...appearance.userPresets,...appearance.builtinPresets]:[];
    const preset=presets.find(item=>item.id===tile?.dataset.presetId) || presets.find(matches);
    const editingCase=section==='case' && caseDraft && (!tile || tile.dataset.caseId==='custom');
    const caseId=editingCase?'custom':tile?.dataset.caseId || preset?.caseId || preference('caseId');
    const palette=tile?.dataset.palette || preset?.palette || preference('palette');
    const mode=appearance.resolveMode(preset?.mode || preference('mode'));
    const custom=preset?.custom || preference('custom');
    const recipe=caseId==='custom'?(editingCase?caseDraft:preset?.customCase || preference('customCase')):null;
    const scalePreview=section==='display' && ['arrayScale','inspectionScale'].includes(displayField);
    const key=JSON.stringify({
      case:[caseId,recipe],colour:[palette,custom],display:[displayField,scalePreview && [caseId,recipe,preference(displayField)]],
      presets:[caseId,recipe,palette,mode,custom,preset?.id],
    }[section]);
    if(group.previewKey===key)return;
    group.previewKey=key;preview.replaceChildren();
    if(section==='colour'){
      preview.append(palettePair(palette,custom,true),element('h3','style-preview-name',labelOf('palette',palette)));
    }else if(scalePreview){
      const shelf=displayField==='arrayScale',sample=casePreview(caseId,shelf?'style-scale-shelf':'style-scale-inspection',shelf?5:1,null,recipe);
      sample.style.setProperty('--sample-scale',preference(displayField)/100);
      preview.append(sample,element('h3','style-preview-name',definition(displayField).label+' · '+preference(displayField)+'%'));
    }else if(section==='display'){
      const sample=element('div','style-type-sample');
      sample.append(element('strong','','Journal'),element('span','','Abstract'),element('p','','Reading typography · 阅读字体'));
      preview.append(sample);
    }else{
      const stage=casePreview(caseId,'style-hero',1,tile,recipe);
      if(section==='presets')presetSurface(stage,{palette,custom},mode);
      preview.append(stage,element('h3','style-preview-name',preset?.name || labelOf('caseId',caseId)));
      if(section==='presets'){
        const labels=[labelOf('palette',palette),labelOf('caseId',caseId),labelOf('mode',preset?.mode || preference('mode'))];
        if(preset?.roomCase){
          labels.push('ROOM '+labelOf('roomCase',preset.roomCase));
          if(preset.roomLight)labels.push(labelOf(appearance.roomLightField(preset.roomCase),preset.roomLight));
        }
        preview.append(element('p','style-preset-summary',labels.join(' · ')));
      }
    }
  }
  function sync(){
    if(caseAction && !caseAction.current())cancelCaseAction();
    if(page.hidden)return;
    renderUserPresets();
    for(const select of content.querySelectorAll('[data-appearance]'))select.value=String(preference(select.dataset.appearance));
    for(const name of ['roomLightWhite','roomLightBlackout'])
      $('style-'+name).parentElement.hidden=name!==appearance.roomLightField(preference('roomCase'));
    $('style-frost').checked=preference('frost');
    const custom=preference('custom');
    $('style-custom').hidden=preference('palette')!=='custom';
    for(const input of $('style-custom').querySelectorAll('input[type=color]')){
      const value=custom[input.dataset.customMode][input.dataset.customKey];
      input.value=value;input.nextElementSibling.textContent=value;
    }
    const presets=new Map([...appearance.builtinPresets,...appearance.userPresets].map(p=>[p.id,p]));
    for(const tile of content.querySelectorAll('.style-card')){
      const {palette,caseId,presetId,roomCase}=tile.dataset;
      const preset=presets.get(presetId);
      const active=preset?matches(preset):palette?palette===preference('palette'):roomCase
        ?roomCase===preference('roomCase'):caseId===preference('caseId');
      tile.setAttribute('aria-pressed',String(active));
      if(roomCase){
        const image=tile.querySelector('img'),url=roomPreview(roomCase);
        if(image.getAttribute('src')!==url)image.src=url;
      }
      if(caseId==='custom'){
        const image=tile.querySelector('img'),recipe=preference('customCase');
        if(!appearance.sameRecipe(recipe,imageRecipes.get(image))){
          imageRecipes.set(image,recipe);imageRequests.delete(image);
          image.removeAttribute('src');lazyHeroes.observe(image);
        }
      }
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
        for(const [key,title] of [['case','ARRAY CASE'],['room','ROOM CASE'],['colour','COLOUR SCHEME'],['display','DISPLAY'],['presets','PRESETS']])
          mountSection(key,title);
      }
      sync();
    },
    leave(){for(const group of sections.values())group.hoverCard=null;},
  });
})();
