'use strict';
const {BrowserFailure}=require('./browser-errors.cjs');
const {checkCanceled,scheduleDeadline,timeoutFailure}=require('./browser-task.cjs');
const USER_PAGE_LIMIT=16;
function pageLimits(value={global_limit:16,service_limit:4}) {
  const user=value?.user_limit ?? USER_PAGE_LIMIT;
  if(!Number.isSafeInteger(value?.global_limit) || value.global_limit<4
    || !Number.isSafeInteger(value?.service_limit) || value.service_limit<3
    || !Number.isSafeInteger(user) || user<1)
    throw Error('Invalid Browser page limits');
  return Object.freeze({global_limit:value.global_limit,service_limit:value.service_limit,user_limit:user});
}
// Reservations and physical resources share both dimensions. A reservation never creates a WebContents.
class PageBudget {
  constructor(limits) {this.limits=pageLimits(limits);this.reservations=new Set();this.claims=new Set();this.queue=[];this.closed=false;}
  usage(bucket,user=false) {
    let total=0,scoped=0;
    for(const claim of this.claims)if(claim.user===user){total++;if(claim.bucket===bucket)scoped++;}
    for(const ticket of this.reservations)if(ticket.user===user){total+=ticket.remaining;if(ticket.bucket===bucket)scoped+=ticket.remaining;}
    return {total,scoped};
  }
  tryAcquire(owner,bucket,count=1,user=false) {
    if(this.closed)throw new BrowserFailure('navigation','canceled');
    const used=this.usage(bucket,user);
    if(user?used.total+count>this.limits.user_limit:
      used.total+count>this.limits.global_limit || used.scoped+count>this.limits.service_limit)return null;
    return this.reserve(owner,bucket,count,user);
  }
  reserve(owner,bucket,count,user) {
    const ticket={owner,bucket,user,remaining:count,revoked:false};
    ticket.split=()=>{
      if(ticket.revoked || this.closed)throw new BrowserFailure('navigation','canceled');
      if(!ticket.remaining)throw new BrowserFailure('navigation','page_capacity');
      ticket.remaining--;if(!ticket.remaining)this.reservations.delete(ticket);
      // Transfer one reserved unit without changing either count.
      return this.reserve(owner,bucket,1,user);
    };
    ticket.take=()=>{
      if(ticket.revoked || this.closed)throw new BrowserFailure('navigation','canceled');
      if(!ticket.remaining)throw new BrowserFailure('navigation','page_capacity');
      ticket.remaining--;if(!ticket.remaining)this.reservations.delete(ticket);
      const claim={owner,bucket,user};this.claims.add(claim);
      claim.release=()=>{if(this.claims.delete(claim)){this.drain();this.onBlocked?.();}};
      return claim;
    };
    ticket.release=()=>{ticket.remaining=0;ticket.revoked=true;this.reservations.delete(ticket);this.drain();this.onBlocked?.();};
    this.reservations.add(ticket);return ticket;
  }
  acquire(owner,bucket,{count=1,user=false,signal,deadline=Infinity,validate=()=>{}}={}) {
    checkCanceled(signal);validate();
    if(Date.now()>=deadline)return Promise.reject(timeoutFailure('navigation','page_admission'));
    const ticket=this.tryAcquire(owner,bucket,count,user);if(ticket)return Promise.resolve(ticket);
    return new Promise((resolve,reject)=>{
      const entry={owner,bucket,count,user,validate,signal,deadline,resolve,reject};
      const remove=()=>{const index=this.queue.indexOf(entry);if(index>=0)this.queue.splice(index,1);entry.clearDeadline();signal?.removeEventListener('abort',entry.abort);};
      entry.finish=(error,ticket)=>{remove();error?reject(error):resolve(ticket);};
      entry.abort=()=>{try{checkCanceled(signal);}catch(error){entry.finish(error);}};
      entry.clearDeadline=scheduleDeadline(deadline,()=>entry.finish(timeoutFailure('navigation','page_admission')));
      signal?.addEventListener('abort',entry.abort,{once:true});this.queue.push(entry);this.onBlocked?.();
      if(signal?.aborted)entry.abort();
    });
  }
  drain() {
    for(const entry of [...this.queue]) {
      try {
        if(this.closed)throw new BrowserFailure('navigation','canceled');
        checkCanceled(entry.signal);entry.validate();
        if(Date.now()>=entry.deadline)throw timeoutFailure('navigation','page_admission');
        const ticket=this.tryAcquire(entry.owner,entry.bucket,entry.count,entry.user);
        if(ticket)entry.finish(null,ticket);
      }catch(error){entry.finish(error);}
    }
  }
  releaseUnused(owner) {
    for(const ticket of [...this.reservations]) {
      if(ticket.owner===owner || owner && ticket.opener===owner)ticket.release();
    }
  }
  update(limits) {
    const next=pageLimits(limits);
    if(next.global_limit===this.limits.global_limit && next.service_limit===this.limits.service_limit
      && next.user_limit===this.limits.user_limit)return this.limits;
    // Existing grants belong to their owners through consumption or cleanup.
    // Only admission of new tickets uses the newly saved capacity.
    this.limits=next;this.drain();return this.limits;
  }
  stop() {this.closed=true;for(const ticket of [...this.reservations])ticket.release();this.drain();}
}
module.exports={PageBudget,pageLimits,USER_PAGE_LIMIT};
