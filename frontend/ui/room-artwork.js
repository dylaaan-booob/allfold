'use strict';

const roomArtwork=(()=>{
  const root=(scene,mode)=>`assets/room/${scene}/${mode}/`;
  const preview=(scene,mode)=>root(scene,mode)+'preview.jpg';
  const softLimit=64*1024*1024,concurrency=8;

  function selection(scene,mode,wake){
    const base=root(scene,mode),owner=new AbortController();
    const files=new Map();
    let needed=new Set(),attempt=0,running=0,bytes=0,failed=false;
    const retryUrl=name=>base+name+(attempt?'?retry='+attempt:'');
    function read(name,load=caseArtwork.loadImage){
      const signal=AbortSignal.any([owner.signal,AbortSignal.timeout(12000)]);
      return load(retryUrl(name),signal);
    }
    function beginFrame(){needed=new Set();}
    function layer(name){
      if(!files.has(name))files.set(name,{name,state:'queued'});
      const file=files.get(name);
      needed.add(file);
      return file;
    }
    function sample(prefix,meta,hasFaces,hasHaze){
      const layers=[];
      if(hasHaze && meta.haze)layers.push('haze');
      if(hasFaces)for(const [face] of roomScene.faces)if(meta.layers[face])layers.push(face);
      const images={};
      let complete=true;
      for(const face of layers){
        const file=layer(`${prefix}-${face}.webp`);
        if(file.image)images[face]=file.image;
        else complete=false;
      }
      return {meta,images,complete};
    }
    function pump(){
      if(owner.signal.aborted)return;
      for(const file of needed){
        if(running>=concurrency)break;
        if(file.state!=='queued')continue;
        file.state='loading';
        running++;
        read(file.name).then(image=>{
          if(owner.signal.aborted)return;
          Object.assign(file,{image,state:'ready',bytes:image.width*image.height*4});
          bytes+=file.bytes;
        },()=>{
          if(!owner.signal.aborted)file.state='failed';
        }).finally(()=>{
          running--;
          if(owner.signal.aborted)return;
          wake();
          pump();
        });
      }
    }
    function endFrame(){
      // Retain the visible samples and only a bounded working set offscreen.
      // The pinned scene itself bounds the visible set even in a large window.
      for(const [name,file] of files){
        if(needed.has(file))continue;
        if(file.state==='queued' || (file.image && bytes>softLimit)){
          files.delete(name);
          bytes-=file.bytes??0;
        }
      }
      failed=[...needed].some(file=>file.state==='failed');
      pump();
    }
    return {
      scene,mode,beginFrame,sample,endFrame,
      get failed(){return failed;},
      retry(){
        attempt++;
        for(const file of files.values())if(file.state==='failed')file.state='queued';
        failed=false;
      },
      async browse(){
        const [meta,plate,selected]=await Promise.all([
          read('room.json',caseArtwork.loadJSON),read('plate.jpg'),read('sel.webp'),
        ]);
        return {meta,plate,selected};
      },
      valley(){return layer('valley.webp').image;},
      async inspection(){
        const [meta,image]=await Promise.all([read('inspect.json',caseArtwork.loadJSON),read('inspect-00.webp')]);
        return {meta,image};
      },
      dispose(){owner.abort();files.clear();needed.clear();},
    };
  }
  return Object.freeze({preview,selection});
})();
