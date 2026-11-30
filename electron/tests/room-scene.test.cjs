'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ui=path.resolve(__dirname,'../../frontend/ui');
const room=vm.runInNewContext(fs.readFileSync(path.join(ui,'room-scene.js'),'utf8')+'\nroomScene');
const root=path.join(ui,'assets/room');
const metadata=(scene,mode='light')=>JSON.parse(fs.readFileSync(path.join(root,scene,mode,'room.json')));
const close=(actual,expected)=>assert.ok(Math.abs(actual-expected)<.01,`${actual} != ${expected}`);

test('ROOM cover-fits its plate and uses the same camera for corners, hit hull and face fit',()=>{
  const meta=metadata('cream'),view=room.geometry(meta,896,720);
  close(view.scale,.455696);
  close(view.plate[0],-135.291);
  const [x,y]=view.project(0,0,4);
  close(x,174.866);close(y,468.912);
  const wide=room.geometry(meta,1200,720);
  close(wide.project(0,0,4)[0]-wide.left,(x-view.left)*wide.scale/view.scale);
  assert.equal(view.project(...meta.camera.pos),null);
  assert.equal(view.box(...meta.camera.pos),null);
  const {corners,points}=view.box(0,0,4);
  const hull=room.convexHull(points);
  assert.ok(hull.length>=4 && hull.length<=8);
  for(const [,face] of room.faces){
    const source=meta.levels[1].fit,map=room.fit(source,corners,face);
    for(const key of face){
      const [x,y]=room.mapPoint(map,source[key]);
      close(x,corners[key][0]);close(y,corners[key][1]);
    }
  }
});

test('ROOM chooses distance levels by ratio and interpolates nearby nodes across position',()=>{
  const frost=metadata('cream'),glass=metadata('glass'),white=metadata('white-l2'),blackout=metadata('blackout-l1');
  for(const scene of [frost,glass]){
    assert.equal(room.levelIndex(scene.levels,40.4),1,'The logarithmic midpoint is below the linear midpoint');
    assert.equal(room.levelIndex(scene.levels,100),5);
    assert.equal(room.lightNodes(scene,room.nodeIndex(scene.nodes),0,0).length,0);
    assert.ok(room.tint(scene,0,8,46)>room.tint(scene,0,0,46));
  }
  for(const scene of [white,blackout]){
    const index=room.nodeIndex(scene.nodes);
    const weights=room.lightNodes(scene,index,scene.dx*.5,-scene.dy*2);
    assert.deepEqual(Array.from(weights,({sprite,weight})=>[sprite.s,sprite.p,weight]),
      [[0,0,.25],[0,4,.25],[1,0,.25],[1,4,.25]]);
    const corner=room.lightNodes(scene,index,0,0);
    assert.deepEqual(Array.from(corner,({sprite,weight})=>[sprite.s,sprite.p,weight]),[[0,0,1]]);
    assert.equal(room.tint(scene,0,8,46),room.tint(scene,0,0,46));
  }
});

test('dark ROOM node lights keep their authored fog while distant haze stops at the ROOM limit',()=>{
  for(const scene of ['white-l3','blackout-l1']){
    const meta=metadata(scene,'dark'),fog=room.tint(meta,30,18,140);
    close(fog,.97);
    close(room.hazeTint(fog,1),.9);
  }
  close(room.hazeTint(0,.5),.175);
});

test('every shipped scene has exactly its authored ROOM, front and optional lighting layers',()=>{
  const scenes=['blackout-l1','blackout-l5','blackout-l6','cream','glass','white-l2','white-l3','white-l5'];
  assert.deepEqual(fs.readdirSync(root).sort(),scenes);
  let optionalLayers=0;
  for(const scene of scenes){
    assert.deepEqual(fs.readdirSync(path.join(root,scene)).sort(),['dark','light']);
    for(const mode of ['light','dark']){
      const dir=path.join(root,scene,mode),meta=metadata(scene,mode);
      const inspection=JSON.parse(fs.readFileSync(path.join(dir,'inspect.json')));
      assert.equal(inspection.inspect.length,1);
      assert.equal(inspection.inspect[0].cover.length,4);
      assert.ok(inspection.inspect_ppu>0 && inspection.inspect[0].crop.every(Number.isFinite));
      assert.deepEqual([meta.wave.h,meta.wave.r,meta.wave.c,meta.wave.pick],[2.4,7,1.3,1.6]);
      const expected=new Set(['plate.jpg','preview.jpg','room.json','sel.webp','inspect.json','inspect-00.webp']);
      if(meta.valley)expected.add('valley.webp');
      const sprites=meta.levels.map((sprite,index)=>['rest-L'+index,sprite]);
      if(scene.includes('-')){
        assert.equal(meta.nodes.length,83);
        sprites.push(...meta.nodes.map(node=>[`node-${node.s}_${node.p}`,node]));
      }
      for(const [prefix,sprite] of sprites){
        for(const [face] of [...room.faces,['haze']]){
          const layer=face==='haze'?sprite.haze:sprite.layers[face];
          if(!layer){optionalLayers++;continue;}
          assert.ok(layer.off.every(Number.isFinite) && layer.size.every(value=>value>0));
          expected.add(`${prefix}-${face}.webp`);
        }
      }
      assert.deepEqual(fs.readdirSync(dir).sort(),[...expected].sort(),`${scene}/${mode}`);
    }
  }
  assert.ok(optionalLayers>0);
});
