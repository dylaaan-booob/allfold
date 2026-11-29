'use strict';
const {randomBytes}=require('node:crypto');
const {BrowserFailure}=require('../browser/browser-errors.cjs');
const {checkCanceled,waitFor}=require('../browser/browser-task.cjs');

async function verifyLocalBodyAssociation(current,send,{signal}={}) {
  const stage='attachment';
  if(current.action!=='local_paper_body')throw new BrowserFailure(stage,'document_changed');
  const invocation=current.controller.signal;
  const signals=[invocation,signal].filter(Boolean);
  const stop=AbortSignal.any(signals);
  checkCanceled(stop,stage);
  if(current.authority)throw new BrowserFailure(stage,'document_changed');
  const checkId=randomBytes(16).toString('hex');
  try {
    const allowed=await waitFor(()=>new Promise(resolve=>{
      current.authority={checkId,resolve};
      try {send({type:'verify_recovery_authority',id:current.id,action:current.action,
        check_id:checkId,data:{}});}
      catch (_) {resolve(false);}
    }),stop,Infinity,stage,'recovery_authority');
    checkCanceled(stop,stage);
    if(!allowed)throw new BrowserFailure(stage,'document_changed');
  } finally {
    current.authority=null;
  }
}

function settleLocalBodyAssociation(current,message) {
  const pending=current?.action==='local_paper_body'?current.authority:null;
  if(pending?.checkId===message.check_id)pending.resolve(message.data?.allowed===true);
}

module.exports={verifyLocalBodyAssociation,settleLocalBodyAssociation};
