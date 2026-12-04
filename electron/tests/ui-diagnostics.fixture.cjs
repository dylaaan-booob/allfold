'use strict';
// Exercise the built renderer and production sandbox bridge against a disposable main process transport.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {EventEmitter}=require('node:events');
const {installUIDiagnosticsIPC}=require('../src/shared/ui-diagnostics-ipc.cjs');
const origin='http://127.0.0.1:18767';
class ErrorEvent {
  constructor(fields){Object.assign(this,fields);}
}
function fixture() {
  const ipcMain=new EventEmitter(),contents={mainFrame:{url:origin+'/'}};
  const sender={sender:contents,senderFrame:contents.mainFrame};
  const dispose=installUIDiagnosticsIPC({ipcMain,hostWindow:{webContents:contents},origin});
  function renderer(options={}, {libraryPapers=false}={}) {
    const packets=[],listeners=new Map();
    const window={location:{origin},innerWidth:1280,innerHeight:720,
      addEventListener:(type,fn)=>listeners.set(type,fn)};
    const document={getElementById:id=>id==='library-papers-view'?{hidden:!libraryPapers}:null,
      querySelector:()=>({dataset:{layout:'array'}})};
    const ipcRenderer={send:(channel,data)=>{
      packets.push(structuredClone(data));ipcMain.emit(channel,sender,data);
    }};
    const contextBridge={exposeInMainWorld:(key,value)=>{window[key]=value;}};
    const source=file=>fs.readFileSync(path.join(__dirname,file),'utf8');
    vm.runInNewContext(source('../src/preload/preload.cjs'),{require:()=>({contextBridge,ipcRenderer})});
    Object.assign(window,options);
    vm.runInNewContext(source('../../src/allfold/web/static/ui/ui-diagnostics.js'),{window,document,Error,ErrorEvent});
    return {window,packets,emit:(type,event)=>listeners.get(type)?.(event)};
  }
  return {renderer,ipcMain,contents,sender,dispose};
}
module.exports={fixture,ErrorEvent,origin};
