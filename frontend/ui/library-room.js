'use strict';

// RhinE 2.4.1 room.js and the square-on ROOM Inspection in archive.js.
// MIT, Copyright (c) 2026 the Audio Archive authors. See SOURCES.md.
function createLibraryRoom({canvas,ctx,wake,journalCover,paintCover,selectionPlate}){
  const {clamp,mix,spring,stepSpring,snap,surface,polygonPath,quadImage,cornerMarks,sourceIdentity,spine}=libraryCanvas;
  const {front,behind,fill,slots,endGap,faces,rowAlpha,endFade,haze,swell}=roomScene;
  const strip=spring(0,9),rows=new Map(),hoverWaves=new Map();
  const material=surface(0,0).getContext('2d'),sample=surface(0,0).getContext('2d');
  let assets,browse,inspection,geometry,lighting,hover,needsSnap=true;
  let ratio=1,visibleReal=0,visibleDecorative=0,fallbackPending=false;

  function selectArtwork(scene,mode){
    const selection=roomArtwork.selection(scene,mode,wake);
    assets=selection;
    return {
      dispose(){
        selection.dispose();
        assets=browse=inspection=geometry=lighting=null;
        visibleReal=visibleDecorative=0;fallbackPending=false;
        reset();
        for(const buffer of [material,sample])buffer.canvas.width=buffer.canvas.height=0;
      },
      browse:{label:'ROOM',status:'idle',read:selection.browse,
        install(data){
          browse=data;
          lighting=roomScene.nodeIndex(data.meta.nodes);
        }},
      inspection:{label:'Inspection',status:'idle',read:selection.inspection,install(data){inspection=data;}},
      retry:selection.retry,
    };
  }

  function resize(width,height,scale){
    ratio=scale;
    geometry=browse && width>0 && height>0?roomScene.geometry(browse.meta,width,height):null;
    if(!geometry)return;
    for(const buffer of [material,sample])if(buffer.canvas.width!==canvas.width || buffer.canvas.height!==canvas.height){
      buffer.canvas.width=canvas.width;buffer.canvas.height=canvas.height;
    }
  }
  function reset(){
    needsSnap=true;rows.clear();hoverWaves.clear();hover=null;
  }
  function setHover(next){hover=next;}
  function targets(index,row,active,position,values){
    const delta=index-row.selected,selected=active && delta===0;
    return {lift:swell(delta,position,values)+(selected?values.selectedLift:0),
      clear:selected?1:0,gap:active?Math.sign(delta)*(browse.meta.gap??.3):0};
  }
  function step(dt,view,values){
    const {shelves,selection,group,appearance}=view;
    if(!geometry || !shelves.length)return false;
    const distance=group-strip.x;
    // Jump past the room only when the destination is beyond its visible fill.
    const reduced=appearance.reducedMotion || needsSnap || distance < -front || distance > fill;
    strip.to=group;
    let more=stepSpring(strip,dt,reduced);
    const first=Math.max(0,group-front-1),last=Math.min(shelves.length-1,group+behind);
    for(let n=first;n<=last;n++)if(!rows.has(n)){
      const selected=selection[n].sel;
      rows.set(n,{selected,scroll:spring(selected,9),cases:new Map()});
    }
    for(const [n,row] of rows){
      const position=n-strip.x;
      if((n<first || n>last) && (position<=-front-1 || position>=behind)){
        rows.delete(n);continue;
      }
      row.selected=selection[n].sel;
      row.scroll.to=row.selected;
      more=stepSpring(row.scroll,dt,reduced) || more;
      const start=Math.max(0,Math.ceil(row.scroll.x+slots[0]));
      const end=Math.min(shelves[n].journals.length-1,Math.floor(row.scroll.x+slots[1]));
      for(const i of row.cases.keys())if(i<start || i>end)row.cases.delete(i);
      for(let i=start;i<=end;i++){
        const valuesAtRest=targets(i,row,n===group,position,values);
        let state=row.cases.get(i);
        if(!state){
          state={lift:spring(valuesAtRest.lift,13),clear:spring(valuesAtRest.clear,8),gap:spring(valuesAtRest.gap,11)};
          row.cases.set(i,state);
        }
        state.lift.w=n===group?13:7;
        for(const key of ['lift','clear','gap']){
          state[key].to=valuesAtRest[key];
          more=stepSpring(state[key],dt,reduced) || more;
        }
      }
    }
    if(hover && !hoverWaves.has(hover.group))hoverWaves.set(hover.group,{slot:spring(hover.slot,14),height:spring(0,12)});
    for(const [group,wave] of hoverWaves){
      const active=hover?.group===group;
      if(active)wave.slot.to=hover.slot;
      wave.height.to=active?1:0;
      more=stepSpring(wave.slot,dt,reduced) || more;
      more=stepSpring(wave.height,dt,reduced) || more;
      if(!active && !wave.height.x)hoverWaves.delete(group);
    }
    needsSnap=false;
    return more;
  }

  function prepareInspection(group,index){
    const row=rows.get(group),state=row?.cases.get(index),{dx,dy}=browse.meta;
    if(!state || !geometry.box((group-strip.x)*dx,-(index-row.scroll.x+state.gap.x)*dy,state.lift.x))reset();
  }

  function items(view,values,press){
    const {shelves,group}=view,{meta}=browse;
    const visible=[];
    function place(item,position,y,z,restY=y,restZ=z){
      if(item.alpha<=0)return;
      const x=position*meta.dx,depth=geometry.depth(x,y,z);
      if(depth<1)return;
      const wave=hoverWaves.get(item.group);
      if(wave)z+=values.hoverLift*wave.height.x*Math.exp(-((item.slot-wave.slot.x)**2)/6)*
        clamp((behind+2-position)/2)*depth/meta.sel.depth;
      const box=geometry.box(x,y,z),rest=restY===y && restZ===z?box:geometry.box(x,restY,restZ);
      if(!box && !rest)return;
      visible.push({...item,x,y,z,box,rest,depth:wave?geometry.depth(x,y,z):depth,
        haze:haze(position),ground:geometry.depth(x,y,0)});
    }
    function fillShelf(group,position,scroll,selected,count,alpha){
      for(let i=Math.ceil(scroll+slots[0]);i<=scroll+slots[1];i++){
        if(count && i>=0 && i<count)continue;
        const slot=i+(count?i<0?-endGap:endGap:0),offset=slot-scroll;
        place({group,slot,alpha:alpha*endFade(offset)},position,-offset*meta.dy,swell(slot-selected,position,values));
      }
    }
    for(const [n,row] of rows){
      const position=n-strip.x,alpha=rowAlpha(position);
      if(!alpha)continue;
      const journals=shelves[n].journals;
      for(const [i,state] of row.cases){
        const selected=n===group && i===row.selected;
        const lift=selected?values.inspectionLift*press:0;
        const target=targets(i,row,n===group,position,values),offset=i-row.scroll.x;
        place({group:n,index:i,slot:i,journal:journals[i],selected,clear:clamp(state.clear.x),alpha:alpha*endFade(offset)},
          position,-(offset+state.gap.x)*meta.dy,state.lift.x+lift,
          -(offset+target.gap)*meta.dy,target.lift+lift);
      }
      fillShelf(n,position,row.scroll.x,row.selected,journals.length,alpha);
    }
    for(let offset=-front;offset<=fill;offset++){
      const n=group+offset,position=n-strip.x;
      if(!rows.has(n))fillShelf(n,position,0,0,0,rowAlpha(position));
    }
    return visible.sort((a,b)=>b.ground-a.ground);
  }

  function layersFor(item){
    const {meta}=browse,hasHaze=item.haze>0,hasFaces=item.haze<1;
    const level=roomScene.levelIndex(meta.levels,geometry.depth(item.x,item.y,item.z+meta.box[2]/2));
    const fallback=()=>{
      const sample=assets.sample('rest-L'+level,meta.levels[level],hasFaces,hasHaze);
      fallbackPending ||= !sample.complete;
      return sample;
    };
    const nodes=roomScene.lightNodes(meta,lighting,item.x,item.y);
    if(!nodes.length)return [{...fallback(),weight:1}];
    const materials=[];
    let fallbackWeight=0;
    for(const {sprite,weight} of nodes){
      const node=assets.sample(`node-${sprite.s}_${sprite.p}`,sprite,hasFaces,hasHaze);
      if(node.complete)materials.push({...node,weight});
      else fallbackWeight+=weight;
    }
    if(fallbackWeight)materials.push({...fallback(),weight:fallbackWeight});
    return materials;
  }

  function commands(item,materials){
    const {corners}=item.box;
    const layers=(entries,keys,opacity)=>entries.flatMap(({meta,images,weight})=>{
      const commands=[];
      for(const [key,fit] of keys){
        const rect=key==='haze'?meta.haze:meta.layers[key],image=images[key];
        if(image)commands.push({image,rect,m:roomScene.fit(meta.fit,corners,fit)});
      }
      return commands.length?[{commands,weight:weight*opacity}]:[];
    });
    const unselected=1-(item.clear??0);
    const mist=item.haze>0?layers(materials,[['haze','ABC']],unselected*clamp(3*item.haze)):[];
    const shell=item.haze<1?layers(materials,faces,unselected*(1-item.haze)):[];
    if(item.clear>0){
      const {sel}=browse.meta,m=roomScene.fit(sel.fit,corners,'ABC');
      shell.push({commands:[{image:browse.selected,rect:{off:[0,0],size:sel.size},m}],weight:item.clear});
      item.selectedWindow=sel.cover.map(point=>roomScene.mapPoint(m,point));
    }
    return {mist,shell};
  }

  function compositingRect(layers){
    let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
    for(const {commands} of layers)for(const {m,rect:{off:[x,y],size:[w,h]}} of commands){
      for(const point of [[x,y],[x+w,y],[x+w,y+h],[x,y+h]]){
        const [px,py]=roomScene.mapPoint(m,point);
        left=Math.min(left,px);top=Math.min(top,py);right=Math.max(right,px);bottom=Math.max(bottom,py);
      }
    }
    const x=clamp(Math.floor(left*ratio)-1,0,canvas.width),y=clamp(Math.floor(top*ratio)-1,0,canvas.height);
    return [x,y,Math.min(canvas.width,Math.ceil(right*ratio)+1)-x,Math.min(canvas.height,Math.ceil(bottom*ratio)+1)-y];
  }
  function paintLayers(buffer,commands){
    for(const {image,m:[a,b,c,d,e,f],rect:{off:[x,y],size:[w,h]}} of commands){
      buffer.setTransform(a*ratio,b*ratio,c*ratio,d*ratio,e*ratio,f*ratio);
      buffer.drawImage(image,x,y,w,h);
    }
    buffer.resetTransform();
  }
  function paintMaterial(layers,tint){
    if(!layers.length)return;
    const [x,y,w,h]=compositingRect(layers);
    if(w<=0 || h<=0)return;
    material.clearRect(x,y,w,h);
    if(layers.length===1 && (layers[0].weight===1 || layers[0].commands.length===1)){
      material.globalAlpha=layers[0].weight;
      paintLayers(material,layers[0].commands);
    }else{
      // Composite each source node in isolation, then interpolate its
      // premultiplied pixels once. A null face contributes transparent pixels.
      material.globalCompositeOperation='lighter';
      for(const layer of layers){
        sample.clearRect(x,y,w,h);
        paintLayers(sample,layer.commands);
        material.globalAlpha=layer.weight;
        material.drawImage(sample.canvas,x,y,w,h,x,y,w,h);
      }
    }
    material.globalCompositeOperation='source-atop';
    material.globalAlpha=tint;
    material.fillStyle=browse.meta.fade;
    material.fillRect(x,y,w,h);
    material.globalCompositeOperation='source-over';
    ctx.drawImage(material.canvas,x,y,w,h,x/ratio,y/ratio,w/ratio,h/ratio);
  }

  function drawCase(item,appearance){
    const {meta}=browse,clear=item.clear??0;
    const {mist,shell}=commands(item,item.materials??[]);
    const tint=roomScene.tint(meta,item.x,item.y,item.depth);
    const hazeTint=roomScene.hazeTint(tint,item.haze),coverTint=tint>0?hazeTint:0;
    const coverWindow=geometry.cover(item.x,item.y,item.z);
    const coverQuad=item.selectedWindow
      ?coverWindow.map((point,i)=>point.map((v,j)=>mix(v,item.selectedWindow[i][j],clear))):coverWindow;
    ctx.save();
    ctx.globalAlpha=item.alpha;
    if(item.cover)paintCover(item.cover,coverQuad,0,0,1,
      !appearance.frost && item.haze<=.5?1:clear,mix(coverTint,tint,clear),meta.fade);
    else{
      polygonPath(ctx,coverQuad);
      ctx.fillStyle=appearance.colors.well;ctx.fill();
      if(coverTint){ctx.globalAlpha*=coverTint;ctx.fillStyle=meta.fade;ctx.fill();ctx.globalAlpha=item.alpha;}
    }
    paintMaterial(mist,hazeTint);
    paintMaterial(shell,tint);
    ctx.restore();
    return item.selected && clear>.6?item.selectedWindow:null;
  }

  function edgeFade(color){
    const {width,height}=geometry;
    const right=ctx.createLinearGradient(width-100,0,width,0);
    right.addColorStop(0,color+'00');right.addColorStop(1,color);
    ctx.fillStyle=right;ctx.fillRect(width-100,0,100,height);
    const edge=height-60,bottom=ctx.createLinearGradient(0,height-155,0,edge);
    bottom.addColorStop(0,color+'00');bottom.addColorStop(1,color);
    ctx.fillStyle=bottom;ctx.fillRect(0,height-155,width,95);
    ctx.fillStyle=color;ctx.fillRect(0,edge,width,60);
  }

  function draw(view,values,press,fade,hitAreas){
    if(!geometry)return null;
    const {appearance,group,selection}=view,{meta,plate}=browse;
    ctx.drawImage(plate,...geometry.plate);
    const visible=items(view,values,press);
    assets.beginFrame();
    fallbackPending=false;
    const nearest=visible.filter(item=>item.journal && item.box).sort((a,b)=>{
      const distance=item=>Math.abs(item.group-group)*12+Math.abs(item.index-selection[item.group].sel);
      return distance(a)-distance(b);
    });
    for(const item of nearest.slice(0,96))item.cover=journalCover(item.journal);
    for(let i=visible.length-1;i>=0;i--){
      const item=visible[i];
      if(item.box && (item.clear??0)<1)item.materials=layersFor(item);
    }
    let real=0,decorative=0,selected;
    for(const item of visible){
      const {group,index,slot,journal,box,rest}=item;
      if(hitAreas && rest)hitAreas.push({group,index,slot,quad:roomScene.convexHull(rest.points)});
      if(!box)continue;
      if(journal)real++;else decorative++;
      const marks=drawCase(item,appearance);
      if(marks){
        cornerMarks(ctx,marks,appearance.colors.accent,item.alpha*(1-fade));
        selected={marks,journal};
      }
      if(hitAreas && hover?.group===group && hover?.slot===slot && !item.selected){
        polygonPath(ctx,roomScene.convexHull(box.points));
        ctx.save();ctx.globalAlpha=item.alpha;ctx.lineWidth=1.5;ctx.strokeStyle=appearance.colors.accent;ctx.stroke();ctx.restore();
      }
    }
    const valley=meta.valley && assets.valley();
    if(valley)ctx.drawImage(valley,...geometry.plate);
    assets.endFrame();
    if(selected && !fade)selectionPlate(sourceIdentity(selected.journal),selected.marks[1]);
    edgeFade(appearance.colors.bg);
    const countsChanged=real!==visibleReal || decorative!==visibleDecorative;
    visibleReal=real;visibleDecorative=decorative;
    return countsChanged;
  }

  function inspectionPose(scale){
    if(!inspection || !geometry)return null;
    const {meta}=inspection,frame=meta.inspect[0],{width,height}=geometry;
    const crop=frame.crop??[0,0,...meta.inspect_res];
    const [x,y,w,h]=crop;
    const ppu=browse.meta.camera.f*geometry.scale/browse.meta.sel.depth;
    const natural=ppu/meta.inspect_ppu*2.05;
    const normal=Math.min(natural,width*.9/w,Math.max(1,height-190)/h);
    const k=Math.min(normal*scale/100,Math.max(1,width-16)/w,Math.max(1,height-128)/h);
    const ox=width*.49-frame.center[0]*k,oy=height*.5-frame.center[1]*k;
    return {k,ox,oy,frame,bounds:{x:ox+x*k,y:oy+y*k,width:w*k,height:h*k}};
  }
  function drawInspection(journal,appearance,fade){
    const pose=inspectionPose(appearance.inspectionScale);
    if(!pose || !fade)return;
    const {frame,bounds,ox,oy,k}=pose,{width,height}=geometry;
    ctx.save();ctx.globalAlpha=.82*fade;ctx.fillStyle=browse.meta.fade;ctx.fillRect(0,0,width,height);
    ctx.globalAlpha=fade;
    quadImage(ctx,journalCover(journal).image,frame.cover,ox,oy,k);
    ctx.drawImage(inspection.image,bounds.x,bounds.y,bounds.width,bounds.height);
    if(frame.label)spine(ctx,frame.label,ox,oy,k,sourceIdentity(journal),appearance);
    cornerMarks(ctx,libraryCanvas.transformedQuad(frame.cover,ox,oy,k),appearance.colors.accent);
    ctx.restore();
  }

  return {
    selectArtwork,resize,reset,setHover,step,draw,prepareInspection,inspectionPose,drawInspection,
    get ready(){return Boolean(geometry);},
    get inspectionReady(){return Boolean(inspection);},
    get degraded(){return Boolean(assets?.failed);},
    get fallbackPending(){return fallbackPending;},
    measure(){
      if(!geometry)return null;
      return {roomScene:assets.scene,roomMode:assets.mode,roomScale:`${geometry.scale.toFixed(3)}×`,
        roomVisibleJournals:visibleReal,roomVisibleDecorative:visibleDecorative};
    },
  };
}
