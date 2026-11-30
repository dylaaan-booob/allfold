'use strict';

// Serialize only fixture state; evaluating this observer never starts an operation.
function rendererDiagnostics() {
  const element=id=>document.getElementById(id);
  const bridge=window.workspaceReader;
  const paperIds=bridge?{
    candidates:bridge.candidateJournals().flatMap(journal=>bridge.ids('candidates',journal.key)),
    downloaded:bridge.ids('downloaded'),trash:bridge.ids('trash'),
  }:null;
  const dialog=id=>{
    const node=element(id);
    return node?{open:node.open,hidden:node.hidden,visibility:getComputedStyle(node).visibility}:null;
  };
  return {
    workspace:window.workspaceNavigation?.current(),
    layout:element('selected-view')?.dataset.workspaceLayout,
    documentFocused:document.hasFocus(),activeElement:document.activeElement?.id,
    workspaceReady:window.uiWorkspace?.ready(),
    workspaceBusy:bridge?.busy(),workspaceAvailable:bridge?.available(),
    navigationDisabled:Object.fromEntries(['workspace','workflows','journals','settings'].map(page=>[page,element(page+'-open')?.disabled])),
    runAvailable:window.workspaceRun?.available(),
    runActive:window.uiRun?.active(),runDialog:dialog('run-view'),
    runCancelDisabled:element('run-cancel')?.disabled,
    paperIds,
    readerPaperId:element('paper-detail')?.dataset.paperId,
    browserVisible:window.allfoldWorkbench?.visible(),
    nativeBody:element('browser-body')?.getBoundingClientRect().toJSON(),
    notice:element('app-notice-summary')?.textContent,
  };
}

async function fixtureDiagnostics(win,browser,{workspaceReads,requests}) {
  let renderer;
  try {
    renderer=await win.webContents.executeJavaScript(`(${rendererDiagnostics.toString()})()`);
  }catch(error){renderer={unavailable:error.message};}
  const presentation=browser?.presentation;
  return {
    renderer,workspaceReads,recentRequests:requests.slice(-12).map(request=>request.route),
    native:{visible:presentation?.visible,suspended:presentation?.suspended,
      sequence:presentation?.sequence,bounds:presentation?.bounds,
      selected:presentation?.selected?.id,mounted:presentation?.mounted?.id},
  };
}

module.exports={fixtureDiagnostics};
