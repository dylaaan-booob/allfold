'use strict';
// RhinE archive.js / motion.js with the Canvas affine drawing adaptation.
// See SOURCES.md for the browser adaptation boundary.
const libraryShelves = (() => {
  const arrayStage = document.getElementById('library-array-template').content.firstElementChild.cloneNode(true);
  const $ = id => arrayStage.querySelector('#'+id);
  const debug = window.createArrayDebug(arrayStage,measureScene);
  const collection = arrayStage.querySelector('.collection');
  const collectionControls = arrayStage.querySelector('.collection-bottom');
  const inspectionControls = arrayStage.querySelector('.inspection-controls');
  const journalView = $('journal-view'), inspectButton = $('open-journal-more');
  const artworkStatus=$('library-array-status');
  const canvas = $('array'), ctx = canvas.getContext('2d');
  const browseLabel=()=>inRoom()
    ?'期刊 ROOM：左右键选期刊，上下键切换货架，Enter 查看'
    :'期刊 ARRAY：上下键选期刊，左右键切换货架，Enter 查看';
  let layout='array',explicitKey=null;
  const inRoom=()=>layout==='room';
  arrayStage.hidden=true;
  canvas.setAttribute('aria-label',browseLabel());
  let effectiveAppearance = window.allfoldAppearance.current;
  function canvasFont(role, size, weight = 400) {
    return libraryCanvas.font(effectiveAppearance,role,size,weight);
  }
  let {minSlots,maxSlots}=debug.values;
  let scene;
  const {mix,easeInOut,clamp,spring:Spring,surface,sourceIdentity,transformedQuad}=libraryCanvas;
  const pad = n => String(n).padStart(2, '0');
  // Browser CSS pixels are logical dp; round only at the device-pixel boundary.
  const dp = value => Math.round(value * (devicePixelRatio || 1)) / (devicePixelRatio || 1);
  function stepSpring(s, dt) {
    return libraryCanvas.stepSpring(s,dt,effectiveAppearance.reducedMotion);
  }
  const paintSharedCover=libraryCanvas.coverPainter(ctx);
  const room=createLibraryRoom({canvas,ctx,wake,journalCover,paintCover:paintSharedCover,selectionPlate});
  const roomView=()=>({shelves,selection:rows,group:selectedShelf,appearance:effectiveAppearance});

  let logicalGroups = [], shelves = [], rows = [], journalMeta, railMeta, arrayClear, arrayFrost, railImages;
  const covers=new Map(),hitAreas=[];
  let tintContours=new WeakMap(), accentedRails=new WeakMap();
  let placeholderRevision=0, structure='', dataReady=false, onSelect;
  let journalByKey=new Map();
  let selectedShelf=0,focusSource=null;
  const strip = Spring(0, 9), selectedDepth=Spring(0,9);
  let inspectionFrames = [];
  const inspection = {time:0,target:0,duration:debug.values.totalDurationMs / 1000,liftEndMs:debug.values.liftEndMs};
  let inspectionReplay=null, replayInspectorAvailable=false, shelfReallocationPending=false;
  const replaySubscribers=new Set();
  let publishedReplayStatus;
  const arrayActive=()=>arrayStage.isConnected && !arrayStage.closest('[hidden],[inert]') && window.workspaceNavigation.current()==='library';
  const inspecting=()=>!journalView.hidden;
  const inspectionMoving=()=>inspection.time!==(inspection.target?inspection.duration:0);
  const sceneReady=()=>inRoom()?room.ready:Boolean(scene);
  const inspectionReady=()=>inRoom()?room.inspectionReady:inspectionFrames.length===60;
  const waitingForInspection=()=>Boolean(inspection.target && !inspectionReady());
  const holdingLift=()=>waitingForInspection() && (effectiveAppearance.reducedMotion || inspection.time>=liftDuration());
  const blocked=()=>window.allfoldLayout.modalActive() || arrayStage.closest('[inert]');
  function refreshArrayControls() {
    const active=arrayActive(), available=active && !blocked() && dataReady && sceneReady();
    inspectButton.disabled=!available || inspecting();
    const view=active?(inspecting()?'journal':'selected'):'none';
    debug.setContext(view,available && !inspectionMoving(),active?layout:'');
    refreshInspectionReplay();
  }
  window.addEventListener('workbench-overlay-change',present);

  const liftDuration = (frame=inspection) => frame.liftEndMs / 1000;
  const phaseTurn = (frame=inspection) => easeInOut(clamp((frame.time - liftDuration(frame)) / (frame.duration - liftDuration(frame))));
  const phaseLift = (frame=inspection) => easeInOut(clamp(frame.time / liftDuration(frame)));
  const AR = { hover: null, pointer: null, hoverTick: -1, focusTick: -1, rulerDrag: null, rulerStart: Spring(0, 14), ticks: new Map() };
  const selectedRow = () => rows[selectedShelf];
  const selectedJournal = () => shelves[selectedShelf]?.journals[selectedRow()?.sel];
  let W=0,H=0,ratio=1,frameRequest=null,lastTime=0,lastWheel=-Infinity;
  function caseTargets(i,row,group) {
    const active=group===selectedShelf, d=i-row.sel;
    const {selectedLift,shoulderLift}=debug.values;
    const bell=Math.exp(-d*d/4.5)-.32*Math.exp(-d*d/18);
    return {
      lift:(active?shoulderLift:shoulderLift*.59)*bell+(active && !d?selectedLift:0),
      clear:active && !d?1:0,
      gap:active?(d>0?.55:d<0?-.25:0):0,
    };
  }
  function hoverWeight(group,i) {
    if(AR.hover?.group!==group || inspecting())return 0;
    return Math.exp(-((i-AR.hover.index)**2)/2.2);
  }

  let CASE_POLY = null;
  function casePoly() {
      if (CASE_POLY && CASE_POLY.meta === journalMeta) return CASE_POLY;   // made again for another skin's case.json
      const m = journalMeta.array.origin, ax = journalMeta.axes, at = (x, y, z) => [m[0] + x * ax.x[0] + y * ax.y[0] + z * ax.z[0], m[1] + x * ax.x[1] + y * ax.y[1] + z * ax.z[1]];
      CASE_POLY = [at(-2, -.23, 0), at(2, -.23, 0), at(2, -.23, 3.5), at(2, .23, 3.5), at(-2, .23, 3.5), at(-2, -.23, 3.5)];
      CASE_POLY.meta = journalMeta;
      return CASE_POLY;
  }


  function syncScene(snap=false) {
    if(inRoom()){
      room.resize(W,H,ratio);
      window.dispatchEvent(new Event('array-layout-change'));
      return;
    }
    if(!journalMeta || !W || !H || !shelves.length){scene=null;return;}
    const longest=Math.max(...shelves.map(shelf=>shelf.slots));
    scene=arrayScene.geometry(W,H,journalMeta,casePoly(),debug.values,effectiveAppearance.arrayScale,longest,shelves.length);
    aimShelves(snap);
    window.dispatchEvent(new Event('array-layout-change'));
  }
  function aimShelves(snap=false) {
    if(!scene)return;
    strip.to=arrayScene.viewportStart(scene,shelves.length,selectedShelf,strip.to);
    selectedDepth.to=selectedShelf;
    rows.forEach((row,group)=>{
      const position=clamp(group-strip.to,0,scene.count-1);
      const {slots}=shelves[group];
      row.scroll.to=arrayScene.scrollTarget(row.sel,slots,arrayScene.visibleSlots(scene,position,slots),row.scroll.to);
      if(snap){row.scroll.x=row.scroll.to;row.scroll.v=0;}
    });
    if(snap){
      for(const spring of [strip,selectedDepth]){spring.x=spring.to;spring.v=0;}
    }
  }
  function measureScene() {
    if(inRoom())return room.measure();
    if(!scene)return null;
    const {wide,x,y,k,count,slotDx,slotDy,rowDx,rowDy}=scene;
    const start=strip.to,{slots}=shelves[selectedShelf];
    const pairs=(a,b)=>`${a.toFixed(1)}, ${b.toFixed(1)}`;
    const last=Math.min(start+count,shelves.length);
    return {
      sceneMode:wide?'Wide':'Ordinary',sceneScale:`${k.toFixed(3)}×`,sceneOrigin:pairs(x,y),
      sceneShelves:`${last-start} (${start+1}–${last})`,
      sceneSlots:`${arrayScene.visibleSlots(scene,selectedShelf-start,slots)} / ${slots}`,
      sceneCaseSpacing:pairs(slotDx,-slotDy),sceneShelfSpacing:pairs(-rowDx,-rowDy),
    };
  }
  function projection(group,index,lift=0,gap=0) {
    const g=scene,ax=journalMeta.axes,position=group-strip.x;
    const slot=index-rows[group].scroll.x+gap;
    return [g.x-position*g.rowDx+slot*g.slotDx+lift*ax.z[0]*g.k,
            g.y-position*g.rowDy-slot*g.slotDy+lift*ax.z[1]*g.k];
  }
  function quadImage(image, q, ox, oy, k, alpha = 1) {
    libraryCanvas.quadImage(ctx,image,q,ox,oy,k,alpha);
  }
  function spine(q, ox, oy, k, identifier, label = 'ISSN / eISSN') {
    libraryCanvas.spine(ctx,q,ox,oy,k,{value:identifier,label},effectiveAppearance,journalMeta.skin.topPaper,journalMeta.skin.labelInk);
  }
  const titleCache=new Map();
  function titleImage(name) {
    const font=`500 ${effectiveAppearance.sizes.label*1.45}px ${effectiveAppearance.fonts.ui}`;
    const paper=journalMeta.skin.topPaper??effectiveAppearance.colors.panel;
    const ink=journalMeta.skin.topInk??effectiveAppearance.colors.fg;
    const key=JSON.stringify([name,font,paper,ink]);
    const cached=titleCache.get(key);
    if(cached){titleCache.delete(key);titleCache.set(key,cached);return cached;}
    const image=surface(290,33),g=image.getContext('2d');
    g.fillStyle=paper;g.fillRect(0,0,image.width,image.height);
    g.fillStyle=ink;g.font=font;g.textBaseline='middle';
    let title=name.toUpperCase();
    if(g.measureText(title).width>274){
      const chars=Array.from(title);
      while(chars.length && g.measureText(chars.join('')+'…').width>274)chars.pop();
      title=chars.join('')+'…';
    }
    g.fillText(title,8,17);
    titleCache.set(key,image);
    if(titleCache.size>160)titleCache.delete(titleCache.keys().next().value);
    return image;
  }
  function topTitle(name,ox,oy,k,alpha) {
    const ax=journalMeta.axes,origin=journalMeta.array.origin;
    const map=(x,y)=>origin.map((v,i)=>v+x*ax.x[i]+y*ax.y[i]+3.5*ax.z[i]);
    const quad=[map(-1.8,.15),map(1.1,.15),map(1.1,-.15),map(-1.8,-.15)];
    const [a,b,,d]=quad,dx=b[0]-a[0],dy=b[1]-a[1],length=Math.hypot(dx,dy);
    const height=Math.abs(dx*(d[1]-a[1])-dy*(d[0]-a[0]))/length;
    if(length*k>=65 && height*k>=7)quadImage(titleImage(name),quad,ox,oy,k,alpha);
  }
  function polygonPath(points) {
    libraryCanvas.polygonPath(ctx,points);
  }
  function caseLift(c) {
    return c.lift.x+c.hover.x*debug.values.hoverLift;
  }
  function caseOutline(group,index,lift,gap) {
    const [x,y]=projection(group,index,lift,gap),{k}=scene;
    const [originX,originY]=journalMeta.array.origin;
    return transformedQuad(casePoly(),x-originX*k,y-originY*k,k);
  }
  function cornerMarks(quad,alpha=1) {
    libraryCanvas.cornerMarks(ctx,quad,effectiveAppearance.colors.accent,alpha);
  }
  function selectionPlate(identity,[x,y]) {
    const lx=x+22,ly=y-27;
    ctx.strokeStyle=effectiveAppearance.colors.fg;ctx.lineWidth=.8;
    ctx.beginPath();ctx.moveTo(x+4,y-4);ctx.lineTo(lx,ly);ctx.lineTo(lx+24,ly);ctx.stroke();
    const label=`${identity.label} ${identity.value}`;
    ctx.font=canvasFont('mono','caption');
    ctx.fillStyle=effectiveAppearance.colors.fg;ctx.fillRect(lx+24,ly-9,ctx.measureText(label).width+14,18);
    ctx.fillStyle=effectiveAppearance.colors.bg;ctx.fillText(label,lx+31,ly+3);
  }
  function arrayCase(group,index,frame,tint,focus) {
    const journal=shelves[group].journals[index],c=caseState(group,index);
    const selected=group===selectedShelf && index===selectedRow().sel;
    const lifted=selected && frame.time>0;
    if(lifted && phaseTurn(frame)>0)return;
    const lift=lifted?phaseLift(frame):0;
    const extraLift=debug.values.inspectionLift*lift;
    const clear=effectiveAppearance.frost?mix(clamp(c.clear.x),1,lift):1;
    const {k}=scene,m=journalMeta.array;
    const [sx,sy]=projection(group,index,caseLift(c)+extraLift,c.gap.x);
    const ox=sx-m.origin[0]*k,oy=sy-m.origin[1]*k;
    const [width,height]=journalMeta.array_res.map(size=>size*k);
    if(ox>W || ox+width<0 || oy>H || oy+height<0)return;
    if(lifted){
      ctx.save();ctx.globalAlpha=mix(ctx.globalAlpha,1,lift);
      tint*=1-lift;focus=mix(focus,1,lift);
    }
    paintCover(journalCover(journal),m.cover,ox,oy,k,clear,tint);
    drawMaterial(arrayFrost,ox,oy,width,height,tint,arrayClear,clear);
    const identity=sourceIdentity(journal);
    if(focus>0){
      ctx.save();ctx.globalAlpha*=focus;spine(m.label,ox,oy,k,identity.value,identity.label);ctx.restore();
    }
    const titleAlpha=(1-lift)*Math.max(clamp((.55-tint)/.24),clamp(c.hover.x));
    if(titleAlpha>0)topTitle(journal.name,ox,oy,k,titleAlpha);
    if(!frame.time && AR.hover?.group===group && AR.hover.index===index){
      polygonPath(transformedQuad(casePoly(),ox,oy,k));
      ctx.strokeStyle=effectiveAppearance.colors.accent;ctx.lineWidth=1.5;ctx.stroke();
    }
    if(selected && c.clear.x>.6 && !frame.time){
      const quad=transformedQuad(m.cover,ox,oy,k);
      cornerMarks(quad);
      selectionPlate(identity,quad[1]);
    }
    if(frame===inspection && !inspecting() && ctx.globalAlpha>=.08){
      // Use the moving shelf/slot and its lift spring before the hover offset.
      hitAreas.push({group,index,quad:caseOutline(group,index,c.lift.x,c.gap.x)});
    }
    if(lifted)ctx.restore();
  }
  const rowAlpha=position=>clamp(1+position)*clamp((scene.count-position)/.8);
  function rowTint(position,distance) {
    if(scene.wide)return clamp(.32*Math.min(distance,1)+.24*distance/Math.max(1,scene.count-1),0,.6);
    return clamp(.38*clamp(position)+.14*Math.max(0,position),0,.8);
  }

  const blendSurfaces=new Map(),materialSurfaces=new WeakMap();
  const rowMaterials=new Map();
  function contour(source) {
    if(tintContours.has(source))return tintContours.get(source);
    const image=surface(source.width,source.height),g=image.getContext('2d');
    g.drawImage(source,0,0);g.globalCompositeOperation='source-in';
    g.fillStyle=effectiveAppearance.colors.bg;g.fillRect(0,0,image.width,image.height);
    tintContours.set(source,image);
    return image;
  }
  function drawMaterial(source,x,y,width,height,tint,clear=source,amount=0) {
    if(amount===1){source=clear;amount=0;}
    if(!tint && !amount){ctx.drawImage(source,x,y,width,height);return;}
    const surfaces=amount?blendSurfaces:materialSurfaces;
    const key=amount?source.width+'x'+source.height:source;
    if(!surfaces.has(key))surfaces.set(key,surface(source.width,source.height));
    const image=surfaces.get(key);
    if(amount || rowMaterials.get(source)!==tint){
      blendMaterial(image,source,tint,clear,amount);
      if(!amount)rowMaterials.set(source,tint);
    }
    ctx.drawImage(image,x,y,width,height);
  }
  function blendMaterial(image,source,tint,clear,amount) {
    const g=image.getContext('2d');
    g.clearRect(0,0,image.width,image.height);
    // Add weighted premultiplied layers in isolation. Alpha is interpolated
    // once, so transparent edges do not gain opacity as the tint increases.
    g.globalCompositeOperation='lighter';
    function layer(sprite,weight){
      if(!weight)return;
      g.globalAlpha=weight*(1-tint);g.drawImage(sprite,0,0);
      if(tint){g.globalAlpha=weight*tint;g.drawImage(contour(sprite),0,0);}
    }
    layer(source,1-amount);layer(clear,amount);
  }
  function paintCover(cover,quad,x,y,k,clear,tint) {
    paintSharedCover(cover,quad,x,y,k,clear,tint,effectiveAppearance.colors.bg);
  }
  function railAccent(source) {
    const accent=effectiveAppearance.colors.accent;
    if(accent==='#ff7a01')return source;
    if(accentedRails.has(source))return accentedRails.get(source);
    const image=surface(source.width,source.height),g=image.getContext('2d');
    g.drawImage(source,0,0);
    const pixels=g.getImageData(0,0,image.width,image.height),{data}=pixels;
    const color=[1,3,5].map(i=>parseInt(accent.slice(i,i+2),16)/255);
    for(let i=0;i<data.length;i+=4){
      const [r,green,b]=[data[i],data[i+1],data[i+2]];
      const chroma=r-b;
      if(!data[i+3] || chroma<=10 || green<=b || green>=r)continue;
      const orange=clamp((chroma-10)/24)*clamp(1-Math.abs((green-b)/chroma-.47)/.25);
      for(let channel=0;channel<3;channel++)data[i+channel]=mix(data[i+channel],b+chroma*color[channel],orange);
    }
    g.putImageData(pixels,0,0);accentedRails.set(source,image);
    return image;
  }
  function drawRail(group,slot,slots,tint) {
    const {k}=scene,[sx,sy]=projection(group,slot),type=slot<0?'front':slot>=slots?'back':'mid';
    const ox=sx-railMeta.origin[0]*k,oy=sy-railMeta.origin[1]*k;
    drawMaterial(railAccent(railImages[type]),ox,oy,railMeta.res[0]*k,railMeta.res[1]*k,tint);
    if(type==='front'){
      const label=railMeta.label;
      ctx.save();
      ctx.transform((label[1][0]-label[0][0])*k/80,(label[1][1]-label[0][1])*k/80,
        (label[3][0]-label[0][0])*k/15,(label[3][1]-label[0][1])*k/15,ox+label[0][0]*k,oy+label[0][1]*k);
      ctx.globalAlpha*=1-tint;
      ctx.fillStyle='#151515';ctx.font=canvasFont('mono','label',500);
      ctx.textAlign='center';ctx.textBaseline='middle';
      ctx.fillText(`ROW ${pad(group+1)}`,40,8,74);ctx.restore();
    }
  }

  function caseWindow(group, slots) {
    // Source caseWindow's projected visibility, solved as an interval instead of scanning a long Group.
    const g=scene, ax=journalMeta.axes, m=journalMeta.array;
    const [x,y]=projection(group,0,0), {slotDx:dx,slotDy:dy}=g, margin=160;
    const left=-Math.max(m.origin[0],railMeta.origin[0])*g.k;
    const right=Math.max(journalMeta.array_res[0]-m.origin[0],900-railMeta.origin[0])*g.k;
    // Include the selection shoulder, hover and inspection lift; capacity itself never uses these animations.
    const top=-Math.max(m.origin[1]+(debug.values.selectedLift+debug.values.shoulderLift+debug.values.hoverLift+debug.values.inspectionLift)*Math.abs(ax.z[1]),railMeta.origin[1])*g.k;
    const bottom=Math.max(journalMeta.array_res[1]-m.origin[1],900-railMeta.origin[1])*g.k;
    return [Math.max(-1,Math.ceil(Math.max((-margin-x-right)/dx,(y+top-H-margin)/dy))),
      Math.min(slots,Math.floor(Math.min((W+margin-x-left)/dx,(y+bottom+margin)/dy)))];
  }

  function segmentLabel(segment) {
    return segment.name+(segment.parts>1?` ${segment.part} / ${segment.parts}`:'');
  }
  function draw() {
    if(!arrayActive())return;
    const frame=inspectionReplay??inspection;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.fillStyle=effectiveAppearance.colors.bg;ctx.fillRect(0, 0, W, H);
    // Replay draws transient poses without replacing the live hit geometry.
    if(frame===inspection)hitAreas.length=0;
    if(inRoom()){
      if(!room.ready || !shelves.length)return;
      const press=phaseLift(frame),fade=phaseTurn(frame);
      const changed=room.draw(roomView(),window.visualDebug.values('room'),press,fade,canBrowse()?hitAreas:null);
      if(fade)room.drawInspection(selectedJournal(),effectiveAppearance,fade);
      inspectionControls.dataset.fading=String(fade>0);
      inspectionControls.style.opacity=String(fade);
      if(fade)layoutJournalControls(room.inspectionPose(effectiveAppearance.inspectionScale)?.bounds);
      if(changed)window.dispatchEvent(new Event('array-layout-change'));
      reportArtwork();
      return;
    }
    if(!scene)return;
    // Back to front across shelves and within each projected rail.
    const front=Math.max(0,Math.floor(strip.x)),back=Math.min(shelves.length-1,Math.floor(strip.x+scene.count));
    for(let group=back;group>=front;group--){
      const row=rows[group],pos=group-strip.x,alpha=rowAlpha(pos);
      if(!alpha)continue;
      const {slots,journals}=shelves[group],[first,last]=caseWindow(group,slots);
      if(first>last)continue;
      ctx.save();ctx.globalAlpha=alpha;
      rowMaterials.clear();
      const distance=Math.abs(group-selectedDepth.x),tint=rowTint(pos,distance),focus=clamp(1-distance);
      const items=[];
      for(let i=first;i<=last;i++)items.push({i,rail:true,close:-.62*(i+.4)*debug.values.casePitch});
      for(let i=Math.max(0,first);i<=Math.min(journals.length-1,last);i++){
        const c=caseState(group,i);
        // Hover changes the artwork pose without changing the stacking of
        // its resting hit polygon and the neighbouring cases.
        items.push({i,rail:false,close:-.62*(i+c.gap.x)*debug.values.casePitch+.128*c.lift.x});
      }
      items.sort((a,b)=>a.close-b.close);
      for(const item of items){
        if(item.rail)drawRail(group,item.i,slots,tint);
        else arrayCase(group,item.i,frame,tint,focus);
      }
      ctx.restore();
    }
    rowMaterials.clear();
    // Keep the front rail's plate readable where it meets the bottom edge.
    const fadeStart=Math.min(H*.95,scene.y+35);
    const fade = ctx.createLinearGradient(0, fadeStart, 0, H+32);
    fade.addColorStop(0, effectiveAppearance.colors.bg+'00'); fade.addColorStop(1, effectiveAppearance.colors.bg);
    ctx.fillStyle = fade; ctx.fillRect(0, fadeStart, W, H-fadeStart);
    if (frame.time > liftDuration(frame)) {
      const progress = phaseTurn(frame);
      ctx.save(); ctx.globalAlpha = progress * .82; ctx.fillStyle = effectiveAppearance.colors.bg; ctx.fillRect(0, 0, W, H); ctx.restore();
      drawInspection(frame);
    }
  }

  function arrayControlGeometry(width, height, metrics, count, positions = {}) {
    // Each widget owns its width. Other widgets may overlap during free tuning.
    const capacity=Math.min(count,Math.max(1,Math.floor((width*.3-dp(86))/dp(7))));
    const rulerWidth=capacity*dp(7)+dp(86);
    const box=(name,w,h,x,y)=>{
      const p=positions[name];
      return {left:clamp(p?p.x*width-w/2:x,0,Math.max(0,width-w)),
        top:clamp(p?p.y*height-h/2:y,0,Math.max(0,height-h)),width:w};
    };
    return {capacity,
      count:box('count',metrics.countWidth,metrics.countHeight,dp(24),height-dp(150)),
      ruler:box('ruler',rulerWidth,dp(40),width*.34-dp(44),height-dp(68)),
      group:box('group',metrics.groupWidth,metrics.groupHeight,width*.774-metrics.groupWidth/2,height-dp(88)),
    };
  }
  let arrayControls = null, arrayControlsKey = '';
  function arrayControlMetrics() {
    const count=collection.querySelector('.selection-count'), group=collection.querySelector('.group-navigation');
    // CSS owns these intrinsic/fixed widths. Never feed a hidden measurement
    // back into their inline width, where zero would survive showing the page.
    count.style.removeProperty('width');
    group.style.removeProperty('width');
    if (!count.getClientRects().length || !group.getClientRects().length) return null;
    // Reserve the largest configured digit count so changing Group cannot shift anchors.
    const digits=String(Math.max(1,...shelves.map(g=>g.journals.length))).length;
    $('selection-number').style.minWidth=`${digits}ch`;
    $('selection-total').style.minWidth=`${digits+2}ch`;
    const countBox=count.getBoundingClientRect(),groupBox=group.getBoundingClientRect();
    return {countWidth:countBox.width,countHeight:countBox.height,groupWidth:groupBox.width,groupHeight:groupBox.height};
  }
  function layoutArrayControls(metrics = arrayControlMetrics()) {
    if (!metrics || !sceneReady() || !shelves.length || W<=0 || H<=0) return;
    const positions=inRoom()?undefined:debug.values.positions;
    const key=[layout,W,H,devicePixelRatio,...Object.values(metrics),shelves[selectedShelf].journals.length,JSON.stringify(positions)].join('|');
    if (key===arrayControlsKey) return;
    arrayControlsKey=key;
    arrayControls=arrayControlGeometry(W,H,metrics,shelves[selectedShelf].journals.length,positions);
    for (const [selector,box] of [['.selection-count',arrayControls.count],['.journal-navigation',arrayControls.ruler],['.group-navigation',arrayControls.group]]) {
      const style=collection.querySelector(selector).style;
      style.left=`${box.left}px`;style.top=`${box.top}px`;
      if (selector==='.journal-navigation') style.width=`${box.width}px`;
    }
    window.dispatchEvent(new Event('array-layout-change'));
  }

  function caseState(group, index) {
    const row=rows[group];
    let c=row.cases.get(index);
    if(!c){
      const target=caseTargets(index,row,group);
      c={lift:Spring(target.lift,13),clear:Spring(target.clear,8),gap:Spring(target.gap,11),hover:Spring(0,13)};
      row.cases.set(index,c);
    }
    return c;
  }
  function syncCaseCache(group) {
    const row=rows[group],position=group-strip.x;
    const [first,last]=rowAlpha(position)>0?caseWindow(group,shelves[group].slots):[1,0];
    const pinned=group===selectedShelf && inspection.time>0?row.sel:-1;
    for(const i of row.cases.keys())if((i<first || i>last) && i!==pinned)row.cases.delete(i);
    for(let i=Math.max(0,first);i<=Math.min(shelves[group].journals.length-1,last);i++)caseState(group,i);
    if(pinned>=0)caseState(group,pinned);
  }

  function tick(now) {
    if(!arrayActive() || document.hidden){frameRequest=null;lastTime=0;return;}
    const dt = lastTime ? Math.min(.05, (now - lastTime) / 1000) : .016;
    lastTime = now;
    let more = stepInspection(dt);
    more = stepInspectionReplay(dt) || more;
    if(sceneReady() && shelves.length && !inspecting())more=updateRuler(dt) || more;
    if(inRoom()){
      more=room.step(Math.min(dt,.032),roomView(),window.visualDebug.values('room')) || more;
    }else if(scene && !inspecting()){
      more = stepSpring(strip, dt) || more;
      more = stepSpring(selectedDepth,dt) || more;
      rows.forEach((row, group) => {
        more = stepSpring(row.scroll, dt) || more;
        syncCaseCache(group);
        row.cases.forEach((c, slot) => {
          const active=group===selectedShelf, target=caseTargets(slot,row,group);
          target.hover=hoverWeight(group,slot);
          c.lift.w=active?13:7;
          for (const key of ['lift', 'clear', 'gap', 'hover']) {
            c[key].to=target[key];
            more=stepSpring(c[key],Math.min(dt,.032)) || more;
          }
        });
      });
    }
    draw();
    if(!inspectionReplay)more=refreshHover() || more;
    if(more)frameRequest=requestAnimationFrame(tick);
    else {frameRequest=null;lastTime=0;}
  }
  function wake() {
    if(!arrayActive() || frameRequest!==null || !dataReady || document.hidden)return;
    lastTime=0;
    frameRequest=requestAnimationFrame(tick);
  }
  function stopDrawing(){
    if(frameRequest!==null)cancelAnimationFrame(frameRequest);
    frameRequest=null;lastTime=0;
  }
  function resizeArray() {
    if(!arrayActive())return;
    if(inRoom())arrayStage.style.removeProperty('height');
    else debug.layout();
    const {width,height}=canvas.getBoundingClientRect();
    const scale=devicePixelRatio || 1;
    if(W===width && H===height && ratio===scale)return;
    stopInspectionReplay();
    W=width;H=height;ratio=scale;
    hitAreas.length=0;
    cancelRulerDrag();
    canvas.width=Math.round(W*ratio);canvas.height=Math.round(H*ratio);
    syncScene(true);
    if (shelves.length) {layoutArrayControls();layoutRuler();}
    hideTickLabel();
    window.dispatchEvent(new Event('array-layout-change'));
    wake();
    return true;
  }
  function applyInspectionTiming() {
    const {pressMs,fadeMs}=window.visualDebug.values('room');
    const {totalDurationMs,liftEndMs}=inRoom()?{totalDurationMs:pressMs+fadeMs,liftEndMs:pressMs}:debug.values;
    inspection.duration=totalDurationMs/1000;
    inspection.liftEndMs=liftEndMs;
    inspection.time=inspection.target?inspection.duration:0;
  }
  function applyShelfLimits() {
    shelfReallocationPending=false;
    const next=debug.values;
    if(minSlots===next.minSlots && maxSlots===next.maxSlots)return;
    ({minSlots,maxSlots}=next);
    rebuildShelves(selectedJournal()?.key);
    syncScene(true);
    if(shelves.length)updateJournal();
    wake();
  }
  const shelfParameters=['array.minSlots','array.maxSlots'];
  const geometryParameters=['array.caseScale','array.casePitch','array.shelfPitch',
    'array.originX','array.originBottom','array.selectedLift','array.shoulderLift'];
  window.visualDebug.subscribe('array',({ids,phase,changed})=>{
    refreshInspectionReplay();
    if(phase!=='input' && ids.some(id=>shelfParameters.includes(id))){
      shelfReallocationPending=true;
      if(!inspectionMoving())applyShelfLimits();
    }
    if(!changed || inRoom())return;
    if(!inspectionMoving() && ids.some(id=>['array.liftEndMs','array.totalDurationMs'].includes(id)))applyInspectionTiming();
    if(ids.includes('array.height'))resizeArray();
    if(ids.some(id=>geometryParameters.includes(id)))syncScene(true);
    if(arrayActive() && shelves.length && ids.some(id=>id.startsWith('array.positions.'))){
      if(inspecting())layoutJournalControls(inspectionPose()?.bounds);
      else {layoutArrayControls();layoutRuler();}
    }
    wake();
  });
  window.visualDebug.subscribe('room',({ids,changed})=>{
    if(!inRoom() || !changed)return;
    refreshInspectionReplay();
    if(!inspectionMoving() && ids.some(id=>id==='room.pressMs' || id==='room.fadeMs'))applyInspectionTiming();
    wake();
  });

  function bringIntoView(group,index) {
    selectedShelf=group;
    selectedRow().sel=index;
    if(!inRoom())aimShelves();
    window.dispatchEvent(new Event('array-layout-change'));
  }
  function selectJournal(group,index) {
    const journal=shelves[group]?.journals[index];
    if(!journal || !canBrowse())return;
    bringIntoView(group,index);
    onSelect(journal.key);
    wake();
  }
  function moveJournal(delta) {
    if(!shelves.length)return;
    const {sel}=selectedRow(),next=clamp(sel+delta,0,shelves[selectedShelf].journals.length-1);
    if(next!==sel)selectJournal(selectedShelf,next);
  }
  function moveShelf(delta) {
    if (!shelves.length) return;
    const group = clamp(selectedShelf + delta, 0, shelves.length - 1);
    if(group!==selectedShelf)selectJournal(group, rows[group].sel);
  }
  function button(text, label, action) {
    const node = document.createElement('button'); node.type = 'button';
    node.textContent = text; node.setAttribute('aria-label', label);
    node.addEventListener('click', action); return node;
  }
  function updateJournal() {
    const group = shelves[selectedShelf];
    const count=group.journals.length;
    $('selection-number').textContent = pad(selectedRow().sel+1);
    $('selection-total').textContent = `/ ${pad(count)}`;
    $('group-number').textContent = `SHELF ${pad(selectedShelf + 1)} / ${pad(shelves.length)}`;
    const labels=group.segments.map(segmentLabel);
    $('group-name').textContent=labels.join(' · ');
    $('group-name').title=labels.join('\n');
    $('group-name').setAttribute('aria-label',labels.join(', '));
    $('previous-group').disabled=selectedShelf===0;
    $('next-group').disabled=selectedShelf===shelves.length-1;
    // Keep a Journal's existing tick button when it stays on the same shelf.
    if ($('journal-ticks').dataset.group !== String(selectedShelf)) {
      cancelRulerDrag();
      hideTickLabel();
      AR.hoverTick = AR.focusTick = -1;
      AR.ticks.clear();
      AR.rulerStart.x = AR.rulerStart.to = rulerStartTarget(); AR.rulerStart.v = 0;
      $('journal-ticks').dataset.group = selectedShelf;
      updateJournalTicks(group);
    }
    layoutArrayControls();layoutRuler();
    $('previous-journal').disabled = selectedRow().sel===0;
    $('next-journal').disabled = selectedRow().sel===count-1;
  }
  function updateJournalTicks(group) {
    const ticks=$('journal-ticks'),focused=document.activeElement;
    const existing=new Map([...ticks.children].map(tick=>[tick.dataset.journal,tick]));
    group.journals.forEach((journal,index)=>{
      const label=`选择 ${journal.name}`;
      let tick=existing.get(journal.key);
      existing.delete(journal.key);
      if(!tick){
        // Pointer selection commits on release. Keyboard clicks have detail 0.
        tick=button('',label,event=>{
          if(event.detail===0 && canBrowse())selectJournal(selectedShelf,Number(tick.dataset.slot));
        });
        tick.addEventListener('focus',()=>{AR.focusTick=Number(tick.dataset.slot);wake();});
        tick.addEventListener('blur',()=>{AR.focusTick=-1;wake();});
        tick.dataset.journal=journal.key;
      }
      tick.dataset.slot=index;
      if(tick.getAttribute('aria-label')!==label)tick.setAttribute('aria-label',label);
      if(ticks.children[index]!==tick)ticks.insertBefore(tick,ticks.children[index] || null);
    });
    for(const tick of existing.values())tick.remove();
    if(focused?.parentElement===ticks){
      if(document.activeElement!==focused)focused.focus({preventScroll:true});
      AR.focusTick=Number(focused.dataset.slot);
    }
  }
  // DOM equivalent of RhinE archive.js::drawRuler's plate, also available to keyboard focus.
  function rulerCount() {
    return arrayControls?.capacity ?? 8;
  }
  function rulerStartTarget() {
    const count = shelves[selectedShelf]?.journals.length || 0;
    return clamp((selectedRow()?.sel || 0) - Math.floor(rulerCount() / 2), 0, Math.max(0, count - rulerCount()));
  }
  function updateRuler(dt) {
    AR.rulerStart.to = rulerStartTarget();
    let more = stepSpring(AR.rulerStart, dt);
    const hover = AR.hoverTick >= 0 ? AR.hoverTick : AR.focusTick;
    for (let i = 0; i < shelves[selectedShelf].journals.length; i++) {
      const distance = hover >= 0 ? i - hover : 99;
      const target = i === selectedRow().sel ? 30 : 10 + 12 * Math.exp(-distance * distance / 1.5);
      if (!AR.ticks.has(i)) AR.ticks.set(i, Spring(target, 18));
      const mark = AR.ticks.get(i); mark.to = target;
      more = stepSpring(mark, Math.min(dt,.032)) || more;
    }
    layoutRuler();
    return more;
  }
  function layoutRuler() {
    if (!shelves.length) return;
    const count = shelves[selectedShelf].journals.length, capacity = rulerCount(), start = AR.rulerStart.x;
    $('journal-ticks').style.width = `${Math.min(count, capacity) * dp(7) + dp(4)}px`;
    $('next-journal').style.left = `${Math.min(count, capacity) * dp(7) + dp(54)}px`;
    [...$('journal-ticks').children].forEach((mark, i) => {
      const selected = i === selectedRow().sel, height = dp(AR.ticks.get(i)?.x ?? (selected ? 30 : 10));
      mark.style.left = `${dp(4) + dp((i - start) * 7)}px`;
      mark.style.top = `calc(50% - ${height / 2}px)`;
      mark.style.height = `${height}px`; mark.style.width = `${dp(selected ? 3 : 2)}px`;
      mark.hidden = !selected && (i < Math.floor(start) - 1 || i > start + capacity);
      mark.tabIndex = selected ? 0 : -1;
      mark.setAttribute('aria-current', String(selected));
    });
    const hover = AR.hoverTick >= 0 ? AR.hoverTick : AR.focusTick;
    if (hover >= 0 && canBrowse()) showTickLabel($('journal-ticks').children[hover], hover);
    else hideTickLabel();
  }
  function canBrowse() {
    return sceneReady() && shelves.length>0 && !inspecting() && arrayActive() && !blocked();
  }
  function rulerTickAt(clientX) {
    const rect = $('journal-ticks').getBoundingClientRect();
    return clamp(Math.round((clientX - rect.left - dp(4)) / dp(7) + AR.rulerStart.x), 0, shelves[selectedShelf].journals.length - 1);
  }
  function cancelRulerDrag() {
    const drag = AR.rulerDrag; AR.rulerDrag = null;
    if (drag && $('journal-ticks').hasPointerCapture(drag.pointerId)) $('journal-ticks').releasePointerCapture(drag.pointerId);
  }
  $('journal-ticks').setAttribute('role', 'group');
  $('journal-ticks').addEventListener('pointerdown', event => {
    if (event.button !== 0 || !canBrowse()) return;
    event.preventDefault();
    AR.rulerDrag = { pointerId: event.pointerId, group: selectedShelf };
    $('journal-ticks').setPointerCapture(event.pointerId);
    AR.hoverTick = rulerTickAt(event.clientX); wake();
  });
  $('journal-ticks').addEventListener('pointermove', event => {
    if (!canBrowse() || (AR.rulerDrag && AR.rulerDrag.pointerId !== event.pointerId)) return;
    AR.hoverTick = rulerTickAt(event.clientX); wake();
  });
  $('journal-ticks').addEventListener('pointerup', event => {
    const drag = AR.rulerDrag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const index = rulerTickAt(event.clientX), enabled = canBrowse() && drag.group === selectedShelf;
    cancelRulerDrag(); AR.hoverTick = -1;
    if (enabled) {
      selectJournal(selectedShelf, index);
      $('journal-ticks').children[index]?.focus({ preventScroll: true });
    }
    wake();
  });
  for (const name of ['pointercancel', 'lostpointercapture']) $('journal-ticks').addEventListener(name, () => {
    cancelRulerDrag(); AR.hoverTick = -1; wake();
  });
  $('journal-ticks').addEventListener('pointerleave', () => {
    if (!AR.rulerDrag) { AR.hoverTick = -1; wake(); }
  });
  $('journal-ticks').addEventListener('keydown', event => {
    if (!canBrowse()) return;
    const last = shelves[selectedShelf].journals.length - 1;
    const delta=inRoom()?{ArrowLeft:-1,ArrowRight:1}:{ArrowUp:1,ArrowDown:-1};
    const index={Home:0,End:last}[event.key]??(event.key in delta?selectedRow().sel+delta[event.key]:undefined);
    if (index === undefined) return;
    event.preventDefault(); selectJournal(selectedShelf, clamp(index, 0, last));
    $('journal-ticks').children[selectedRow().sel]?.focus({ preventScroll: true });
  });
  function showTickLabel(tick, index) {
    const journal = shelves[selectedShelf]?.journals[index];
    if (!journal) return;
    const label = $('journal-tick-label'), area = collection.getBoundingClientRect();
    if (!label.firstElementChild) label.append(document.createElement('span'));
    label.firstElementChild.textContent = `${pad(index+1)} · ${journal.name}`;
    label.hidden = false;
    const box = label.getBoundingClientRect();
    const marks = $('journal-ticks').getBoundingClientRect();
    const center = marks.left - area.left + dp(4) + (index - AR.rulerStart.x) * dp(7);
    const left = Math.max(dp(8), Math.min(center - box.width / 2, area.width - box.width - dp(8)));
    label.style.left = `${left}px`;
    label.style.top = `${Math.max(dp(8), marks.top - area.top - box.height - dp(10))}px`;
    label.style.setProperty('--ruler-stem-left', `${center - left}px`);
    $('journal-ticks').querySelectorAll('[aria-describedby]').forEach(mark => {
      if (mark !== tick) mark.removeAttribute('aria-describedby');
    });
    tick.setAttribute('aria-describedby', 'journal-tick-label');
  }
  function hideTickLabel() {
    $('journal-tick-label').hidden = true;
    $('journal-ticks').querySelectorAll('[aria-describedby]').forEach(tick => tick.removeAttribute('aria-describedby'));
  }

  function replayUnavailableReason() {
    if(!replayInspectorAvailable || !window.visualDebug.enabled || blocked())
      return 'Open the Developer Inspector to replay.';
    if(!arrayActive() || !inspecting())return 'Open a Journal Inspection to replay.';
    if(!inspection.target || inspectionMoving())return 'Wait for the current Inspection to settle.';
    if(effectiveAppearance.reducedMotion)return 'Replay skipped while reduced motion is enabled.';
    if(!selectedJournal() || !sceneReady() || W<=0 || H<=0 || !inspectionReady())
      return `Wait for the ${layout.toUpperCase()} artwork to load.`;
    return '';
  }
  function inspectionReplayStatus() {
    const active=Boolean(inspectionReplay),reason=active?'':replayUnavailableReason();
    return {active,available:!active && !reason,reason};
  }
  function publishInspectionReplayStatus() {
    const status=inspectionReplayStatus(),previous=publishedReplayStatus;
    if(previous?.active===status.active && previous.reason===status.reason)return;
    publishedReplayStatus=status;
    for(const callback of replaySubscribers)callback(status);
  }
  function startInspectionReplay() {
    if(inspectionReplay || replayUnavailableReason())return false;
    window.visualDebug.finish();
    if(replayUnavailableReason())return false;
    const {duration,liftEndMs}=inspection;
    const focus=document.activeElement;
    inspectionReplay={time:duration,duration,liftEndMs,returning:true,
      journalKey:selectedJournal().key,revision:window.visualDebug.revision,
      focus:focus===canvas || journalView.contains(focus)?focus:null};
    arrayStage.classList.add('inspection-replaying');
    canvas.inert=true;
    syncInspectionControls();
    publishInspectionReplayStatus();
    wake();
    return true;
  }
  function stopInspectionReplay() {
    if(!inspectionReplay)return;
    const {focus,journalKey}=inspectionReplay;
    inspectionReplay=null;
    arrayStage.classList.remove('inspection-replaying');
    canvas.inert=false;
    if(inspecting())syncInspectionControls();
    if(focus?.isConnected && document.activeElement===document.body && selectedJournal()?.key===journalKey &&
        arrayActive() && !window.allfoldLayout.modalActive() && !focus.closest('[hidden],[inert]'))focus.focus({preventScroll:true});
    publishInspectionReplayStatus();
    wake();
  }
  function refreshInspectionReplay() {
    if(inspectionReplay && (inspectionReplay.revision!==window.visualDebug.revision || replayUnavailableReason() ||
        inspectionReplay.journalKey!==selectedJournal()?.key))stopInspectionReplay();
    else publishInspectionReplayStatus();
  }
  function stepInspectionReplay(dt) {
    const frame=inspectionReplay;
    if(!frame)return false;
    if(frame.returning){
      frame.time=Math.max(0,frame.time-dt);
      if(frame.time===0)frame.returning=false;
    }else{
      frame.time=Math.min(frame.duration,frame.time+dt);
      if(frame.time===frame.duration)stopInspectionReplay();
    }
    return Boolean(inspectionReplay);
  }
  const replay=Object.freeze({
    status:inspectionReplayStatus,start:startInspectionReplay,stop:stopInspectionReplay,
    subscribe(callback){replaySubscribers.add(callback);return ()=>replaySubscribers.delete(callback);},
    setInspectorAvailable(available){replayInspectorAvailable=available;refreshInspectionReplay();},
  });
  window.visualDebug.subscribe('status',refreshInspectionReplay);
  // RhinE lift / 60-frame Inspection driven by the shared stage durations.
  function inspectionScale() {
    const crop = journalMeta.inspect.at(-1).crop;
    const k0 = scene.baseK * journalMeta.array_ppu / journalMeta.inspect_ppu;
    const normal=Math.min(k0 * debug.values.inspectionZoom, W * .9 / crop[2], Math.max(1,H - 190) / crop[3]);
    // At larger settings the artwork can use the default composition's spare margins.
    return Math.max(Number.EPSILON, Math.min(normal * effectiveAppearance.inspectionScale/100,
      Math.max(1,W-16) / crop[2], Math.max(1,H-128) / crop[3]));
  }
  function inspectionPose(frame=inspection) {
    const turning = phaseTurn(frame);
    if (!turning || !scene || !selectedJournal()) return null;
    const g = scene, c = caseState(selectedShelf,selectedRow().sel);
    const [sx, sy] = projection(selectedShelf, selectedRow().sel, caseLift(c) + debug.values.inspectionLift * phaseLift(frame), c.gap.x);
    const start = [sx + (journalMeta.array.center[0] - journalMeta.array.origin[0]) * g.k,
                   sy + (journalMeta.array.center[1] - journalMeta.array.origin[1]) * g.k];
    const index = turning * 59, i = Math.min(58, Math.floor(index)), f = index - i;
    const a = journalMeta.inspect[i], b = journalMeta.inspect[i + 1], crop = journalMeta.inspect[59].crop;
    const k0 = g.k * journalMeta.array_ppu / journalMeta.inspect_ppu;
    const frontK = inspectionScale();
    const k = mix(k0, frontK, turning);
    const end = [W * .5, H * .50];
    const center = a.center.map((v, axis) => mix(v, b.center[axis], f));
    const destination = [end[0] - (crop[0] + crop[2] / 2) * frontK,
                         end[1] - (crop[1] + crop[3] / 2) * frontK];
    const ox = mix(start[0] - center[0] * k, destination[0], turning);
    const oy = mix(start[1] - center[1] * k, destination[1], turning);
    const q = key => a[key].map((point, n) => point.map((v, axis) => mix(v, b[key][n][axis], f)));
    return { ox, oy, k, i, f, a, b, q, bounds: {x:ox + crop[0] * k, y:oy + crop[1] * k, width:crop[2] * k, height:crop[3] * k} };
  }
  function journalControlGeometry(width,height,bounds,metrics,positions={}) {
    const box=(name,w,h,left,top)=>{
      const p=positions[name];
      return {left:clamp(p?p.x*width-w/2:left,0,Math.max(0,width-w)),
        top:clamp(p?p.y*height-h/2:top,0,Math.max(0,height-h))};
    };
    return {
      inspectionHeading:box('inspectionHeading',metrics.headingWidth,metrics.headingHeight,bounds.x,bounds.y-dp(16)-metrics.headingHeight),
      inspectionBack:box('inspectionBack',metrics.backWidth,metrics.backHeight,bounds.x,bounds.y+bounds.height+dp(16)),
    };
  }
  function layoutJournalControls(bounds) {
    const area=inspectionControls;
    if(!bounds || (!inRoom() && area.dataset.ready!=='true'))return;
    const widgets=[...area.querySelectorAll('[data-journal-widget]')];
    const [heading,back]=widgets.map(widget=>widget.getBoundingClientRect());
    const boxes=journalControlGeometry(area.clientWidth,area.clientHeight,bounds,
      {headingWidth:heading.width,headingHeight:heading.height,backWidth:back.width,backHeight:back.height},
      inRoom()?undefined:debug.values.positions);
    let changed=false;
    for(const widget of widgets){
      const box=boxes[widget.dataset.journalWidget],{left,top}=widget.style;
      widget.style.left=`${box.left}px`;widget.style.top=`${box.top}px`;
      changed ||= widget.style.left!==left || widget.style.top!==top;
    }
    if(changed)window.dispatchEvent(new Event('array-layout-change'));
  }
  function drawInspection(frame) {
    const pose = inspectionPose(frame);
    if (!pose) return;
    const {ox, oy, k, i, f, a, b, q} = pose, journal = selectedJournal();
    layoutJournalControls(pose.bounds);
    quadImage(journalCover(journal).image, q('cover'), ox, oy, k);
    const sprite = (image, meta, alpha) => {
      const [x, y, w, h] = meta.crop;
      ctx.save(); ctx.globalAlpha = alpha;
      ctx.drawImage(image, ox + x * k, oy + y * k, w * k, h * k); ctx.restore();
    };
    if (inspectionFrames.length) {
      sprite(inspectionFrames[i], a, 1);
      if (f > .001) sprite(inspectionFrames[i + 1], b, f);
    }
    const identity=sourceIdentity(journal);spine(q('label'), ox, oy, k, identity.value,identity.label);
    const marks=clamp((phaseTurn(frame)-.85)/.15);
    if(marks>0)cornerMarks(transformedQuad(q('cover'),ox,oy,k),marks);
  }

  function syncInspectionControls() {
    const ready=inspecting() && !inspectionReplay && inspection.target===1 && !inspectionMoving() && inspectionReady();
    journalView.inert=!ready;
    inspectionControls.dataset.ready=String(ready);
    arrayStage.dataset.inspection=!inspecting()?'browse':ready || inspectionReplay?'open':holdingLift()?'waiting':inspection.target?'opening':'returning';
    refreshArrayControls();
    window.dispatchEvent(new Event('array-layout-change'));
  }
  function stepInspection(dt) {
    if(!inspectionMoving() || (inspection.target && !sceneReady()))return false;
    const end=inspection.target?(waitingForInspection()?liftDuration():inspection.duration):0;
    if(effectiveAppearance.reducedMotion)inspection.time=waitingForInspection()?0:end;
    else if(inspection.time!==end)inspection.time=inspection.target?Math.min(end,inspection.time+dt):Math.max(0,inspection.time-dt);
    if(holdingLift()){
      if(arrayStage.dataset.inspection!=='waiting')syncInspectionControls();
      return false;
    }
    if(inspectionMoving())return true;
    if(!inspection.target)finishReturn(true);
    else {
      applyInspectionTiming();
      if(shelfReallocationPending)applyShelfLimits();
      syncInspectionControls();
      const active=document.activeElement;
      if(active===canvas || active===document.body || artworkStatus.contains(active))$('back').focus({preventScroll:true});
    }
    return false;
  }
  function openView(source=canvas) {
    if (inspectButton.disabled || !canBrowse())return;
    const journal=selectedJournal();
    onSelect(journal.key);
    resizeArray();
    cancelRulerDrag();AR.hoverTick=AR.focusTick=-1;hideTickLabel();
    focusSource=source;
    // Keyboard and ruler selection can get ahead of a moving strip. Keep a
    // clicked case in place, but give an off-screen selection a real start pose.
    if(inRoom())room.prepareInspection(selectedShelf,selectedRow().sel);
    else{
      const {sel}=selectedRow(),c=caseState(selectedShelf,sel);
      const quad=caseOutline(selectedShelf,sel,caseLift(c),c.gap.x);
      const outside=quad.every(([x])=>x<0) || quad.every(([x])=>x>W) ||
        quad.every(([,y])=>y<0) || quad.every(([,y])=>y>H);
      if(outside || rowAlpha(selectedShelf-strip.x)<.08)aimShelves(true);
    }
    inspection.target=1;
    collectionControls.inert=true;
    journalView.hidden=false;
    canvas.setAttribute('aria-label',journal.name+' · Journal Inspection');
    arrayStage.classList.add('inspecting');
    syncInspectionControls();
    presentArtwork();
    if(effectiveAppearance.reducedMotion)stepInspection(0);
    wake();
  }
  function back() {
    if(!inspecting() || !inspection.target || inspectionReplay)return;
    inspection.target=0;
    syncInspectionControls();
    if(!inspection.time)finishReturn(true);
    else if(effectiveAppearance.reducedMotion)stepInspection(0);
    else wake();
    presentArtwork();
  }
  function finishReturn(restoreFocus=false) {
    inspection.target=0;
    applyInspectionTiming();
    stopInspectionReplay();
    journalView.hidden=true;
    collectionControls.inert=false;
    arrayStage.classList.remove('inspecting');
    canvas.setAttribute('aria-label',browseLabel());
    if(shelfReallocationPending)applyShelfLimits();
    syncInspectionControls();
    const active=document.activeElement;
    if(restoreFocus && arrayActive() && !blocked() &&
        (active===document.body || active===canvas || journalView.contains(active) || artworkStatus.contains(active))) {
      const source=focusSource;
      (source?.isConnected && !source.disabled?source:canvas).focus({preventScroll:true});
    }
    focusSource=null;
  }
  inspectButton.addEventListener('click',()=>openView(inspectButton));
  collectionControls.addEventListener('transitionend',event=>{
    if(event.target===collectionControls && event.propertyName==='opacity')window.dispatchEvent(new Event('array-layout-change'));
  });
  $('back').addEventListener('click', back);
  $('previous-journal').addEventListener('click', () => moveJournal(-1));
  $('next-journal').addEventListener('click', () => moveJournal(1));
  $('previous-group').addEventListener('click', () => moveShelf(-1));
  $('next-group').addEventListener('click', () => moveShelf(1));

  document.addEventListener('keydown', event => {
    if (event.defaultPrevented || !arrayActive() || blocked() || event.altKey || event.metaKey || event.ctrlKey) return;
    if(inspectionReplay){
      if(event.key==='Escape'){stopInspectionReplay();event.preventDefault();}
      return;
    }
    if (event.key==='Escape' && inspecting() &&
        !event.target.closest('[data-sidebar-mode=overlay] :is([data-sidebar],[data-sidebar-trigger])')) {
      back();event.preventDefault();
    }
    else if (event.target===canvas && !inspecting()) {
      const directions=inRoom()
        ?{ArrowLeft:()=>moveJournal(-1),ArrowRight:()=>moveJournal(1),ArrowUp:()=>moveShelf(1),ArrowDown:()=>moveShelf(-1)}
        :{ArrowUp:()=>moveJournal(1),ArrowDown:()=>moveJournal(-1),ArrowLeft:()=>moveShelf(1),ArrowRight:()=>moveShelf(-1)};
      const action=event.key==='Enter'?openView:directions[event.key];
      if(action){action();event.preventDefault();}
    }
  });
  canvas.addEventListener('wheel', event => {
    if(!canBrowse())return;
    event.preventDefault();
    if(performance.now()-lastWheel<160)return;
    lastWheel=performance.now();
    if(inRoom() && event.shiftKey)moveShelf(Math.sign(event.deltaX || event.deltaY));
    else if(Math.abs(event.deltaX)>Math.abs(event.deltaY))moveShelf(Math.sign(event.deltaX));
    else moveJournal(Math.sign(event.deltaY));
  }, {passive:false});
  // Same point-in-polygon hit testing as the existing Canvas adaptation.
  function contains(q, x, y) {
    let inside = false;
    for (let i = 0, j = q.length - 1; i < q.length; j = i++) {
      const [xi, yi] = q[i], [xj, yj] = q[j];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }
  function hit({clientX,clientY}) {
    const r=canvas.getBoundingClientRect(),x=clientX-r.left,y=clientY-r.top;
    if(x<0 || x>=W || y<0 || y>=H)return null;
    return hitAreas.findLast(h=>contains(h.quad,x,y))??null;
  }
  function refreshHover() {
    const pointer=AR.pointer;
    const next=pointer && canBrowse() && document.elementFromPoint(pointer.clientX,pointer.clientY)===canvas?hit(pointer):null;
    canvas.style.cursor=next?'pointer':'';
    if(next?.group===AR.hover?.group && next?.index===AR.hover?.index && next?.slot===AR.hover?.slot)return false;
    AR.hover=next;
    if(inRoom())room.setHover(next);
    return true;
  }
  canvas.addEventListener('pointermove',event=>{
    AR.pointer={clientX:event.clientX,clientY:event.clientY};
    if(refreshHover())wake();
  });
  canvas.addEventListener('pointerleave',()=>{
    AR.pointer=null;
    if(refreshHover())wake();
  });
  canvas.addEventListener('click',event=>{
    if(!canBrowse())return;
    const match=hit(event);
    if(!match)return;
    const shelf=shelves[match.group];
    if(match.index===undefined){
      // Backfill can represent a catalogue shelf outside the kept rows.
      if(shelf?.journals.length)selectJournal(match.group,match.slot<0?0:shelf.journals.length-1);
    }else if(match.group===selectedShelf && match.index===selectedRow().sel &&
        (!inRoom() || explicitKey===selectedJournal().key))openView();
    else selectJournal(match.group,match.index);
  });
  function arrayFontsChanged() {
    if(arrayActive() && shelves.length){layoutArrayControls();layoutRuler();}
  }
  window.allfoldAppearance.subscribe(({current,previous,colorsChanged,fontsChanged,motionChanged,
      uiTextSizeChanged,arrayScaleChanged,caseChanged,roomSceneChanged})=>{
    effectiveAppearance=current;
    if(inRoom()?roomSceneChanged:caseChanged){
      if(inRoom() && inspecting())finishReturn(true);
      replaceArtwork();present();
    }
    if(colorsChanged && current.colors.bg!==previous.colors.bg)tintContours=new WeakMap();
    if(colorsChanged && current.colors.accent!==previous.colors.accent)accentedRails=new WeakMap();
    if(colorsChanged || fontsChanged || uiTextSizeChanged)placeholderRevision++;
    if(fontsChanged || uiTextSizeChanged)arrayFontsChanged();
    if(arrayScaleChanged && !inRoom())syncScene(true);
    if(motionChanged){
      refreshInspectionReplay();
      if(current.reducedMotion && inspecting())stepInspection(0);
    }
    wake();
  });
  document.fonts.addEventListener('loadingdone',()=>{
    placeholderRevision++;titleCache.clear();
    arrayFontsChanged();wake();
  });
  function wrapArrayTitle(text, width, measure) {
    let remaining = text.replace(/\s+/g, ' ').trim();
    const lines = [];
    while (remaining && lines.length < 2) {
      if (measure(remaining) <= width) { lines.push(remaining); break; }
      const chars = Array.from(remaining);
      if (lines.length === 1) {
        while (chars.length && measure(chars.join('').trimEnd() + '…') > width) chars.pop();
        lines.push(chars.join('').trimEnd() + '…'); break;
      }
      let fit = 0;
      while (fit < chars.length && measure(chars.slice(0, fit + 1).join('')) <= width) fit++;
      fit = Math.max(1, fit);
      const prefix = chars.slice(0, fit).join(''), space = prefix.lastIndexOf(' ');
      const line = space > 0 ? prefix.slice(0, space) : prefix;
      lines.push(line); remaining = remaining.slice(line.length).trimStart();
    }
    return lines;
  }
  function coverPair(journal, source) {
    // Saved original-pixel crop, or the centered square for an uncropped cover.
    const square = document.createElement('canvas'); square.width = square.height = 512;
    const g=square.getContext('2d',{alpha:false});
    g.fillStyle=effectiveAppearance.colors.case;g.fillRect(0,0,512,512);
    if (source) {
      const crop=libraryCanvas.coverCrop(source.naturalWidth,source.naturalHeight,journal.cover?.crop);
      g.drawImage(source,crop.x,crop.y,crop.size,crop.size,0,0,512,512);
    } else {
      g.strokeStyle = effectiveAppearance.colors.mark; g.strokeRect(26, 26, 460, 460);
      g.fillStyle = effectiveAppearance.colors.fg; g.font = canvasFont('ui','coverHeading',500);
      wrapArrayTitle(journal.name,400,text=>g.measureText(text).width)
        .forEach((line,index)=>g.fillText(line,50,180+index*40));
      g.font = canvasFont('mono','coverIdentity');
      g.fillText(journal.key || '—', 50, 420); g.fillStyle = effectiveAppearance.colors['text-muted']; g.fillText('GENERATED COVER', 50, 455);
    }
    // RhinE draws blurred thumbnails under frost, and blends the sharp image in.
    const blur = document.createElement('canvas'); blur.width = blur.height = 128;
    const b=blur.getContext('2d',{alpha:false});b.drawImage(square,0,0,128,128);b.filter = 'blur(14px)'; b.drawImage(square, -4, -4, 136, 136);
    return { image: square, blur };
  }
  // Only cases actually drawn need a cover. A late decode uses the current
  // catalog entry and appearance; a replaced Journal or cover drops its result.
  function journalCover(journal) {
    const detail=journal.cover;
    const url=detail?.image ?? null;
    let entry=covers.get(journal.key);
    const crop=detail?.crop,cropKey=crop?`${crop.x}/${crop.y}/${crop.size}`:'';
    if(!entry || entry.url!==url || entry.cropKey!==cropKey || entry.name!==journal.name){
      const previous=entry;
      entry={url,cropKey,name:journal.name,source:previous?.url===url?previous.source:null};
      covers.set(journal.key,entry);
      if(url && !entry.source){
        caseArtwork.loadImage(url).then(source=>{
          if(covers.get(journal.key)!==entry)return;
          entry.source=source;entry.pair=null;wake();
        }).catch(()=>{}); // The existing placeholder remains readable.
      }
    }
    if(!entry.pair || entry.revision!==placeholderRevision){
      entry.pair=coverPair(journal,entry.source);
      entry.revision=placeholderRevision;
    }
    if(inRoom()){
      covers.delete(journal.key);covers.set(journal.key,entry);
      if(covers.size>112)covers.delete(covers.keys().next().value);
    }
    return entry.pair;
  }
  function rebuildShelves(selectedKey) {
    const selectedKeys=new Set(shelves.map((shelf,i)=>shelf.journals[rows[i]?.sel]?.key));
    const cases=new Map(),scrolls=new Map();
    shelves.forEach((shelf,i)=>{
      for(const [slot,value] of rows[i].cases){const journal=shelf.journals[slot];if(journal)cases.set(journal.key,value);}
      const key=shelf.journals[rows[i].sel]?.key;
      if(key)scrolls.set(key,rows[i].scroll);
    });
    shelves=arrayScene.buildShelves(logicalGroups,minSlots,maxSlots);
    rows=shelves.map(shelf=>{
      const sel=Math.max(0,shelf.journals.findIndex(j=>selectedKeys.has(j.key)));
      const previous=scrolls.get(shelf.journals[sel].key);
      return {sel,scroll:previous?{...previous}:Spring(0,9),
        cases:new Map(shelf.journals.flatMap((j,i)=>cases.has(j.key)?[[i,cases.get(j.key)]]:[]))};
    });
    const index=shelves.findIndex(shelf=>shelf.journals.some(j=>j.key===selectedKey));
    selectedShelf=index>=0?index:Math.min(selectedShelf,Math.max(0,shelves.length-1));
    if(index>=0)rows[index].sel=shelves[index].journals.findIndex(j=>j.key===selectedKey);
    cancelRulerDrag();hideTickLabel();AR.hover=null;AR.hoverTick=AR.focusTick=-1;AR.ticks.clear();
    hitAreas.length=0;
    if(inRoom())room.reset();
    $('journal-ticks').dataset.group='';arrayControlsKey='';
  }
  function makeArrayArtwork() {
    const source=caseArtwork.selection(effectiveAppearance.caseId,effectiveAppearance.customCase);
    const controller=new AbortController();
    return {
      dispose(){
        controller.abort();
        for(const image of inspectionFrames)image.close?.();
      },
      browse:{label:'ARRAY',status:'idle',read:()=>Promise.all([source.array(),caseArtwork.rails()]),
      install([shell,rail]){
        journalMeta=shell.meta;[arrayClear,arrayFrost]=shell.images;
        railMeta=rail.meta;railImages=rail.images;
      }},
      inspection:{label:'Inspection',status:'idle',
        read:()=>source.inspection(journalMeta,controller.signal),
        install(frames){inspectionFrames=frames;}},
    };
  }
  let artwork=null;
  function replaceArtwork() {
    stopInspectionReplay();
    if(inspecting() && !inspection.target)finishReturn();
    artwork?.dispose();
    artwork=null;
    journalMeta=arrayClear=arrayFrost=CASE_POLY=scene=null;
    inspectionFrames=[];hitAreas.length=0;
    inspection.time=0;
    ctx.clearRect(0,0,canvas.width,canvas.height);
    syncInspectionControls();
  }
  function reportArtwork(){
    const status=artworkStatus;
    const selection=artwork;
    if(!dataReady || !shelves.length || !selection){status.hidden=true;return;}
    const resource=inspecting() && selection.browse.status==='ready'?selection.inspection:selection.browse;
    const waiting=waitingForInspection(),roomBrowse=inRoom() && resource===selection.browse;
    const partial=roomBrowse && room.degraded,loadingFaces=roomBrowse && room.fallbackPending;
    const statusKey=[resource.label,resource.status,waiting,partial,loadingFaces].join(':');
    status.hidden=resource.status==='ready' && !partial && !loadingFaces;
    if(status.dataset.state!==statusKey){
      status.dataset.state=statusKey;
      if(resource.status==='failed' || partial){
        const retry=button('重试',`重新载入 ${resource.label}`,()=>{
          if(selection!==artwork)return;
          selection.retry?.();
          if(resource.status==='failed')resource.status='idle';
          presentArtwork();wake();
        });
        status.replaceChildren(partial?'部分 ROOM 图像载入失败。 ':`${resource.label} 图像载入失败。 `,retry);
      }else if(!status.hidden)status.textContent=loadingFaces?'正在载入 ROOM 分面…':`正在载入 ${resource.label} 图像…`;
      if(waiting){
        const label=`返回 ${layout.toUpperCase()}`;
        status.append(' ',button(label,label,back));
      }
    }
  }
  function presentArtwork(){
    if(!arrayActive())return;
    if(!dataReady || !shelves.length){reportArtwork();return;}
    const selection=artwork??=(inRoom()
      ?room.selectArtwork(effectiveAppearance.roomScene,effectiveAppearance.resolvedMode)
      :makeArrayArtwork());
    const resource=inspecting() && selection.browse.status==='ready'?selection.inspection:selection.browse;
    reportArtwork();
    collectionControls.inert=inspecting() || selection.browse.status!=='ready';
    if(resource.status!=='idle')return;
    resource.status='loading';
    resource.read().then(data=>{
      if(selection!==artwork){
        if(Array.isArray(data))for(const image of data)image.close?.();
        return;
      }
      resource.install(data);
      resource.status='ready';
      if(arrayActive()){
        if(resource===selection.browse)present();
        else {
          presentArtwork();
          syncInspectionControls();
          wake();
        }
      }
    },()=>{
      if(selection!==artwork)return;
      resource.status='failed';presentArtwork();
    });
  }

  function setLayout(next) {
    if(layout===next){arrayStage.hidden=next==='grid';return;}
    const replace=inRoom() || next==='room';
    finishReturn();
    stopDrawing();AR.pointer=null;AR.hover=null;
    layout=next;
    arrayStage.hidden=layout==='grid';
    arrayStage.dataset.shelfLayout=layout;
    arrayStage.setAttribute('aria-label',`Journal ${layout.toUpperCase()}`);
    canvas.setAttribute('aria-label',browseLabel());
    $('back').textContent=`← RETURN TO ${layout.toUpperCase()}`;
    $('previous-journal').textContent=inRoom()?'←':'↑';
    $('next-journal').textContent=inRoom()?'→':'↓';
    $('previous-group').textContent=inRoom()?'↓':'←';
    $('next-group').textContent=inRoom()?'↑':'→';
    delete inspectionControls.dataset.fading;
    inspectionControls.style.removeProperty('opacity');
    if(replace)replaceArtwork();
    applyInspectionTiming();
  }
  function positionSelection(key) {
    explicitKey=key;
    if(selectedJournal()?.key===key)return;
    if(inspecting())finishReturn();
    const group=shelves.findIndex(shelf=>shelf.journals.some(j=>j.key===key));
    if(group>=0)bringIntoView(group,shelves[group].journals.findIndex(j=>j.key===key));
  }
  function select(key) {
    positionSelection(key);
    if(arrayActive() && shelves.length){updateJournal();wake();}
  }
  function show(next,key) {
    if(layout===next && next==='grid')return;
    setLayout(next);
    if(next!=='grid')positionSelection(key);
    present();
  }
  function update({journals,groups,selectedKey,emptyMessage,layout:nextLayout}) {
    setLayout(nextLayout);
    explicitKey=selectedKey;
    journalByKey=new Map(journals.map(journal=>[journal.key,journal]));
    for(const key of covers.keys())if(!journalByKey.has(key))covers.delete(key);
    const groupsById=new Map(groups.map(({id,name})=>[id,{id,name,journals:[]}]));
    groupsById.set(null,{id:null,name:'Ungrouped',journals:[]});
    for(const journal of journals)(groupsById.get(journal.groupId)??groupsById.get(null)).journals.push(journal);
    logicalGroups=[...groupsById.values()].filter(group=>group.journals.length);
    const nextStructure=JSON.stringify(logicalGroups.map(({id,name,journals})=>[id,name,journals.map(j=>j.key)]));
    const currentKey=selectedJournal()?.key;
    if(inspecting() && (currentKey!==selectedKey || (inRoom() && nextStructure!==structure)))finishReturn();
    if(nextStructure!==structure){
      structure=nextStructure;
      rebuildShelves(selectedKey);
      syncScene(true);
    }else{
      for(const shelf of shelves){
        shelf.journals=shelf.journals.map(j=>journalByKey.get(j.key));
      }
      positionSelection(selectedKey);
    }
    dataReady=true;
    if(!shelves.length && inRoom() && artwork)replaceArtwork();
    collection.hidden=!shelves.length;
    $('array-empty').hidden=shelves.length>0;
    if(!shelves.length)$('array-empty').textContent=emptyMessage;
    canvas.tabIndex=shelves.length?0:-1;
    if(shelves.length && inspecting())canvas.setAttribute('aria-label',selectedJournal().name+' · Journal Inspection');
    present();
  }
  function updateCover(key,detail) {
    const journal=journalByKey.get(key);
    if(!journal)return;
    journal.cover=detail;
    wake();
  }
  function present() {
    if(!arrayActive()){
      stopDrawing();AR.pointer=null;AR.hover=null;
      if(inRoom() && artwork){if(inspecting())finishReturn();replaceArtwork();}
      refreshArrayControls();return;
    }
    presentArtwork();
    if(!resizeArray() && !sceneReady())syncScene(true);
    if(shelves.length)updateJournal();
    refreshArrayControls();
    wake();
  }
  window.addEventListener('workspace-navigation-state',present);
  window.addEventListener('resize',resizeArray);
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden)stopDrawing();
    else present();
  });
  return Object.freeze({
    debug,replay,update,updateCover,select,show,
    get canvas(){return canvas;},
    mount(center,select){
      onSelect=select;
      center.append(arrayStage);
      new ResizeObserver(resizeArray).observe(center);
    },
  });
})();
