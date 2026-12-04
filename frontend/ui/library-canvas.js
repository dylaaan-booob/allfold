'use strict';

// Canvas drawing and motion primitives for the Library.
const libraryCanvas=(()=>{
  const mix=(a,b,t)=>a+(b-a)*t;
  const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
  const easeInOut=t=>t<.5?4*t*t*t:1-(-2*t+2)**3/2;
  const spring=(x=0,w=16)=>({x,v:0,to:x,w});
  function snap(s){s.x=s.to;s.v=0;}
  function stepSpring(s,dt,reducedMotion){
    if(reducedMotion){snap(s);return false;}
    const a=s.w*s.w*(s.to-s.x)-2*s.w*s.v;
    s.v+=a*dt;s.x+=s.v*dt;
    if(Math.abs(s.to-s.x)<.01 && Math.abs(s.v)<.05){snap(s);return false;}
    return true;
  }
  function surface(width,height){
    const image=document.createElement('canvas');
    image.width=width;image.height=height;
    return image;
  }
  const transformedQuad=(q,ox,oy,k)=>q.map(([x,y])=>[ox+x*k,oy+y*k]);
  function quadImage(ctx,image,q,ox,oy,k,alpha=1){
    ctx.save();ctx.globalAlpha*=alpha;
    ctx.transform((q[1][0]-q[0][0])*k/image.width,(q[1][1]-q[0][1])*k/image.width,
      (q[3][0]-q[0][0])*k/image.height,(q[3][1]-q[0][1])*k/image.height,ox+q[0][0]*k,oy+q[0][1]*k);
    ctx.drawImage(image,0,0);ctx.restore();
  }
  function polygonPath(ctx,points){
    ctx.beginPath();
    points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));
    ctx.closePath();
  }
  function cornerMarks(ctx,quad,color,alpha=1){
    ctx.save();ctx.globalAlpha*=alpha;ctx.fillStyle=color;
    quad.forEach(([x,y])=>ctx.fillRect(x-2.5,y-2.5,5,5));ctx.restore();
  }
  function sourceIdentity(source) {
    if(source.issn)return {value:source.issn,label:'ISSN'};
    if(source.eissn)return {value:source.eissn,label:'eISSN'};
    if(source.sourceId)return {value:source.sourceId,label:'OpenAlex'};
    return {value:source.sourceType || '',label:''};
  }
  const font=(appearance,role,size,weight=400)=>`${weight} ${appearance.sizes[size]}px ${appearance.fonts[role]}`;
  function spine(ctx,q,ox,oy,k,identity,appearance,paper,ink){
    ctx.save();
    ctx.transform((q[1][0]-q[0][0])*k/100,(q[1][1]-q[0][1])*k/100,
      (q[3][0]-q[0][0])*k/60,(q[3][1]-q[0][1])*k/60,ox+q[0][0]*k,oy+q[0][1]*k);
    ctx.fillStyle=paper??appearance.colors.panel;ctx.fillRect(3,2,94,56);
    ctx.fillStyle=ink??appearance.colors.fg;ctx.font=font(appearance,'ui','label',500);
    ctx.fillText(identity.label,8,21,84);
    ctx.font=font(appearance,'mono','body');ctx.fillText(identity.value,8,48,84);
    ctx.restore();
  }
  // GRID, Source File, Crop and ARRAY use original image pixels.
  function coverCrop(width,height,crop){
    const size=Math.min(width,height);
    return crop || {x:(width-size)/2,y:(height-size)/2,size};
  }
  function coverPainter(ctx){
    const blend=surface(256,256),g=blend.getContext('2d');
    return function paintCover({image,blur},quad,x,y,k,clear,tint,color){
      if(!tint && (clear===0 || clear===1)){
        quadImage(ctx,clear?image:blur,quad,x,y,k);
        return;
      }
      g.globalAlpha=1;g.drawImage(clear===1?image:blur,0,0,256,256);
      if(clear>0 && clear<1){g.globalAlpha=clear;g.drawImage(image,0,0,256,256);}
      if(tint){g.globalAlpha=tint;g.fillStyle=color;g.fillRect(0,0,256,256);}
      quadImage(ctx,blend,quad,x,y,k);
    };
  }
  return Object.freeze({mix,clamp,easeInOut,spring,snap,stepSpring,surface,transformedQuad,quadImage,
    polygonPath,cornerMarks,sourceIdentity,font,spine,coverCrop,coverPainter});
})();
