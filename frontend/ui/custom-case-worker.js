'use strict';

// RhinE customcase.js mask layers, adapted to sRGB image data.
// MIT, Copyright (c) 2026 the Audio Archive authors. See SOURCES.md.
const artRoot='assets/cases/';
const whiteReference=.92;
const channels=['stripes','blocks','band'];

async function load(url) {
  const response=await fetch(artRoot+url);
  if(!response.ok)throw Error(`Custom case artwork: ${response.status}`);
  return createImageBitmap(await response.blob(),{colorSpaceConversion:'none'});
}
async function pixels(url) {
  const bitmap=await load(url);
  const {width,height}=bitmap;
  const canvas=new OffscreenCanvas(width,height);
  const graphics=canvas.getContext('2d',{willReadFrequently:true});
  try {
    graphics.drawImage(bitmap,0,0);
    return {canvas,graphics,image:graphics.getImageData(0,0,width,height)};
  } finally {
    bitmap.close();
  }
}
function multiplier(hex) {
  return [1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/(255*whiteReference));
}

self.onmessage=async ({data:{recipe,names}})=>{
  const images=[];
  try {
    const base=multiplier(recipe.base),accent=multiplier(recipe.accent);
    const pattern=channels.indexOf(recipe.pattern);
    let maskName,m1,m2;
    for(const name of names){
      const {canvas,graphics,image}=await pixels('white/'+name+'.webp');
      const mask=name==='array-frost'?'array-clear':name;
      if(mask!==maskName){
        const layers=await Promise.all([pixels('custom-masks/'+mask+'-m1.webp'),
          pattern<0?null:pixels('custom-masks/'+mask+'-m2.webp')]);
        m1=layers[0].image;
        m2=layers[1]?.image;
        maskName=mask;
      }
      if([m1,m2].some(layer=>layer && (layer.width!==image.width || layer.height!==image.height)))
        throw Error('Custom case mask dimensions differ from WHITE');
      const {data}=image;
      for(let i=0;i<data.length;i+=4){
        if(!data[i+3])continue;
        const body=m1.data[i]/255,detail=m1.data[i+1]/255,original=m1.data[i+2]/255;
        const design=m2?m2.data[i+pattern]/255:0;
        for(let c=0;c<3;c++){
          const white=data[i+c],pigment=Math.min(255,white*accent[c]);
          let value=white+(Math.min(255,white*base[c])-white)*body;
          value+=(pigment-value)*detail;
          value+=(pigment-value)*design;
          data[i+c]=value+(white-value)*original;
        }
      }
      // The source alpha is authoritative along the translucent shell edges.
      graphics.putImageData(image,0,0);
      images.push(name==='hero'?await canvas.convertToBlob():canvas.transferToImageBitmap());
    }
    self.postMessage({images},images.filter(image=>image instanceof ImageBitmap));
  } catch (error) {
    self.postMessage({error:error.message});
  }
};
