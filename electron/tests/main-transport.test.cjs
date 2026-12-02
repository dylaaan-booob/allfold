'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {EventEmitter}=require('node:events');
const source=fs.readFileSync(path.join(__dirname,'../src/main.cjs'),'utf8');
test('authenticated bridge ready installs saved detail level before manual browser activity',async()=>{
  const levels=[],messages=[];
  class Socket extends EventEmitter {
    constructor(url){super();this.url=url;Socket.current=this;}
    addEventListener(...args){this.on(...args);}
    close(){throw Error('unexpected close');}
  }
  const context=vm.createContext({WebSocket:Socket,base:'http://127.0.0.1:18767',token:'fixture',bridgeReady:false,
    diagnosticsStatus:()=>({available:true,incomplete:false,write_failures:0}),
    setLogLevel:value=>levels.push(value),send:value=>messages.push(value)});
  vm.runInContext(source.slice(source.indexOf('async function connect('),source.indexOf('async function main(')),context);
  const connecting=context.connect();
  assert.equal(Socket.current.url,'ws://127.0.0.1:18767/api/electron/ws');
  Socket.current.emit('open');
  assert.equal(messages[0].type,'hello');assert.equal(messages[0].token,'fixture');
  assert.equal(messages[0].diagnostics_status?.available,true);
  Socket.current.emit('message',{data:JSON.stringify({type:'ready',log_level:'warn'})});await connecting;
  assert.deepEqual(levels,['warn']);assert.equal(context.bridgeReady,true);
});
test('unexpected Python startup exit persists its safe event before HTTP readiness',async()=>{
  const child=new EventEmitter();child.stdout=new EventEmitter();child.stderr=new EventEmitter();child.exitCode=null;
  const logs=[],processArgs=[],context=vm.createContext({path,ROOT:'/isolated',fs:{existsSync:()=>true},
    spawn:(_python,args)=>{processArgs.push(...args);return child;},
    process:{env:{},stderr:{write(){}}},setTimeout,clearTimeout,
    token:'fixture',exiting:false,base:undefined,stopOperations(){},readyToExit:false,dispatchCloudflare:{drained(){}},
    dialog:{showErrorBox(){throw Error('existing startup error UI must remain deferred');}},
    app:{quit(){throw Error('existing startup quit remains deferred');}},log:(level,event,details)=>logs.push({level,event,...details})});
  vm.runInContext(source.slice(source.indexOf('async function startPython('),source.indexOf('async function connect(')),context);
  const protectedPaths=['/isolated/个人资料','/isolated/browser state','/isolated/logs','/elsewhere/diagnostics'];
  const starting=context.startPython('/isolated/config.yaml','',protectedPaths);child.emit('exit',1,null);
  await assert.rejects(starting,/Python exited during startup/);
  assert.deepEqual(processArgs,['-u','-m','allfold.web.electron_server','/isolated/config.yaml',...protectedPaths]);
  assert.deepEqual(logs,[{level:'error',event:'python_exited',exit_code:1}]);assert.equal(context.readyToExit,true);
});
