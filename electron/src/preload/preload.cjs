'use strict';
const {contextBridge, ipcRenderer} = require('electron');
// The sandbox bridge accepts only these numeric enum indexes, dimensions, positions and motion flag.
const uiFields=new Set(['ui_category','ui_error_type','ui_script','ui_line','ui_column','ui_view','ui_layout',
  'ui_palette','ui_mode','ui_reduced_motion','ui_viewport_width','ui_viewport_height']);
function reportUIException(report) {
  if(!report || typeof report!=='object' || Array.isArray(report))return;
  const safe={};
  for(const [key,value] of Object.entries(report)) {
    if(!uiFields.has(key))return;
    if(key==='ui_reduced_motion'?typeof value!=='boolean':!(Number.isSafeInteger(value) && value>=0 && value<=1000000))return;
    safe[key]=value;
  }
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
