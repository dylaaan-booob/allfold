'use strict';
const {contextBridge, ipcRenderer} = require('electron');
// A sandboxed preload cannot require local JSON. The contract test checks these IPC bounds against the schema.
const uiBounds=Object.freeze({
  ui_category:[0,2],ui_error_type:[0,8],ui_script:[0,46],
  ui_line:[1,1000000],ui_column:[1,1000000],ui_view:[0,5],ui_layout:[0,3],
  ui_palette:[0,8],ui_mode:[0,1],ui_viewport_width:[0,32768],ui_viewport_height:[0,32768],
});
const listLayout=0,workspaceView=0,libraryView=2;
function reportUIException(report) {
  if(!report || typeof report!=='object' || Array.isArray(report))return;
  const safe={};
  for(const [key,value] of Object.entries(report)) {
    if(key==='ui_reduced_motion') {
      if(typeof value!=='boolean')return;
    } else {
      if(!Object.hasOwn(uiBounds,key))return;
      const [minimum,maximum]=uiBounds[key];
      if(!Number.isSafeInteger(value) || value<minimum || value>maximum)return;
    }
    safe[key]=value;
  }
  if(safe.ui_category===undefined || safe.ui_error_type===undefined)return;
  if(safe.ui_line!==undefined && safe.ui_script===undefined)return;
  if(safe.ui_column!==undefined && safe.ui_line===undefined)return;
  const layoutMatchesView=safe.ui_view===libraryView || (safe.ui_view===workspaceView && safe.ui_layout===listLayout);
  if(safe.ui_layout!==undefined && !layoutMatchesView)return;
  ipcRenderer.send('ui:exception',safe);
}
const subscribe=(channel,callback)=>{
  const listener=(_event,value)=>callback(value);
  ipcRenderer.on(channel,listener);return ()=>ipcRenderer.removeListener(channel,listener);
};
contextBridge.exposeInMainWorld('allfoldDesktop', Object.freeze({
  reportUIException,
  showBrowser: () => ipcRenderer.invoke('browser:show'),
  browserState: () => ipcRenderer.invoke('browser:state'),
  browserCommand: value => ipcRenderer.invoke('browser:command',value),
  setBrowserPresentation: value => ipcRenderer.invoke('browser:presentation',value),
  onBrowserState: callback => subscribe('browser:state',callback),
  onBrowserPresentation: callback => subscribe('browser:presentation',callback),
  onBrowserLayout: callback => subscribe('browser:layout',callback),
  casStatus: () => ipcRenderer.invoke('cas:status'),
}));
