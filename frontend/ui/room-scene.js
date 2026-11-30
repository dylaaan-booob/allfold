'use strict';

// RhinE 2.4.1 room.js camera, lighting samples and shelf fades.
// MIT, Copyright (c) 2026 the Audio Archive authors. See SOURCES.md.
const roomScene=(()=>{
  const clamp=(n,min=0,max=1)=>Math.max(min,Math.min(max,n));
  const front=2,behind=6,fill=9,slots=[-70,60],endGap=1.5;
  const hazeLimit=.9;
  const faces=[['side','ADC'],['top','ABD'],['front','ABC']];
  const rowAlpha=position=>clamp((fill+1-position)/2)*clamp(front+1+position);
  const endFade=slot=>clamp((slot-slots[0])/12);
  const haze=position=>{
    const t=clamp((position-1.5)/2);
    return t*t*(3-2*t);
  };
  const swell=(slot,position,{waveHeight,waveAlong,waveAcross})=>
    waveHeight*Math.exp(-((slot/waveAlong)**2)-((position/waveAcross)**2));

  function convexHull(points){
    const half=ordered=>{
      const hull=[];
      for(const point of ordered){
        while(hull.length>=2){
          const [a,b]=hull.slice(-2);
          if((b[0]-a[0])*(point[1]-a[1])-(b[1]-a[1])*(point[0]-a[0])>0)break;
          hull.pop();
        }
        hull.push(point);
      }
      return hull.slice(0,-1);
    };
    const sorted=points.slice().sort((a,b)=>a[0]-b[0] || a[1]-b[1]);
    return [...half(sorted),...half(sorted.reverse())];
  }

  function geometry(meta,width,height){
    const [pw,ph]=meta.size,{camera}=meta;
    const scale=Math.max(width/pw,height/ph),left=(width-pw*scale)/2,top=(height-ph*scale)/2;
    const cx=width/2,cy=height/2,focal=camera.f*scale;
    const dot=(axis,x,y,z)=>axis[0]*x+axis[1]*y+axis[2]*z;
    const depth=(x,y,z)=>dot(camera.fwd,x-camera.pos[0],y-camera.pos[1],z-camera.pos[2]);
    function project(x,y,z){
      const tx=x-camera.pos[0],ty=y-camera.pos[1],tz=z-camera.pos[2],d=dot(camera.fwd,tx,ty,tz);
      if(d<1)return null;
      return [cx+focal*dot(camera.right,tx,ty,tz)/d,cy-focal*dot(camera.up,tx,ty,tz)/d];
    }
    function box(x,y,z){
      const [hx,hy,h]=meta.box;
      const near=x-hx,far=x+hx,front=y-hy,back=y+hy,upper=z+h;
      const A=project(near,front,upper),B=project(far,front,upper);
      const C=project(near,front,z),D=project(near,back,upper);
      const points=[A,B,C,D,project(far,front,z),project(far,back,z),project(far,back,upper),project(near,back,z)];
      if(points.some(point=>!point))return null;
      const xs=points.map(point=>point[0]),ys=points.map(point=>point[1]);
      const left=Math.min(...xs),top=Math.min(...ys),right=Math.max(...xs),bottom=Math.max(...ys);
      if(left>width || top>height || right<0 || bottom<0)return null;
      return {corners:{A,B,C,D},points,left,top,right,bottom};
    }
    function cover(x,y,z){
      const [x0,z0,x1,z1,offset]=meta.cover;
      return [[x0,z1],[x1,z1],[x1,z0],[x0,z0]].map(([dx,dz])=>project(x+dx,y+offset,z+dz));
    }
    return {width,height,scale,left,top,depth,project,box,cover,plate:[left,top,pw*scale,ph*scale]};
  }

  // Map three authored pixels onto three projected box corners. Offsets and
  // sizes always live in the authored plane, even when the raster is smaller.
  function fit(source,target,face){
    const [p,q,r]=[...face].map(key=>source[key]);
    const [P,Q,R]=[...face].map(key=>target[key]);
    const ux=q[0]-p[0],uy=q[1]-p[1],vx=r[0]-p[0],vy=r[1]-p[1],det=ux*vy-vx*uy;
    const Ux=Q[0]-P[0],Uy=Q[1]-P[1],Vx=R[0]-P[0],Vy=R[1]-P[1];
    const a=(Ux*vy-Vx*uy)/det,b=(Uy*vy-Vy*uy)/det,c=(Vx*ux-Ux*vx)/det,d=(Vy*ux-Uy*vx)/det;
    return [a,b,c,d,P[0]-a*p[0]-c*p[1],P[1]-b*p[0]-d*p[1]];
  }
  const mapPoint=([a,b,c,d,e,f],[x,y])=>[a*x+c*y+e,b*x+d*y+f];

  function levelIndex(levels,depth){
    let nearest=0,gap=Infinity;
    levels.forEach((level,index)=>{
      const distance=Math.abs(Math.log(level.depth/depth));
      if(distance<gap){nearest=index;gap=distance;}
    });
    return nearest;
  }

  function nodeIndex(nodes=[]){
    const rows=new Map();
    for(const node of nodes){
      if(!rows.has(node.s))rows.set(node.s,[]);
      rows.get(node.s).push(node);
    }
    for(const row of rows.values())row.sort((a,b)=>a.p-b.p);
    return {rows,positions:[...rows.keys()].sort((a,b)=>a-b)};
  }
  function lightNodes(meta,{rows,positions},x,y){
    if(!positions.length)return [];
    const shelf=clamp(x/meta.dx,positions[0],positions.at(-1)),slot=-y/meta.dy;
    const first=Math.floor(shelf),across=shelf-first,samples=[];
    for(const [position,weight] of [[first,1-across],[first+1,across]]){
      const row=rows.get(position);
      if(!row || weight<.02)continue;
      let i=0;
      while(i<row.length-1 && row[i+1].p<=slot)i++;
      const a=row[i],b=row[i+1],along=b?clamp((slot-a.p)/(b.p-a.p)):0;
      if(weight*(1-along)>=.02)samples.push({sprite:a,weight:weight*(1-along)});
      if(weight*along>=.02)samples.push({sprite:b,weight:weight*along});
    }
    const sum=samples.reduce((total,sample)=>total+sample.weight,0);
    for(const sample of samples)sample.weight/=sum;
    return samples.sort((a,b)=>b.weight-a.weight);
  }

  function tint(meta,x,y,depth){
    const lit=Boolean(meta.nodes?.length);
    const {start,depth:range,amount,veil=0}=lit?meta.fog:{start:24,depth:55,amount:hazeLimit};
    const fog=veil+clamp((depth-start)/range)**2*((lit?amount:1)-veil);
    const light=lit?1:.25+.75*Math.exp(-((Math.hypot(x,y)/9)**2));
    return clamp(1-(1-fog)*light,0,amount);
  }
  const hazeTint=(tint,haze)=>Math.min(hazeLimit,tint+(1-tint)*.35*haze);

  return Object.freeze({front,behind,fill,slots,endGap,faces,rowAlpha,endFade,haze,swell,
    geometry,convexHull,fit,mapPoint,levelIndex,nodeIndex,lightNodes,tint,hazeTint});
})();
