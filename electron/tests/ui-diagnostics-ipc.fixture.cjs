'use strict';
const {app,BrowserWindow,ipcMain}=require('electron');
const fs=require('node:fs'),http=require('node:http'),path=require('node:path');
const {createHash}=require('node:crypto');
const {once}=require('node:events');
const {initializeLogging}=require('../src/shared/logging.cjs');
const {installUIDiagnosticsIPC}=require('../src/shared/ui-diagnostics-ipc.cjs');
const {PRELOAD_DIR,PROJECT_ROOT}=require('../src/shared/paths.cjs');

const [temp,runtimeId,marker]=process.argv.slice(2);
const profile=path.join(temp,'profile');
app.setPath('userData',profile);
app.setPath('sessionData',profile);
app.setAppLogsPath(path.join(temp,'app-logs'));
app.commandLine.appendSwitch('disable-background-networking');
app.on('window-all-closed',()=>{});

app.whenReady().then(async()=>{
  const config=fs.realpathSync(path.join(temp,'fixture.yaml'));
  initializeLogging({root:path.join(temp,'logs'),runtimeId,scopeId:createHash('sha256').update(config).digest('hex')});
  const collector=fs.readFileSync(path.join(PROJECT_ROOT,'src/allfold/web/static/ui/ui-diagnostics.js'));
  const server=http.createServer((request,response)=>{
    if(request.url==='/'){
      response.writeHead(200,{'Content-Type':'text/html'});
      response.end('<!doctype html><script src="/static/ui/ui-diagnostics.js"></script>'+
        '<script>throw new TypeError('+JSON.stringify(marker)+')</script>');
    }else if(request.url==='/static/ui/ui-diagnostics.js'){
      response.writeHead(200,{'Content-Type':'text/javascript'});
      response.end(collector);
    }else{response.writeHead(404);response.end();}
  });
  let window;
  try{
    server.listen(0,'127.0.0.1');
    await once(server,'listening');
    const origin='http://127.0.0.1:'+server.address().port;
    window=new BrowserWindow({show:false,webPreferences:{
      preload:path.join(PRELOAD_DIR,'preload.cjs'),sandbox:true,contextIsolation:true,nodeIntegration:false,
    }});
    window.once('closed',installUIDiagnosticsIPC({ipcMain,hostWindow:window,origin}));
    // Wait for the real IPC turn, then let the parent inspect the logger's files after normal quit.
    await Promise.all([
      once(ipcMain,'ui:exception',{signal:AbortSignal.timeout(10000)}),
      window.loadURL(origin+'/'),
    ]);
  }finally{
    window?.close();
    if(server.listening)await new Promise(resolve=>server.close(resolve));
  }
  app.quit();
}).catch(error=>{console.error(error);app.exit(1);});
