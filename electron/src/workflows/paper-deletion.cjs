'use strict';
const fs=require('node:fs');
const path=require('node:path');

const UUID=/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
const pair=value=>Array.isArray(value) && value.length===2 &&
  value.every(number=>typeof number==='string' && /^(0|[1-9][0-9]{0,19})$/.test(number));
const matches=(info,expected)=>info.isDirectory() && String(info.dev)===expected[0] && String(info.ino)===expected[1];

// This operation is available only on the authenticated Python bridge. Python
// supplies identities for a Paper it already moved into its private UUID slot.
async function trashPaperDirectory(data,{shell,signal}){
  const {workspace_root:root,repository_id:repositoryId,paper_id:paperId,directories}=data || {};
  if(typeof paperId!=='string' || !UUID.test(paperId) || typeof repositoryId!=='string' || !UUID.test(repositoryId)
    || typeof root!=='string' || !path.isAbsolute(root) || path.resolve(root)!==root || root===path.parse(root).root
    || directories?.length!==5 || !Array.isArray(directories) || !directories.every(pair))return {ok:false};
  const handles=[];
  const identities=[];
  function pin(name,expected,{privateDirectory=false}={}){
    const descriptor=fs.openSync(name,fs.constants.O_RDONLY | fs.constants.O_DIRECTORY | fs.constants.O_NOFOLLOW);
    handles.push(descriptor);
    const info=fs.fstatSync(descriptor,{bigint:true});
    const actual=[String(info.dev),String(info.ino)];
    if(!matches(info,expected || actual))throw Error('directory-changed');
    if(privateDirectory && (info.uid!==BigInt(process.getuid()) || (info.mode & 0o777n)!==0o700n))
      throw Error('disposal-directory-unsafe');
    identities.push([name,actual]);
  }
  let disposed=false,closed=true;
  try{
    const volume=path.parse(root).root;
    let directory=volume;
    pin(directory);
    for(const part of root.slice(volume.length).split(path.sep).filter(Boolean)){
      directory=path.join(directory,part);
      pin(directory,directory===root?directories[0]:undefined);
    }
    const [device,inode]=directories[4];
    const parts=['Documents','.paper-deletion',paperId,`${paperId}.${device}-${inode}`];
    for(const [index,part] of parts.entries()){
      directory=path.join(directory,part);
      pin(directory,directories[index+1],{privateDirectory:index===1 || index===2});
    }
    for(const [name,expected] of identities){
      if(!matches(fs.lstatSync(name,{bigint:true}),expected))throw Error('directory-changed');
    }
    if(!signal?.aborted){
      await shell.trashItem(directory);
      disposed=true;
    }
  }catch(_){}
  finally{
    for(const descriptor of handles.reverse()){
      try{fs.closeSync(descriptor);}catch(_){closed=false;}
    }
  }
  return {ok:disposed && closed};
}

module.exports={trashPaperDirectory};
