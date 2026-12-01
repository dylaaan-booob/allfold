'use strict';

// RhinE 2.4.1 semantic palettes. See SOURCES.md and licenses/RhinE-MIT.txt.
window.allfoldAppearance=(()=>{
  const palettes={
    classic:{label:'CLASSIC',
      light:{
        'bg':'#eeede7','fg':'#252821','fg-soft':'#4d4f49','text-muted':'#63665d',
        'mark':'#8d9185','line-dim':'#8a8a84','line-faint':'#cacac3','hair':'#d2d1cb',
        'panel':'#f4f3ee','panel-hi':'#faf9f4','case':'#e4e2da','case-hi':'#fbfaf5',
        'well':'#e3e2db','accent':'#ff7a01','on-accent':'#0b0b0b',
      },
      dark:{
        'bg':'#0b0b0b','fg':'#f2f0ea','fg-soft':'#bbb9b4','text-muted':'#8c8b88',
        'mark':'#8a8984','line-dim':'#73726f','line-faint':'#393938','hair':'#30302f',
        'panel':'#111110','panel-hi':'#181817','case':'#1b1b1a','case-hi':'#2b2b29',
        'well':'#121212','accent':'#ff7a01','on-accent':'#0b0b0b',
      },
    },
    hazard:{label:'HAZARD',
      light:{
        'bg':'#ebe8dc','fg':'#1a1a16','fg-soft':'#45443c','text-muted':'#5f5d53',
        'mark':'#86857d','line-dim':'#8a877c','line-faint':'#c5c3b8','hair':'#cecbc0',
        'panel':'#f2efe2','panel-hi':'#f8f5e8','case':'#dfdcd1','case-hi':'#f9f6e9',
        'well':'#dfdcd1','accent':'#f2b800','on-accent':'#1a1a16',
      },
      dark:{
        'bg':'#0d0d0b','fg':'#f2efe4','fg-soft':'#bcb8ab','text-muted':'#8f8b7f',
        'mark':'#8a8982','line-dim':'#6f6c62','line-faint':'#3b3a37','hair':'#32312e',
        'panel':'#131310','panel-hi':'#1a1a17','case':'#1d1d1a','case-hi':'#2d2c29',
        'well':'#141412','accent':'#ffcf1a','on-accent':'#0d0d0b',
      },
    },
    flare:{label:'FLARE',
      light:{
        'bg':'#ff6b1a','fg':'#060403','fg-soft':'#3b1f0f','text-muted':'#4a2610',
        'mark':'#87390f','line-dim':'#7a3810','line-faint':'#d25916','hair':'#dc5c17',
        'panel':'#ff6e1b','panel-hi':'#ff711b','case':'#f16519','case-hi':'#ff721c',
        'well':'#f16519','accent':'#ffffff','on-accent':'#060403',
      },
      dark:{
        'bg':'#140a05','fg':'#ffe9da','fg-soft':'#ffb991','text-muted':'#d98a5c',
        'mark':'#95847a','line-dim':'#9a5a35','line-faint':'#433730','hair':'#3a2e27',
        'panel':'#1a100a','panel-hi':'#211611','case':'#241914','case-hi':'#342922',
        'well':'#1b110c','accent':'#ff6b1a','on-accent':'#140a05',
      },
    },
    field:{label:'FIELD',
      light:{
        'bg':'#edf1e6','fg':'#1c261a','fg-soft':'#435040','text-muted':'#59665a',
        'mark':'#888f84','line-dim':'#859183','line-faint':'#c7cdc1','hair':'#d0d4c9',
        'panel':'#f4f7ed','panel-hi':'#fafef3','case':'#e1e5da','case-hi':'#fbfff4',
        'well':'#e1e5da','accent':'#1fa84f','on-accent':'#1c261a',
      },
      dark:{
        'bg':'#090d09','fg':'#e7f1e3','fg-soft':'#b2c0ad','text-muted':'#869683',
        'mark':'#838a80','line-dim':'#66755f','line-faint':'#363b35','hair':'#2d322c',
        'panel':'#0f130e','panel-hi':'#151a15','case':'#181d18','case-hi':'#282c27',
        'well':'#101410','accent':'#4fdc76','on-accent':'#090d09',
      },
    },
    front:{label:'COLD FRONT',
      light:{
        'bg':'#e9eef3','fg':'#15202b','fg-soft':'#3e4a57','text-muted':'#56636f',
        'mark':'#838b93','line-dim':'#84909b','line-faint':'#c3c9cf','hair':'#cbd1d7',
        'panel':'#f0f5f9','panel-hi':'#f6fbff','case':'#dde2e8','case-hi':'#f7fcff',
        'well':'#dde2e8','accent':'#1f6fff','on-accent':'#e9eef3',
      },
      dark:{
        'bg':'#070a0f','fg':'#e5edf6','fg-soft':'#aebccb','text-muted':'#83919f',
        'mark':'#81868d','line-dim':'#5f6d7b','line-faint':'#34383d','hair':'#2b2f34',
        'panel':'#0d1015','panel-hi':'#13171c','case':'#161a1f','case-hi':'#26292f',
        'well':'#0e1116','accent':'#3d8bff','on-accent':'#070a0f',
      },
    },
    hearth:{label:'HEARTH',
      light:{
        'bg':'#f1e7d8','fg':'#2a1b0f','fg-soft':'#55402d','text-muted':'#6c5440',
        'mark':'#918577','line-dim':'#9a826b','line-faint':'#cdc2b4','hair':'#d5cabc',
        'panel':'#f7eede','panel-hi':'#fdf4e4','case':'#e6dbcd','case-hi':'#fef5e5',
        'well':'#e6dbcd','accent':'#c9631c','on-accent':'#2a1b0f',
      },
      dark:{
        'bg':'#140b05','fg':'#f5e6d0','fg-soft':'#cdb497','text-muted':'#a2876c',
        'mark':'#8f8374','line-dim':'#78604a','line-faint':'#41372e','hair':'#382e26',
        'panel':'#1a100a','panel-hi':'#211710','case':'#231a13','case-hi':'#332921',
        'well':'#1b120b','accent':'#f29a3f','on-accent':'#140b05',
      },
    },
    livewire:{label:'LIVEWIRE',
      light:{
        'bg':'#dce85c','fg':'#10171a','fg-soft':'#2c3622','text-muted':'#3e4a2c',
        'mark':'#7a833c','line-dim':'#6f7d34','line-faint':'#b7c250','hair':'#bfcb53',
        'panel':'#e3ef5e','panel-hi':'#e9f560','case':'#d0dc58','case-hi':'#eaf660',
        'well':'#d0dc58','accent':'#17699a','on-accent':'#dce85c',
      },
      dark:{
        'bg':'#0b1012','fg':'#dbea4a','fg-soft':'#b8c650','text-muted':'#929e48',
        'mark':'#7d8731','line-dim':'#6a7340','line-faint':'#353c1d','hair':'#2d331b',
        'panel':'#101513','panel-hi':'#171c15','case':'#191f16','case-hi':'#282e1a',
        'well':'#111714','accent':'#5cc4ee','on-accent':'#0b1012',
      },
    },
    matcha:{label:'MATCHA',
      light:{
        'bg':'#f4efdf','fg':'#232c1a','fg-soft':'#46512f','text-muted':'#5b6444',
        'mark':'#8f9180','line-dim':'#8d9470','line-faint':'#ceccbc','hair':'#d7d4c3',
        'panel':'#fbf5e5','panel-hi':'#fffbeb','case':'#e8e4d4','case-hi':'#fffcec',
        'well':'#e8e4d4','accent':'#5f8d2e','on-accent':'#232c1a',
      },
      dark:{
        'bg':'#12170e','fg':'#f0e9d3','fg-soft':'#cdc6ad','text-muted':'#a39e86',
        'mark':'#8c8a7a','line-dim':'#6d735c','line-faint':'#3f4136','hair':'#36392e',
        'panel':'#181c13','panel-hi':'#1e2319','case':'#21251c','case-hi':'#313429',
        'well':'#191d14','accent':'#a3c95e','on-accent':'#12170e',
      },
    },
  };
  const modes=['light','dark'],customKeys=['bg','fg','accent'];
  const rgb=hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
  const hexByte=channel=>Math.max(0,Math.min(255,Math.round(channel))).toString(16).padStart(2,'0');
  function luminance(hex){
    const [r,g,b]=rgb(hex).map(value=>{
      const channel=value/255;
      return channel<=.04045?channel/12.92:((channel+.055)/1.055)**2.4;
    });
    return .2126*r+.7152*g+.0722*b;
  }
  function contrast(a,b){return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);}
  function deriveCustomMode(source,mode){
    const reference=palettes.classic[mode],from=rgb(reference.bg),to=rgb(reference.fg);
    const bg=rgb(source.bg),fg=rgb(source.fg),colors={...source};
    for(const [key,value] of Object.entries(reference)){
      if(customKeys.includes(key) || key==='on-accent')continue;
      const referenceColor=rgb(value);
      const steps=from.flatMap((v,i)=>Math.abs(to[i]-v)>8?[(referenceColor[i]-v)/(to[i]-v)]:[]);
      const step=steps.length?steps.reduce((sum,value)=>sum+value,0)/steps.length:.5;
      colors[key]='#'+bg.map((v,i)=>hexByte(v+(fg[i]-v)*step)).join('');
    }
    const accent=luminance(source.accent);
    colors['on-accent']=contrast(luminance(source.bg),accent)>contrast(luminance(source.fg),accent)?source.bg:source.fg;
    return Object.freeze(colors);
  }
  function color(value){
    if(typeof value==='string' && /^#[0-9a-f]{6}$/i.test(value))return value.toLowerCase();
  }
  function customSources(value){
    const custom={};
    for(const mode of modes){
      const source={};
      for(const key of customKeys)source[key]=color(value?.[mode]?.[key])??palettes.classic[mode][key];
      custom[mode]=Object.freeze(source);
    }
    return Object.freeze(custom);
  }
  function paletteColors(id,mode,custom=preferences.custom){
    return id==='custom'?deriveCustomMode(custom[mode],mode):{...palettes[id][mode]};
  }
  const sizes=Object.freeze({caption:9,label:13,body:15,coverIdentity:18,coverHeading:26});
  const textSizes={'caption':11,'small':12,'body':14,'abstract':16,'journal-title':25};
  const rules={thin:1,heavy:2};
  const systemSans='system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", "MiSans", sans-serif';
  const mono='"Geist Mono", "MiSans", ui-monospace, monospace';
  const reading='"Source Sans 3", "MiSans", system-ui, sans-serif';
  const display='"Novecento Sans Wide", "MiSans", system-ui, sans-serif';
  const choice=(name,label,defaultValue,entries)=>Object.freeze({
    id:'appearance.'+name,name,label,type:'enum',defaultValue,
    options:Object.freeze(entries.map(([value,label])=>Object.freeze({value,label}))),
  });
  const percentage=(name,label,levels)=>choice(name,label,100,levels.map(level=>[level,level+'%']));
  const caseIds=['white','blackout','marble','hazard','glass','frost','red','blue','coral','tide','aurora','custom'];
  const caseColors=Object.freeze(['#f1efe8','#d9cfbb','#b9b2a5','#8a8d84','#5f6570','#2b3240','#1d1d1f',
    '#b7372b','#e2722b','#e6c44a','#7fa37a','#84aecb','#a596c8','#e3a2ae']);
  const casePatterns=Object.freeze({none:'NONE',stripes:'STRIPES',blocks:'BLOCKS',band:'EDGE BAND'});
  const defaultCustomCase=Object.freeze({base:'#2b3240',accent:'#e2722b',pattern:'stripes'});
  function customCaseRecipe(value) {
    const base=color(value?.base),accent=color(value?.accent),pattern=value?.pattern;
    if(caseColors.includes(base) && caseColors.includes(accent) && typeof pattern==='string' &&
        Object.hasOwn(casePatterns,pattern))return Object.freeze({base,accent,pattern});
  }
  const sameRecipe=(a,b)=>a?.base===b?.base && a?.accent===b?.accent && a?.pattern===b?.pattern;
  const roomMaterials=Object.freeze({frost:'cream',glass:'glass',white:'white',blackout:'blackout'});
  const roomLightField=material=>({white:'roomLightWhite',blackout:'roomLightBlackout'})[material];
  const roomScene=(material,light)=>roomMaterials[material]+(light?'-'+light:'');
  const roomSelections=[
    choice('roomCase','ROOM case','frost',Object.keys(roomMaterials).map(id=>[id,id.toUpperCase()])),
    choice('roomLightWhite','ROOM light','l2',[['l2','TOP LIGHT'],['l3','BACKLIGHT'],['l5','TWO-TONE']]),
    choice('roomLightBlackout','ROOM light','l1',[['l1','WARM KEY'],['l5','TWO-TONE'],['l6','SOFTBOX']]),
  ];
  const selections=Object.freeze([
    choice('palette','Palette','classic',[...Object.entries(palettes).map(([key,palette])=>[key,palette.label]),['custom','CUSTOM']]),
    choice('mode','Mode','light',[['light','Light'],['dark','Dark'],['system','System']]),
    choice('caseId','ARRAY case','white',caseIds.map(id=>[id,id.toUpperCase()])),
    choice('uiFont','Interface font','geist-mono',[['geist-mono','Geist Mono'],['system-sans','System Sans']]),
    choice('readingFont','Reading font','source-sans-3',[['source-sans-3','Source Sans 3'],['system-sans','System Sans']]),
    percentage('abstractSize','Abstract size',[100,110,125]),
    percentage('uiTextSize','Interface text size',[80,90,100,110,125,150]),
    percentage('arrayScale','ARRAY scale',[80,90,100,115,130]),
    percentage('inspectionScale','Inspection scale',[100,115,130,150]),
    choice('gridDensity','GRID density',24,[[12,'12 · Large'],[24,'24 · Standard'],[48,'48 · Compact'],[80,'80 · Dense']]),
    choice('motion','Motion','system',[['system','Follow system'],['reduce','Reduce motion']]),
    ...roomSelections,
  ]);
  const definition=Object.fromEntries(selections.map(parameter=>[parameter.name,parameter]));
  const builtinPresets=Object.freeze([
    ['CLASSIC','classic','white'],['BLACKOUT','classic','blackout'],['HAZARD','hazard','hazard'],
    ['HEARTH','hearth','frost'],['MATCHA','matcha','marble'],['COLD FRONT','front','tide'],
    ['LIVEWIRE','livewire','glass'],['FLARE','flare','coral'],
  ].map(([name,palette,caseId])=>Object.freeze({id:'builtin:'+caseId,name,palette,caseId})));
  const editableColors={'bg':'Background','fg':'Foreground','fg-soft':'Soft foreground','text-muted':'Muted text',
    'panel':'Panel','line-dim':'Divider','accent':'Accent','on-accent':'On accent'};
  const colorParameters=Object.freeze([...Object.keys(palettes),'custom'].flatMap(palette=>
    modes.flatMap(mode=>(palette==='custom'?customKeys:Object.keys(editableColors)).map(name=>Object.freeze({
      id:'appearance.palette.'+palette+'.'+mode+'.'+name,palette,mode,name,label:editableColors[name],type:'color',
      defaultValue:(palette==='custom'?palettes.classic:palettes[palette])[mode][name],
    })))));
  function validate(parameter,value){
    if(parameter.type==='enum')return parameter.options.find(option=>option.value===value)?.value;
    if(parameter.type==='color')return color(value);
  }
  function loadPresets(records){
    const presets=[],ids=new Set();
    for(const record of Array.isArray(records)?records:[]){
      const {id,name,palette,mode,caseId,custom,customCase,roomCase,roomLight}=record??{};
      if(typeof id!=='string' || !id.startsWith('user:') || ids.has(id) || typeof name!=='string' || !name.trim())continue;
      if(!validate(definition.palette,palette) || !validate(definition.mode,mode) || !validate(definition.caseId,caseId))continue;
      const preset={id,name,palette,mode,caseId};
      if(roomCase!==undefined){
        if(!validate(definition.roomCase,roomCase))continue;
        const lightField=roomLightField(roomCase);
        if(lightField ? !validate(definition[lightField],roomLight) : roomLight!==null)continue;
        Object.assign(preset,{roomCase,roomLight});
      }
      if(palette==='custom'){
        if(!modes.every(mode=>customKeys.every(key=>color(custom?.[mode]?.[key]))))continue;
        preset.custom=customSources(custom);
      }
      if(caseId==='custom'){
        preset.customCase=customCaseRecipe(customCase);
        if(!preset.customCase)continue;
      }
      presets.push(Object.freeze(preset));
      ids.add(id);
    }
    return Object.freeze(presets);
  }

  const preferenceKey='allfold.ui.appearance',subscribers=new Set(),beforeSubscribers=new Set();
  const systemDark=window.matchMedia?.('(prefers-color-scheme: dark)');
  const systemReduce=window.matchMedia?.('(prefers-reduced-motion: reduce)');
  function resolveMode(mode){return mode==='system'?(systemDark?.matches?'dark':'light'):mode;}
  let preferences,overrides={},current,storageError='';
  function load(){
    let record;
    try{record=JSON.parse(localStorage.getItem(preferenceKey));}
    catch{storageError='无法读取已保存的外观偏好';}
    const values=Object.fromEntries(selections.map(parameter=>[parameter.name,
      validate(parameter,record?.[parameter.name])??parameter.defaultValue]));
    return {...values,custom:customSources(record?.custom),frost:record?.frost!==false,
      customCase:customCaseRecipe(record?.customCase)??defaultCustomCase,userPresets:loadPresets(record?.userPresets)};
  }
  function persist(){
    try{localStorage.setItem(preferenceKey,JSON.stringify(preferences));storageError='';}
    catch{storageError='外观偏好已应用，本次更改未保存';}
    publish();
  }
  function applyCombination({palette,caseId,mode,custom,customCase,roomCase,roomLight},reset=false){
    preferences.palette=palette;
    preferences.caseId=caseId;
    if(mode!==undefined)preferences.mode=mode;
    if(custom!==undefined)preferences.custom=custom;
    if(customCase!==undefined)preferences.customCase=customCase;
    if(roomCase!==undefined){
      preferences.roomCase=roomCase;
      const lightField=roomLightField(roomCase);
      if(lightField)preferences[lightField]=roomLight;
    }
    if(reset)for(const {name,defaultValue} of roomSelections)preferences[name]=defaultValue;
    persist();
  }
  function resolve(){
    const selected=Object.fromEntries(selections.map(({id,name})=>[name,overrides[id]??preferences[name]]));
    const resolvedMode=resolveMode(selected.mode);
    const custom=selected.palette==='custom',prefix='appearance.palette.'+selected.palette+'.'+resolvedMode+'.';
    const base=custom?preferences.custom[resolvedMode]:palettes[selected.palette][resolvedMode];
    const branch=Object.freeze(Object.fromEntries(Object.entries(base).map(([name,value])=>[name,overrides[prefix+name]??value])));
    const colors=custom?deriveCustomMode(branch,resolvedMode):branch;
    const fonts=Object.freeze({ui:selected.uiFont==='system-sans'?systemSans:mono,
      reading:selected.readingFont==='system-sans'?systemSans:reading,mono,display});
    const hasActiveOverrides=selections.some(({id})=>Object.hasOwn(overrides,id)) ||
      Object.keys(base).some(name=>Object.hasOwn(overrides,prefix+name));
    const canvasSizes=Object.freeze(Object.fromEntries(Object.entries(sizes).map(([name,px])=>[name,px*selected.uiTextSize/100])));
    const roomLight=selected[roomLightField(selected.roomCase)]??null;
    return Object.freeze({...selected,resolvedMode,roomLight,roomScene:roomScene(selected.roomCase,roomLight),
      colors,fonts,sizes:canvasSizes,hasActiveOverrides,
      customCase:preferences.customCase,frost:preferences.frost,
      reducedMotion:selected.motion==='reduce' || Boolean(systemReduce?.matches)});
  }
  function publish(){
    const previous=current;
    current=resolve();
    const colorsChanged=!previous || Object.keys(current.colors).some(key=>current.colors[key]!==previous.colors[key]);
    const fontsChanged=!previous || previous.uiFont!==current.uiFont || previous.readingFont!==current.readingFont;
    const sizeChanged=!previous || previous.abstractSize!==current.abstractSize;
    const motionChanged=!previous || previous.reducedMotion!==current.reducedMotion;
    const uiTextSizeChanged=previous?.uiTextSize!==current.uiTextSize;
    const caseChanged=previous?.caseId!==current.caseId ||
      (current.caseId==='custom' && !sameRecipe(previous.customCase,current.customCase));
    const roomSceneChanged=previous?.roomScene!==current.roomScene || previous?.resolvedMode!==current.resolvedMode;
    const change={current,previous,colorsChanged,fontsChanged,sizeChanged,motionChanged,uiTextSizeChanged,caseChanged,roomSceneChanged,
      arrayScaleChanged:previous?.arrayScale!==current.arrayScale,inspectionScaleChanged:previous?.inspectionScale!==current.inspectionScale,
      gridDensityChanged:previous?.gridDensity!==current.gridDensity};
    for(const callback of beforeSubscribers)callback(change);
    const root=window.document?.documentElement;
    if(root){
      if(!previous){
        for(const [name,width] of Object.entries(rules))root.style.setProperty('--rule-'+name,width+'px');
      }
      if(uiTextSizeChanged){
        root.style.setProperty('--ui-text-scale',String(current.uiTextSize/100));
        for(const [name,size] of Object.entries(textSizes))
          root.style.setProperty('--text-'+name,(name==='abstract'?size:size*current.uiTextSize/100)+'px');
      }
      if(colorsChanged)for(const [name,value] of Object.entries(current.colors))root.style.setProperty('--'+name,value);
      if(fontsChanged)for(const [name,value] of Object.entries(current.fonts))root.style.setProperty('--font-'+name,value);
      if(sizeChanged)root.style.setProperty('--abstract-scale',String(current.abstractSize/100));
      if(motionChanged)root.dataset.reducedMotion=String(current.reducedMotion);
      root.style.colorScheme=current.resolvedMode;
    }
    for(const callback of subscribers)callback(change);
  }
  preferences=load();
  publish();
  for(const media of [systemDark,systemReduce])media?.addEventListener('change',publish);

  return Object.freeze({
    selections,colorParameters,validate,paletteColors,resolveMode,builtinPresets,caseColors,casePatterns,sameRecipe,roomLightField,roomScene,
    get userPresets(){return preferences.userPresets;},
    savePreset(name){
      if(typeof name!=='string' || !name.trim())throw new TypeError('Enter a preset name');
      const {palette,mode,caseId,custom,customCase,roomCase}=preferences;
      const preset={id:'user:'+crypto.randomUUID(),name:name.trim(),palette,mode,caseId,
        roomCase,roomLight:preferences[roomLightField(roomCase)]??null};
      if(palette==='custom')preset.custom=custom;
      if(caseId==='custom')preset.customCase=customCase;
      preferences.userPresets=Object.freeze([...preferences.userPresets,Object.freeze(preset)]);
      persist();
      return preset.id;
    },
    applyPreset(id){
      const preset=builtinPresets.find(preset=>preset.id===id)??preferences.userPresets.find(preset=>preset.id===id);
      if(preset)applyCombination(preset);
    },
    deletePreset(id){
      if(preferences.userPresets.some(preset=>preset.id===id)){
        preferences.userPresets=Object.freeze(preferences.userPresets.filter(preset=>preset.id!==id));
        persist();
      }
    },
    restoreDefaultPreset(){
      applyCombination({palette:definition.palette.defaultValue,caseId:definition.caseId.defaultValue,mode:definition.mode.defaultValue},true);
    },
    get current(){return current;},
    get storageError(){return storageError;},
    preference:name=>preferences[name],
    setPreference(name,value){
      if(name==='frost' && typeof value==='boolean'){preferences.frost=value;persist();return;}
      const parameter=Object.hasOwn(definition,name)?definition[name]:undefined;
      if(!parameter || validate(parameter,value)===undefined)throw new TypeError('Invalid appearance preference');
      preferences[name]=value;
      persist();
    },
    setCustomCase(recipe){
      const customCase=customCaseRecipe(recipe);
      if(!customCase)throw new TypeError('Invalid custom case recipe');
      preferences.customCase=customCase;
      preferences.caseId='custom';
      persist();
    },
    setCustomColor(mode,key,value){
      const normalized=color(value);
      if(!modes.includes(mode) || !customKeys.includes(key) || !normalized)throw new TypeError('Invalid custom color');
      const custom=preferences.custom;
      preferences.custom=customSources({...custom,[mode]:{...custom[mode],[key]:normalized}});
      persist();
    },
    setOverrides(values){overrides=values;publish();},
    parameterValue(parameter){
      if(parameter.type!=='color')return current[parameter.name];
      return overrides[parameter.id]??(parameter.palette==='custom'?preferences.custom[parameter.mode][parameter.name]:parameter.defaultValue);
    },
    subscribeBefore(callback){beforeSubscribers.add(callback);return ()=>beforeSubscribers.delete(callback);},
    subscribe(callback){subscribers.add(callback);return ()=>subscribers.delete(callback);},
  });
})();
