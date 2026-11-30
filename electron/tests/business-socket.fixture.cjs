'use strict';

const {createHash}=require('node:crypto');

function attachBusinessSocket(server,token='fixture') {
  const sockets=new Map(),stream='fixture';
  let sequence=0,connections=0,context=0;
  function send(socket,body) {
    const payload=Buffer.from(JSON.stringify(body));
    let header;
    if(payload.length<126)header=Buffer.from([0x81,payload.length]);
    else {
      header=Buffer.from([0x81,126,0,0]);header.writeUInt16BE(payload.length,2);
    }
    socket.write(Buffer.concat([header,payload]));
  }
  server.on('upgrade',(request,socket,head)=>{
    const key=request.headers['sec-websocket-key'];
    if(request.url!=='/api/business/ws' || !key){socket.destroy();return;}
    const accept=createHash('sha1').update(key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
    socket.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: '+accept+'\r\n\r\n');
    sockets.set(socket,false);
    socket.on('close',()=>sockets.delete(socket));
    socket.on('error',()=>socket.destroy());
    let input=Buffer.alloc(0);
    function receive(chunk) {
      input=Buffer.concat([input,chunk]);
      while(input.length>=6) {
        // Fixture clients send a single short auth frame and a close control frame.
        const opcode=input[0]&15,length=input[1]&127,masked=input[1]&128;
        if(!masked || length>=126){socket.destroy();return;}
        if(input.length<6+length)return;
        const payload=Buffer.from(input.subarray(6,6+length));
        for(let i=0;i<payload.length;i++)payload[i]^=input[2+(i%4)];
        input=input.subarray(6+length);
        if(opcode===8){socket.end(Buffer.from([0x88,0]));return;}
        if(opcode!==1 || sockets.get(socket)){socket.destroy();return;}
        let auth;
        try{auth=JSON.parse(payload.toString());}catch{socket.destroy();return;}
        if(auth.type!=='auth' || auth.token!==token){socket.destroy();return;}
        sockets.set(socket,true);connections++;
        send(socket,{type:'ready',stream,context,sequence});
      }
    }
    socket.on('data',receive);
    if(head.length)receive(head);
  });
  return {
    bootstrap(res) {
      res.writeHead(200,{'Content-Type':'application/json'});
      res.end(JSON.stringify({token}));
    },
    change(...domains) {
      const frame={type:'changed',stream,context,sequence:++sequence,
        changes:domains.map(value=>typeof value==='string'?{domain:value}:value)};
      for(const [socket,ready] of sockets)if(ready)send(socket,frame);
    },
    overflow() {
      const frame={type:'resync',reason:'overflow',stream,context,sequence:++sequence};
      for(const [socket,ready] of sockets)if(ready)send(socket,frame);
    },
    advanceContext() {
      const frame={type:'resync',reason:'context',stream,context:++context,sequence:++sequence};
      for(const [socket,ready] of sockets)if(ready)send(socket,frame);
    },
    stamp:()=>stream+'.'+context,
    connections:()=>connections,
    disconnect() {for(const socket of sockets.keys())socket.destroy();},
  };
}
module.exports={attachBusinessSocket};
