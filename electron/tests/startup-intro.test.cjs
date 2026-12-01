'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),path=require('node:path');
const runFixture=require('./fixture-process.cjs');

test('startup plays one continuous timeline and releases its resources on finish, skip or failure',{timeout:45000},async t=>{
  const {stdout}=await runFixture(t,require('electron'),[path.join(__dirname,'startup-intro.fixture.cjs')],{
    env:{...process.env,ELECTRON_RUN_AS_NODE:''},
  });
  assert.match(stdout,/STARTUP LIFECYCLE PASS/);
});
