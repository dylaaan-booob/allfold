'use strict';
// RhinE archive.js / motion.js + visual-lab's Canvas affine drawing adaptation.
// Original springs, selection shoulders, axes, quads and sprites are retained.
// See SOURCES.md for the browser adaptation boundary.
const $ = id => document.getElementById(id);
let effectiveAppearance = window.allfoldAppearance.current;
function canvasFont(role, size, weight = 400) {
  return `${weight} ${effectiveAppearance.sizes[size]}px ${effectiveAppearance.fonts[role]}`;
}
let arrayLayout, shelfCapacity = arrayDebug.values.shelfCapacity;
// Only the artwork is scaled; the array origin stays independent of Journal selection.
const ARRAY_FRAME = { scale: 1.2, controlHeight: 40 };
const mix = (a, b, t) => a + (b - a) * t;
const easeInOut = t => t < .5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const pad = n => String(n).padStart(2, '0');
// Browser CSS pixels are logical dp; round only at the device-pixel boundary.
const dp = value => Math.round(value * (devicePixelRatio || 1)) / (devicePixelRatio || 1);
const initialParams = new URLSearchParams(location.search);
const initialView = initialParams.get('view') ?? 'list';
const initialPaper = initialParams.get('paper');
const initialLinkValid = ['list','candidates','downloaded','trash'].includes(initialView) &&
  [...initialParams.keys()].every(key=>['view','paper'].includes(key)) &&
  initialParams.getAll('view').length <= 1 && initialParams.getAll('paper').length <= 1 &&
  (!initialParams.has('paper') || (initialParams.has('view') &&
    /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(initialPaper)));
window.allfoldUIInitialLink = initialLinkValid
  ? {view:initialView,paper:initialPaper?.toLowerCase() || null}
  : {view:'list',paper:null};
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
const covers = new Map(), lists = new Map(), hitAreas = [];
const coverChanges = new Map();
let placeholderRevision=0;
let coverSequence=0;
const fadedSprites = new Map();
const state = { shelf: 0, track: 0, businessReady: false, view: 'selected', pendingPaper: null, focusSource: null };
// Bounded shelf positions move as one strip; each row owns its Journal scroll.
const strip = Spring(0, 9);
let selectedCoverQuad = [], stageWidth = 0, inspectionWidth = 0, inspectionFrames = [];
const inspection = {time:0,target:0, duration:arrayDebug.values.totalDurationMs / 1000,
  liftEndMs:arrayDebug.values.liftEndMs,panelShift:arrayDebug.values.panelShift,removeAfter:false,completionPending:false};
// Replay supplies a drawing timeline while the live Inspection stays settled.
let inspectionReplay=null, replayInspectorAvailable=false;
const replaySubscribers=new Set();
let publishedReplayStatus;
let shelfReallocationPending=false;
const directoryScroll = Spring(0, 12);
const directoryCanvas = document.createElement('canvas');
directoryCanvas.width = directoryCanvas.height = 768;
const directoryContext = directoryCanvas.getContext('2d');
let directoryAreas = [];
const paragraphLayout = window.ParagraphLayout?.create($('paper-abstract'), {
  scrollRoot:$('paper-detail'),
});
const filePanel = document.querySelector('.file-panel');
const arrayStage = $('selected-view'), journalView = $('journal-view');
const collectionControls = arrayStage.querySelector('.collection-bottom');
const inspectionControls = journalView.querySelector('.review-left');
const completionSurface = new SurfaceTransition($('array-empty'), undefined, inspection.liftEndMs, 180);
const catalog = new Map(), paperLocations = new Map(), paperRows = new Map();
const memberJournals = {candidates:new Set(),downloaded:new Set(),trash:new Set()};
const memberCounts = {candidates:0,downloaded:0,trash:0};
let catalogGroups=[], catalogStructure=null;
let readerContext=null;
const reviewPanel=document.querySelector('.review-right');
const paperNavigation=reviewPanel.querySelector('.paper-navigation');
const paperTitle=$('view-paper-title'),paperMetadata=$('paper-metadata-details');
const decisionButtons=[$('reject-paper'),$('restore-paper'),$('clear-paper-metadata')];
const decisionHost=decisionButtons[0].parentElement;
let decisionPending=false, explicitSync;
const paperTools={paperId:null,fields:null,loading:false,error:'',generation:0,pending:false,focus:null,needsReload:false,resetRevision:null,inputTarget:null};
const paperToolsBusy=()=>paperTools.pending || $('paper-tools-dialog').open;
const reviewPaperIds = () => readerContext
  ? memberIds(readerContext.status,readerContext.filter) : selectedJournal()?.members.candidates || [];
const reviewJournal = () => paperLocations.get(state.pendingPaper)?.journal;
const currentPaper = () => state.pendingPaper && paperLocations.has(state.pendingPaper) ? paperStore.get(state.pendingPaper) : null;
const arrayActive=()=>window.workspaceNavigation.current()==='workspace' && $('selected-view').dataset.workspaceLayout==='array';
const listActive=()=>window.workspaceNavigation.current()==='workspace' && $('selected-view').dataset.workspaceLayout==='list';
const inspectionMoving=()=>inspection.target ? inspection.time!==inspection.duration : inspection.time!==0;
// Keep the shelf visible and navigation available while the first turn waits for
// its cropped sprites. Reduced motion can present the Reader immediately.
const waitingForInspection=()=>Boolean(inspection.target && !inspection.time && !inspectionFrames.length && !effectiveAppearance.reducedMotion);
const navigationBusy=()=>decisionPending || Boolean(explicitSync) || paperToolsBusy() ||
  (arrayActive() && inspectionMoving() && !waitingForInspection());
function syncNavigation() {window.workspaceNavigation.refresh();}
function refreshArrayControls() {
  const busy=navigationBusy(),previewOpen=$('s-file-preview')?.hidden===false;
  const settingsBusy=$('configuration-workspace').dataset.busy==='true';
  $('open-journal-more').disabled=!state.businessReady || !journalMeta || state.view!=='selected' || busy || previewOpen || settingsBusy ||
    !arrayActive() || $('run-view').open;
  const debugView=arrayActive()?(state.view==='journal'?'journal':'selected'):'none';
  arrayDebug.setContext(debugView,debugView!=='none' && state.businessReady && Boolean(journalMeta) && !busy && !previewOpen && !settingsBusy && !$('run-view').open &&
    (debugView!=='journal' || Boolean(inspection.target)));
  renderPaperTools();
  refreshInspectionReplay();
}
window.addEventListener('workspace-navigation-state',refreshArrayControls);
window.addEventListener('developer-mode-change',syncNavigation);
const activeSlots = group => shelves[group].journals.flatMap((j, i) => j ? [i] : []);
const liftDuration = (frame=inspection) => frame.liftEndMs / 1000;
const phaseTurn = (frame=inspection) => easeInOut(clamp((frame.time - liftDuration(frame)) / (frame.duration - liftDuration(frame))));
const phaseLift = (frame=inspection) => easeInOut(clamp(frame.time / liftDuration(frame)));
const AR = { hover: -1, hoverTick: -1, focusTick: -1, rulerDrag: null, rulerStart: Spring(0, 14), ticks: new Map() };
const slotOf = (row, i) => i;
// Empty slots are presentation only; allocation and navigation use real Journals.
const slotCount = () => shelfCapacity;
const selectedRow = () => rows[state.shelf];
const selectedJournal = () => shelves[state.shelf]?.journals[selectedRow()?.sel];
let W = 0, H = 0, ratio = 1, running = false, lastTime = 0, lastWheel = 0;
const canvas = $('array'), ctx = canvas.getContext('2d');
function caseTargets(i, r, active, row, hover = AR.hover) {
    const d = slotOf(row, i) - slotOf(row, r.sel), bell = Math.exp(-d * d / 4.5) - .32 * Math.exp(-d * d / 18);
    const isSel = active && i === r.sel;
    const hd = i - hover, hov = active && hover >= 0 ? .5 * Math.exp(-hd * hd / 2.2) : 0;
    return {
        lift: (active ? 1.1 : .65) * bell + hov + (isSel ? 1.35 : 0),
        clear: isSel ? 1 : 0,
        gap: active ? (i > r.sel ? .55 : i < r.sel ? -.25 : 0) : 0,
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
  const preferred=.54 * ARRAY_FRAME.scale * clamp(Math.min(width/936,height/731),1,1.6);
  const available=Math.max(.05,Math.min((width-dp(48))/boxWidth,(height-dp(106))/boxHeight));
  const baseK=Math.min(preferred,available);
  const k=Math.min(preferred * effectiveAppearance.arrayScale/100,available);
  const lift=caseTargets(0,{sel:0},true,null,-1).lift;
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
  return {value:source.issn || source.eissn || 'UNMAPPED',label:source.issn?'ISSN':source.eissn?'eISSN':'ISSN / eISSN'};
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
  if (frame===inspection && journal && active && index === selectedRow().sel) {
    selectedCoverQuad = quad;
  }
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
    const target = caseTargets(index, rows[group], active, shelves[group], -1);
    const rest = projection(group, index, target.lift, target.gap, position);
    hitAreas.push({ group, track, index, empty: false, quad: transformedQuad(casePoly(), rest[0] - m.origin[0] * g.k, rest[1] - m.origin[1] * g.k, g.k) });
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
  ctx.fillStyle=effectiveAppearance.colors.bg;ctx.fillRect(0, 0, stageWidth, H);
  // Replay draws transient poses without replacing the live hit geometry.
  if(frame===inspection){hitAreas.length=0;selectedCoverQuad=[];}
  if (!journalMeta || !shelves.length || W <= 0 || H <= 0) return;
  // Preserve the original shelf viewport while inspection can cross the full stage.
  ctx.save(); ctx.beginPath(); ctx.rect(0, 0, W, H); ctx.clip();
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
  const {rightWidth,fadeStart,fadeEnd}=fadeGeometry();
  drawPaneEdge(W,rightWidth);
  const fade = ctx.createLinearGradient(0, fadeStart, 0, fadeEnd);
  fade.addColorStop(0, effectiveAppearance.colors.bg+'00'); fade.addColorStop(1, effectiveAppearance.colors.bg);
  ctx.fillStyle = fade; ctx.fillRect(0, fadeStart, W, H-fadeStart);
  ctx.restore();
  if (frame.time > liftDuration(frame)) {
    const progress = phaseTurn(frame);
    ctx.save(); ctx.globalAlpha = progress * .82; ctx.fillStyle = effectiveAppearance.colors.bg; ctx.fillRect(0, 0, stageWidth, H); ctx.restore();
    drawInspection(frame);
    ctx.save();ctx.globalAlpha=progress;
    drawPaneEdge(inspectionWidth,rightWidth);
    ctx.restore();
  }
}

function drawPaneEdge(width,fadeWidth) {
  const edge=ctx.createLinearGradient(width-fadeWidth,0,width,0);
  edge.addColorStop(0,effectiveAppearance.colors.bg+'00');edge.addColorStop(1,effectiveAppearance.colors.bg);
  ctx.fillStyle=edge;ctx.fillRect(width-fadeWidth,0,fadeWidth,H);
}

function fadeGeometry(frame = geometry()) {
  const k=frame.k, points=casePoly();
  const width=(Math.max(...points.map(p=>p[0]))-Math.min(...points.map(p=>p[0])))*k;
  const height=(Math.max(...points.map(p=>p[1]))-Math.min(...points.map(p=>p[1])))*k;
  // A local offset from the shelf origin, independent of the controls below.
  const fadeEnd=frame.y+dp(39*k/(.54*ARRAY_FRAME.scale));
  return {rightWidth:dp(clamp(width*.4,64,128)),fadeEnd,fadeStart:fadeEnd-dp(clamp(height*.3,56,96))};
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
  const count=document.querySelector('.selection-count'), group=document.querySelector('.group-navigation');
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
  const key=[W,H,devicePixelRatio,...Object.values(metrics),shelves[state.shelf].journals.length,JSON.stringify(arrayDebug.values.positions)].join('|');
  if (key===arrayControlsKey) return;
  arrayControlsKey=key;
  arrayControls=arrayControlGeometry(W,H,metrics,shelves[state.shelf].journals.length,arrayDebug.values.positions);
  for (const [selector,box] of [['.selection-count',arrayControls.count],['.journal-navigation',arrayControls.ruler],['.group-navigation',arrayControls.group]]) {
    const style=document.querySelector(selector).style;
    style.left=`${box.left}px`;style.top=`${box.top}px`;
    if (selector==='.journal-navigation') style.width=`${box.width}px`;
  }
  window.dispatchEvent(new Event('array-layout-change'));
}

function caseState(group, index) {
  const row=rows[group];
  let c=row.cases.get(index);
  if(!c){
    const target=caseTargets(index,row,group===state.shelf,shelves[group]);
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
  let more = false;
  if(arrayActive()) {
    more=stepInspection(dt);
    more=stepInspectionReplay(dt) || more;
    syncInspectionPanel(inspectionReplay??inspection);
  }
  if (arrayActive() && !shelves.length && !readerContext) { draw(); running = false; lastTime = 0; return; }
  if (journalMeta && state.view === 'selected') {
    more = updateRuler(dt) || more;
    strip.to = state.track;
    more = stepSpring(strip, dt) || more;
    rows.forEach((row, g) => {
      more = stepSpring(row.scroll, dt) || more;
      syncCaseCache(g);
      row.cases.forEach((c, i) => {
        const target = shelves[g].journals[i] ? caseTargets(i, row, g === state.shelf, shelves[g]) : {lift:0,clear:0,gap:g === state.shelf ? .55 : 0};
        for (const key of ['lift', 'clear', 'gap']) {
          if(key==='lift')c[key].w=g===state.shelf?13:7;
          c[key].to = target[key];
          more = stepSpring(c[key], dt) || more;
        }
      });
    });
  }
  if (arrayActive() && state.view === 'journal') {
    more = stepSpring(directoryScroll, dt) || more;
    if (!inspection.removeAfter) paintDirectory();
  }
  draw();
  if (more) requestAnimationFrame(tick);
  else { running = false; lastTime = 0; }
}
function wake() { if (arrayActive() && (journalMeta || inspectionMoving()) && !running && state.businessReady) { running = true; lastTime = 0; requestAnimationFrame(tick); } }
function resize({preserveDirectory=false}={}) {
  syncNavigation();
  if(readerContext && listActive())fillAbstractPlaceholder();
  resizeArray({preserveDirectory});
}
function resizeArray({preserveDirectory=true}={}) {
  if(!arrayActive() || !arrayLayout)return;
  const width=arrayStage.clientWidth;
  // Keep space for the artwork and its controls at the supported window minimum.
  const dimensions=arrayDebug.layout(Math.min(dp(arrayLayout.infoWidth+arrayLayout.rightMargin)+dp(arrayLayout.gap),width*.60),
    Math.min(clamp(width*.48,640,900),width*.60));
  const r = canvas.getBoundingClientRect();
  stageWidth=r.width;H=r.height;
  // RhinE infoX / arrayW: round the content + right margin together, then the gap.
  const readerPane=dimensions.readerPaneWidth;
  $('selected-view').style.setProperty('--array-pane-width',`${dimensions.paneWidth}px`);
  $('selected-view').style.setProperty('--array-gap',`${dp(arrayLayout.gap)}px`);
  $('selected-view').style.setProperty('--array-right-margin',`${dp(arrayLayout.rightMargin)}px`);
  $('selected-view').style.setProperty('--reader-pane-width',`${readerPane}px`);
  $('selected-view').style.setProperty('--array-control-height',`${dp(ARRAY_FRAME.controlHeight)}px`);
  W=document.querySelector('.collection').clientWidth;inspectionWidth=stageWidth-readerPane;
  cancelRulerDrag();
  ratio = Math.min(devicePixelRatio || 1, 2);
  const pixelWidth=Math.round(stageWidth * ratio),pixelHeight=Math.round(H * ratio);
  if(canvas.width!==pixelWidth)canvas.width=pixelWidth;
  if(canvas.height!==pixelHeight)canvas.height=pixelHeight;
  if (journalMeta) rows.forEach((row,i)=>{row.scroll.x=row.scroll.to=scrollTarget(row.sel,shelves[i]);row.scroll.v=0;});
  if (shelves.length) {layoutArrayControls();layoutRuler();}
  if (state.businessReady && shelves.length && W > 0 && state.view === 'selected') {
    layoutJournalTitle();
    layoutPaperPreview();
    layoutSelectionDecoration();
  }
  if (state.view === 'journal' && !inspection.target) {
    const selection = returnSelection();
    if (selection) layoutJournalTitle(shelves[selection.group].journals[selection.slot]);
    layoutSelectionDecoration();
  }
  hideTickLabel();
  if (!preserveDirectory && state.view === 'journal' && shelves.length) resetDirectory(true);
  if (state.view === 'journal' || readerContext) fillAbstractPlaceholder();
  refreshInspectionReplay();
  window.dispatchEvent(new Event('array-layout-change'));
  wake();
}
const arrayResizeObserver=new ResizeObserver(()=>resizeArray());
arrayResizeObserver.observe($('selected-view').parentElement);
arrayResizeObserver.observe(canvas);
window.addEventListener('resize',()=>{
  stopInspectionReplay();
  resizeArray();
});

function applyInspectionTiming() {
  const {totalDurationMs,liftEndMs,panelShift}=arrayDebug.values;
  inspection.duration=totalDurationMs/1000;
  inspection.liftEndMs=liftEndMs;inspection.panelShift=panelShift;
  inspection.time=inspection.target?inspection.duration:0;
}
function applyShelfCapacity() {
  shelfReallocationPending=false;
  const next=arrayDebug.values.shelfCapacity;
  if(shelfCapacity===next)return false;
  shelfCapacity=next;
  if(state.businessReady)rebuildShelves();
  return true;
}
function settleArrayParameters() {
  applyInspectionTiming();
  if(shelfReallocationPending && applyShelfCapacity()){
    if(shelves.length)updateJournal();
    resizeArray();
  }
}
window.visualDebug.subscribe('array',({ids,phase,changed})=>{
  refreshInspectionReplay();
  let shelvesChanged=false;
  if(phase!=='input' && ids.includes('array.shelfCapacity')){
    shelfReallocationPending=true;
    if(!inspectionMoving())shelvesChanged=applyShelfCapacity();
  }
  if(!changed && !shelvesChanged)return;
  if(shelvesChanged && shelves.length)updateJournal();
  const timingChanged=ids.some(id=>['array.liftEndMs','array.totalDurationMs','array.panelShift'].includes(id));
  if(timingChanged && !inspectionMoving()){
    applyInspectionTiming();
    if(arrayActive())syncInspectionPanel();
  }
  if(shelvesChanged || ids.some(id=>['array.paneWidth','array.readerPaneWidth','array.height'].includes(id)))resizeArray();
  else if(arrayActive() && ids.some(id=>id.startsWith('array.positions.'))){
    if(state.view==='journal')layoutJournalControls(inspectionPose()?.bounds);
    else {layoutArrayControls();layoutRuler();}
  }
});

function visibleSlots() {
  if (!journalMeta || W <= 0 || H <= 0) return 1;
  // S: a selected case's full resting silhouette must fit, independently of hover and current springs.
  const g=arrayFrame(), ax=journalMeta.axes, m=journalMeta.array;
  const lift=caseTargets(0,{sel:0},true,null,-1).lift;
  const points=casePoly().map(([x,y])=>[g.x+(x-m.origin[0])*g.k,g.y+(y-m.origin[1]+lift*ax.z[1])*g.k]);
  const across=(W-dp(24)-Math.max(...points.map(p=>p[0])))/(ax.y[0]*g.k);
  const above=(Math.min(...points.map(p=>p[1]))-dp(24))/(-ax.y[1]*g.k);
  return Math.max(1,Math.floor(Math.min(across,above))+1);
}
function scrollTarget(index, row) {
  const visible = visibleSlots(), anchor = arrayFrame().anchor;
  return clamp(slotOf(row, index) - anchor, 0, Math.max(0, shelfCapacity - visible));
}
function selectJournal(group, index) {
  if (!journalMeta || !state.businessReady || !shelves.length || state.view !== 'selected') return;
  state.shelf = clamp(group, 0, shelves.length - 1);
  state.track = state.shelf;
  const row = selectedRow();
  row.sel = clamp(index, 0, shelves[state.shelf].journals.length - 1);
  row.scroll.to = scrollTarget(row.sel, shelves[state.shelf]);
  AR.hover = -1;
  updateJournal(); wake();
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
  renderJournalFile(state.shelf, selectedRow().sel);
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
  // Keep each Journal's actual list DOM and scroll position across selections.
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
function renderJournalService() {
  const serviceId=catalog.get(filePanel.dataset.journal)?.service_id;
  const services=window.businessState.peek('browser-services')?.services || [];
  const label=$('profile-service');
  label.textContent=services.find(service=>service.id===serviceId)?.name || '未配置';
  label.setAttribute('aria-label',label.textContent);
}
window.businessState.watch('browser-services',renderJournalService);
// Render the return destination without removing the case that is still animating.
function renderJournalFile(groupIndex, slot) {
  const group = shelves[groupIndex], j = group.journals[slot];
  filePanel.dataset.journal = j.key;
  layoutJournalTitle(j);
  $('ghost-subject').textContent = j.logicalGroupName.toUpperCase();
  $('array-subject').textContent=j.logicalGroupName;
  $('profile-identity').textContent = [j.issn,j.eissn].filter(Boolean).join(' / ') || 'UNMAPPED';
  $('profile-publisher').textContent = j.publisher || '未配置';
  renderJournalService();
  for (const [issn, list] of lists) list.hidden = issn !== j.key;
  $('profile-publisher').removeAttribute('title');
  $('profile-publisher').setAttribute('aria-label',$('profile-publisher').textContent);
  requestAnimationFrame(()=>{layoutPaperPreview();layoutSelectionDecoration();});
}
function layoutPaperPreview() {
  const list=lists.get(filePanel.dataset.journal),more=$('open-journal-more');
  if (!list || filePanel.hidden || !list.getClientRects().length) return;
  const total=list.children.length;
  const rowHeight=total?parseFloat(getComputedStyle(list.firstElementChild).height):1;
  const room=$('array-preview').clientHeight,allFit=total*rowHeight<=room;
  const moreStyle=getComputedStyle(more);
  const moreHeight=parseFloat(moreStyle.height)+parseFloat(moreStyle.marginTop);
  const fit=Math.min(total,Math.max(0,Math.floor((room-(allFit?0:moreHeight))/rowHeight)));
  [...list.children].forEach((row,i)=>{row.hidden=i>=fit;});
  $('paper-lists').style.height=`${fit*rowHeight}px`;
  const remaining=Math.max(0,total-fit);
  more.hidden=remaining===0;
  more.textContent=`+ ${remaining} MORE · OPEN JOURNAL`;
  more.setAttribute('aria-label',`还有 ${remaining} 篇论文，打开完整期刊目录`);
  list.scrollTop=0;
}
$('open-journal-more').addEventListener('click',()=>{
  const more=$('open-journal-more');
  if (!more.disabled && filePanel.dataset.journal===selectedJournal()?.key) openView(null,more);
});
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
  return journalMeta && state.businessReady && state.view === 'selected' && !inspection.time && !decisionPending && arrayActive();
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
  const label = $('journal-tick-label'), area = document.querySelector('.collection').getBoundingClientRect();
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
  document.querySelectorAll('#journal-ticks [aria-describedby]').forEach(mark => {
    if (mark !== tick) mark.removeAttribute('aria-describedby');
  });
  tick.setAttribute('aria-describedby', 'journal-tick-label');
}
function hideTickLabel() {
  $('journal-tick-label').hidden = true;
  document.querySelectorAll('#journal-ticks [aria-describedby]').forEach(tick => tick.removeAttribute('aria-describedby'));
}
function layoutSelectionDecoration() {
  if (filePanel.hidden) return;
  const list = lists.get(filePanel.dataset.journal), ghost = $('ghost-subject');
  if (!list || !ghost.getClientRects().length) return;
  const bounds = ghost.getBoundingClientRect(), viewport = list.getBoundingClientRect();
  const overlaps = [...list.children].some(row => {
    const rect = row.getBoundingClientRect();
    return rect.top < Math.min(bounds.bottom, viewport.bottom) && rect.bottom > Math.max(bounds.top, viewport.top);
  });
  document.querySelector('.file-panel').dataset.ghostHidden = String(overlaps);
}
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
function layoutJournalTitle(journal = selectedJournal()) {
  if (!journal || !arrayLayout) return;
  const title = $('journal-title'), style = getComputedStyle(title);
  ctx.save(); ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  const lines = wrapArrayTitle(journal.name, Math.max(1, title.clientWidth - dp(24)), text => ctx.measureText(text).width);
  ctx.restore();
  title.title = journal.name; title.setAttribute('aria-label', journal.name);
  title.replaceChildren(...lines.map(text => {
    const plate = document.createElement('span'); plate.textContent = text; return plate;
  }));
}
function journalList(journal) {
  let list=lists.get(journal.key);
  if(!list){
    list=document.createElement('div');list.className='paper-list';list.hidden=journal.key!==filePanel.dataset.journal;
    list.addEventListener('scroll',layoutSelectionDecoration);
    list.dataset.journal=journal.key;
    lists.set(journal.key,list);$('paper-lists').append(list);
  }
  return list;
}
function arrayRow(paper) {
  let row=paperRows.get(paper.id);
  if(row)return row;
  row=button('',displayTitle(paper),()=>openView(paper.id,row));
  row.className='paper-row';row.dataset.paperId=paper.id;
  const number=document.createElement('span');number.className='row-number';
  const clip=document.createElement('span');clip.className='title-clip';
  const title=document.createElement('span');title.className='title-text';clip.append(title);
  row.append(number,clip,document.createElement('time'));
  paperRows.set(paper.id,row);patchPaperRow(row,paper);
  return row;
}
function numberArrayRows(list,start=0) {
  for(let index=start;index<list.children.length;index++){
    const number=list.children[index].firstElementChild,value=pad(index+1);
    if(number.textContent!==value)number.textContent=value;
  }
}
function captureListAnchor(root,list,changing) {
  if(!list || list.hidden || root.clientHeight===0)return null;
  const bounds=root.getBoundingClientRect();
  for(const row of list.children){
    if(changing.has(row.dataset.paperId))continue;
    const rowBounds=row.getBoundingClientRect();
    if(rowBounds.bottom>bounds.top && rowBounds.top<bounds.bottom)
      return {row,offset:rowBounds.top-bounds.top};
  }
  return null;
}
function restoreListAnchor(root,anchor) {
  if(anchor?.row.isConnected)
    root.scrollTop+=anchor.row.getBoundingClientRect().top-root.getBoundingClientRect().top-anchor.offset;
}
function patchPaperRow(row,paper) {
  const title=row.querySelector('.title-text'),date=row.querySelector('time'),name=displayTitle(paper);
  if(title.textContent!==name)title.textContent=name;
  if(row.getAttribute('aria-label')!==name)row.setAttribute('aria-label',name);
  const value=paper.publication_date || '—';
  if(date.textContent!==value)date.textContent=value;
  if(paper.publication_date){if(date.dateTime!==paper.publication_date)date.dateTime=paper.publication_date;date.removeAttribute('aria-label');}
  else {date.removeAttribute('datetime');date.setAttribute('aria-label','Publication date unavailable');}
}

function replayUnavailableReason() {
  if(!replayInspectorAvailable || !window.visualDebug.enabled || window.allfoldLayout.overlayActive())
    return 'Open the Developer Inspector to replay.';
  if(!arrayActive() || state.view!=='journal' || readerContext)
    return 'Open a Journal Inspection to replay.';
  if(!arrayDebug.editable || !inspection.target || inspectionMoving() || inspection.removeAfter)
    return 'Wait for the current Inspection to settle.';
  const journal=selectedJournal(),location=paperLocations.get(state.pendingPaper);
  if(!journal || location?.status!=='candidates' || location.journal!==journal || !currentPaper())
    return 'The open Journal and Paper must still be available.';
  if(effectiveAppearance.reducedMotion)return 'Replay skipped while reduced motion is enabled.';
  if(!state.businessReady || W<=0 || H<=0 || inspectionWidth<=0 || !covers.has(journal.key) || inspectionFrames.length!==60)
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
  const {duration,liftEndMs,panelShift}=inspection;
  const focus=document.activeElement;
  inspectionReplay={time:duration,duration,liftEndMs,panelShift,returning:true,
    journal:selectedJournal(),paperId:state.pendingPaper,revision:window.visualDebug.revision,
    focus:focus===canvas || journalView.contains(focus)?focus:null};
  arrayStage.classList.add('inspection-replaying');
  canvas.inert=true;
  syncInspectionPanel(inspectionReplay);
  publishInspectionReplayStatus();
  wake();
  return true;
}
function stopInspectionReplay() {
  if(!inspectionReplay)return;
  const {focus,journal,paperId}=inspectionReplay;
  inspectionReplay=null;
  arrayStage.classList.remove('inspection-replaying');
  canvas.inert=false;
  if(!journalView.hidden)syncInspectionPanel();
  if(focus?.isConnected && document.activeElement===document.body && selectedJournal()===journal && state.pendingPaper===paperId &&
      paperLocations.get(paperId)?.journal===journal && currentPaper() &&
      arrayActive() && !window.allfoldLayout.overlayActive() && !focus.closest('[hidden],[inert]'))focus.focus({preventScroll:true});
  publishInspectionReplayStatus();
  wake();
}
function refreshInspectionReplay() {
  if(inspectionReplay && (inspectionReplay.revision!==window.visualDebug.revision || replayUnavailableReason() ||
      inspectionReplay.journal!==selectedJournal() || inspectionReplay.paperId!==state.pendingPaper))stopInspectionReplay();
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
window.addEventListener('workbench-overlay-change',refreshInspectionReplay);
window.addEventListener('workspace-data-changed',refreshInspectionReplay);

// RhinE lift / 60-frame Inspection driven by the shared stage durations.
function inspectionScale() {
  const crop = journalMeta.inspect.at(-1).crop;
  const k0 = geometry().baseK * journalMeta.array_ppu / journalMeta.inspect_ppu;
  const normal=Math.min(k0 * 2.05, inspectionWidth * .9 / crop[2], Math.max(1,H - 190) / crop[3]);
  // At larger settings the artwork can use the default composition's spare margins.
  return Math.max(Number.EPSILON, Math.min(normal * effectiveAppearance.inspectionScale/100,
    Math.max(1,inspectionWidth-16) / crop[2], Math.max(1,H-128) / crop[3]));
}
function inspectionPose(frame=inspection) {
  const turning = phaseTurn(frame);
  if (!turning || !journalMeta) return null;
  const g = geometry(), c = caseState(state.shelf,selectedRow().sel);
  const [sx, sy] = projection(state.shelf, selectedRow().sel, c.lift.x + 2.2 * phaseLift(frame), c.gap.x);
  const start = [sx + (journalMeta.array.center[0] - journalMeta.array.origin[0]) * g.k,
                 sy + (journalMeta.array.center[1] - journalMeta.array.origin[1]) * g.k];
  const index = turning * 59, i = Math.min(58, Math.floor(index)), f = index - i;
  const a = journalMeta.inspect[i], b = journalMeta.inspect[i + 1], crop = journalMeta.inspect[59].crop;
  const k0 = g.k * journalMeta.array_ppu / journalMeta.inspect_ppu;
  const frontK = inspectionScale();
  const k = mix(k0, frontK, turning);
  const end = [inspectionWidth * .5, H * .50];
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
    inspectionActions:box('inspectionActions',metrics.actionsWidth,metrics.actionsHeight,bounds.x+bounds.width-metrics.actionsWidth,bounds.y+bounds.height+dp(16)),
  };
}
function layoutJournalControls(bounds) {
  const area=inspectionControls;
  if(!bounds || area.dataset.ready!=='true')return;
  const widgets=[...area.querySelectorAll('[data-journal-widget]')];
  const [heading,back,actions]=widgets.map(widget=>widget.getBoundingClientRect());
  const boxes=journalControlGeometry(area.clientWidth,area.clientHeight,bounds,
    {headingWidth:heading.width,headingHeight:heading.height,backWidth:back.width,backHeight:back.height,
      actionsWidth:actions.width,actionsHeight:actions.height},arrayDebug.values.positions);
  if(!arrayDebug.values.positions.inspectionHeading){
    const layout=$('array-layout-controls').getBoundingClientRect(),pane=area.getBoundingClientRect();
    const target=boxes.inspectionHeading,right=layout.right-pane.left,bottom=layout.bottom-pane.top;
    if(target.left<right && target.left+heading.width>layout.left-pane.left &&
        target.top<bottom && target.top+heading.height>layout.top-pane.top){
      if(right+8+heading.width<=pane.width)target.left=right+8;
      else target.top=bottom+4;
    }
  }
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
  const lift=liftDuration(frame),revealDuration = Math.min(lift,frame.duration - lift);
  const reveal = clamp((frame.time - (frame.duration - revealDuration)) / revealDuration);
  quadImage(journalCover(journal).image, q('cover'), ox, oy, k);
  if (reveal) quadImage(directoryCanvas, q('cover'), ox, oy, k, reveal);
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
  if(frame===inspection)selectedCoverQuad=coverQuad;
  ctx.fillStyle = effectiveAppearance.colors.accent;
  coverQuad.forEach(([x,y]) => ctx.fillRect(x - 2, y - 2, 4, 4));
}
function syncInspectionPanel(frame=inspection) {
  if (readerContext || state.view !== 'journal') return;
  filePanel.style.opacity = String(1 - phaseLift(frame));
  const progress = phaseTurn(frame),{panelShift} = frame;
  journalView.style.setProperty('--journal-reveal-progress',String(progress));
  $('paper-detail').style.opacity = String(progress);
  $('paper-detail').style.transform = `translateX(${panelShift * (1 - progress)}px)`;
  const ready=!inspectionReplay && inspection.target===1 && inspection.time===inspection.duration;
  journalView.inert=!ready;
  if(inspectionControls.dataset.ready!==String(ready)){
    inspectionControls.dataset.ready=String(ready);
    window.dispatchEvent(new Event('array-layout-change'));
  }
}
function clearInspectionPanel() {
  filePanel.style.removeProperty('opacity');
  $('journal-view').style.removeProperty('--journal-reveal-progress');
  $('paper-detail').style.removeProperty('opacity');
  $('paper-detail').style.removeProperty('transform');
}
function revealCompletionSurface(immediate = false) {
  if (!inspection.completionPending) return;
  syncInspectionPanel();
  inspection.completionPending = false;
  completionSurface.enterDuration = inspection.liftEndMs;
  completionSurface.show(immediate || effectiveAppearance.reducedMotion);
}
function stepInspection(dt) {
  const target = inspection.target ? inspection.duration : 0;
  if (inspection.time === target || waitingForInspection()) return false;
  const nextTime = effectiveAppearance.reducedMotion ? target : clamp(inspection.time + Math.sign(target - inspection.time) * dt, 0, inspection.duration);
  const lift = liftDuration();
  // Give the completion fade the whole lift phase, even when a frame crosses its boundary.
  inspection.time = !effectiveAppearance.reducedMotion && !inspection.target && inspection.completionPending && inspection.time > lift && nextTime <= lift ? lift : nextTime;
  if (!inspection.target && inspection.time <= lift) revealCompletionSurface(inspection.time === 0);
  if (inspection.time === inspection.duration) {
    // Keep the in-flight timeline coherent if Developer Mode changed during it.
    settleArrayParameters();
    $('mode-label').textContent = 'ARRAY / JOURNAL'; renderReadingControls();
  }
  if (inspection.time === 0) finishReturn();
  return inspectionMoving();
}
function openView(paperId = null, source = canvas) {
  if(window.allfoldUIPreferences.arrayDisabled()){
    if(paperId)window.workspaceList?.openPaper(paperId);
    return;
  }
  if (!journalMeta || state.view !== 'selected' || !shelves.length || decisionPending || inspection.time) return;
  $('paper-metadata-details').open=false;
  const journal = selectedJournal();
  cancelRulerDrag(); AR.hoverTick = AR.focusTick = -1; hideTickLabel();
  collectionControls.inert = true;
  state.view = 'journal'; state.pendingPaper = paperId || journal.members.candidates[0]; state.focusSource = source;

  inspection.target = 1; inspection.removeAfter = false; inspection.completionPending = false;
  canvas.title = journal.name;
  canvas.setAttribute('aria-label', `${journal.name}：论文目录，可滚动并点击标题阅读`);
  document.querySelector('.review-left').dataset.ready = 'false';
  filePanel.hidden = false; filePanel.inert = true;
  $('selected-view').classList.add('inspecting');
  $('mode-label').textContent = 'ARRAY / INSPECTION';
  syncInspectionPanel(); $('journal-view').hidden = false;
  presentArtwork();resize(); renderPaper();
  if (effectiveAppearance.reducedMotion) { stepInspection(0); syncInspectionPanel(); }
  fillAbstractPlaceholder(); wake();
}
function back() {
  if (state.view !== 'journal' || !inspection.target || decisionPending || paperToolsBusy()) return;
  inspection.target = 0;
  $('journal-view').inert = true;
  const selection = returnSelection();
  if (selection) {
    filePanel.hidden = false;
    renderJournalFile(selection.group, selection.slot);
    requestAnimationFrame(layoutSelectionDecoration);
  } else {
    filePanel.hidden = true;
    $('selected-view').classList.add('returning-complete');
    inspection.completionPending = true;
  }
  if (inspection.time <= liftDuration()) revealCompletionSurface(true);
  renderReadingControls();
  $('mode-label').textContent = 'ARRAY / RETURN';
  if (inspection.time === 0) finishReturn();
  else if (effectiveAppearance.reducedMotion) stepInspection(0);
  wake();
}
function returnSelection() {
  if (!inspection.removeAfter) return {group:state.shelf, slot:selectedRow().sel};
  const group = shelves[state.shelf], slot = selectedRow().sel;
  if (group.journals.length > 1)
    return {group:state.shelf, slot:slot + 1 < group.journals.length ? slot + 1 : 0};
  if (shelves.length > 1) {
    const nextGroup = (state.shelf + 1) % shelves.length;
    return {group:nextGroup, slot:rows[nextGroup].sel};
  }
  return null;
}
function finishReturn() {
  inspection.completionPending = false;
  paragraphLayout?.clear();
  completionSurface.dispose();
  $('journal-view').hidden = true; $('journal-view').inert = true;
  clearInspectionPanel();
  canvas.removeAttribute('title');
  canvas.setAttribute('aria-label', '期刊档案架：上下键选期刊，左右键切换货架，Enter 查看');
  if (inspection.removeAfter) removeFinishedJournal();
  inspection.removeAfter = false;
  state.pendingPaper = null;
  collectionControls.inert = false;
  $('selected-view').classList.remove('inspecting', 'returning-complete');
  applyInspectionTiming();
  if(shelfReallocationPending)applyShelfCapacity();

  syncNavigation();
  if (!shelves.length) {
    filePanel.hidden = true;
    state.view = 'empty'; $('array-empty').hidden = false;
    document.querySelector('.collection').hidden=true;
    $('mode-label').textContent = 'ARRAY / COMPLETE'; updateSnapshotCount(); syncNavigation(); return;
  }
  state.view = 'selected'; filePanel.hidden = false; filePanel.inert = false;
  updateJournal(); updateSnapshotCount();presentArtwork();
  $('mode-label').textContent = 'ARRAY / BROWSE';
  syncNavigation();
  resize();
  const source = state.focusSource?.isConnected && !state.focusSource.hidden ? state.focusSource : canvas;
  source.focus({preventScroll:true});
}
function directoryLayout() {
  if (!journalMeta || W <= 0 || H <= 0 || !selectedJournal()) return null;
  const scale=effectiveAppearance.uiTextSize/100;
  const top=86,start=90,bottom=730,row=116*scale,pitch=row+12,gap=pitch-row,height=bottom-top;
  return {top,start,bottom,height,row,pitch,scale,x:30,width:708,
    maxScroll:Math.max(0,start-top+selectedJournal().members.candidates.length*pitch-gap-height)};
}
function resetDirectory(immediate = false) {
  const layout = directoryLayout();
  if (!layout) return;
  const index = selectedJournal().members.candidates.indexOf(state.pendingPaper);
  directoryScroll.to = clamp(layout.start-layout.top + index * layout.pitch - (layout.height - layout.row) / 2, 0, layout.maxScroll);
  if (immediate || effectiveAppearance.reducedMotion) { directoryScroll.x = directoryScroll.to; directoryScroll.v = 0; }
  paintDirectory();
}
function fitDirectoryText(text, width) {
  const g = directoryContext;
  if (g.measureText(text).width <= width) return text;
  const chars = Array.from(text);
  while (chars.length && g.measureText(chars.join('') + '…').width > width) chars.pop();
  return chars.length ? chars.join('') + '…' : '';
}
function directoryTitleLines(text, width) {
  const g = directoryContext;
  if (g.measureText(text).width <= width) return [text];
  const chars = Array.from(text); let n = 0;
  while (n < chars.length && g.measureText(chars.slice(0,n + 1).join('')).width <= width) n++;
  if (!n) return [];
  const prefix = chars.slice(0,n).join(''), space = prefix.lastIndexOf(' ');
  const first = space > 0 ? prefix.slice(0,space) : prefix;
  return [first, fitDirectoryText(text.slice(first.length).trimStart(), width)];
}
function paintDirectory() {
  const m = directoryLayout();
  if (!m) return;
  const journal=selectedJournal(),g=directoryContext;
  directoryScroll.to=clamp(directoryScroll.to,0,m.maxScroll);
  directoryScroll.x=clamp(directoryScroll.x,0,m.maxScroll);
  g.save();g.textBaseline='alphabetic';g.fillStyle=effectiveAppearance.colors.bg;g.fillRect(0,0,768,768);
  g.fillStyle=effectiveAppearance.colors.fg;g.font=canvasFont('reading','directoryHeading',500);
  g.fillText(fitDirectoryText(journal.name,692),38,45);
  g.fillStyle=effectiveAppearance.colors.fg;g.fillRect(38,65,692,3);
  directoryAreas=[];g.save();g.beginPath();g.rect(m.x,m.top,m.width,m.height);g.clip();
  const members=journal.members.candidates;
  const first=Math.max(0,Math.floor((directoryScroll.x+m.top-m.start)/m.pitch));
  for(let index=first;index<members.length;index++){
    const paper=paperStore.get(members[index]);
    const y=m.start+index*m.pitch-directoryScroll.x;
    if(y>m.bottom)break;
    if(y+m.row<m.top)continue;
    const selected=paper.id===state.pendingPaper;
    g.fillStyle=selected?effectiveAppearance.colors.fg:effectiveAppearance.colors.well;g.fillRect(m.x,y,m.width,m.row);
    const titleX=46+45*m.scale;
    g.fillStyle=selected?effectiveAppearance.colors.bg:effectiveAppearance.colors.fg;g.font=canvasFont('mono','directoryMeta');g.fillText(pad(index+1),46,y+30*m.scale);
    g.font=canvasFont('reading','directoryTitle',500);
    directoryTitleLines(displayTitle(paper),666-titleX).forEach((line,i)=>g.fillText(line,titleX,y+(31+i*29)*m.scale));
    g.fillStyle=selected?effectiveAppearance.colors.hair:effectiveAppearance.colors['text-muted'];g.font=canvasFont('mono','directoryMeta');
    g.fillText(paper.publication_date || 'DATE UNAVAILABLE',titleX,y+98*m.scale);
    const top=Math.max(m.top,y),bottom=Math.min(m.bottom,y+m.row);
    directoryAreas.push({id:paper.id,x:m.x,y:top,width:m.width,height:bottom-top});
  }
  g.restore();g.restore();
}

function directoryPoint(event) {
  if (inspectionReplay || selectedCoverQuad.length !== 4 || inspection.time !== inspection.duration) return null;
  const rect=canvas.getBoundingClientRect(), x=event.clientX-rect.left, y=event.clientY-rect.top;
  if (!contains(selectedCoverQuad,x,y)) return null;
  const [p,a,,b]=selectedCoverQuad, ax=a[0]-p[0], ay=a[1]-p[1], bx=b[0]-p[0], by=b[1]-p[1];
  const determinant=ax*by-ay*bx;
  return {x:((x-p[0])*by-(y-p[1])*bx)/determinant*768,y:(ax*(y-p[1])-ay*(x-p[0]))/determinant*768};
}
function directoryHit(event) {
  if (state.view !== 'journal' || !inspection.target || inspection.removeAfter) return null;
  const point = directoryPoint(event);
  return point && directoryAreas.find(a => point.x >= a.x && point.x <= a.x+a.width && point.y >= a.y && point.y <= a.y+a.height);
}
function selectPaper(id, immediateDirectory = false) {
  if (decisionPending || paperToolsBusy() || inspection.removeAfter || id === state.pendingPaper) return;
  state.pendingPaper = id;
  renderPaper();
  if(readerContext) window.dispatchEvent(new CustomEvent('list-paper-selected',{detail:id}));
  else resetDirectory(immediateDirectory);
  wake();
}
function movePaper(delta) {
  const ids=reviewPaperIds();
  if(ids.length<2)return;
  const next=ids.indexOf(state.pendingPaper)+delta;
  selectPaper(ids[(next+ids.length)%ids.length],next<0 || next>=ids.length);
}
function renderField(id, text, missing, bars=1) {
  const root=$(id); root.replaceChildren();
  if (!missing) { root.textContent=text; return; }
  const placeholder=document.createElement('span');placeholder.className='missing-field';
  placeholder.setAttribute('aria-label','暂无内容');
  for (let i=0;i<bars;i++) { const bar=document.createElement('span'); bar.className='missing-ink'; placeholder.append(bar); }
  root.append(placeholder);
}
function renderPaperPosition() {
  const ids=reviewPaperIds(), index=ids.indexOf(state.pendingPaper), position=`${pad(index+1)} / ${pad(ids.length)}`;
  if($('paper-position').textContent!==position)$('paper-position').textContent=position;
  if(!readerContext && $('directory-position').textContent!==position+' PAPERS')
    $('directory-position').textContent=position+' PAPERS';
}
function renderPaper(previous=null,{background=false}={}) {
  const paper=currentPaper(); if (!paper) return;
  const text=(id,value)=>{if($(id).textContent!==value)$(id).textContent=value;};
  const differs=field=>!previous || JSON.stringify(previous[field])!==JSON.stringify(paper[field]);
  const detail=$('paper-detail'), changed=detail.dataset.paperId!==paper.id;
  if(changed) {paperMetadata.open=false;paragraphLayout?.clear();}
  if(readerContext && changed)paperMetadata.open=true;
  text('view-paper-title',paper.title || paper.identity_label); text('view-paper-id',paper.id);
  renderPaperPosition();
  renderPaperFields(paper, ['abstract','authors','publication_date'].filter(differs));
  if(['ordinary_dates','first_public_at','preprints'].some(differs))
    window.allfoldPaperDates.render(paper,$('paper-dates'),$('paper-date-evidence'));
  text('paper-source',paper.conference || paper.journal || reviewJournal()?.name || '—');
  text('paper-identifiers',Object.entries(paper.external_ids).filter(([key])=>key!=='doi').map(([key,value])=>`${key}: ${value}`).join('; ') || '—');
  text('paper-indexed-terms',(paper.indexed_terms || []).map(item=>`${item.value}${item.kind || item.source ? ` (${[item.kind,item.source].filter(Boolean).join(' · ')})` : ''}`).join('; ') || '—');
  text('paper-providers',(paper.sources || []).map(source=>`${source.provider}${source.role?` (${source.role})`:''}: ${source.record_id}${source.version?` · ${source.version}`:''}`).join('; ') || '—');
  const doi=paper.external_ids.doi;
  text('paper-doi',doi || 'DOI unavailable');
  const link=doi?`https://doi.org/${encodeURI(doi)}`:null;
  if(link && $('paper-doi').getAttribute('href')!==link)$('paper-doi').setAttribute('href',link);
  else if(!link && $('paper-doi').hasAttribute('href'))$('paper-doi').removeAttribute('href');
  detail.dataset.paperId=paper.id;
  detail.classList.toggle('abstract-locked', !paper.abstract?.trim());
  if (changed) detail.scrollTop=0;
  renderPaperTools((!previous || ['abstract','authors','publication_date'].some(differs)) && !paperToolsBusy());
  renderReadingControls({background});
}
function renderPaperFields(paper, fields) {
  if (fields.includes('authors')) {
    renderField('paper-authors',paper.authors.join(', '),!paper.authors.length);
    if (paper.authors.length) {
      $('paper-authors').replaceChildren(...paper.authors.flatMap((name,index) => {
        const author=document.createElement('span'); author.className='paper-author'; author.textContent=name;
        return index ? [document.createTextNode('; '),author] : [author];
      }));
    }
  }
  if (fields.includes('publication_date')) {
    renderField('paper-date',paper.publication_date,!paper.publication_date);

  }
  if (fields.includes('abstract')) {
    if(paragraphLayout && paper.abstract?.trim()) {
      paragraphLayout.setText(paper.abstract);
    } else {
      paragraphLayout?.clear();
      renderField('paper-abstract',paper.abstract,!paper.abstract?.trim());
    }
  }
  const missing=Number(!paper.authors.length)+Number(!paper.publication_date);
  $('paper-metadata-summary').textContent=`Infos${missing ? ` · ${missing} missing` : ''}`;
}
function fillAbstractPlaceholder() {
  const placeholder=$('paper-abstract').querySelector('.missing-field');
  if (!placeholder || (state.view!=='journal' && !(readerContext && listActive()))) return;
  const root=$('paper-abstract'), metrics=abstractLineMetrics(root);
  const top=metrics.top+24;
  root.style.setProperty('--abstract-ink-top',`${top}px`);
  root.style.setProperty('--abstract-ink-height',`${metrics.height}px`);
  root.style.setProperty('--abstract-line-height',`${metrics.lineHeight}px`);
  const height=root.getBoundingClientRect().height;
  const count=Math.max(1,Math.ceil((height-top)/metrics.lineHeight));
  placeholder.replaceChildren(...Array.from({length:count},(_,i) => {
    const bar=document.createElement('span'); bar.className='missing-ink';
    bar.style.setProperty('--abstract-line',i);
    if (i===count-1) bar.style.height=`${Math.max(0,height-top-i*metrics.lineHeight)}px`;
    return bar;
  }));
}
function paperOccupied(paper) {
  return paper.occupancy.collection || paper.occupancy.download || paper.occupancy.local !== null;
}
function renderReadingControls({background=false}={}) {
  if(!background){syncNavigation();window.dispatchEvent(new Event('paper-reading-state'));}
  const paper=currentPaper();if(!paper)return;
  const busy=decisionPending || paperToolsBusy();
  const single=reviewPaperIds().length<=1;
  for(const id of ['previous-paper','next-paper'])$(id).disabled=busy || single;
  const reading=readerContext ? listActive() : inspection.time===inspection.duration && inspection.target;
  $('reject-paper').hidden=paper.excluded;
  $('reject-paper').disabled=busy || !reading || !paper.admission.workspace;
  $('restore-paper').hidden=!paper.excluded;
  $('restore-paper').disabled=busy || !reading || !paper.admission.workspace;
  $('restore-paper').textContent=paper.metadata_present?'Restore':'解除排除';
  $('clear-paper-metadata').hidden=!paper.excluded || !paper.metadata_present;
  $('clear-paper-metadata').disabled=busy || !reading || !paper.admission.workspace || paperOccupied(paper);
  $('back').disabled=busy || !inspection.target;
  const collection=paper.collection;
  $('paper-collection').hidden=!paper.metadata_present;
  const collectionLabels={not_started:'尚未采集',queued:'等待采集',running:'正在采集',completed:'采集完成',failed:'采集未完成',cancelled:'采集已取消'};
  let collectionStatus=collectionLabels[collection.status] || '';
  if(collection.cleaning_up)collectionStatus='正在清理采集资源…';
  else if(!collection.active && paper.occupancy.collection)collectionStatus='正在等待此前的采集资源释放…';
  else if(!collection.active && ['queued','running'].includes(collection.status))collectionStatus='上次采集未结束';
  else if(collection.status==='failed' && collection.reason==='storage-error')collectionStatus='采集已结束，但数据库终态保存失败；存储恢复后可重试。';
  else if(collection.warning)collectionStatus=collection.warning;
  $('paper-collection-status').textContent=collectionStatus;
  $('paper-collection-retry').hidden=paper.excluded || !['failed','cancelled'].includes(collection.status);
  $('paper-collection-retry').disabled=busy || !collection.retry_available;
  const retryReasons={'paper-busy':'Paper 资源尚未结束','workspace-maintenance':'Workspace 暂时无法接受任务',
    'service-unprepared':'请先在 Login 中打开此 Manual Service','service-missing':'此 Paper 的 Service 已不存在'};
  $('paper-collection-retry').title=retryReasons[collection.retry_reason] || '';
  renderBodyControls(paper);
  if(!background)fillAbstractPlaceholder();
}
const bodyRequests=new Set();
function renderBodyControls(paper) {
  const download=paper.download;
  const active=download.active;
  const localDelete=paper.occupancy.local==='delete';
  $('paper-body-actions').hidden=!paper.occupancy.download && !paper.body_present && (!paper.metadata_present || paper.excluded);
  $('paper-download').hidden=!paper.body_present && (active || paper.excluded || !paper.metadata_present);
  $('paper-download').textContent=paper.body_present?'打开 PDF':'Download';
  $('paper-download').disabled=bodyRequests.has(paper.id) || !paper.admission.workspace || localDelete || (paper.body_present?!paper.admission.native:!download.available);
  $('paper-locate').hidden=!paper.body_present;
  $('paper-locate').disabled=bodyRequests.has(paper.id) || !paper.admission.workspace || localDelete || !paper.admission.native;
  $('paper-delete-body').hidden=!paper.body_present || !paper.excluded;
  $('paper-delete-body').disabled=bodyRequests.has(paper.id) || !paper.admission.workspace || paperOccupied(paper);
  $('paper-download-cancel').hidden=!active;
  $('paper-download-cancel').disabled=bodyRequests.has(paper.id) || !download?.cancel_available;
  const bytes=value=>value>=1048576?(value/1048576).toFixed(1)+' MB':value>=1024?Math.round(value/1024)+' KB':value+' B';
  const serviceReasons={'service-unassigned':'当前机构访问来源没有对应的 Service。','service-ambiguous':'当前机构访问来源的 Service 映射有歧义。',
    'service-missing':'当前机构访问来源的 Service 已不存在。','service-unprepared':'当前机构访问来源的 Service 尚未 Prepare。',
    'service-invalidated':'当前来源使用的 Service 访问上下文已失效。'};
  const accessIssues=(download?.source_observations || []).filter(item=>serviceReasons[item.pdf_reason]);
  let text='';
  if(active){
    text=download.cleaning_up?'正在清理下载资源…':download.status==='queued'?'等待下载':'正在下载';
    if(download.received_bytes>0)text+=' · '+bytes(download.received_bytes)+(download.total_bytes?' / '+bytes(download.total_bytes):'');
  }else if(paper.occupancy.download)text='正在等待此前的下载资源释放…';
  else if(!paper.body_present && ['failed','queued','running','cancelled'].includes(download.status))text=download.status==='cancelled'?'下载已取消':'下载未完成';
  if(!active && !paper.body_present && download?.reason){
    const reasons={'storage-error':'数据库写入失败；存储恢复后可重新下载。','path-conflict':'目标 PDF 已存在，未覆盖文件。',
      'output-cleanup':'下载已结束，但临时文件清理失败。','file-io':'正文文件写入失败。',
      'native-output':'原生下载输出文件无法安全使用。','local-completion':'正文文件发布或关联失败。',
      'access-blocked':'当前来源访问受阻。','access-challenge':'当前来源需要完成验证。',
      'access-login':'当前来源需要登录。','access-authorization':'当前来源拒绝访问。',
      'entry-unavailable':'当前来源的下载入口不可用。','reader-unavailable':'当前来源的 Reader 不可用。',
      'native-action':'当前来源未取得正文。','parse-failed':'当前来源解析失败。',
      'partial-response':'当前来源只取得部分解析结果。','non-pdf':'当前响应不是 PDF。',
      'source-failed':'当前来源请求失败。','no-pdf-entry':'当前来源没有可用正文入口。',
      'no-pdf-candidates':'没有剩余的合格 PDF 候选。','provider-unavailable':'后续 PDF 来源不可用。',
      ...serviceReasons,
      'response-loop':'当前来源重复返回相同响应。','expired':'下载已到达父任务期限。',
      'cancelled':'下载已取消。','stale':'本次下载的 Paper 或任务资格已失效。'};
    text=reasons[download.reason] || text;
  }
  if(!active && !paper.body_present && download?.source_observations?.some(item=>item.subsequent_attempted))text+=' 已尝试后续来源。';
  if(!active && paper.body_present && download?.status==='completed' && accessIssues.length)text='下载成功。已跳过无法使用的机构访问来源。';
  if(!active && download?.warning)text=[text,download.warning].filter(Boolean).join(' ');
  $('paper-download-status').textContent=text;
  $('paper-download-status').title=accessIssues
    .map(item=>`${serviceReasons[item.pdf_reason]}${item.service_id?` · ${item.service_id}`:''}`).join('\n');
  $('paper-download-status').hidden=!text;
}
async function bodyAction(action) {
  const paper=currentPaper();if(!paper || bodyRequests.has(paper.id))return;
  const workspace=paper.workspace_id,epoch=allfoldUI.workspaceEpoch,id=paper.id;
  const qualification=action==='cancel'?{task_id:paper.download.task_id,attempt:paper.download.attempt}:
    ['open','locate','delete'].includes(action)?{body_generation:paper.download.qualification.body_generation}:
      {qualification:{...paper.download.qualification,attempt:paper.download.attempt}};
  bodyRequests.add(id);renderBodyControls(paper);
  try {
    const result=await allfoldUI.request(`/api/papers/${id}/body/${action}`,{workspace_id:workspace,...qualification});
    const message=confirmPaperCommand(result,id,epoch);
    if(epoch===allfoldUI.workspaceEpoch){
      if(message)allfoldUI.notice(message);
      else if(result.outcome==='missing')allfoldUI.notice('PDF 文件已缺失，已移除当前正文关联。');
    }
  }catch(error){if(epoch===allfoldUI.workspaceEpoch && !error.stale)allfoldUI.notice(error.message);}
  finally{
    if(epoch===allfoldUI.workspaceEpoch){bodyRequests.delete(id);renderReadingControls();}
  }
}
$('paper-download').addEventListener('click',()=>void bodyAction(currentPaper()?.body_present?'open':'download'));
$('paper-locate').addEventListener('click',()=>void bodyAction('locate'));
$('paper-delete-body').addEventListener('click',()=>void bodyAction('delete'));
$('paper-download-cancel').addEventListener('click',()=>void bodyAction('cancel'));
$('paper-collection-retry').addEventListener('click',async()=>{
  const paper=currentPaper();
  if(!paper || $('paper-collection-retry').disabled)return;
  const workspace=paper.workspace_id, epoch=allfoldUI.workspaceEpoch, id=paper.id;
  const captured={attempt:paper.collection.attempt,token:{...paper.collection.retry.token}};
  decisionPending=true;renderReadingControls();
  try {
    const result=await allfoldUI.request(`/api/papers/${id}/collection/retry`,{workspace_id:workspace,...captured});
    const message=confirmPaperCommand(result,id,epoch);
    if(message)allfoldUI.notice(message);
  }catch(error){if(epoch===allfoldUI.workspaceEpoch && !error.stale)allfoldUI.notice(error.message);}
  finally {if(epoch===allfoldUI.workspaceEpoch){decisionPending=false;renderReadingControls();}}
});

function renderPaperTools(reload=false) {
  const paper=currentPaper(), reading=readerContext ? listActive() : arrayActive() && state.view==='journal' &&
    inspection.target && inspection.time===inspection.duration && !inspection.removeAfter;
  const visible=Boolean(state.businessReady && reading && paper?.metadata_present && !paper.excluded && window.visualDebug.enabled);
  $('paper-dev-tools').hidden=!visible;
  document.documentElement.classList.toggle('paper-tools-active',visible);
  const paperId=visible?paper.id:null;
  if(paperTools.paperId!==paperId){
    Object.assign(paperTools,{paperId,fields:null,error:'',loading:false,needsReload:false,resetRevision:null,generation:paperTools.generation+1});
    document.querySelectorAll('[data-paper-reset]').forEach(node=>{node.checked=false;});
  }
  if(!visible)return;
  if(reload)paperTools.needsReload=true;
  const checks=[...document.querySelectorAll('[data-paper-reset]')],checked=checks.some(node=>node.checked);
  if(!paperToolsBusy() && !paperTools.loading && !checked &&
      (paperTools.needsReload || (!paperTools.fields && !paperTools.error)))void loadPaperFields(paperId);
  const busy=decisionPending || paperToolsBusy();
  const ready=Boolean(paper.admission.workspace && paperTools.fields && !paperTools.loading && !busy);
  checks.forEach(node=>{node.disabled=!ready;});
  $('paper-reset-fields').disabled=!ready || !checked;
  $('paper-abstract-input').disabled=!ready || Boolean(paperTools.fields.abstract?.trim());
  $('paper-tools-status').textContent=paperTools.pending?'正在保存…':paperTools.loading?'正在读取字段…':paperTools.error;
}
async function loadPaperFields(paperId) {
  const generation=++paperTools.generation;
  paperTools.loading=true;paperTools.fields=null;paperTools.error='';paperTools.needsReload=false;
  try {
    const fields=await allfoldUI.request(`/api/papers/${paperId}/fields?workspace_id=${encodeURIComponent(allfoldUI.libraryIdentity || '')}`);
    if(generation===paperTools.generation && paperTools.paperId===paperId)paperTools.fields=fields;
  }catch(error){if(generation===paperTools.generation)paperTools.error=error.message;}
  finally {if(generation===paperTools.generation){paperTools.loading=false;renderPaperTools();}}
}
function updatePaperSave() {
  const target=paperTools.inputTarget && paperStore.get(paperTools.inputTarget.id);
  $('paper-dialog-save').disabled=paperTools.pending || !target?.admission.workspace || !target.metadata_present ||
    target.excluded || !$('paper-input-text').value.trim();
}
window.businessState.onChange('workspace-structure',({reason})=>{
  if(reason==='change' || !paperTools.paperId)return;
  if(paperTools.loading){
    paperTools.generation++;paperTools.loading=false;
  }
  renderPaperTools(true);
});
function openAbstractInput() {
  const paper=currentPaper();
  if(!paper || $('paper-dev-tools').hidden || paperToolsBusy() || $('paper-abstract-input').disabled)return;
  paperTools.focus=document.activeElement;
  paperTools.inputTarget={id:paper.id,workspace_id:paper.workspace_id,revision:paperTools.fields?.revision};
  $('paper-tools-paper').textContent=paper.title;
  $('paper-dialog-error').textContent='';$('paper-input-text').value='';$('paper-dialog-save').disabled=true;
  $('paper-tools-dialog').showModal();renderReadingControls();$('paper-input-text').focus();
}

async function submitPaperEdit(kind) {
  const input=kind==='input', paper=currentPaper(), target=input?paperTools.inputTarget:paper;
  if(!target || paperTools.pending || (!input && !paperTools.fields))return;
  const fields=[...document.querySelectorAll('[data-paper-reset]:checked')].map(node=>node.dataset.paperReset);
  if(input ? $('paper-dialog-save').disabled : $('paper-reset-fields').disabled)return;
  const body={workspace_id:target.workspace_id,
    ...(input?{revision:target.revision,abstract:$('paper-input-text').value}
      :{revision:paperTools.resetRevision || paperTools.fields.revision,fields})};
  const epoch=allfoldUI.workspaceEpoch;
  paperTools.pending=true;$('paper-dialog-save').disabled=true;$('paper-dialog-cancel').disabled=true;
  $('paper-dialog-error').textContent='';renderReadingControls();
  let saved=false;
  try {
    const result=await allfoldUI.request(`/api/papers/${target.id}/${input?'abstract/input':'fields/reset'}`,body);
    if(epoch!==allfoldUI.workspaceEpoch)return;
    saved=true;
    if(input)$('paper-tools-dialog').close();
    else {
      document.querySelectorAll('[data-paper-reset]').forEach(node=>{node.checked=false;});
      paperTools.resetRevision=null;
    }
    paperTools.fields=null;
    const message=confirmPaperCommand(result,target.id,epoch);
    allfoldUI.notice(message || (input?'摘要已保存。':'所选字段已清空。'));
  }catch(error){
    if(epoch!==allfoldUI.workspaceEpoch)return;
    if(saved)allfoldUI.notice(`字段已保存，但界面刷新失败：${error.message}`);
    else if(input)$('paper-dialog-error').textContent=error.message;
    else {paperTools.error=error.message;allfoldUI.notice(error.message);}
  }finally{
    if(epoch!==allfoldUI.workspaceEpoch)return;
    paperTools.pending=false;$('paper-dialog-cancel').disabled=false;renderPaperTools(true);
    updatePaperSave();renderReadingControls();
    if(input && !$('paper-tools-dialog').open)$('paper-abstract-input').focus();
  }
}
$('paper-dev-tools').addEventListener('change',()=>{
  paperTools.resetRevision=document.querySelector('[data-paper-reset]:checked')
    ? paperTools.resetRevision || paperTools.fields?.revision : null;
  renderPaperTools();
});
$('paper-reset-fields').addEventListener('click',()=>void submitPaperEdit('reset'));
$('paper-abstract-input').addEventListener('click',openAbstractInput);
$('paper-input-text').addEventListener('input',updatePaperSave);
$('paper-dialog-save').addEventListener('click',()=>void submitPaperEdit('input'));
$('paper-dialog-cancel').addEventListener('click',()=>{if(!paperTools.pending)$('paper-tools-dialog').close();});
$('paper-tools-dialog').addEventListener('cancel',event=>{if(paperTools.pending)event.preventDefault();});
$('paper-tools-dialog').addEventListener('close',()=>{
  paperTools.inputTarget=null;
  if(!paperTools.pending)renderPaperTools(true);
  renderReadingControls();
  if(!paperTools.pending && paperTools.focus?.isConnected)paperTools.focus.focus();
});
function applyPaperResponse(result) {
  if(allfoldUI.isCurrentEnvelope(result))applyPaperChanges(paperStore.accept(result));
}
function confirmPaperCommand(result,paperId,epoch) {
  if(epoch!==allfoldUI.workspaceEpoch || result.workspace_id!==allfoldUI.libraryIdentity)return null;
  try {
    applyPaperResponse(result);
  }catch(error){
    paperUpdates.invalidate(paperId);
    return `操作已完成，但界面刷新失败：${error.message}`;
  }
  if(!result.paper || result.refresh_error)paperUpdates.invalidate(paperId);
  return result.refresh_error || result.warning;
}
async function paperAction(action) {
  const paper=currentPaper();
  if(!paper || decisionPending || paperToolsBusy())return;
  const paperId=paper.id,workspaceId=allfoldUI.libraryIdentity,epoch=allfoldUI.workspaceEpoch;
  decisionPending=true;renderReadingControls();
  try {
    const result=await allfoldUI.request(`/api/ui/papers/${paperId}/${action}`,{workspace_id:workspaceId,expected_status:paper.status});
    const message=confirmPaperCommand(result,paperId,epoch);
    if(message)allfoldUI.notice(message);
  } catch(error) {if(epoch===allfoldUI.workspaceEpoch && !error.stale)allfoldUI.notice(error.message);}
  finally {if(epoch===allfoldUI.workspaceEpoch){decisionPending=false;renderReadingControls();}}
}
function removeFinishedJournal(key=selectedJournal()?.key) {
  const groupIndex=shelves.findIndex(group=>group.journals.some(journal=>journal.key===key));
  if(groupIndex<0)return;
  const group=shelves[groupIndex], row=rows[groupIndex], slot=group.journals.findIndex(journal=>journal.key===key), journal=group.journals[slot];
  const selectedKey=group.journals[row.sel]?.key;
  lists.get(journal.key)?.remove(); lists.delete(journal.key);
  for(const logical of logicalGroups)logical.journals=logical.journals.filter(j=>j.key!==journal.key);
  logicalGroups=logicalGroups.filter(g=>g.journals.length);
  for(const segment of group.segments)segment.journals=segment.journals.filter(j=>j.key!==journal.key);
  refreshShelfSegments(shelves);
  // Keep surviving cases at their current positions, then let their existing
  // gap springs close the removed slot. WHITE padding belongs at the tail.
  row.cases=new Map([...row.cases].filter(([i])=>i!==slot).map(([i,c])=>{
    if(i>slot){c.gap.x+=1;return [i-1,c];}return [i,c];
  }));
  if (group.journals.length) {
    const retained=group.journals.findIndex(journal=>journal.key===selectedKey);
    row.sel=retained>=0?retained:(slot<group.journals.length?slot:0);
  }
  else {
    shelves.splice(groupIndex,1); rows.splice(groupIndex,1);
    if(groupIndex<state.shelf)state.shelf--;
    else if(groupIndex===state.shelf)state.shelf=shelves.length ? state.shelf % shelves.length : 0;
    state.track=state.shelf; strip.x=strip.to=state.track; strip.v=0;
  }
  if (shelves.length) selectedRow().scroll.to=scrollTarget(selectedRow().sel,shelves[state.shelf]);
  // Removing a segment may change part/parts on a different shelf as well.
  arrayControlsKey='';
  AR.hover=-1;
  $('journal-ticks').dataset.group='';
}
function updateSnapshotCount() {
  $('snapshot-label').textContent=`${memberJournals.candidates.size} JOURNALS / ${memberCounts.candidates} CANDIDATES / WORKSPACE`;
  $('downloaded-count').textContent=pad(memberCounts.downloaded);$('trash-count').textContent=pad(memberCounts.trash);
}
$('previous-paper').addEventListener('click',() => movePaper(-1));
$('next-paper').addEventListener('click',() => movePaper(1));
$('reject-paper').addEventListener('click',()=>void paperAction('reject'));
$('restore-paper').addEventListener('click',()=>void paperAction(currentPaper()?.metadata_present?'restore':'unexclude'));
$('clear-paper-metadata').addEventListener('click',()=>void paperAction('clear-metadata'));
paperMetadata.addEventListener('toggle',()=>{
  fillAbstractPlaceholder();
  if(arrayActive())window.dispatchEvent(new Event('array-layout-change'));
});
collectionControls.addEventListener('transitionend',event=>{
  if(event.target===collectionControls && event.propertyName==='opacity')window.dispatchEvent(new Event('array-layout-change'));
});

$('back').addEventListener('click', back);
$('previous-journal').addEventListener('click', () => moveJournal(-1));
$('next-journal').addEventListener('click', () => moveJournal(1));
$('previous-group').addEventListener('click', () => moveShelf(-1));
$('next-group').addEventListener('click', () => moveShelf(1));
document.addEventListener('keydown', event => {
  if (event.defaultPrevented || $('selected-view').closest('[inert]') || !arrayActive() || !state.businessReady || event.altKey || event.metaKey || event.ctrlKey) return;
  if(document.querySelector('dialog[open]'))return;
  if(inspectionReplay){
    if(event.key==='Escape'){stopInspectionReplay();event.preventDefault();}
    return;
  }
  if (event.key === 'Escape' && state.view === 'journal') { back(); event.preventDefault(); }
  else if (state.view === 'journal' && ['ArrowUp','ArrowDown'].includes(event.key)) {
    if (event.shiftKey || !inspection.target || inspection.time !== inspection.duration || inspection.removeAfter ||
        decisionPending || document.querySelector('dialog[open]') ||
        event.target.isContentEditable || event.target.closest('input,textarea,select,[contenteditable],.array-widget-handle,#debug-split,#debug-bottom')) return;
    movePaper(event.key === 'ArrowUp' ? -1 : 1); event.preventDefault();
  }
  else if (event.target === canvas && state.view === 'selected') {
    const action = { ArrowUp: () => moveJournal(1), ArrowDown: () => moveJournal(-1),
      ArrowLeft: () => moveShelf(1), ArrowRight: () => moveShelf(-1), Enter: () => openView() }[event.key];
    if (action) { action(); event.preventDefault(); }
  }
});
canvas.addEventListener('wheel', event => {
  if (!state.businessReady || !shelves.length) return;
  event.preventDefault();
  if (state.view === 'journal') {
    if (inspection.target && inspection.time === inspection.duration && !inspection.removeAfter && directoryPoint(event)) {
      const layout = directoryLayout();
      if (layout) directoryScroll.to = clamp(directoryScroll.to + event.deltaY * 768 / Math.max(1,Math.hypot(selectedCoverQuad[1][0]-selectedCoverQuad[0][0],selectedCoverQuad[1][1]-selectedCoverQuad[0][1])), 0, layout.maxScroll);
      wake();
    }
    return;
  }
  if (performance.now() - lastWheel < 160) return;
  lastWheel = performance.now();
  if (Math.abs(event.deltaX) > Math.abs(event.deltaY)) moveShelf(Math.sign(event.deltaX));
  else moveJournal(Math.sign(event.deltaY));
}, { passive: false });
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
  if (state.view === 'journal') {
    canvas.style.cursor = directoryHit(event) ? 'pointer' : 'default'; return;
  }
  const h = hit(event), next = h && !h.empty && h.track === state.track ? h.index : -1;
  canvas.style.cursor = h && !h.empty ? 'pointer' : 'default';
  if (next !== AR.hover) { AR.hover = next; wake(); }
});
canvas.addEventListener('pointerleave', () => { AR.hover = -1; wake(); });
canvas.addEventListener('click', event => {
  if (!state.businessReady || !shelves.length) return;
  if (state.view === 'journal') {
    const paper = directoryHit(event); if (paper && inspection.time === inspection.duration && inspection.target) selectPaper(paper.id);
    return;
  }
  const h = hit(event);
  if (!h || h.empty) return;
  if (h.track === state.track && h.index === selectedRow().sel) openView();
  else selectJournal(h.group, h.index, h.track);
});
function arrayFontsChanged() {
  if (arrayActive() && journalMeta && shelves.length) {
    const destination=state.view==='journal' && !inspection.target ? returnSelection() : null;
    layoutJournalTitle(destination ? shelves[destination.group].journals[destination.slot] : selectedJournal());
    layoutArrayControls();layoutRuler();
    if(state.view==='selected'){layoutPaperPreview();layoutSelectionDecoration();}
  }
  fillAbstractPlaceholder();
}
window.allfoldAppearance.subscribe(({current,previous,colorsChanged,fontsChanged,sizeChanged,motionChanged,
    uiTextSizeChanged,arrayScaleChanged,inspectionScaleChanged,caseChanged})=>{
  effectiveAppearance=current;
  if(caseChanged)selectCaseArtwork();
  if(colorsChanged && current.colors.bg!==previous.colors.bg)fadedSprites.clear();
  if(colorsChanged || fontsChanged || uiTextSizeChanged)placeholderRevision++;
  if(fontsChanged || uiTextSizeChanged)arrayFontsChanged();
  else if(sizeChanged)fillAbstractPlaceholder();
  if(arrayScaleChanged)resizeArray();
  if(motionChanged){
    refreshInspectionReplay();
    if(current.reducedMotion && state.view==='journal'){stepInspection(0);syncInspectionPanel();}
  }
  if(colorsChanged || fontsChanged || uiTextSizeChanged || inspectionScaleChanged || motionChanged)wake();
});
document.fonts.addEventListener('loadingdone',()=>{
  placeholderRevision++;
  arrayFontsChanged();wake();
});

async function image(url) { const img = new Image(); img.src = url; await img.decode(); return img; }
async function json(url) { const r = await fetch(url); if (!r.ok) throw new Error(`${url}: ${r.status}`); return r.json(); }
function coverPair(journal, source) {
  // Saved original-pixel crop, or the centered square for an uncropped cover.
  const square = document.createElement('canvas'); square.width = square.height = 512;
  const g = square.getContext('2d');
  if (source) {
    const side = Math.min(source.naturalWidth, source.naturalHeight);
    const crop=journal.cover_detail?.crop || {x:(source.naturalWidth-side)/2,y:(source.naturalHeight-side)/2,size:side};
    g.drawImage(source,crop.x,crop.y,crop.size,crop.size,0,0,512,512);
  } else {
    g.fillStyle = effectiveAppearance.colors.case; g.fillRect(0, 0, 512, 512);
    g.strokeStyle = effectiveAppearance.colors.mark; g.strokeRect(26, 26, 460, 460);
    g.fillStyle = effectiveAppearance.colors.fg; g.font = canvasFont('ui','directoryHeading',500);
    wrapArrayTitle(journal.name,400,text=>g.measureText(text).width)
      .forEach((line,index)=>g.fillText(line,50,180+index*40));
    g.font = canvasFont('mono','directoryMeta');
    g.fillText(journal.key || 'UNMAPPED', 50, 420); g.fillStyle = effectiveAppearance.colors['text-muted']; g.fillText('COVER UNAVAILABLE', 50, 455);
  }
  // RhinE draws blurred thumbnails under frost, and blends the sharp image in.
  const blur = document.createElement('canvas'); blur.width = blur.height = 128;
  const b = blur.getContext('2d'); b.filter = 'blur(14px)'; b.drawImage(square, -4, -4, 136, 136);
  return { image: square, blur };
}
// Only cases actually drawn need a cover. A late decode uses the current
// catalog entry and appearance; a replaced Workspace or cover drops its result.
function journalCover(journal) {
  const detail=journal.cover_detail;
  const url=journal.cover && ['Uploaded','Downloaded'].includes(detail?.state)
    ? journal.cover+(detail.sha256?'?revision='+detail.sha256:'') : null;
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
window.addEventListener('journal-cover-changed',event=>{
  const {journalKey,cover}=event.detail;
  coverChanges.set(journalKey,{sequence:++coverSequence,cover});
  const journal=catalog.get(journalKey);
  if(journal){journal.cover_detail=cover;wake();}
});
function rebuildShelves(selection={issn:selectedJournal()?.key}) {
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
  const index=shelves.findIndex(shelf=>shelf.journals.some(j=>j.key===selection?.issn));
  state.shelf=index>=0?index:Math.min(state.shelf,Math.max(0,shelves.length-1));
  if(index>=0)rows[index].sel=shelves[index].journals.findIndex(j=>j.key===selection.issn);
  state.track=state.shelf;strip.x=strip.to=state.track;strip.v=0;
  cancelRulerDrag();hideTickLabel();AR.hover=AR.hoverTick=AR.focusTick=-1;AR.ticks.clear();
  $('journal-ticks').dataset.group='';arrayControlsKey='';
}
const statusOf=paper=>paper?.status==='candidate'?'candidates':['downloaded','trash'].includes(paper?.status)?paper.status:null;
const displayTitle=paper=>paper.title || paper.identity_label || '';
const orderText=(left,right)=>left===right?0:left<right?-1:1;
const arrayOrder=(left,right)=>orderText(right.discovered_at || '',left.discovered_at || '') ||
  orderText(right.publication_date || '',left.publication_date || '') || orderText(displayTitle(left),displayTitle(right)) ||
  orderText(left.id,right.id);
const listOrder=(left,right)=>(right.first_public_at || right.publication_date || '').localeCompare(left.first_public_at || left.publication_date || '') ||
  (right.discovered_at || '').localeCompare(left.discovered_at || '') || left.id.localeCompare(right.id);
const flatMemberIds={downloaded:null,trash:null};
function journalGroup(journal) {
  if(journal.source_type==='unmapped')return catalogGroups.length+1;
  const index=catalogGroups.indexOf(journal.group);
  return index>=0?index:catalogGroups.length;
}
function addJournal(data) {
  const group=journalGroup(data),name=catalogGroups[group] ?? (data.source_type==='unmapped'?'Unmapped sources':'Ungrouped / virtual');
  const journal={...data, rank:catalog.size,logicalGroupId:group,logicalGroupName:name,
    members:{candidates:[],downloaded:[],trash:[]}};
  catalog.set(journal.key,journal);
  return journal;
}
function locationFor(paper) {
  const status=statusOf(paper);
  if(!status)return null;
  const sourceName=paper.conference || paper.journal || 'Unassigned';
  const key=paper.metadata_present && paper.journal_key && catalog.has(paper.journal_key)?paper.journal_key:`unmapped:${sourceName}`;
  const journal=catalog.get(key) || addJournal({key,name:sourceName,source_type:'unmapped',issn:null,eissn:null,group:null,labels:[]});
  return {status,journal};
}
function sortedJournals(status) {
  return [...memberJournals[status]].sort((a,b)=>a.rank-b.rank);
}
function memberIds(status,filter) {
  if(status==='candidates')return catalog.get(filter)?.members.candidates || [];
  return flatMemberIds[status] ??= sortedJournals(status).flatMap(journal=>journal.members[status]);
}
function paperEntry(id) {
  const location=paperLocations.get(id);
  return location?{paper:paperStore.get(id),journal:location.journal}:null;
}
function* visibleEntries(status) {
  if(status==='candidates'){
    for(const group of logicalGroups)for(const journal of group.journals)
      for(const id of journal.members.candidates)yield paperEntry(id);
  }else for(const id of memberIds(status))yield paperEntry(id);
}
function removeMembership(id,{status,journal}) {
  const ids=journal.members[status],index=ids.indexOf(id);
  ids.splice(index,1);memberCounts[status]--;paperLocations.delete(id);
  if(!ids.length)memberJournals[status].delete(journal);
  if(status!=='candidates')flatMemberIds[status]=null;
  return index;
}
function insertMembership(paper,{status,journal}) {
  const ids=journal.members[status],compare=status==='candidates'?arrayOrder:listOrder;
  let lo=0,hi=ids.length;
  while(lo<hi){
    const mid=(lo+hi)>>1;
    if(compare(paperStore.get(ids[mid]),paper)<=0)lo=mid+1;else hi=mid;
  }
  ids.splice(lo,0,paper.id);memberCounts[status]++;
  memberJournals[status].add(journal);paperLocations.set(paper.id,{status,journal});
  if(status!=='candidates')flatMemberIds[status]=null;
  return lo;
}
function syncArrayShelves(selection) {
  const priorJournal=selectedJournal()?.key;
  const groups=new Map();
  for(const journal of sortedJournals('candidates')){
    if(!groups.has(journal.logicalGroupId))groups.set(journal.logicalGroupId,{id:journal.logicalGroupId,name:journal.logicalGroupName,journals:[]});
    groups.get(journal.logicalGroupId).journals.push(journal);
  }
  logicalGroups=[...groups.values()].sort((a,b)=>a.id-b.id);
  rebuildShelves(selection);
  document.querySelector('.collection').hidden=!shelves.length;
  $('array-empty').hidden=Boolean(shelves.length);
  if(state.view!=='journal')state.view=shelves.length?'selected':'empty';
  filePanel.hidden=!shelves.length;
  filePanel.inert=state.view==='journal' || listActive();
  if(shelves.length)updateJournal();
  if(arrayActive() && state.view!=='journal')$('mode-label').textContent='ARRAY / '+(shelves.length?'BROWSE':'COMPLETE');
  presentArtwork();resize({preserveDirectory:priorJournal===selectedJournal()?.key});wake();
}
function synchronizeReader(previous,priorJournal,orderingChanged) {
  if(!state.pendingPaper)return;
  const location=paperLocations.get(state.pendingPaper);
  if(readerContext){
    if(!location){
      closeListReader(true);window.dispatchEvent(new Event('list-reader-empty'));return;
    }
    if(location.status!==readerContext.status || (location.status==='candidates' && location.journal.key!==readerContext.filter)){
      readerContext={status:location.status,filter:location.status==='candidates'?location.journal.key:null};
      window.workspaceList.followClassification(readerContext.status,state.pendingPaper,readerContext.filter);
      $(location.status==='candidates'?'list-candidate-infos':'list-file-infos').append(paperMetadata);
      orderingChanged=true;
    }
  }else if(state.view==='journal' && location?.status!=='candidates'){
    inspection.time=inspection.target=0;inspection.removeAfter=inspection.completionPending=false;state.pendingPaper=null;
    clearInspectionPanel();paragraphLayout?.clear();
    $('journal-view').hidden=true;$('journal-view').inert=true;
    $('selected-view').classList.remove('inspecting','returning-complete');
    collectionControls.inert=false;
    filePanel.inert=false;filePanel.hidden=!shelves.length;
    completionSurface.dispose();
    state.view=shelves.length?'selected':'empty';
    settleArrayParameters();presentArtwork();
    $('mode-label').textContent='ARRAY / '+(shelves.length?'BROWSE':'COMPLETE');
    syncNavigation();return;
  }
  const current=currentPaper();
  if(!current || (!readerContext && state.view!=='journal'))return;
  if(previous && (previous.revision!==current.revision || priorJournal?.key!==location?.journal.key || priorJournal?.name!==location?.journal.name))
    renderPaper(previous,{background:true});
  else if(previous!==current || orderingChanged){
    if(orderingChanged)renderPaperPosition();
    if(previous?.admission.workspace!==current.admission.workspace)renderPaperTools();
    renderReadingControls({background:true});
  }
}
function applyPaperChanges(changes) {
  if(!changes.length)return;
  const selected=state.pendingPaper,previous=changes.find(change=>change.id===selected)?.previous ?? currentPaper();
  const priorJournal=paperLocations.get(selected)?.journal,priorStatus=readerContext?.status || 'candidates';
  const updates=changes.map(({id,previous,paper})=>{
    const old=paperLocations.get(id),next=locationFor(paper);
    const same=old?.status===next?.status && old?.journal===next?.journal;
    const titleChanged=displayTitle(previous || {})!==displayTitle(paper || {});
    const rowChanged=previous?.publication_date!==paper?.publication_date || titleChanged;
    const discoveryChanged=previous?.discovered_at!==paper?.discovered_at;
    const ordering=!same || Boolean(next && (discoveryChanged ||
      (next.status==='candidates'?rowChanged:((previous?.first_public_at || previous?.publication_date)!==(paper.first_public_at || paper.publication_date)))));
    return {id,previous,paper,old,next,same,rowChanged,titleChanged,ordering};
  });
  const changedIds=new Set(updates.filter(update=>update.ordering).map(update=>update.id));
  const selectedJournalKey=selectedJournal()?.key;
  const arrayChanged=selectedJournalKey && updates.some(update=>update.ordering && [update.old,update.next].some(location=>
    location?.status==='candidates' && location.journal.key===selectedJournalKey));
  const anchor=arrayChanged?captureListAnchor(filePanel,lists.get(selectedJournalKey),changedIds):null;
  const directoryMetrics=arrayChanged && state.view==='journal' && directoryLayout();
  const directoryIds=selectedJournal()?.members.candidates;
  const topIndex=directoryMetrics?Math.max(0,Math.floor((directoryScroll.x+directoryMetrics.top-directoryMetrics.start)/directoryMetrics.pitch)):0;
  let oldDirectoryIndex=directoryMetrics?topIndex:-1;
  while(oldDirectoryIndex>=0 && changedIds.has(directoryIds[oldDirectoryIndex]))oldDirectoryIndex++;
  const directoryAnchor=oldDirectoryIndex>=0 && directoryIds[oldDirectoryIndex];
  const countsBefore=new Map(),renumber=new Map(),changedStatuses=new Set(),renamedIds=new Map();
  const track=(journal,index=0)=>{
    renumber.set(journal,Math.min(index,renumber.get(journal) ?? index));
  };
  for(const {id,old,next,same,ordering,titleChanged} of updates){
    for(const location of [old,next])if(location?.status==='candidates' && !countsBefore.has(location.journal))
      countsBefore.set(location.journal,location.journal.members.candidates.length);
    if(ordering && old){
      const index=removeMembership(id,old);
      if(old.status==='candidates'){
        track(old.journal,index);
        if(!same){paperRows.get(id)?.remove();if(next?.status!=='candidates')paperRows.delete(id);}
      }
      if(!same || old.status!=='candidates')changedStatuses.add(old.status);
    }
    if(titleChanged && same && next && next.status!=='candidates')renamedIds.set(id,next.status);
  }
  for(const {id,paper,next,same,ordering,rowChanged} of updates){
    if(ordering && next){
      const index=insertMembership(paper,next);
      if(next.status==='candidates')track(next.journal,index);
      if(!same || next.status!=='candidates')changedStatuses.add(next.status);
    }
    const row=paperRows.get(id);
    if(row && rowChanged && next?.status==='candidates')patchPaperRow(row,paper);
  }
  let shelvesChanged=false;
  const focused=document.activeElement;
  for(const [journal,index] of renumber){
    const members=journal.members.candidates;
    if(!members.length){
      lists.get(journal.key)?.remove();lists.delete(journal.key);continue;
    }
    const list=journalList(journal);
    for(let i=members.length-1;i>=index;i--){
      if(!changedIds.has(members[i]))continue;
      const row=arrayRow(paperStore.get(members[i])),after=paperRows.get(members[i+1]) || null;
      if(row.parentElement!==list || row.nextElementSibling!==after)list.insertBefore(row,after);
    }
    numberArrayRows(list,index);
  }
  for(const [journal,count] of countsBefore)
    if(Boolean(count)!==Boolean(journal.members.candidates.length))shelvesChanged=true;
  const target=paperLocations.get(selected);
  if(shelvesChanged || (!readerContext && state.view==='journal' && target?.status==='candidates' && target.journal.key!==selectedJournalKey))
    syncArrayShelves({issn:(!readerContext && state.view==='journal' && target?.status==='candidates')?target.journal.key:selectedJournalKey});
  else if(arrayChanged){layoutPaperPreview();layoutSelectionDecoration();}
  if(anchor?.row.parentElement===lists.get(filePanel.dataset.journal))restoreListAnchor(filePanel,anchor);
  if(focused?.dataset.paperId && focused.isConnected && focused.getClientRects().length && document.activeElement!==focused)
    focused.focus({preventScroll:true});
  if(directoryAnchor && selectedJournal()===priorJournal){
    const shift=(directoryIds.indexOf(directoryAnchor)-oldDirectoryIndex)*directoryMetrics.pitch;
    directoryScroll.x+=shift;directoryScroll.to+=shift;
  }
  const readerOrderChanged=updates.some(update=>update.ordering &&
    [update.old,update.next].some(location=>location?.status===priorStatus && (priorStatus!=='candidates' || location.journal===priorJournal)));
  synchronizeReader(previous,priorJournal,readerOrderChanged);
  if(paperTools.inputTarget && updates.some(update=>update.id===paperTools.inputTarget.id))updatePaperSave();
  if(!readerContext && state.view==='journal' && (readerOrderChanged || updates.some(update=>update.rowChanged && update.next?.journal===selectedJournal())))
    paintDirectory();
  if(changedStatuses.size)updateSnapshotCount();
  if(changedStatuses.size || renamedIds.size)
    window.dispatchEvent(new CustomEvent('workspace-data-changed',{detail:{statuses:changedStatuses,renamedIds}}));
  if(updates.some(({old,next,same,rowChanged,previous,paper})=>(old || next) &&
      (!same || rowChanged || previous?.external_ids?.doi!==paper?.external_ids?.doi)))workspaceSearch.refresh();
}
function applySnapshot(data,selection=window.workspaceRun?.selection(),coverVersion=coverSequence,epoch=allfoldUI.workspaceEpoch) {
  if(epoch!==allfoldUI.workspaceEpoch || !allfoldUI.isCurrentEnvelope(data))return;
  const structure=JSON.stringify([data.groups,data.journals.map(({cover_detail,...journal})=>journal)]);
  const previous=currentPaper(), priorJournal=reviewJournal();
  const changes=paperStore.acceptSnapshot(data);
  if(catalogStructure===structure){
    applyPaperChanges(changes);
  }else{
    catalogStructure=structure;catalogGroups=data.groups;
    catalog.clear();paperLocations.clear();
    for(const status of Object.keys(memberJournals)){memberJournals[status].clear();memberCounts[status]=0;}
    flatMemberIds.downloaded=flatMemberIds.trash=null;
    for(const journal of data.journals)addJournal(journal);
    for(const paper of paperStore.values()){
      const location=locationFor(paper);
      if(location)insertMembership(paper,location);
    }
    for(const [key,list] of lists)if(!catalog.get(key)?.members.candidates.length){list.remove();lists.delete(key);}
    for(const [id,row] of paperRows)if(paperLocations.get(id)?.status!=='candidates'){row.remove();paperRows.delete(id);}
    for(const journal of memberJournals.candidates){
      const list=journalList(journal);
      journal.members.candidates.forEach((id,index)=>{
        const paper=paperStore.get(id),row=arrayRow(paper);
        patchPaperRow(row,paper);
        if(list.children[index]!==row)list.insertBefore(row,list.children[index] || null);
      });
      numberArrayRows(list);
    }
    const location=paperLocations.get(state.pendingPaper);
    syncArrayShelves(!readerContext && state.view==='journal' && location?.status==='candidates'?{issn:location.journal.key}:selection);
    synchronizeReader(previous,priorJournal,true);
    if(paperTools.inputTarget)updatePaperSave();
    if(!readerContext && state.view==='journal')paintDirectory();
    updateSnapshotCount();
    window.dispatchEvent(new Event('workspace-data-changed'));workspaceSearch.refresh();
  }
  for(const source of data.journals){
    const journal=catalog.get(source.key),change=coverChanges.get(source.key);
    const cover=change?.sequence>coverVersion?change.cover:source.cover_detail;
    if(!journal)continue;
    const changed=journal.cover_detail?.state!==cover?.state || journal.cover_detail?.sha256!==cover?.sha256;
    journal.cover_detail=cover;
    if(changed)wake();
  }
  if(data.issues.length)allfoldUI.notice(data.issues.join(' · '));
  return data;
}
async function refreshWorkspace(selection) {
  const work=paperUpdates.synchronize(selection);
  explicitSync=work;syncNavigation();
  try{return await work;}
  finally{if(explicitSync===work){explicitSync=undefined;syncNavigation();}}
}
window.addEventListener('business-workspace-context',()=>{
  catalogStructure=null;catalogGroups=[];
  allfoldUI.resetWorkspace();paperStore.clear();decisionPending=false;explicitSync=undefined;
  covers.clear();coverChanges.clear();
  bodyRequests.clear();
  paperTools.pending=false;if($('paper-tools-dialog').open)$('paper-tools-dialog').close();
  closeListReader(true);clearInspectionPanel();
  paragraphLayout?.clear();paperMetadata.open=false;
  for(const id of ['view-paper-title','view-paper-id','paper-position','paper-authors','paper-date','paper-source','paper-identifiers','paper-indexed-terms','paper-providers','paper-doi','paper-abstract'])$(id).replaceChildren();
  window.allfoldPaperDates.render(null,$('paper-dates'),$('paper-date-evidence'));
  $('paper-doi').removeAttribute('href');delete $('paper-detail').dataset.paperId;
  $('paper-metadata-summary').textContent='Infos';
  Object.assign(paperTools,{paperId:null,fields:null,loading:false,error:'',needsReload:false,resetRevision:null,inputTarget:null,
    generation:paperTools.generation+1});
  catalog.clear();paperLocations.clear();paperRows.clear();
  flatMemberIds.downloaded=flatMemberIds.trash=null;
  for(const status of Object.keys(memberJournals)){memberJournals[status].clear();memberCounts[status]=0;}
  logicalGroups=[];shelves=[];rows=[];
  inspection.time=inspection.target=0;inspection.completionPending=false;state.pendingPaper=null;state.view='empty';
  applyInspectionTiming();
  if(shelfReallocationPending)applyShelfCapacity();
  for(const list of lists.values())list.remove();lists.clear();
  $('journal-view').hidden=true;$('journal-view').inert=true;
  $('selected-view').classList.remove('inspecting');
  filePanel.hidden=true;document.querySelector('.collection').hidden=true;
  completionSurface.dispose();updateSnapshotCount();renderReadingControls();wake();
  window.dispatchEvent(new Event('workspace-data-changed'));
});
// Only the selected case retains decoded files. Retries share successful or
// pending files within that selection; rails and layout are common to all cases.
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
        shared('array-layout.json',json),file('array-clear.webp'),file('array-frost.webp'),
        Promise.all(railNames.map(async name=>[name,await shared(`assets/rail/rail-${name}.png`)]))]);
    },install([meta,rail,layout,clear,frost,rails]){
      journalMeta=meta;railMeta=rail;arrayLayout=layout;arrayClear=clear;arrayFrost=frost;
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
  inspectionFrames=[];hitAreas.length=0;selectedCoverQuad=[];
  fadedSprites.clear();
  ctx.clearRect(0,0,canvas.width,canvas.height);
  refreshArrayControls();presentArtwork();
}
function presentArtwork(){
  if(!state.businessReady || !arrayActive())return;
  // Inspection also draws its shelf during the lift and return.
  const selection=artwork;
  const resource=state.view==='journal' && selection.array.status==='ready'?selection.inspection:selection.array;
  const status=$('load-status');
  status.hidden=resource.status==='ready';
  if(resource.status==='failed'){
    const retry=button('重试',`重新载入 ${resource.label}`,()=>{
      resource.status='idle';presentArtwork();
    });
    status.replaceChildren(`${resource.label} 图像载入失败。 `,retry);
  }else if(!status.hidden)status.textContent=`正在载入 ${resource.label} 图像…`;
  if(waitingForInspection())status.append(' ',button('返回 ARRAY','返回 ARRAY',back));
  filePanel.inert=state.view==='journal' || !journalMeta;
  collectionControls.inert=state.view==='journal' || !journalMeta;
  if(resource.status!=='idle')return;
  resource.status='loading';
  resource.read().then(data=>{
    if(selection!==artwork)return;
    resource.install(data);
    resource.status='ready';
    presentArtwork();
    if(arrayActive()){
      if(resource===selection.array)resizeArray();
      syncNavigation();wake();
    }
  },()=>{
    if(selection!==artwork)return;
    resource.status='failed';presentArtwork();
  });
}
let loadingWorkspace;
function load() {
  return loadingWorkspace ||= loadWorkspace().finally(()=>{loadingWorkspace=null;});
}
async function loadWorkspace() {
  try {
    await paperUpdates.initialize();
  }catch(error){$('load-status').textContent=`读取失败：${error.message}`;allfoldUI.notice(error.message);}
}
function workspaceReady() {
  if(state.businessReady)return;
  state.businessReady=true;
  if(window.allfoldUIPreferences.arrayDisabled())window.workspaceReader.setLayout('list');
  $('load-status').hidden=true;resize();wake();
  window.dispatchEvent(new Event('workspace-ready'));
  presentArtwork();
}
let arrayScrollPosition=0;
function leaveArrayReview() {
  if(state.view!=='journal') return;

  inspection.target=inspection.time=0;finishReturn();
}
function closeListReader(snapshot=false) {
  if(!snapshot && (decisionPending || paperToolsBusy()))return false;
  if(readerContext){
    paragraphLayout?.clear();
    readerContext=null;state.pendingPaper=null;
    window.allfoldPaperDates.render(null,$('paper-dates'),$('paper-date-evidence'));
    $('paper-detail').prepend(paperMetadata);
    $('paper-detail').prepend(paperTitle);
    paperMetadata.open=false;
    paperNavigation.hidden=false;
    reviewPanel.prepend(paperNavigation);
    $('journal-view').append(reviewPanel);
    decisionHost.append(...decisionButtons);
    $('list-decision-tools').hidden=true;
  }
  return true;
}
window.workspaceReader={
  available:()=>state.businessReady && !decisionPending && !paperToolsBusy() && !$('run-view').open &&
    (['selected','empty'].includes(state.view) || (state.view==='journal' && inspection.target &&
      (inspection.time===inspection.duration || waitingForInspection()))),
  busy:()=>decisionPending || paperToolsBusy(),
  ready:()=>state.businessReady,
  ids:memberIds,
  entry:paperEntry,
  candidateJournals:()=>sortedJournals('candidates'),
  setLayout(layout) {
    if(!['array','list'].includes(layout) || (layout==='array' && window.allfoldUIPreferences.arrayDisabled()) || !this.available())return false;
    leaveArrayReview();
    if(!closeListReader())return false;
    $('selected-view').dataset.workspaceLayout=layout;
    $('list-view').hidden=$('list-view').inert=layout!=='list';
    for(const node of document.querySelectorAll('#selected-view > .collection, #selected-view > .file-panel, #selected-view > #array-empty'))node.inert=layout==='list';
    if(layout==='list'){
      $('selected-view').style.removeProperty('height');
      clearInspectionPanel();
    }else {
      document.querySelector('.collection').hidden=!shelves.length;
      $('array-empty').hidden=Boolean(shelves.length);
      filePanel.hidden=!shelves.length;filePanel.inert=false;
      if(shelves.length)updateJournal();
      $('mode-label').textContent='ARRAY / '+(shelves.length?'BROWSE':'COMPLETE');
      presentArtwork();resize();wake();
    }
    syncNavigation();return true;
  },
  suspend() {renderReadingControls();},
  openReader(id,status,filter) {
    const location=paperLocations.get(id);
    if(this.busy() || !listActive() || location?.status!==status || (status==='candidates' && location.journal.key!==filter))return false;

    clearInspectionPanel();
    if(!readerContext)paperMetadata.open=false;
    readerContext={status,filter};state.pendingPaper=id;
    $('list-reader-body').append(reviewPanel);
    $('list-paper-heading').append(paperTitle);
    $(status==='candidates'?'list-candidate-infos':'list-file-infos').append(paperMetadata);
    $('paper-abstract-heading').append(paperNavigation);
    paperNavigation.hidden=false;
    $('list-decision-tools').hidden=false;
    $('list-decision-tools').append(...decisionButtons);
    renderPaper();wake();return true;
  },
  closeReader:closeListReader,
};
new ResizeObserver(()=>{if(readerContext && listActive()) fillAbstractPlaceholder();}).observe($('list-reader'));
window.workspaceRun={
  available:()=>state.businessReady && !decisionPending && !paperToolsBusy() && !window.uiRun?.active() &&
    (inspection.time===0 || inspection.time===inspection.duration),
  selection:()=>({issn:selectedJournal()?.key,scroll:lists.get(selectedJournal()?.key)?.scrollTop || 0}),
  prepare:()=>paperUpdates.drain(),
};
function searchPaper({paper,journal}) {
  return {id:paper.id,name:displayTitle(paper),detail:journal.name,keywords:paper.external_ids.doi};
}
workspaceSearch.register('papers',{
  label:'Paper',
  *items(){
    for(const status of ['candidates','downloaded','trash'])
      for(const entry of visibleEntries(status))yield searchPaper(entry);
  },
  get(id){const entry=paperEntry(id);return entry?searchPaper(entry):null;},
  select:item=>window.workspaceList?.openPaper(item.id),
});
const paperUpdates=window.createPaperUpdates({
  async sync(selection,signal){
    const epoch=allfoldUI.workspaceEpoch,version=coverSequence;
    const data=await allfoldUI.workspace({signal});
    const applied=applySnapshot(data,selection,version,epoch);
    if(applied)workspaceReady();
    return applied;
  },
  apply:applyPaperResponse,
  report:error=>allfoldUI.notice(error.message),
});
window.uiWorkspace={
  refresh:async selection=>{
    if(state.businessReady)return refreshWorkspace(selection);
    await load();if(!state.businessReady)throw new Error($('load-status').textContent);
  },
  ready:()=>state.businessReady,
};
window.addEventListener('pagehide',event=>{
  stopInspectionReplay();
  if(!event.persisted)paragraphLayout?.destroy();
});
window.workspaceNavigation.register('workspace',{
  canNavigate:()=>!navigationBusy(),
  canEnter:()=>state.businessReady,
  leave:()=>{
    paragraphLayout?.suspend();
    window.workspaceList?.leave();
    renderReadingControls();
    arrayScrollPosition=lists.get(selectedJournal()?.key)?.scrollTop || 0;
  },
  enter:()=>{
    paragraphLayout?.resume();
    if(listActive()){window.workspaceList?.enter();return;}
    $('mode-label').textContent='ARRAY / '+(state.view==='journal'?'JOURNAL':shelves.length?'BROWSE':'COMPLETE');
    presentArtwork();resize({preserveDirectory:true});const list=lists.get(selectedJournal()?.key);
    if(list)list.scrollTop=arrayScrollPosition;
    wake();
  },
});
load();
