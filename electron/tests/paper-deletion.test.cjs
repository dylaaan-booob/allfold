'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {randomUUID}=require('node:crypto');
const {trashPaperDirectory}=require('../src/workflows/paper-deletion.cjs');

function fixture(t){
  const root=fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()),'allfold-delete-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const paper=randomUUID(),documents=path.join(root,'Documents'),disposal=path.join(documents,'.paper-deletion');
  const slot=path.join(disposal,paper),original=path.join(documents,paper);
  for(const directory of [documents,original,disposal,slot])fs.mkdirSync(directory,{mode:0o700});
  const identify=directory=>{
    const {dev,ino}=fs.lstatSync(directory,{bigint:true});
    return [String(dev),String(ino)];
  };
  const [device,inode]=identify(original);
  const target=path.join(slot,`${paper}.${device}-${inode}`);
  fs.renameSync(original,target);
  return {root,target,capability:{workspace_root:root,repository_id:randomUUID(),paper_id:paper,
    directories:[root,documents,disposal,slot,target].map(identify)}};
}

test('native Paper Trash accepts the confirmed UUID directory from its private slot',async t=>{
  const {root,target,capability}=fixture(t);
  const trash=path.join(root,'fake-trash');
  const shell={async trashItem(requested){fs.renameSync(requested,trash);}};
  assert.deepEqual(await trashPaperDirectory(capability,{shell}),{ok:true});
  assert.equal(fs.existsSync(target),false);
  assert.equal(fs.existsSync(trash),true);
});

test('native Paper Trash refuses a substituted directory or symlink before calling the system',async t=>{
  const {root,target,capability}=fixture(t);
  const sentinel=path.join(root,'sentinel');
  fs.renameSync(target,sentinel);
  fs.mkdirSync(target);
  let called=false;
  const shell={async trashItem(){called=true;}};
  assert.deepEqual(await trashPaperDirectory(capability,{shell}),{ok:false});
  fs.rmdirSync(target);
  fs.symlinkSync(sentinel,target,'dir');
  assert.deepEqual(await trashPaperDirectory(capability,{shell}),{ok:false});
  assert.equal(called,false);
  assert.equal(fs.existsSync(sentinel),true);
});
