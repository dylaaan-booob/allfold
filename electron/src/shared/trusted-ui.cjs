'use strict';
function isMainUIDocument(event,hostWindow,origin) {
  if(event.sender!==hostWindow.webContents || !event.senderFrame || event.senderFrame!==event.sender.mainFrame)return false;
  try {
    const url=new URL(event.senderFrame.url);
    return url.origin===origin && url.pathname==='/' && !url.username && !url.password;
  }catch{return false;}
}
module.exports={isMainUIDocument};
