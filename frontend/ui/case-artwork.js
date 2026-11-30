'use strict';

// One artwork interface for the Style Hero, ARRAY and Inspection.
const caseArtwork=(()=>{
  const root='assets/cases/';
  const maskRevision='rhine-2.4.1';
  const customCache=new Map(),customJobs=new Map(),queued=[];
  const railFiles=new Map();
  let activeJobs=0;

  async function loadImage(url,signal) {
    signal?.throwIfAborted();
    const image=new Image();
    const abort=()=>image.removeAttribute('src');
    signal?.addEventListener('abort',abort,{once:true});
    image.src=url;
    try{
      await image.decode();
      return image;
    }finally{signal?.removeEventListener('abort',abort);}
  }
  async function loadJSON(url,signal) {
    const response=await fetch(url,{signal});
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
      if(signal?.aborted){reject(signal.reason);return;}
      const worker=new Worker('custom-case-worker.js');
      function finish() {
        signal?.removeEventListener('abort',abort);
        worker.terminate();
      }
      function abort() {finish();reject(signal.reason);}
      signal?.addEventListener('abort',abort,{once:true});
      worker.onmessage=({data})=>{
        finish();
        if(data.error)reject(Error(data.error));
        else resolve(data.images);
      };
      worker.onerror=event=>{finish();reject(Error(event.message || 'Custom case generation failed'));};
      worker.postMessage({recipe,names});
    });
  }
  function startBasicJob() {
    if(activeJobs>=3 || !queued.length)return;
    const {recipe,names,resolve,reject}=queued.shift();
    activeJobs++;
    generate(recipe,names).then(resolve,reject).finally(()=>{
      activeJobs--;
      startBasicJob();
    });
  }
  function customStage(recipe,key,names) {
    const id=JSON.stringify([maskRevision,recipe.base,recipe.accent,recipe.pattern,key]);
    if(customCache.has(id)){
      const images=customCache.get(id);
      customCache.delete(id);
      customCache.set(id,images);
      return Promise.resolve(images);
    }
    if(!customJobs.has(id)){
      // Scroll and preview requests share work. Only finished results are
      // evictable, and at most three basic jobs decode artwork at once.
      const result=new Promise((resolve,reject)=>{
        queued.push({recipe,names,resolve,reject});
        startBasicJob();
      }).then(images=>{
        customCache.set(id,images);
        if(customCache.size>12)customCache.delete(customCache.keys().next().value);
        return images;
      }).finally(()=>customJobs.delete(id));
      customJobs.set(id,result);
    }
    return customJobs.get(id);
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
  async function rails() {
    const file=(name,read=loadImage)=>memoize(railFiles,name,()=>read('assets/rail/'+name));
    const [meta,images]=await Promise.all([file('rail.json',loadJSON),
      Promise.all(['front','mid','back'].map(async end=>[end,await file(`rail-${end}.png`)]))]);
    return {meta,images:Object.fromEntries(images)};
  }
  return Object.freeze({selection,loadImage,loadJSON,rails});
})();
