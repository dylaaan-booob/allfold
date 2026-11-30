'use strict';
// RhinE archive.js / motion.js with the Canvas affine drawing adaptation.
// See SOURCES.md for the browser adaptation boundary.
const libraryArray = (() => {
  const arrayStage = document.getElementById('library-array-template').content.firstElementChild.cloneNode(true);
  const $ = id => arrayStage.querySelector('#'+id);
  const debug = window.createArrayDebug(arrayStage);
  const collection = arrayStage.querySelector('.collection');
  const collectionControls = arrayStage.querySelector('.collection-bottom');
  const inspectionControls = arrayStage.querySelector('.inspection-controls');
  const journalView = $('journal-view'), inspectButton = $('open-journal-more');
  const canvas = $('array'), ctx = canvas.getContext('2d');
  const browseLabel = '期刊档案架：上下键选期刊，左右键切换货架，Enter 查看';
  canvas.setAttribute('aria-label', browseLabel);
  let effectiveAppearance = window.allfoldAppearance.current;
  function canvasFont(role, size, weight = 400) {
    return `${weight} ${effectiveAppearance.sizes[size]}px ${effectiveAppearance.fonts[role]}`;
  }
  let shelfCapacity = debug.values.shelfCapacity;
  // Only the artwork is scaled; the array origin stays independent of Journal selection.
  const arrayScale = 1.2;
  const mix = (a, b, t) => a + (b - a) * t;
  const easeInOut = t => t < .5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const pad = n => String(n).padStart(2, '0');
  // Browser CSS pixels are logical dp; round only at the device-pixel boundary.
  const dp = value => Math.round(value * (devicePixelRatio || 1)) / (devicePixelRatio || 1);
  function Spring(x = 0, w = 16) { return { x, v: 0, to: x, w }; }
  function stepSpring(s, dt) {
      if (effectiveAppearance.reducedMotion) { s.x = s.to; s.v = 0; return false; }
      const a = s.w * s.w * (s.to - s.x) - 2 * s.w * s.v;
      s.v += a * dt;
      s.x += s.v * dt;
      if (Math.abs(s.to - s.x) < 0.01 && Math.abs(s.v) < 0.05) { s.x = s.to; s.v = 0; return false; }
      return true;
  }

  // Whole, ordered Group segments are the units of packing and balancing.
  function allocateShelves(logicalGroups, capacity) {
    if(!Number.isSafeInteger(capacity) || capacity<1)throw new RangeError('Invalid shelf capacity');
    const segments=[];
    logicalGroups.map((group,order)=>({group,order}))
      .sort((a,b)=>b.group.journals.length-a.group.journals.length || a.order-b.order)
      .forEach(({group,order})=>{
        const parts=Math.ceil(group.journals.length/capacity);
        for(let part=0;part<parts;part++)segments.push({groupId:group.id??order,name:group.name,order,
          originalPart:part,part:part+1,parts,journals:group.journals.slice(part*capacity,(part+1)*capacity)});
      });
    const order=(a,b)=>a.order-b.order || a.originalPart-b.originalPart;
    segments.sort((a,b)=>b.journals.length-a.journals.length || order(a,b));
    const result=[],loads=[];
    for(const segment of segments){
      let index=loads.findIndex(load=>load+segment.journals.length<=capacity);
      if(index<0){index=result.length;result.push({segments:[]});loads.push(0);}
      result[index].segments.push(segment);loads[index]+=segment.journals.length;
    }
    for(;;){
      let best=null;
      const consider=(from,to,a,b=null)=>{
        const left=loads[from]-a.journals.length+(b?.journals.length||0);
        const right=loads[to]+a.journals.length-(b?.journals.length||0);
        if(left>capacity || right>capacity)return;
        const removed=left===0?1:0,delta=left*left+right*right-loads[from]**2-loads[to]**2;
        if(!removed && delta>=0)return;
        if(!best || removed>best.removed || (removed===best.removed && delta<best.delta))best={from,to,a,b,left,right,removed,delta};
      };
      // This stable scan order also breaks ties between equally good operations.
      for(let from=0;from<result.length;from++)for(let to=0;to<result.length;to++){
        if(from===to)continue;
        for(const a of [...result[from].segments].sort(order)){
          consider(from,to,a);
          if(from<to)for(const b of [...result[to].segments].sort(order))consider(from,to,a,b);
        }
      }
      if(!best)break;
      const {from,to,a,b,left,right}=best;
      result[from].segments.splice(result[from].segments.indexOf(a),1);
      if(b){result[to].segments.splice(result[to].segments.indexOf(b),1);result[from].segments.push(b);}
      result[to].segments.push(a);loads[from]=left;loads[to]=right;
      if(!left){result.splice(from,1);loads.splice(from,1);}
    }
    for(const shelf of result)shelf.segments.sort(order);
    refreshShelfSegments(result);
    return result;
  }
  function refreshShelfSegments(shelves) {
    const byGroup=new Map();
    for(const shelf of shelves){
      shelf.segments=shelf.segments.filter(segment=>segment.journals.length);
      shelf.journals=shelf.segments.flatMap(segment=>segment.journals);
      for(const segment of shelf.segments){
        if(!byGroup.has(segment.groupId))byGroup.set(segment.groupId,[]);
        byGroup.get(segment.groupId).push(segment);
      }
    }
    for(const segments of byGroup.values())segments.sort((a,b)=>a.originalPart-b.originalPart)
      .forEach((segment,index)=>{segment.part=index+1;segment.parts=segments.length;});
  }


  let logicalGroups = [], shelves = [], rows = [], journalMeta, railMeta, arrayClear, arrayFrost, railImages;
  const covers = new Map(), hitAreas = [], fadedSprites = new Map();
  let placeholderRevision=0, structure='', dataReady=false, onSelect;
  let journalByKey=new Map();
  const state = {shelf:0,track:0,focusSource:null};
  const strip = Spring(0, 9);
  let inspectionFrames = [];
  const inspection = {time:0,target:0,duration:debug.values.totalDurationMs / 1000,liftEndMs:debug.values.liftEndMs};
  let inspectionReplay=null, replayInspectorAvailable=false, shelfReallocationPending=false;
  const replaySubscribers=new Set();
  let publishedReplayStatus;
  const arrayActive=()=>arrayStage.isConnected && !arrayStage.closest('[hidden],[inert]') && window.workspaceNavigation.current()==='library';
  const inspecting=()=>!journalView.hidden;
  const inspectionMoving=()=>inspection.time!==(inspection.target?inspection.duration:0);
  const waitingForInspection=()=>Boolean(inspection.target && !inspection.time && !inspectionFrames.length && !effectiveAppearance.reducedMotion);
  const blocked=()=>window.allfoldLayout.modalActive() || arrayStage.closest('[inert]');
  function refreshArrayControls() {
    const active=arrayActive(), available=active && !blocked() && dataReady && Boolean(journalMeta) && shelves.length>0;
    inspectButton.disabled=!available || inspecting();
    const view=active?(inspecting()?'journal':'selected'):'none';
    debug.setContext(view,available && !inspectionMoving());
    refreshInspectionReplay();
  }
  window.addEventListener('workbench-overlay-change',present);

  const activeSlots = group => shelves[group].journals.flatMap((j, i) => j ? [i] : []);
  const liftDuration = (frame=inspection) => frame.liftEndMs / 1000;
  const phaseTurn = (frame=inspection) => easeInOut(clamp((frame.time - liftDuration(frame)) / (frame.duration - liftDuration(frame))));
  const phaseLift = (frame=inspection) => easeInOut(clamp(frame.time / liftDuration(frame)));
  const AR = { hover: -1, hoverTick: -1, focusTick: -1, rulerDrag: null, rulerStart: Spring(0, 14), ticks: new Map() };
  // Empty slots are presentation only; allocation and navigation use real Journals.
  const slotCount = () => shelfCapacity;
  const selectedRow = () => rows[state.shelf];
  const selectedJournal = () => shelves[state.shelf]?.journals[selectedRow()?.sel];
  let W = 0, H = 0, ratio = 1, running = false, lastTime = 0, lastWheel = 0;
  function caseTargets(i, row, active, hover = AR.hover) {
      const d = i - row.sel, bell = Math.exp(-d * d / 4.5) - .32 * Math.exp(-d * d / 18);
      const isSel = active && i === row.sel;
      const hd = i - hover, hov = active && hover >= 0 ? .5 * Math.exp(-hd * hd / 2.2) : 0;
      return {
          lift: (active ? 1.1 : .65) * bell + hov + (isSel ? 1.35 : 0),
          clear: isSel ? 1 : 0,
          gap: active ? (i > row.sel ? .55 : i < row.sel ? -.25 : 0) : 0,
      };
  }

  let CASE_POLY = null;
  function casePoly() {
      if (CASE_POLY && CASE_POLY.meta === journalMeta) return CASE_POLY;   // made again for another skin's case.json
      const m = journalMeta.array.origin, ax = journalMeta.axes, at = (x, y, z) => [m[0] + x * ax.x[0] + y * ax.y[0] + z * ax.z[0], m[1] + x * ax.x[1] + y * ax.y[1] + z * ax.z[1]];
      CASE_POLY = [at(-2, -.23, 0), at(2, -.23, 0), at(2, -.23, 3.5), at(2, .23, 3.5), at(-2, .23, 3.5), at(-2, -.23, 3.5)];
      CASE_POLY.meta = journalMeta;
      return CASE_POLY;
  }


  function arrayFrame(width = W, height = H) {
    const ax=journalMeta.axes, m=journalMeta.array, points=casePoly();
    const boxWidth=Math.max(...points.map(p=>p[0]))-Math.min(...points.map(p=>p[0]));
    const boxHeight=Math.max(...points.map(p=>p[1]))-Math.min(...points.map(p=>p[1]));
    const preferred=.54 * arrayScale * clamp(Math.min(width/936,height/731),1,1.6);
    const available=Math.max(.05,Math.min((width-dp(48))/boxWidth,(height-dp(106))/boxHeight));
    const baseK=Math.min(preferred,available);
    const k=Math.min(preferred * effectiveAppearance.arrayScale/100,available);
    const lift=caseTargets(0,{sel:0},true,-1).lift;
    const center=m.cover.reduce((p,q)=>[p[0]+q[0]/4,p[1]+q[1]/4],[0,0]);
    const offset=[(center[0]-m.origin[0])*k,(center[1]-m.origin[1]+lift*ax.z[1])*k];
    // RhinE's whole-scene origin leaves room in front of the shelves. Moving this
    // origin also moves every rail/case; the sprite axes and camera remain intact.
    const y=Math.max(height-dp(87),(height-dp(56))/2-offset[1]);
    const anchor=Math.max(0,((height-dp(56))/2-y-offset[1])/(ax.y[1]*k));
    // The resting cover center passes through the center of the artwork area.
    // This origin depends on the viewport only, never on the selected Journal.
    return {k,baseK,x:width/2-offset[0]-anchor*ax.y[0]*k,y,anchor,width,height};
  }
  function geometry() {
    return arrayFrame();
  }
  function projection(group, index, lift, gap = 0, position = state.track - strip.x) {
    const g = geometry(), ax = journalMeta.axes;
    const y = index - rows[group].scroll.x + gap, x = -position * 4.7;
    return [g.x + (x * ax.x[0] + y * ax.y[0] + lift * ax.z[0]) * g.k,
            g.y + (x * ax.x[1] + y * ax.y[1] + lift * ax.z[1]) * g.k];
  }
  function transformedQuad(q, ox, oy, k) { return q.map(([x, y]) => [ox + x * k, oy + y * k]); }
  function quadImage(image, q, ox, oy, k, alpha = 1) {
    ctx.save(); ctx.globalAlpha *= alpha;
    ctx.transform((q[1][0] - q[0][0]) * k / image.width, (q[1][1] - q[0][1]) * k / image.width,
      (q[3][0] - q[0][0]) * k / image.height, (q[3][1] - q[0][1]) * k / image.height, ox + q[0][0] * k, oy + q[0][1] * k);
    ctx.drawImage(image, 0, 0); ctx.restore();
  }
  function sourceIdentity(source) {
    return {value:source.issn || source.eissn || '—',label:source.issn?'ISSN':source.eissn?'eISSN':'ISSN / eISSN'};
  }
  function spine(q, ox, oy, k, identifier, label = 'ISSN / eISSN') {
    ctx.save(); ctx.transform((q[1][0] - q[0][0]) * k / 100, (q[1][1] - q[0][1]) * k / 100,
      (q[3][0] - q[0][0]) * k / 60, (q[3][1] - q[0][1]) * k / 60, ox + q[0][0] * k, oy + q[0][1] * k);
    ctx.fillStyle = journalMeta.skin.topPaper ?? effectiveAppearance.colors.panel; ctx.fillRect(3, 2, 94, 56);
    ctx.fillStyle = journalMeta.skin.labelInk ?? effectiveAppearance.colors.fg; ctx.font = canvasFont('ui','label',500); ctx.fillText(label, 8, 21, 84);
    ctx.font = canvasFont('mono','body'); ctx.fillText(identifier, 8, 48, 84); ctx.restore();
  }
  function topTitle(group, index, ox, oy, k) {
    const ax = journalMeta.axes, m = journalMeta.array.origin;
    const map = (x, y, z) => [ox + (m[0] + x * ax.x[0] + y * ax.y[0] + z * ax.z[0]) * k, oy + (m[1] + x * ax.x[1] + y * ax.y[1] + z * ax.z[1]) * k];
    const a = map(-1.8, .15, 3.5), b = map(1.1, .15, 3.5), c = map(-1.8, -.15, 3.5);
    ctx.save(); ctx.transform((b[0] - a[0]) / 290, (b[1] - a[1]) / 290, (c[0] - a[0]) / 33, (c[1] - a[1]) / 33, ...a);
    ctx.fillStyle = journalMeta.skin.topPaper ?? effectiveAppearance.colors.panel; ctx.fillRect(0, 0, 290, 33);
    ctx.fillStyle = journalMeta.skin.topInk ?? effectiveAppearance.colors.fg;
    ctx.font = canvasFont('ui','label',500);
    let title = shelves[group].journals[index].name.toUpperCase();
    if (ctx.measureText(title).width > 275) {
      while (ctx.measureText(title + '…').width > 275) title = title.slice(0, -1);
      title += '…';
    }
    ctx.fillText(title, 8, 23); ctx.restore();
  }
  function arrayCase(group, index, track, frame) {
    const journal = shelves[group].journals[index];
    const isInspected = group === state.shelf && track === state.track && index === selectedRow().sel && frame.time > 0;
    if (isInspected && phaseTurn(frame) > 0) return;
    const active = track === state.track, position = track - strip.x;
    // Empty cases are drawing slots only, with no Journal or selection state.
    const c = rows[group].cases.get(index) || { lift: { x: 0 }, clear: { x: 0 }, gap: { x: active ? .55 : 0 } };
    const clear = active ? c.clear.x : 0;
    const g = geometry(), m = journalMeta.array;
    const [sx, sy] = projection(group, index, c.lift.x + (isInspected ? 2.2 * phaseLift(frame) : 0), c.gap.x, position);
    const ox = sx - m.origin[0] * g.k, oy = sy - m.origin[1] * g.k, [width,height] = journalMeta.array_res.map(size=>size*g.k);
    ctx.save();
    const artworkPair = journal && journalCover(journal);
    const tint = rowTint(position);
    if (artworkPair) quadImage(artworkPair.blur, m.cover, ox, oy, g.k);
    else {
      ctx.beginPath(); transformedQuad(m.cover, ox, oy, g.k).forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
      ctx.closePath(); ctx.fillStyle = effectiveAppearance.colors.case; ctx.fill();
    }
    if (tint > 0) {
      ctx.save(); ctx.globalAlpha *= tint;
      ctx.beginPath(); transformedQuad(m.cover, ox, oy, g.k).forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
      ctx.closePath(); ctx.fillStyle = effectiveAppearance.colors.bg; ctx.fill(); ctx.restore();
      ctx.drawImage(tintedSprite(arrayFrost, tint, 'case'), ox, oy, width, height);
    } else {
      if (artworkPair && clear > .01) quadImage(artworkPair.image, m.cover, ox, oy, g.k, clamp(clear));
      ctx.save(); ctx.globalAlpha *= 1 - clamp(clear); ctx.drawImage(arrayFrost, ox, oy, width, height); ctx.restore();
      ctx.save(); ctx.globalAlpha *= clamp(clear); ctx.drawImage(arrayClear, ox, oy, width, height); ctx.restore();
    }
    ctx.restore();
    ctx.save();
    if (journal && active) {const identity=sourceIdentity(journal);spine(m.label, ox, oy, g.k, identity.value,identity.label);}
    if (journal && tint < .5) topTitle(group, index, ox, oy, g.k);
    ctx.restore();
    const quad = transformedQuad(m.cover, ox, oy, g.k);
    if (journal && active && index === selectedRow().sel && clear > .6 && frame.time === 0) {
      ctx.fillStyle = effectiveAppearance.colors.accent; quad.forEach(([x, y]) => ctx.fillRect(x - 2.5, y - 2.5, 5, 5));
      const [x, y] = quad[1], lx = x + 22, ly = y - 27;
      ctx.strokeStyle = effectiveAppearance.colors.fg; ctx.lineWidth = .8; ctx.beginPath(); ctx.moveTo(x + 4, y - 4); ctx.lineTo(lx, ly); ctx.lineTo(lx + 24, ly); ctx.stroke();
      const identity=sourceIdentity(journal),label=`${identity.label} ${identity.value}`;
      ctx.font = canvasFont('mono','caption');
      ctx.fillStyle = effectiveAppearance.colors.fg; ctx.fillRect(lx + 24, ly - 9, ctx.measureText(label).width + 14, 18);
      ctx.fillStyle = effectiveAppearance.colors.bg; ctx.fillText(label, lx + 31, ly + 3);
    }
    // Original resting hit polygon avoids moving the target under the pointer.
    if (frame===inspection && active && journal) {
      const target = caseTargets(index, rows[group], active, -1);
      const rest = projection(group, index, target.lift, target.gap, position);
      hitAreas.push({ group, index, quad: transformedQuad(casePoly(), rest[0] - m.origin[0] * g.k, rest[1] - m.origin[1] * g.k, g.k) });
    }
  }
  const rowAlpha = position => clamp(1 + position);
  const rowTint = position => Math.round(clamp(.38 * clamp(position) + .14 * Math.max(0, position), 0, .8) * 10) / 10;
  function tintedSprite(source, f, type) {
    // Canvas equivalent of RhinE's Direct2D colour matrix: RGB*(1-f)+background*f,
    // preserving source alpha. Cached at the original 0.1 tint steps.
    const key = `${type}-${f}`;
    if (fadedSprites.has(key)) return fadedSprites.get(key);
    const image = document.createElement('canvas'); image.width = source.width; image.height = source.height;
    const g = image.getContext('2d'); g.drawImage(source, 0, 0);
    const pixels = g.getImageData(0, 0, image.width, image.height);
    const bg = effectiveAppearance.colors.bg.slice(1).match(/../g).map(byte=>parseInt(byte,16));
    for (let i = 0; i < pixels.data.length; i += 4)
      for (let c = 0; c < 3; c++) pixels.data[i + c] = pixels.data[i + c] * (1 - f) + bg[c] * f;
    g.putImageData(pixels, 0, 0); fadedSprites.set(key, image); return image;
  }
  function drawRail(group, slot, slots, position) {
    const g = geometry(), [sx, sy] = projection(group, slot, 0, 0, position), type = slot < 0 ? 'front' : slot >= slots ? 'back' : 'mid';
    ctx.save();
    const ox = sx - railMeta.origin[0] * g.k, oy = sy - railMeta.origin[1] * g.k;
    const tint = rowTint(position), image = railImages[type];
    ctx.drawImage(tint > 0 ? tintedSprite(image, tint, `rail-${type}`) : image, ox, oy, 900 * g.k, 900 * g.k);
    ctx.restore();
  }

  function caseWindow(group, position, slots) {
    // Source caseWindow's projected visibility, solved as an interval instead of scanning a long Group.
    const g=geometry(), ax=journalMeta.axes, m=journalMeta.array;
    const [x,y]=projection(group,0,0,0,position), dx=ax.y[0]*g.k, dy=-ax.y[1]*g.k, margin=dp(160);
    const left=-Math.max(m.origin[0],railMeta.origin[0])*g.k;
    const right=Math.max(journalMeta.array_res[0]-m.origin[0],900-railMeta.origin[0])*g.k;
    // Include the selection shoulder, hover and inspection lift; capacity itself never uses these animations.
    const top=-Math.max(m.origin[1]+(4.3+.5)*Math.abs(ax.z[1]),railMeta.origin[1])*g.k;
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
    if (!journalMeta || !shelves.length || W <= 0 || H <= 0) return;
    // RhinE's back-to-front rail/case ordering, one finite row per physical shelf.
    for (let track = shelves.length - 1; track >= Math.max(0, Math.floor(strip.x) - 1); track--) {
      const group = track, row = rows[group], pos = track - strip.x, active = track === state.track;
      if (pos <= -1) continue;
      const slots = slotCount(group), [first,last]=caseWindow(group,pos,slots);
      if (first > last) continue;
      ctx.save();
      ctx.globalAlpha = rowAlpha(pos);
      const items = [];
      for (let i = first; i <= last; i++)
        items.push({ i, rail: true, close: -.62 * (i - row.scroll.x + .4) });
      for (let i = Math.max(0,first); i <= Math.min(slots-1,last); i++) {
        const c = row.cases.get(i);
        items.push({ i, rail: false, close: -.62 * (i - row.scroll.x + (c ? c.gap.x : active ? .55 : 0)) + .64 * (c ? c.lift.x : 0) * .2 });
      }
      items.sort((a, b) => a.close - b.close);
      for (const item of items) {
        if (item.rail) drawRail(group, item.i, slots, pos);
        else arrayCase(group, item.i, track, frame);
      }
      ctx.restore();
    }
    const {fadeStart,fadeEnd}=fadeGeometry();
    const fade = ctx.createLinearGradient(0, fadeStart, 0, fadeEnd);
    fade.addColorStop(0, effectiveAppearance.colors.bg+'00'); fade.addColorStop(1, effectiveAppearance.colors.bg);
    ctx.fillStyle = fade; ctx.fillRect(0, fadeStart, W, H-fadeStart);
    if (frame.time > liftDuration(frame)) {
      const progress = phaseTurn(frame);
      ctx.save(); ctx.globalAlpha = progress * .82; ctx.fillStyle = effectiveAppearance.colors.bg; ctx.fillRect(0, 0, W, H); ctx.restore();
      drawInspection(frame);
    }
  }

  function fadeGeometry(frame = geometry()) {
    const k=frame.k, points=casePoly();
    const height=(Math.max(...points.map(p=>p[1]))-Math.min(...points.map(p=>p[1])))*k;
    // A local offset from the shelf origin, independent of the controls below.
    const fadeEnd=frame.y+dp(39*k/(.54*arrayScale));
    return {fadeEnd,fadeStart:fadeEnd-dp(clamp(height*.3,56,96))};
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
    if (!metrics || !journalMeta || !railMeta || !shelves.length || W<=0 || H<=0) return;
    const key=[W,H,devicePixelRatio,...Object.values(metrics),shelves[state.shelf].journals.length,JSON.stringify(debug.values.positions)].join('|');
    if (key===arrayControlsKey) return;
    arrayControlsKey=key;
    arrayControls=arrayControlGeometry(W,H,metrics,shelves[state.shelf].journals.length,debug.values.positions);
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
      const target=caseTargets(index,row,group===state.shelf);
      c={lift:Spring(target.lift,13),clear:Spring(target.clear,8),gap:Spring(target.gap,11)};
      row.cases.set(index,c);
    }
    return c;
  }
  function syncCaseCache(group) {
    const row=rows[group],position=group-strip.x;
    const [first,last]=position>-1?caseWindow(group,position,slotCount(group)):[1,0];
    const pinned=group===state.shelf && inspection.time>0?row.sel:-1;
    for(const i of row.cases.keys())if((i<first || i>last) && i!==pinned)row.cases.delete(i);
    for(let i=Math.max(0,first);i<=Math.min(shelves[group].journals.length-1,last);i++)caseState(group,i);
    if(pinned>=0)caseState(group,pinned);
  }

  function tick(now) {
    if(!arrayActive()){running=false;lastTime=0;return;}
    const dt = lastTime ? Math.min(.05, (now - lastTime) / 1000) : .016;
    lastTime = now;
    let more = stepInspection(dt);
    more = stepInspectionReplay(dt) || more;
    if (journalMeta && shelves.length && !inspecting()) {
      more = updateRuler(dt) || more;
      strip.to = state.track;
      more = stepSpring(strip, dt) || more;
      rows.forEach((row, group) => {
        more = stepSpring(row.scroll, dt) || more;
        syncCaseCache(group);
        row.cases.forEach((c, slot) => {
          const active=group===state.shelf, target=caseTargets(slot,row,active);
          c.lift.w=active?13:7;
          for (const key of ['lift', 'clear', 'gap']) {
            c[key].to=target[key];
            more=stepSpring(c[key],dt) || more;
          }
        });
      });
    }
    draw();
    if (more) requestAnimationFrame(tick);
    else { running=false;lastTime=0; }
  }
  function wake() {
    if (!arrayActive() || running || !dataReady) return;
    running=true;lastTime=0;
    requestAnimationFrame(tick);
  }
  function resizeArray() {
    if(!arrayActive())return;
    debug.layout();
    const {width,height}=canvas.getBoundingClientRect();
    const scale=devicePixelRatio || 1;
    if(W===width && H===height && ratio===scale)return;
    stopInspectionReplay();
    W=width;H=height;ratio=scale;
    cancelRulerDrag();
    canvas.width=Math.round(W*ratio);canvas.height=Math.round(H*ratio);
    settleShelfScroll();
    if (shelves.length) {layoutArrayControls();layoutRuler();}
    hideTickLabel();
    window.dispatchEvent(new Event('array-layout-change'));
    wake();
  }
  function settleShelfScroll() {
    if (journalMeta) rows.forEach(row=>{
      row.scroll.x=row.scroll.to=scrollTarget(row.sel);row.scroll.v=0;
    });
  }
  function applyInspectionTiming() {
    const {totalDurationMs,liftEndMs}=debug.values;
    inspection.duration=totalDurationMs/1000;
    inspection.liftEndMs=liftEndMs;
    inspection.time=inspection.target?inspection.duration:0;
  }
  function applyShelfCapacity() {
    shelfReallocationPending=false;
    const next=debug.values.shelfCapacity;
    if(shelfCapacity===next)return;
    shelfCapacity=next;
    rebuildShelves(selectedJournal()?.key);
    settleShelfScroll();
    if(shelves.length)updateJournal();
  }
  window.visualDebug.subscribe('array',({ids,phase,changed})=>{
    refreshInspectionReplay();
    if(phase!=='input' && ids.includes('array.shelfCapacity')){
      shelfReallocationPending=true;
      if(!inspectionMoving())applyShelfCapacity();
    }
    if(!changed)return;
    if(!inspectionMoving() && ids.some(id=>['array.liftEndMs','array.totalDurationMs'].includes(id)))applyInspectionTiming();
    if(ids.includes('array.height'))resizeArray();
    if(arrayActive() && shelves.length && ids.some(id=>id.startsWith('array.positions.'))){
      if(inspecting())layoutJournalControls(inspectionPose()?.bounds);
      else {layoutArrayControls();layoutRuler();}
    }
    wake();
  });

  function visibleSlots() {
    if (!journalMeta || W <= 0 || H <= 0) return 1;
    // S: a selected case's full resting silhouette must fit, independently of hover and current springs.
    const g=arrayFrame(), ax=journalMeta.axes, m=journalMeta.array;
    const lift=caseTargets(0,{sel:0},true,-1).lift;
    const points=casePoly().map(([x,y])=>[g.x+(x-m.origin[0])*g.k,g.y+(y-m.origin[1]+lift*ax.z[1])*g.k]);
    const across=(W-dp(24)-Math.max(...points.map(p=>p[0])))/(ax.y[0]*g.k);
    const above=(Math.min(...points.map(p=>p[1]))-dp(24))/(-ax.y[1]*g.k);
    return Math.max(1,Math.floor(Math.min(across,above))+1);
  }
  function scrollTarget(index) {
    const visible = visibleSlots(), anchor = arrayFrame().anchor;
    return clamp(index - anchor, 0, Math.max(0, shelfCapacity - visible));
  }

  function bringIntoView(group,index) {
    state.shelf=state.track=group;
    const row=selectedRow();
    row.sel=index;
    if(journalMeta)row.scroll.to=scrollTarget(index);
    AR.hover=-1;
  }
  function selectJournal(group,index) {
    if (!rulerEnabled())return;
    bringIntoView(group,index);
    updateJournal();
    onSelect(selectedJournal().key);
    wake();
  }
  function moveJournal(delta) {
    if (!shelves.length) return;
    const slots = activeSlots(state.shelf), position = slots.indexOf(selectedRow().sel);
    selectJournal(state.shelf, slots[clamp(position + delta, 0, slots.length - 1)]);
  }
  function moveShelf(delta) {
    if (!shelves.length) return;
    const group = clamp(state.shelf + delta, 0, shelves.length - 1);
    if(group!==state.shelf)selectJournal(group, rows[group].sel);
  }
  function button(text, label, action) {
    const node = document.createElement('button'); node.type = 'button';
    node.textContent = text; node.setAttribute('aria-label', label);
    node.addEventListener('click', action); return node;
  }
  function updateJournal() {
    const group = shelves[state.shelf];
    const slots = activeSlots(state.shelf);
    $('selection-number').textContent = pad(slots.indexOf(selectedRow().sel) + 1);
    $('selection-total').textContent = `/ ${pad(slots.length)}`;
    $('group-number').textContent = `SHELF ${pad(state.shelf + 1)} / ${pad(shelves.length)}`;
    const labels=group.segments.map(segmentLabel);
    $('group-name').replaceChildren(...labels.map(label=>{
      const line=document.createElement('span');line.textContent=label;return line;
    }));
    $('group-name').title=labels.join('\n');
    $('group-name').setAttribute('aria-label',labels.join(', '));
    $('previous-group').disabled=state.shelf===0;
    $('next-group').disabled=state.shelf===shelves.length-1;
    // Keep a Journal's existing tick button when it stays on the same shelf.
    if ($('journal-ticks').dataset.group !== String(state.shelf)) {
      cancelRulerDrag();
      hideTickLabel();
      AR.hoverTick = AR.focusTick = -1;
      AR.ticks.clear();
      AR.rulerStart.x = AR.rulerStart.to = rulerStartTarget(); AR.rulerStart.v = 0;
      $('journal-ticks').dataset.group = state.shelf;
      updateJournalTicks(group,slots);
    }
    layoutArrayControls();layoutRuler();
    $('previous-journal').disabled = selectedRow().sel === slots[0];
    $('next-journal').disabled = selectedRow().sel === slots.at(-1);
  }
  function updateJournalTicks(group,slots) {
    const ticks=$('journal-ticks'),focused=document.activeElement;
    const existing=new Map([...ticks.children].map(tick=>[tick.dataset.journal,tick]));
    slots.forEach((slot,index)=>{
      const journal=group.journals[slot],label=`选择 ${journal.name}`;
      let tick=existing.get(journal.key);
      existing.delete(journal.key);
      if(!tick){
        // Pointer selection commits on release. Keyboard clicks have detail 0.
        tick=button('',label,event=>{
          if(event.detail===0 && rulerEnabled())selectJournal(state.shelf,Number(tick.dataset.slot));
        });
        tick.addEventListener('focus',()=>{AR.focusTick=Number(tick.dataset.slot);wake();});
        tick.addEventListener('blur',()=>{AR.focusTick=-1;wake();});
        tick.dataset.journal=journal.key;
      }
      tick.dataset.slot=slot;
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
    const count = shelves[state.shelf]?.journals.length || 0;
    return clamp((selectedRow()?.sel || 0) - Math.floor(rulerCount() / 2), 0, Math.max(0, count - rulerCount()));
  }
  function updateRuler(dt) {
    AR.rulerStart.to = rulerStartTarget();
    if (effectiveAppearance.reducedMotion) { AR.rulerStart.x = AR.rulerStart.to; AR.rulerStart.v = 0; }
    let more = stepSpring(AR.rulerStart, dt);
    const hover = AR.hoverTick >= 0 ? AR.hoverTick : AR.focusTick;
    for (let i = 0; i < shelves[state.shelf].journals.length; i++) {
      const distance = hover >= 0 ? i - hover : 99;
      const target = i === selectedRow().sel ? 30 : 10 + 12 * Math.exp(-distance * distance / 1.5);
      if (!AR.ticks.has(i)) AR.ticks.set(i, Spring(target, 18));
      const mark = AR.ticks.get(i); mark.to = target;
      if (effectiveAppearance.reducedMotion) { mark.x = mark.to; mark.v = 0; }
      more = stepSpring(mark, dt) || more;
    }
    layoutRuler();
    return more;
  }
  function layoutRuler() {
    if (!shelves.length) return;
    const count = shelves[state.shelf].journals.length, capacity = rulerCount(), start = AR.rulerStart.x;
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
    if (hover >= 0 && rulerEnabled()) showTickLabel($('journal-ticks').children[hover], hover);
    else hideTickLabel();
  }
  function rulerEnabled() {
    return journalMeta && dataReady && shelves.length && !inspecting() && arrayActive() && !blocked();
  }
  function rulerTickAt(clientX) {
    const rect = $('journal-ticks').getBoundingClientRect();
    return clamp(Math.round((clientX - rect.left - dp(4)) / dp(7) + AR.rulerStart.x), 0, shelves[state.shelf].journals.length - 1);
  }
  function cancelRulerDrag() {
    const drag = AR.rulerDrag; AR.rulerDrag = null;
    if (drag && $('journal-ticks').hasPointerCapture(drag.pointerId)) $('journal-ticks').releasePointerCapture(drag.pointerId);
  }
  $('journal-ticks').setAttribute('role', 'group');
  $('journal-ticks').addEventListener('pointerdown', event => {
    if (event.button !== 0 || !rulerEnabled()) return;
    event.preventDefault();
    AR.rulerDrag = { pointerId: event.pointerId, group: state.shelf };
    $('journal-ticks').setPointerCapture(event.pointerId);
    AR.hoverTick = rulerTickAt(event.clientX); wake();
  });
  $('journal-ticks').addEventListener('pointermove', event => {
    if (!rulerEnabled() || (AR.rulerDrag && AR.rulerDrag.pointerId !== event.pointerId)) return;
    AR.hoverTick = rulerTickAt(event.clientX); wake();
  });
  $('journal-ticks').addEventListener('pointerup', event => {
    const drag = AR.rulerDrag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const index = rulerTickAt(event.clientX), enabled = rulerEnabled() && drag.group === state.shelf;
    cancelRulerDrag(); AR.hoverTick = -1;
    if (enabled) {
      selectJournal(state.shelf, index);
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
    if (!rulerEnabled()) return;
    const last = shelves[state.shelf].journals.length - 1;
    const index = { ArrowUp: selectedRow().sel + 1, ArrowDown: selectedRow().sel - 1, Home: 0, End: last }[event.key];
    if (index === undefined) return;
    event.preventDefault(); selectJournal(state.shelf, clamp(index, 0, last));
    $('journal-ticks').children[selectedRow().sel]?.focus({ preventScroll: true });
  });
  function showTickLabel(tick, index) {
    const journal = shelves[state.shelf]?.journals[index];
    if (!journal) return;
    const label = $('journal-tick-label'), area = collection.getBoundingClientRect();
    if (!label.firstElementChild) label.append(document.createElement('span'));
    label.firstElementChild.textContent = `${pad(activeSlots(state.shelf).indexOf(index) + 1)} · ${journal.name}`;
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
    if(!selectedJournal() || !journalMeta || W<=0 || H<=0 || inspectionFrames.length!==60)
      return 'Wait for the ARRAY artwork to load.';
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
  window.arrayInspectionReplay=Object.freeze({
    status:inspectionReplayStatus,start:startInspectionReplay,stop:stopInspectionReplay,
    subscribe(callback){replaySubscribers.add(callback);return ()=>replaySubscribers.delete(callback);},
    setInspectorAvailable(available){replayInspectorAvailable=available;refreshInspectionReplay();},
  });
  window.visualDebug.subscribe('status',refreshInspectionReplay);
  // RhinE lift / 60-frame Inspection driven by the shared stage durations.
  function inspectionScale() {
    const crop = journalMeta.inspect.at(-1).crop;
    const k0 = geometry().baseK * journalMeta.array_ppu / journalMeta.inspect_ppu;
    const normal=Math.min(k0 * 2.05, W * .9 / crop[2], Math.max(1,H - 190) / crop[3]);
    // At larger settings the artwork can use the default composition's spare margins.
    return Math.max(Number.EPSILON, Math.min(normal * effectiveAppearance.inspectionScale/100,
      Math.max(1,W-16) / crop[2], Math.max(1,H-128) / crop[3]));
  }
  function inspectionPose(frame=inspection) {
    const turning = phaseTurn(frame);
    if (!turning || !journalMeta || !selectedJournal()) return null;
    const g = geometry(), c = caseState(state.shelf,selectedRow().sel);
    const [sx, sy] = projection(state.shelf, selectedRow().sel, c.lift.x + 2.2 * phaseLift(frame), c.gap.x);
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
    if(!bounds || area.dataset.ready!=='true')return;
    const widgets=[...area.querySelectorAll('[data-journal-widget]')];
    const [heading,back]=widgets.map(widget=>widget.getBoundingClientRect());
    const boxes=journalControlGeometry(area.clientWidth,area.clientHeight,bounds,
      {headingWidth:heading.width,headingHeight:heading.height,backWidth:back.width,backHeight:back.height},debug.values.positions);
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
    const coverQuad = transformedQuad(q('cover'), ox, oy, k);
    ctx.fillStyle = effectiveAppearance.colors.accent;
    coverQuad.forEach(([x,y]) => ctx.fillRect(x - 2, y - 2, 4, 4));
  }

  function syncInspectionControls() {
    const ready=inspecting() && !inspectionReplay && inspection.target===1 && !inspectionMoving();
    journalView.inert=!ready;
    inspectionControls.dataset.ready=String(ready);
    arrayStage.dataset.inspection=!inspecting()?'browse':ready || inspectionReplay?'open':inspection.target?'opening':'returning';
    refreshArrayControls();
    window.dispatchEvent(new Event('array-layout-change'));
  }
  function stepInspection(dt) {
    if (!inspectionMoving() || waitingForInspection()) return false;
    const target=inspection.target?inspection.duration:0;
    inspection.time=effectiveAppearance.reducedMotion?target:clamp(inspection.time+Math.sign(target-inspection.time)*dt,0,inspection.duration);
    if(inspectionMoving())return true;
    if(!inspection.target)finishReturn(true);
    else {
      applyInspectionTiming();
      if(shelfReallocationPending)applyShelfCapacity();
      syncInspectionControls();
      if(document.activeElement===canvas || document.activeElement===document.body)$('back').focus({preventScroll:true});
    }
    return false;
  }
  function openView(source=canvas) {
    if (inspectButton.disabled || !rulerEnabled())return;
    const journal=selectedJournal();
    onSelect(journal.key);
    resizeArray();
    cancelRulerDrag();AR.hoverTick=AR.focusTick=-1;hideTickLabel();
    state.focusSource=source;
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
    canvas.setAttribute('aria-label',browseLabel);
    if(shelfReallocationPending)applyShelfCapacity();
    syncInspectionControls();
    if(restoreFocus && arrayActive() && !blocked() && (document.activeElement===document.body || document.activeElement===canvas || journalView.contains(document.activeElement))) {
      const source=state.focusSource;
      (source?.isConnected && !source.disabled?source:canvas).focus({preventScroll:true});
    }
    state.focusSource=null;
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
      const action={ArrowUp:()=>moveJournal(1),ArrowDown:()=>moveJournal(-1),
        ArrowLeft:()=>moveShelf(1),ArrowRight:()=>moveShelf(-1),Enter:()=>openView()}[event.key];
      if(action){action();event.preventDefault();}
    }
  });
  canvas.addEventListener('wheel', event => {
    if(!rulerEnabled())return;
    event.preventDefault();
    if(performance.now()-lastWheel<160)return;
    lastWheel=performance.now();
    if(Math.abs(event.deltaX)>Math.abs(event.deltaY))moveShelf(Math.sign(event.deltaX));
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
  function hit(event) {
    const r = canvas.getBoundingClientRect();
    return [...hitAreas].reverse().find(h => contains(h.quad, event.clientX - r.left, event.clientY - r.top));
  }

  canvas.addEventListener('pointermove', event => {
    const target=rulerEnabled()?hit(event):null, next=target?.index ?? -1;
    canvas.style.cursor=target?'pointer':'default';
    if(next!==AR.hover){AR.hover=next;wake();}
  });
  canvas.addEventListener('pointerleave',()=>{AR.hover=-1;wake();});
  canvas.addEventListener('click', event => {
    if(!rulerEnabled())return;
    const match=hit(event);
    if(!match)return;
    if(match.index===selectedRow().sel)openView();
    else selectJournal(match.group,match.index);
  });
  function arrayFontsChanged() {
    if(arrayActive() && shelves.length){layoutArrayControls();layoutRuler();}
  }
  window.allfoldAppearance.subscribe(({current,previous,colorsChanged,fontsChanged,motionChanged,
      uiTextSizeChanged,arrayScaleChanged,caseChanged})=>{
    effectiveAppearance=current;
    if(caseChanged)selectCaseArtwork();
    if(colorsChanged && current.colors.bg!==previous.colors.bg)fadedSprites.clear();
    if(colorsChanged || fontsChanged || uiTextSizeChanged)placeholderRevision++;
    if(fontsChanged || uiTextSizeChanged)arrayFontsChanged();
    if(arrayScaleChanged)settleShelfScroll();
    if(motionChanged){
      refreshInspectionReplay();
      if(current.reducedMotion && inspecting())stepInspection(0);
    }
    wake();
  });
  document.fonts.addEventListener('loadingdone',()=>{
    placeholderRevision++;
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
  async function image(url) { const img = new Image(); img.src = url; await img.decode(); return img; }
  async function json(url) { const r = await fetch(url); if (!r.ok) throw new Error(`${url}: ${r.status}`); return r.json(); }
  function coverPair(journal, source) {
    // Saved original-pixel crop, or the centered square for an uncropped cover.
    const square = document.createElement('canvas'); square.width = square.height = 512;
    const g = square.getContext('2d');
    if (source) {
      const side = Math.min(source.naturalWidth, source.naturalHeight);
      const crop=journal.cover?.crop || {x:(source.naturalWidth-side)/2,y:(source.naturalHeight-side)/2,size:side};
      g.drawImage(source,crop.x,crop.y,crop.size,crop.size,0,0,512,512);
    } else {
      g.fillStyle = effectiveAppearance.colors.case; g.fillRect(0, 0, 512, 512);
      g.strokeStyle = effectiveAppearance.colors.mark; g.strokeRect(26, 26, 460, 460);
      g.fillStyle = effectiveAppearance.colors.fg; g.font = canvasFont('ui','coverHeading',500);
      wrapArrayTitle(journal.name,400,text=>g.measureText(text).width)
        .forEach((line,index)=>g.fillText(line,50,180+index*40));
      g.font = canvasFont('mono','coverIdentity');
      g.fillText(journal.key || '—', 50, 420); g.fillStyle = effectiveAppearance.colors['text-muted']; g.fillText('GENERATED COVER', 50, 455);
    }
    // RhinE draws blurred thumbnails under frost, and blends the sharp image in.
    const blur = document.createElement('canvas'); blur.width = blur.height = 128;
    const b = blur.getContext('2d'); b.filter = 'blur(14px)'; b.drawImage(square, -4, -4, 136, 136);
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
        image(url).then(source=>{
          if(covers.get(journal.key)!==entry)return;
          entry.source=source;entry.pair=null;wake();
        }).catch(()=>{}); // The existing placeholder remains readable.
      }
    }
    if(!entry.pair || (!entry.source && entry.revision!==placeholderRevision)){
      entry.pair=coverPair(journal,entry.source);
      entry.revision=placeholderRevision;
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
    shelves=allocateShelves(logicalGroups,shelfCapacity);
    rows=shelves.map(shelf=>{
      const sel=Math.max(0,shelf.journals.findIndex(j=>selectedKeys.has(j.key)));
      const previous=scrolls.get(shelf.journals[sel].key);
      return {sel,scroll:previous?{...previous}:Spring(0,9),
        cases:new Map(shelf.journals.flatMap((j,i)=>cases.has(j.key)?[[i,cases.get(j.key)]]:[]))};
    });
    const index=shelves.findIndex(shelf=>shelf.journals.some(j=>j.key===selectedKey));
    state.shelf=index>=0?index:Math.min(state.shelf,Math.max(0,shelves.length-1));
    if(index>=0)rows[index].sel=shelves[index].journals.findIndex(j=>j.key===selectedKey);
    state.track=state.shelf;strip.x=strip.to=state.track;strip.v=0;
    cancelRulerDrag();hideTickLabel();AR.hover=AR.hoverTick=AR.focusTick=-1;AR.ticks.clear();
    $('journal-ticks').dataset.group='';arrayControlsKey='';
  }
  function sceneFile(cache,path,read=image){
    if(!cache.has(path))cache.set(path,read(path).catch(error=>{
      cache.delete(path);throw error;
    }));
    return cache.get(path);
  }
  const sharedSceneFiles=new Map();
  function caseArtwork(id){
    const files=new Map();
    const file=(name,read)=>sceneFile(files,`assets/cases/${id}/${name}`,read);
    const shared=(path,read)=>sceneFile(sharedSceneFiles,path,read);
    return {
      array:{label:'ARRAY',status:'idle',async read(){
        const railNames=['front','mid','back'];
        return Promise.all([file('case.json',json),shared('assets/rail/rail.json',json),
          file('array-clear.webp'),file('array-frost.webp'),
          Promise.all(railNames.map(async name=>[name,await shared(`assets/rail/rail-${name}.png`)]))]);
      },install([meta,rail,clear,frost,rails]){
        journalMeta=meta;railMeta=rail;arrayClear=clear;arrayFrost=frost;
        railImages=Object.fromEntries(rails);
      }},
      inspection:{label:'Inspection',status:'idle',
        read:()=>Promise.all(journalMeta.inspect.map((_,i)=>file(`inspect-${pad(i)}.webp`))),
        install(frames){inspectionFrames=frames;}},
    };
  }
  let artwork=caseArtwork(effectiveAppearance.caseId);
  function selectCaseArtwork(){
    artwork=caseArtwork(effectiveAppearance.caseId);
    journalMeta=arrayClear=arrayFrost=CASE_POLY=null;
    inspectionFrames=[];hitAreas.length=0;
    fadedSprites.clear();
    ctx.clearRect(0,0,canvas.width,canvas.height);
    refreshArrayControls();presentArtwork();
  }
  function presentArtwork(){
    if(!arrayActive())return;
    const status=$('library-array-status');
    if(!dataReady || !shelves.length){status.hidden=true;return;}
    // Inspection also draws its shelf during the lift and return.
    const selection=artwork;
    const resource=inspecting() && selection.array.status==='ready'?selection.inspection:selection.array;
    const waiting=waitingForInspection();
    const statusKey=resource.label+':'+resource.status+':'+waiting;
    status.hidden=resource.status==='ready';
    if(status.dataset.state!==statusKey){
      status.dataset.state=statusKey;
      if(resource.status==='failed'){
        const retry=button('重试',`重新载入 ${resource.label}`,()=>{
          resource.status='idle';presentArtwork();
        });
        status.replaceChildren(`${resource.label} 图像载入失败。 `,retry);
      }else if(!status.hidden)status.textContent=`正在载入 ${resource.label} 图像…`;
      if(waiting)status.append(' ',button('返回 ARRAY','返回 ARRAY',back));
    }
    collectionControls.inert=inspecting() || !journalMeta;
    if(resource.status!=='idle')return;
    resource.status='loading';
    resource.read().then(data=>{
      if(selection!==artwork)return;
      resource.install(data);
      resource.status='ready';
      presentArtwork();
      if(arrayActive()){
        if(resource===selection.array && shelves.length){resizeArray();settleShelfScroll();updateJournal();}
        refreshArrayControls();wake();
      }
    },()=>{
      if(selection!==artwork)return;
      resource.status='failed';presentArtwork();
    });
  }

  function update({journals,groups,selectedKey,emptyMessage}) {
    journalByKey=new Map(journals.map(journal=>[journal.key,journal]));
    for(const key of covers.keys())if(!journalByKey.has(key))covers.delete(key);
    const groupsById=new Map(groups.map(({id,name})=>[id,{id,name,journals:[]}]));
    groupsById.set(null,{id:null,name:'Ungrouped',journals:[]});
    for(const journal of journals)(groupsById.get(journal.groupId)??groupsById.get(null)).journals.push(journal);
    logicalGroups=[...groupsById.values()].filter(group=>group.journals.length);
    const nextStructure=JSON.stringify(logicalGroups.map(({id,name,journals})=>[id,name,journals.map(j=>j.key)]));
    const currentKey=selectedJournal()?.key;
    if(inspecting() && currentKey!==selectedKey)finishReturn();
    if(nextStructure!==structure){
      structure=nextStructure;
      rebuildShelves(selectedKey);
      settleShelfScroll();
    }else{
      for(const shelf of shelves){
        for(const segment of shelf.segments)segment.journals=segment.journals.map(j=>journalByKey.get(j.key));
        shelf.journals=shelf.journals.map(j=>journalByKey.get(j.key));
      }
      if(currentKey!==selectedKey){
        const group=shelves.findIndex(shelf=>shelf.journals.some(j=>j.key===selectedKey));
        if(group>=0)bringIntoView(group,shelves[group].journals.findIndex(j=>j.key===selectedKey));
      }
    }
    dataReady=true;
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
    refreshArrayControls();
    if(!arrayActive())return;
    presentArtwork();
    resizeArray();
    if(shelves.length)updateJournal();
    wake();
  }
  window.addEventListener('workspace-navigation-state',present);
  window.addEventListener('resize',resizeArray);
  return Object.freeze({
    debug,update,updateCover,
    show(visible){arrayStage.hidden=!visible;present();},
    mount(center,select){
      onSelect=select;
      center.append(arrayStage);
      new ResizeObserver(resizeArray).observe(center);
    },
  });
})();
