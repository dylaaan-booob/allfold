'use strict';

// One artwork interface for the Style Hero, ARRAY and Inspection.
const caseArtwork=(()=>{
  const root='assets/cases/';
  const maskRevision='rhine-2.4.1';
  const customCache=new Map();

  async function loadImage(url) {
    const image=new Image();
    image.src=url;
    await image.decode();
    return image;
  }
  async function loadJSON(url) {
    const response=await fetch(url);
    if(!response.ok)throw Error(`${url}: ${response.status}`);
    return response.json();
  }
  function memoize(files,key,read) {
    if(!files.has(key))files.set(key,read().catch(error=>{
      files.delete(key);
      throw error;
    }));
    return files.get(key);
  }
  function generate(recipe,names,signal) {
    return new Promise((resolve,reject)=>{
      if(signal.aborted){reject(signal.reason);return;}
      const worker=new Worker('custom-case-worker.js');
      function finish() {
        signal.removeEventListener('abort',abort);
        worker.terminate();
      }
      function abort() {finish();reject(signal.reason);}
      signal.addEventListener('abort',abort,{once:true});
      worker.onmessage=({data})=>{
        finish();
        if(data.error)reject(Error(data.error));
        else resolve(data.images);
      };
      worker.onerror=event=>{finish();reject(Error(event.message || 'Custom case generation failed'));};
      worker.postMessage({recipe,names});
    });
  }
  function customStage(recipe,key,names) {
    const id=JSON.stringify([maskRevision,recipe.base,recipe.accent,recipe.pattern]);
    let entry=customCache.get(id);
    if(!entry)entry={files:new Map(),controller:new AbortController()};
    customCache.delete(id);
    customCache.set(id,entry);
    if(customCache.size>8){
      const oldest=customCache.keys().next().value;
      customCache.get(oldest).controller.abort();
      customCache.delete(oldest);
    }
    return memoize(entry.files,key,()=>generate(recipe,names,entry.controller.signal));
  }

  function selection(id,recipe) {
    const custom=id==='custom',base=root+(custom?'white':id)+'/';
    const files=new Map();
    const file=(name,read=loadImage)=>memoize(files,name,()=>read(base+name));
    const shelf=['array-clear','array-frost'];
    return {
      hero(attempt=0){
        return custom?customStage(recipe,'hero',['hero']).then(([hero])=>hero):
          base+'hero.webp'+(attempt?'?retry='+attempt:'');
      },
      async array(){
        const [meta,images]=await Promise.all([file('case.json',loadJSON),custom?
          customStage(recipe,'array',shelf):Promise.all(shelf.map(name=>file(name+'.webp')))]);
        return {meta,images};
      },
      inspection(meta,signal){
        const names=meta.inspect.map((_,i)=>'inspect-'+String(i).padStart(2,'0'));
        // Inspection frames are owned by the active ARRAY selection.
        if(custom)return generate(recipe,names,signal);
        return Promise.all(names.map(name=>file(name+'.webp')));
      },
    };
  }
  return Object.freeze({selection,loadImage,loadJSON});
})();
