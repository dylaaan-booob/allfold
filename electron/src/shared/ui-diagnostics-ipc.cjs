'use strict';
const {ui_exception_fields:fields}=require('../../../src/allfold/diagnostic_schema.json');
const {isMainUIDocument}=require('./trusted-ui.cjs');
const {logUIException}=require('./logging.cjs');

function installUIDiagnosticsIPC({ipcMain,hostWindow,origin}) {
  function receive(event,wire) {
    try {
      if(!isMainUIDocument(event,hostWindow,origin) || !wire || typeof wire!=='object' || Array.isArray(wire))return;
      const report={};
      for(const [key,value] of Object.entries(wire)){
        if(!Object.hasOwn(fields,key))return;
        const choices=fields[key].enum;
        if(choices && !(Number.isSafeInteger(value) && value>=0 && value<choices.length))return;
        report[key]=choices?choices[value]:value;
      }
      logUIException(report);
    }catch{ /* Reporting is best effort even if the frame disappears or the sink fails. */ }
  }
  ipcMain.on('ui:exception',receive);
  return ()=>ipcMain.removeListener('ui:exception',receive);
}
module.exports={installUIDiagnosticsIPC};
