'use strict';
const {app,BrowserWindow}=require('electron'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'allfold-intro-'));
const built=path.join(__dirname,'../../src/allfold/web/static/ui');
app.setPath('userData',path.join(temp,'profile'));
app.commandLine.appendSwitch('disable-background-networking');
app.on('window-all-closed',()=>{});

// The real startup module loads this scene through its production import boundary.
// Hold evaluation so cancel and failure can be delivered in a deterministic order.
const scene=`
window.sceneRequested=true;
await window.releaseModule.promise;
export function createIntroScene(stage){
  ++window.scenes;
  stage.append(document.createElement('svg'));
  if(window.failMount)throw new Error('fixture initialization failure');
  return time=>window.frameTimes.push(time);
}`;

// This module runs immediately before the shipped startup script in a fresh Document.
function setup(){
  const mode=new URLSearchParams(location.search).get('case');
  Object.assign(window,{frameTimes:[],scenes:0,faults:0,unhandled:0,subs:0,rafCount:0,activeFrames:new Map(),
    sceneRequested:false,failMount:mode==='mount-error',releaseModule:Promise.withResolvers()});
  window.allfoldUIDiagnostics={introFailure(){++window.faults;}};
  window.addEventListener('unhandledrejection',()=>++window.unhandled);
  window.requestAnimationFrame=callback=>{
    activeFrames.set(++window.rafCount,callback);
    return window.rafCount;
  };
  window.cancelAnimationFrame=id=>activeFrames.delete(id);
  Object.defineProperty(performance,'now',{value:()=>5000});
  window.step=elapsed=>{
    const callbacks=[...activeFrames.values()];
    activeFrames.clear();
    for(const callback of callbacks)callback(5000+elapsed);
  };
  const appearance=window.allfoldAppearance;
  window.allfoldAppearance={...appearance,get current(){return appearance.current;},subscribe(fn){
    ++window.subs;
    const off=appearance.subscribe(fn);
    return ()=>{--window.subs;off();};
  }};
  document.getElementById('queue').focus();
}

app.whenReady().then(async()=>{
  let win;
  try{
    const bootstrap=['ui-preferences.js','appearance.js','workspace-layout-model.js','visual-debug-state.js','ui-transitions.js'];
    for(const name of bootstrap)
      fs.copyFileSync(path.join(built,name),path.join(temp,name));
    fs.writeFileSync(path.join(temp,'startup-intro-app.js'),scene);
    fs.writeFileSync(path.join(temp,'setup.js'),'('+setup.toString()+')();');
    fs.writeFileSync(path.join(temp,'index.html'),`<!doctype html><meta charset=utf-8>
      <button id="queue">Workspace</button><p id="status">Loading</p>
      <script>
        localStorage.clear();
        const mode=new URLSearchParams(location.search).get('case');
        if(mode!=='reload')sessionStorage.clear();
        if(mode==='skip')localStorage.setItem('allfold.ui.skip-startup-intro','true');
        if(mode==='reduce')localStorage.setItem('allfold.ui.appearance',JSON.stringify({motion:'reduce'}));
        if(mode==='inspector'){
          localStorage.setItem('allfold.developer-mode','true');
          localStorage.setItem('allfold.developer-snapshot',JSON.stringify({version:2,overrides:{'appearance.motion':'reduce'}}));
        }
      </script>
      ${bootstrap.slice(0,-1).map(file=>`<script defer src="${file}"></script>`).join('')}
      <script defer src="setup.js"></script><script defer src="ui-transitions.js"></script>`);
    win=new BrowserWindow({show:false,webPreferences:{sandbox:true,contextIsolation:true,backgroundThrottling:false,partition:'startup-test'}});
    await win.loadURL('about:blank');
    const contents=win.webContents,js=code=>contents.executeJavaScript(code);
    contents.debugger.attach('1.3');
    const requests=[];
    contents.session.webRequest.onBeforeRequest((details,done)=>{
      requests.push(path.basename(new URL(details.url).pathname));
      done({cancel:!details.url.startsWith('file:')});
    });
    async function ready(predicate){
      for(let i=0;i<200;i++){
        if(await js(predicate))return;
        await new Promise(resolve=>setTimeout(resolve,10));
      }
      throw Error('Timed out waiting for '+predicate);
    }
    async function start(mode){
      requests.length=0;
      await contents.debugger.sendCommand('Emulation.setEmulatedMedia',{features:[{
        name:'prefers-reduced-motion',value:mode==='system-reduce'?'reduce':'no-preference',
      }]});
      await win.loadFile(path.join(temp,'index.html'),{query:{case:mode}});
      if(!['skip','reduce','system-reduce','inspector','reload'].includes(mode)){
        await ready('sceneRequested && !!document.querySelector("dialog:modal")');
        // Retain the fixture nodes to inspect their actual Chromium listeners after removal.
        await js("window.introNodes=[...document.querySelectorAll('dialog,dialog *')]; true");
      }
    }
    async function released({faults=0,saved=false,status='Loading'}={}){
      assert.deepEqual(await js(`({
        modals:document.querySelectorAll('dialog,svg').length,raf:activeFrames.size,subs,faults,unhandled,
        focus:document.activeElement.id,saved:allfoldUIPreferences.skipStartupIntro(),
        status:document.getElementById('status').textContent,
      })`),{modals:0,raf:0,subs:0,faults,unhandled:0,focus:'queue',saved,status});
      const {result,exceptionDetails}=await contents.debugger.sendCommand('Runtime.evaluate',{
        expression:`!getEventListeners(window).pagehide?.length &&
          (window.introNodes || []).every(node=>Object.keys(getEventListeners(node)).length===0)`,
        includeCommandLineAPI:true,returnByValue:true,
      });
      assert.equal(exceptionDetails,undefined);assert.equal(result.value,true,'all Intro listeners released');
    }
    for(const mode of ['inspector','skip','reduce','system-reduce']){
      await start(mode);
      assert.deepEqual(await js('[sceneRequested,scenes,rafCount]'),[false,0,0]);
      assert.deepEqual(new Set(requests),new Set(['index.html','setup.js',...bootstrap]),mode+' loaded an unexpected dedicated asset');
      await released({saved:mode==='skip'});
      // The preference and motion overrides are clear on the second document in this window.
      await start('reload');
      assert.ok(!requests.includes('startup-intro-app.js'),'a pre-skipped startup was replayed');
      await released();
    }
    await start('play');
    await js('releaseModule.resolve()');await ready('frameTimes.length===1');
    await js("allfoldAppearance.applyPreset('builtin:glass');step(1000);step(15000);step(20159)");
    assert.deepEqual(await js('frameTimes.map(time=>Math.round(time*1000))'),[1760,2760,16760,21919]);
    assert.equal(await js("!!document.querySelector('dialog:modal')"),true);
    await js('step(20160);step(40000)');
    assert.deepEqual(await js('[frameTimes.at(-1),frameTimes.length,scenes]'),[21.92,5,1]);
    await released();
    await start('reload');
    assert.ok(!requests.includes('startup-intro-app.js'),'a finished startup was replayed');
    await released();
    for(const mode of ['late-success','late-error']){
      await start(mode);
      // requestClose uses the native cancel event, the dialog's Escape path.
      await js("document.querySelector('dialog').requestClose()");
      await released();
      await js(mode==='late-success'?'releaseModule.resolve()':"releaseModule.reject(new Error('late fixture failure'))");
      // Observe completion of that same module evaluation, including a rejected import.
      await js("import('./startup-intro-app.js').then(()=>true,()=>false)");
      assert.deepEqual(await js('[scenes,rafCount,faults]'),[0,0,0]);
      await released();
    }
    for(const mode of ['skip-playing','reduce-playing']){
      await start(mode);await js('releaseModule.resolve()');await ready('activeFrames.size===1');
      await js(mode==='skip-playing'?"document.querySelector('dialog button').click()":"allfoldAppearance.setPreference('motion','reduce')");
      await js('step(20160)');assert.deepEqual(await js('frameTimes'),[1.76]);
      await released();
    }
    for(const mode of ['load-error','mount-error']){
      await start(mode);await js("document.getElementById('status').textContent='Workspace error'");
      await js(mode==='load-error'?"releaseModule.reject(new Error('load failure'))":'releaseModule.resolve()');
      await ready('faults===1');
      await released({faults:1,status:'Workspace error'});
    }
    console.log('STARTUP LIFECYCLE PASS');
  }catch(error){console.error(error);process.exitCode=1;}
  finally{win?.destroy();fs.rmSync(temp,{recursive:true,force:true});app.exit(process.exitCode||0);}
});
