'use strict';

// RhinE archive.js shelf allocation and geometry, adapted to a central DOM viewport.
// MIT, Copyright (c) 2026 the Audio Archive authors. See SOURCES.md.
const arrayScene=(()=>{
  const clamp=(value,min,max)=>Math.max(min,Math.min(value,max));

  function buildShelves(groups,min,max) {
    if(!Number.isSafeInteger(min) || !Number.isSafeInteger(max) || min<1 || min>max)
      throw new RangeError('Invalid shelf slots');
    const shelves=[];
    let shelf;
    for(const {name,journals} of groups){
      const size=journals.length;
      if(!size)continue;
      const segments=[];
      let start=0;
      function place(count) {
        const segment={name,part:0,parts:0};
        shelf.journals.push(...journals.slice(start,start+count));
        shelf.segments.push(segment);
        shelf.slots=Math.max(min,shelf.journals.length);
        segments.push(segment);
        start+=count;
      }
      if(shelf && shelf.journals.length+size<=max)place(size);
      else {
        if(shelf && shelf.journals.length<min)place(min-shelf.journals.length);
        const remaining=size-start,count=Math.ceil(remaining/max);
        for(let part=0;part<count;part++){
          shelf={journals:[],segments:[],slots:0};
          shelves.push(shelf);
          place(Math.floor(remaining/count)+Number(part<remaining%count));
        }
      }
      segments.forEach((segment,i)=>{segment.part=i+1;segment.parts=segments.length;});
    }
    return shelves;
  }

  function viewportStart({wide,count},total,selected,previous) {
    if(!wide)return selected;
    const end=Math.max(0,total-count);
    return clamp(clamp(previous,selected-count+1,selected),0,end);
  }

  function geometry(width,height,meta,polygon,values,scale,longest,total) {
    const {axes,array:{origin}}=meta;
    const {caseScale,casePitch,shelfPitch,originX,originBottom,selectedLift,shoulderLift}=values;
    const wide=width>2*height;
    const x=width*originX,y=height-Math.min(originBottom,height*.5);
    const left=Math.min(...polygon.map(p=>p[0]))-origin[0];
    const right=Math.max(...polygon.map(p=>p[0]))-origin[0];
    const top=Math.min(...polygon.map(p=>p[1]))-origin[1]+(selectedLift+.68*shoulderLift)*axes.z[1];
    const bottom=Math.max(...polygon.map(p=>p[1]))-origin[1];
    const preferred=caseScale*clamp(Math.min(width/936,height/731),1,1.6);
    const fit=Math.min(wide?width*.9/(right-left):Math.min(x/-left,(width-x)/right),
      (y-Math.min(16,y*.15))/-top,(height-y)/Math.max(1,bottom));
    const k=Math.max(Number.EPSILON,Math.min(preferred*scale/100,fit));
    const baseK=Math.max(Number.EPSILON,Math.min(preferred,fit));
    const slotDx=axes.y[0]*k*casePitch, slotDy=-axes.y[1]*k*casePitch;
    const pad=Math.min(48,width*.06),topPad=Math.min(48,y*.15);
    const frame={wide,width,height,k,baseK,x,y,slotDx,slotDy,count:4,pad,topPad,
      rowDx:axes.x[0]*k*shelfPitch,rowDy:axes.x[1]*k*shelfPitch,
      caseRight:right*k,caseTop:top*k};
    if(!wide)return frame;

    // Plan for the longest rail, limited by the number of slots the height
    // can show. Longer rails continue through the same per-shelf scroll.
    const usableWidth=width-2*pad;
    const railEnds=(right-left)*k+2*slotDx;
    const along=Math.max(0,Math.min(longest-1,
      Math.floor((y+frame.caseTop-topPad)/slotDy),
      Math.floor((usableWidth-railEnds)/slotDx)));
    const span=Math.min(usableWidth,railEnds+along*slotDx);
    // A changed shelf pitch can make the ordinary spacing narrow. Keep wide
    // rows far enough apart that a case's face can sit alongside its neighbour.
    const pitch=Math.max(frame.rowDx,(right-left)*k);
    const capacity=Math.max(1,Math.floor((usableWidth-span)/pitch)+1);
    const count=Math.max(1,Math.min(total,capacity));
    const used=total>=capacity && count>1?usableWidth:span+(count-1)*pitch;
    frame.count=count;
    frame.x=(width+used)/2-right*k-(along+1)*slotDx;
    frame.rowDx=count>1?(used-span)/(count-1):pitch;
    frame.rowDy=Math.min(frame.rowDy,Math.max(0,y+frame.caseTop-topPad-along*slotDy)/Math.max(1,count-1));
    return frame;
  }

  function visibleSlots(frame,position,slots) {
    const {width,x,y,rowDx,rowDy,caseRight,caseTop,slotDx,slotDy,pad,topPad}=frame;
    const across=(width-pad-x+position*rowDx-caseRight)/slotDx;
    const above=(y-position*rowDy+caseTop-topPad)/slotDy;
    return clamp(Math.floor(Math.min(across,above))+1,1,slots);
  }

  function scrollTarget(index,slots,visible,previous) {
    const limit=Math.max(0,slots-visible),start=clamp(previous,0,limit);
    if(index>=start && index<start+visible)return start;
    return clamp(index-Math.min(4,visible-1),0,limit);
  }

  return Object.freeze({buildShelves,geometry,viewportStart,visibleSlots,scrollTarget});
})();
