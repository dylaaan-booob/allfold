'use strict';
(() => {
  const $=id=>document.getElementById('paper-deletion-'+id);
  const dialog=$('dialog'),form=$('form'),options=$('options'),submit=$('submit'),close=$('close');
  let active;

  function fileSize(bytes){
    const units=['B','KB','MB','GB','TB'];
    let unit=0;
    while(bytes>=1000 && unit<units.length-1){bytes/=1000;unit++;}
    return `${new Intl.NumberFormat(undefined,{maximumFractionDigits:1}).format(bytes)} ${units[unit]}`;
  }

  function hint(){
    $('hint').textContent=$('trash').checked
      ? 'Papers are deleted from Allfold. Their files remain in the system Trash until it is emptied.'
      : 'Papers are deleted from Allfold and their files are removed directly.';
  }

  async function open(repositoryId,workspaceId=null){
    if(dialog.open)return;
    if(!repositoryId){allfoldUI.notice('Create a Workspace to initialize the Repository.');return;}
    const operation={repositoryId,busy:false};
    active=operation;
    $('title').textContent=workspaceId?'Delete Workspace':'Delete Unreferenced Papers';
    $('summary').textContent='Checking deletion scope…';
    $('status').textContent='';
    $('trash').checked=true;
    close.textContent='Cancel';
    close.disabled=false;
    options.hidden=options.disabled=submit.disabled=true;
    hint();
    dialog.showModal();
    try {
      const plan=await allfoldUI.request('/api/papers/deletion/preview',{repository_id:repositoryId,workspace_id:workspaceId});
      if(active!==operation)return;
      if(!allfoldUI.isCurrentEnvelope(plan) || (plan.workspace?.id || null)!==workspaceId)
        throw Error('Repository changed. Reopen deletion to review the current scope.');
      const count=plan.paper_count;
      const affected=`${count.toLocaleString()} ${count===1?'Paper':'Papers'} · ${fileSize(plan.estimated_bytes)} estimated`;
      $('summary').textContent=plan.workspace?`“${plan.workspace.name}” and its research data · ${affected}`
        : count?affected:'There are no unreferenced Papers.';
      if(plan.unavailable_directories)
        $('status').textContent=`Could not inspect ${plan.unavailable_directories.toLocaleString()} managed directories. Their Papers will be retained.`;
      if(plan.workspace || count){
        operation.plan=plan;
        options.hidden=options.disabled=submit.disabled=false;
      }
    }catch(error){
      if(active!==operation)return;
      $('summary').textContent='';
      $('status').textContent=error.message;
    }
  }

  async function confirm(){
    const operation=active;
    if(!operation?.plan || operation.busy)return;
    const disposition=new FormData(form).get('disposition');
    const token=operation.plan.confirmation_token;
    operation.plan=undefined;
    operation.busy=true;
    options.disabled=submit.disabled=close.disabled=true;
    $('status').textContent='Deleting…';
    try{
      const result=await allfoldUI.request('/api/papers/deletion/confirm',{
        repository_id:operation.repositoryId,confirmation_token:token,disposition,
      });
      if(active!==operation)return;
      const count=result.deleted_paper_ids.length;
      const receipt=[result.workspace_deleted?'Workspace deleted.':'',`${count} ${count===1?'Paper':'Papers'} deleted.`].filter(Boolean).join(' ');
      if(result.failures.length){
        const details=[...new Set(result.failures.map(item=>item.message))].join(' ');
        $('status').textContent=`${receipt} ${result.failures.length} retained. ${details} Review Delete Unreferenced Papers in Settings → Data to retry.`;
      }else{
        dialog.close();
        allfoldUI.notice(receipt);
      }
    }catch(error){
      if(active===operation)$('status').textContent=error.message;
    }finally{
      if(active===operation){
        operation.busy=false;
        close.disabled=false;
        close.textContent='Close';
      }
    }
  }

  options.addEventListener('change',hint);
  form.addEventListener('submit',event=>{event.preventDefault();void confirm();});
  close.addEventListener('click',()=>{if(!active?.busy)dialog.close();});
  dialog.addEventListener('cancel',event=>{if(active?.busy)event.preventDefault();});
  dialog.addEventListener('close',()=>{if(!dialog.open)active=undefined;});
  window.addEventListener('business-workspace-context',()=>{if(dialog.open)dialog.close();});
  document.addEventListener('click',event=>{
    if(event.target.closest('#delete-unreferenced-papers'))void open(allfoldUI.repositoryId);
  });
  window.paperDeletion={open};
})();
