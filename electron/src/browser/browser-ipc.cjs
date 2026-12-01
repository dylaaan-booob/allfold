'use strict';
const {isMainUIDocument}=require('../shared/trusted-ui.cjs');
function installBrowserIPC({ipcMain,hostWindow,origin,browser}) {
  const commands={
    'browser:show':()=>browser.show(),
    'browser:state':()=>browser.state(),
    'browser:command':value=>browser.command(value),
    'browser:presentation':value=>browser.setPresentation(value),
  };
  for(const [channel,handler]of Object.entries(commands))ipcMain.handle(channel,(event,value)=>{
    if(!isMainUIDocument(event,hostWindow,origin))throw Error('Untrusted Browser sender');
    return handler(value);
  });
  return ()=>{for(const channel of Object.keys(commands))ipcMain.removeHandler(channel);};
}
module.exports={installBrowserIPC};
