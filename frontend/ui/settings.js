// RhinE / RhineLabUI MIT adaptation; see SOURCES.md and licenses/.
import {mountLibrarySources} from './library-sources.js';
import {createAutosave} from './settings-autosave.js';
import {readImportChoices,renderImportRows} from './research-scope-import.js';
import {providerNames as providerDefaults} from './business-results.js';
import {resetImpact} from './history-view.js';
import {mountAppearance} from './appearance-panel.js';
import {mountLibraryNavigation} from './library-navigation.js';
const keyMask='••••••••',libraryPath='/api/ui/library';
const root=document.getElementById('configuration-workspace');
const markup=document.createElement('template');
markup.innerHTML=`<header class="s-header">
<div class="s-header-actions">
<span id="s-dirty" class="s-dirty">Saved baseline</span>
<button id="s-autosave-retry" class="s-button" hidden>Retry</button><button id="s-autosave-reconcile" class="s-button" hidden>Review saved state</button>
</div>
</header>
<p id="s-message" class="s-message" role="status" aria-live="polite" hidden>
</p>
<div class="s-content">
<section id="s-settings" class="s-panel workbench-layout" hidden aria-labelledby="settings-open">
<div class="s-settings-main">
<fieldset class="s-setting-group">
<legend>Application</legend>
<label class="s-setting-row" data-field="name">
<span class="s-setting-label">Application Name</span>
<input type="text" data-monitor="name" >
</label>
<label class="s-setting-row s-field-wide" data-field="workspace">
<span class="s-setting-label">Repository Path</span>
<input type="text" data-monitor="workspace" >
</label>
<label class="s-setting-row" data-field="log">
<span class="s-setting-label">Log Level</span>
<select data-monitor="log">
<option>DEBUG</option>
<option>INFO</option>
<option>WARNING</option>
<option>ERROR</option>
</select>
</label>
<p id="s-log-help" class="s-help s-field-wide">级别修改后重启应用生效；运行记录与关键结果始终保留。</p>
<label class="s-setting-row s-check s-field-wide">
<input id="s-skip-startup-intro" type="checkbox">
<span class="s-setting-label">跳过启动动画</span>
</label>
</fieldset>
<fieldset id="s-institution" class="s-setting-group" aria-label="Institution">
<label class="s-setting-row s-field-wide" data-field="institutionName">
<span class="s-setting-label">Institution</span>
<input id="s-institution-query" type="text" data-monitor="institutionName" autocomplete="off" placeholder="输入中文或英文名称后选择机构" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="s-institutions" aria-describedby="s-institution-help">
</label>
<div id="s-institution-popup" popover="manual"><div id="s-institutions" role="listbox" aria-label="机构搜索结果"></div><p id="s-institution-results" role="status"></p></div>
<label class="s-setting-row s-field-wide" data-field="idp">
<span class="s-setting-label">Public IdP Entity ID</span>
<input type="text" data-monitor="idp" readonly>
</label>
<label class="s-setting-row s-check s-field-wide" data-field="useShibboleth">
<input type="checkbox" data-monitor="useShibboleth">
<span class="s-setting-label">Preselect institution in CARSI Portal</span>
</label>
<label class="s-setting-row s-field-wide" data-field="productTenant">
<span class="s-setting-label">智通达 tenant</span>
<input type="text" data-monitor="productTenant" autocomplete="off">
</label>
<label class="s-setting-row s-field-wide" data-field="galeLocation">
<span class="s-setting-label">Gale Location ID</span>
<input type="text" data-monitor="galeLocation" autocomplete="off">
</label>
<label class="s-setting-row s-field-wide" data-field="institutionResource">
<span class="s-setting-label">龙源机构资源 URL</span>
<input type="text" data-monitor="institutionResource" autocomplete="off">
</label>
<p id="s-institution-help" class="s-help s-field-wide" role="status">正在加载本地机构名录。</p>
</fieldset>
<fieldset id="s-institution-auth" class="s-setting-group" hidden>
<legend>厦门大学自动登录</legend>
<label class="s-setting-row s-field-wide">
<span class="s-setting-label">用户名</span>
<input id="s-cas-username" type="text" autocomplete="off" spellcheck="false">
</label>
<label class="s-setting-row s-field-wide">
<span class="s-setting-label">密码</span>
<input id="s-cas-password" type="password" autocomplete="new-password" aria-describedby="s-cas-status">
</label>
<p id="s-cas-status" class="s-help" role="status" aria-live="polite" hidden></p>
</fieldset>
<fieldset id="research-mcp-settings" class="s-setting-group" data-settings-section="application">
<legend>Research MCP</legend>
<output id="research-mcp-status" class="s-help" aria-live="polite">Checking local access…</output>
<label id="research-mcp-endpoint" class="s-setting-row s-field-wide" hidden>
<span class="s-setting-label">Streamable HTTP URL</span>
<input readonly aria-label="Streamable HTTP URL">
</label>
<div class="research-actions">
<button id="research-mcp-toggle" class="s-button" type="button" disabled>Enable</button>
<button id="research-mcp-copy" class="s-button" type="button" hidden>Copy token</button>
<button id="research-mcp-rotate" class="s-button" type="button" hidden>Rotate token</button>
</div>
</fieldset>
<section class="s-provider-settings" data-settings-section="application" aria-labelledby="s-provider-heading">
<h3 id="s-provider-heading">Providers</h3>
<div id="s-providers" role="group" aria-label="Provider"></div>
<div id="s-provider-detail">
<div class="s-provider-tools">
<label class="s-provider-alias"><span>Provider name</span><input id="s-provider-alias" maxlength="120" autocomplete="off"></label>
<div class="s-directory-order">
<button id="s-provider-up" class="s-button" aria-label="Move Provider up">↑</button><button id="s-provider-down" class="s-button" aria-label="Move Provider down">↓</button>
</div>
</div>
<fieldset data-provider-settings="pubmed" class="s-setting-group" aria-label="PubMed settings" hidden>
<label class="s-setting-row" data-field="pubmedKey">
<span class="s-setting-label">API Key</span>
<input type="password" data-monitor="pubmedKey" autocomplete="new-password" spellcheck="false">
</label>
<p id="s-pubmed-key-status" class="s-help">
</p>
</fieldset>
<fieldset data-provider-settings="openalex" class="s-setting-group" aria-label="OpenAlex settings" hidden>
<label class="s-setting-row" data-field="openalexKey">
<span class="s-setting-label">API Key</span>
<input type="password" data-monitor="openalexKey" autocomplete="new-password" spellcheck="false">
</label>
<p id="s-openalex-key-status" class="s-help">
</p>
</fieldset>
<fieldset data-provider-settings="crossref" class="s-setting-group" aria-label="Crossref settings" hidden>
<label class="s-setting-row" data-field="crossrefMailto">
<span class="s-setting-label">Contact Email</span>
<input type="email" data-monitor="crossrefMailto" >
</label>
</fieldset>

<section data-provider-settings="wos" hidden>
<p id="s-wos-access-status" class="s-help">Web of Science 使用 Login 中已准备的 Service 页面。</p>
<button id="s-wos-access" class="s-button" type="button">Open Login</button>
</section>
</div>
</section>
</div>
<aside id="settings-system-sidebar" class="workspace-sidebar" data-sidebar="right" aria-label="System and Diagnostics" hidden>
<div class="sidebar-resize" role="separator" tabindex="0" aria-label="Resize System Sidebar" aria-orientation="vertical"></div>
<div class="sidebar-heading"><span>SYSTEM</span><button data-sidebar-close aria-label="Close System Sidebar">×</button></div>
<div class="sidebar-scroll">
<section id="s-system" class="s-system" aria-label="System">
<div class="s-files">
<button id="s-files" class="s-button" aria-expanded="false" aria-controls="s-file-menu">FILES ↓</button>
<div id="s-file-menu" class="s-file-menu" popover="auto" aria-label="Files">
<button data-file-action="import">Import Research Scope</button>
<button data-file-action="export">Export User Data</button>

<button data-file-action="reload">Reload Settings from Disk</button>
</div>
</div>
<label class="s-setting-row s-check s-field-wide">
<input id="s-developer-mode" type="checkbox">
<span class="s-setting-label">Developer Mode</span>
</label>
<p class="s-help">从顶部 INSPECTOR 调节界面。开发模式下拖动 Sidebar 修改开发覆盖。</p>
      <details>
<summary>Repository Health</summary>
<div class="s-diagnostic">
<p id="s-health-result" role="status">Not checked. 使用已保存路径。</p>
<button id="s-health-refresh" class="s-button" type="button">Refresh</button>
</div>
</details>
      <details id="settings-diagnostics">
<summary>Diagnostics</summary>
<div class="s-diagnostic">
<button id="task-history-open" class="s-button" type="button" aria-haspopup="dialog">Task History</button>
<p class="s-help">导出当前配置中保留的最近诊断，不含网页正文、凭据或 Repository 文件。仅在本地下载，不自动上传。</p>
<button id="s-export-diagnostics" class="s-button" type="button">导出最近诊断</button>
<p id="s-export-diagnostics-status" class="s-help" role="status"></p>
</div>
</details>
<details class="s-reset" name="settings-reset" data-reset-scope="logs">
<summary>Logs Reset</summary>
<div class="s-reset-confirm">
<div class="s-actions">
<button type="button" class="s-button" data-reset-cancel>Cancel</button>
<button type="button" class="s-button s-primary" data-reset-confirm disabled>Review Logs Reset</button>
</div>
<p class="s-help" role="status"></p>
</div>
</details>
<div id="s-browser-session-controls">
<button id="s-browser-session-reset" type="button" class="s-button">Browser Session Reset</button>
<p id="s-browser-session-result" class="s-help" role="status" hidden></p>
</div>
    </section>
</div>
</aside>
</section>
    <section id="s-file-preview" class="s-file-preview" hidden aria-label="Full file preview">
<div class="s-preview-head">
<div>
<span class="s-eyebrow">FILES / TRANSIENT PREVIEW</span>
<h2 id="s-preview-title">
</h2>
</div>
<span id="s-preview-file" class="s-eyebrow">
</span>
</div>
<div class="s-preview-body">
<p id="s-preview-summary" class="s-preview-summary">
</p>
<div id="s-preview-columns" class="s-preview-columns">
</div>
</div>
<div id="s-preview-actions" class="s-preview-actions">
</div>
</section>
  </div>
  <dialog id="s-dialog" class="s-dialog" aria-labelledby="s-dialog-title">
<h2 id="s-dialog-title">
</h2>
<div id="s-dialog-body" class="s-dialog-body">
</div>
<div id="s-dialog-actions" class="s-actions">
</div>
</dialog>`;
const $=id=>document.getElementById(id);
$('settings-view').append(markup.content.querySelector('#s-settings'));
root.querySelector('.s-content').append(markup.content.querySelector('#s-file-preview'));
document.body.append(markup.content.querySelector('#s-dialog'));
const shell=$('settings-shell'),header=markup.content.querySelector('.s-header');

shell.append(markup.content.querySelector('#s-message'),header.querySelector('.s-header-actions'));header.remove();
const settingsPage=$('s-settings');

const mcpStatus=$('research-mcp-status'),mcpToggle=$('research-mcp-toggle');
const mcpEndpoint=$('research-mcp-endpoint'),mcpCopy=$('research-mcp-copy'),mcpRotate=$('research-mcp-rotate');
let mcpEnabled=false,mcpPending=false,mcpRefreshPending=false;
async function mcpAccess(action='status') {
  if(mcpPending){
    if(action==='status')mcpRefreshPending=true;
    return;
  }
  mcpPending=true;
  for(const control of [mcpToggle,mcpCopy,mcpRotate])control.disabled=true;
  try {
    const state=await allfoldUI.request('/api/ui/mcp/access',{action});
    mcpEnabled=state.enabled;
    mcpToggle.textContent=mcpEnabled?'Disable':'Enable';
    mcpEndpoint.hidden=mcpCopy.hidden=mcpRotate.hidden=!mcpEnabled;
    mcpEndpoint.querySelector('input').value=state.url;
    mcpStatus.textContent=mcpEnabled?
      state.last_request?'Last request '+new Date(state.last_request).toLocaleString():'Enabled across restarts · Waiting for client':
      state.error || 'Disabled';
    if(action==='reveal' && state.token){
      await navigator.clipboard.writeText(state.token);
      mcpStatus.textContent='Token copied';
    }
  }catch(error){mcpStatus.textContent=error.message;}
  finally{
    mcpPending=false;
    for(const control of [mcpToggle,mcpCopy,mcpRotate])control.disabled=false;
    if(mcpRefreshPending){mcpRefreshPending=false;void mcpAccess();}
  }
}
mcpToggle.addEventListener('click',()=>void mcpAccess(mcpEnabled?'disable':'enable'));
mcpCopy.addEventListener('click',()=>void mcpAccess('reveal'));
mcpRotate.addEventListener('click',()=>void mcpAccess('rotate'));
window.businessState.onChange('mcp-status',()=>void mcpAccess());
window.businessState.whenReady().then(()=>mcpAccess());


for(const button of root.querySelectorAll('[data-diagnostic]')){
 const summary=button.closest('details').querySelector('summary'),name=document.createElement('span'),status=document.createElement('span');
 name.className='s-diagnostic-name';name.textContent=summary.textContent;status.id=`s-${button.dataset.diagnostic}-summary`;status.className='s-diagnostic-summary';status.textContent='Not checked';summary.replaceChildren(name,status);
}
// Reparent the existing controls; one controller and one saved source own them.
const icon=(path)=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>`;
function rail(label,buttons,tool=false) {
  const node=document.createElement('nav');node.className=tool?'tool-rail':'navigation-rail';node.setAttribute('aria-label',label);node.innerHTML=buttons;return node;
}
const loginAccess=$('login-access-settings'),providerPanel=settingsPage.querySelector('.s-provider-settings');
loginAccess.append($('s-institution'),$('s-institution-auth'));
const pageLimitFields=[
  ['managed_page_service_limit','managedPageServiceLimit','Pages per Service',16,3],
  ['managed_page_global_limit','managedPageGlobalLimit','Managed pages total',64,4],
];
function concurrencyGroup(fields,legend) {
  const group=document.createElement('fieldset');
  group.className='s-setting-group';
  group.innerHTML=`<legend>${legend}</legend>`+fields.map(([,key,label,max,min])=>
    `<label class="s-setting-row" data-field="${key}"><span class="s-setting-label">${label}</span>
      <input type="number" data-monitor="${key}" min="${min}" max="${max}" step="1"></label>`).join('');
  return group;
}
const applicationGroup=settingsPage.querySelector('.s-settings-main fieldset');applicationGroup.dataset.settingsSection='application';
const workspaceApply=document.createElement('button');workspaceApply.id='s-workspace-apply';workspaceApply.className='s-button';workspaceApply.textContent='Review Repository Path change';applicationGroup.append(workspaceApply);
const workspaceRebuild=document.createElement('button');
workspaceRebuild.id='s-workspace-rebuild';workspaceRebuild.type='button';workspaceRebuild.className='s-button';
workspaceRebuild.textContent='Review Repository rebuild';workspaceRebuild.hidden=true;applicationGroup.append(workspaceRebuild);
const pageLimitsGroup=concurrencyGroup(pageLimitFields,'Browser pages');pageLimitsGroup.dataset.settingsSection='access';
const developerGroup=document.createElement('fieldset');developerGroup.className='s-setting-group';developerGroup.dataset.settingsSection='developer';developerGroup.innerHTML='<legend>Developer</legend>';
const developerToggle=$('s-developer-mode').closest('label');
developerGroup.append(developerToggle,developerToggle.nextElementSibling);
const dataGroup=document.createElement('section');dataGroup.dataset.settingsSection='data';
dataGroup.innerHTML='<h2>Data</h2><button id="delete-unreferenced-papers" class="s-button" type="button">Delete Unreferenced Papers</button>';
const files=$('s-files').closest('.s-files');
dataGroup.append(files,settingsPage.querySelector('[data-reset-scope="logs"]'),$('s-browser-session-controls'));
const settingsMain=settingsPage.querySelector('.s-settings-main');settingsMain.classList.add('workspace-content');settingsMain.tabIndex=-1;
settingsMain.append($('login-main'),pageLimitsGroup,$('settings-appearance'),dataGroup,developerGroup);
const settingsSections=[
  ['application','Application','M4 4h16v16H4zM8 8h8M8 12h8M8 16h4'],
  ['access','Access','M4 11h16v10H4zM8 11V7a4 4 0 0 1 8 0v4M12 14v4'],
  ['appearance','Appearance','M4 5h16v14H4zM4 19l5-6 4 3 3-4 4 5'],
  ['data','Data','M4 5h16v14H4zM8 9h8M8 13h8'],
  ['developer','Developer','M8 5 2 12l6 7M16 5l6 7-6 7M14 3l-4 18'],
];
const settingsButtons=settingsSections.map(([key,label,path])=>
  `<button type="button" class="rail-button" data-settings-open="${key}" title="${label}" aria-label="${label}">${icon(path)}</button>`).join('');
settingsPage.prepend(rail('Settings navigation',settingsButtons));
settingsPage.append(rail('Settings tools',`<button class="rail-button" data-sidebar-trigger="system" title="System / Diagnostics" aria-label="System / Diagnostics">${icon('M4 4h16v16H4zM12 10v7M12 7v1')}</button>`,true));
const showAppearance=mountAppearance($('settings-appearance'));
const settingsScroll=new Map();
let settingsSection='application';
function selectSettingsSection({section=settingsSection,focus}={}) {
  if(!settingsSections.some(([key])=>key===section))return;
  const changed=section!==settingsSection;
  if(changed)settingsScroll.set(settingsSection,settingsMain.scrollTop);
  settingsSection=section;
  for(const panel of settingsMain.querySelectorAll('[data-settings-section]'))panel.hidden=panel.dataset.settingsSection!==section;
  for(const button of settingsPage.querySelectorAll('[data-settings-open]'))button.setAttribute('aria-pressed',String(button.dataset.settingsOpen===section));
  showAppearance(section==='appearance' && window.workspaceNavigation.current()==='settings');
  if(changed)settingsMain.scrollTop=settingsScroll.get(section) || 0;
  if(focus==='login')$('login-heading').focus();
}
for(const button of settingsPage.querySelectorAll('[data-settings-open]')){
  button.addEventListener('click',()=>window.workspaceNavigation.go('settings',{section:button.dataset.settingsOpen}));
}
selectSettingsSection();
window.workspaceSearch.registerCommand('login',{name:'Login',run:()=>window.workspaceNavigation.go('settings',{instant:true,section:'access',focus:'login'})});
window.workspaceSearch.registerCommand('appearance',{name:'Appearance',run:()=>window.workspaceNavigation.go('settings',{instant:true,section:'appearance'})});
for(const host of [settingsMain,$('s-institution')]){const status=document.createElement('p');status.className='s-help s-domain-save-status';status.dataset.autosaveStatus='';host.append(status);}
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const copy=value=>structuredClone(value);
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const reduced=()=>window.allfoldAppearance.current.reducedMotion;
let saved=null,draft=null,view='settings',preview=null,revision=0,loading=true,operationPending=false;
let serverState=null,reconcileRequired=false,autosave=null;
let deferredSettings=null,settingsObservationQueued=false,credentialsRefreshDeferred=false,maintenance=false;
let autosaveStatus={status:'Saved',dirty:false,busy:false,storageError:''};
let institutions=[],institutionInputInvalid=false,institutionCatalogMessage='正在加载本地机构名录。';
const casAPI=typeof window.allfoldDesktop?.casStatus==='function'?window.allfoldDesktop:null;
let casSaved={configured:false,username:'',revision:null},casDraft={username:'',password:''},casError='',casReadVersion=0,casHasBaseline=false;
const casEditVersions={username:0,password:0};
let selectedProvider;
const dialog=$('s-dialog');let dialogFocus=null,dialogVersion=0;
export const librarySources=mountLibrarySources({
  visible:()=>window.workspaceNavigation.current()==='library' && !$('library-sources-view')?.hidden,
  editor:{
    get library(){return draft?.library;},
    get dialogVersion(){return dialogVersion;},
    edit(change){change(draft.library);changed({immediate:true});librarySources.render();},
    async removeService(id){
      if(!await window.allfoldAutosave?.flush())return false;
      const source=copy(saved);
      if(!source.library.services.some(service=>service.id===id))return false;
      source.library.services=source.library.services.filter(service=>service.id!==id);
      for(const journal of source.library.journals)if(journal.serviceId===id)journal.serviceId=null;
      return applyExplicit(source,{}, {skipFlush:true});
    },
    async writeSource(path,body){
      if(!await window.allfoldAutosave?.flush())throw Error('Save or review the pending Settings draft first.');
      if(body.base_revision!==saved?.revisions.library_revision_digest)throw Error('Library changed. Review the current Sources and retry.');
      setOperationPending(true);
      let receipt;
      try {receipt=await allfoldUI.request(path,{...body,csrf_token:allfoldUI.csrf_token});}
      finally {setOperationPending(false);}
      const checks=await Promise.allSettled(['settings','library'].map(key=>window.businessState.refresh(key)));
      if(checks.some(result=>result.status==='rejected'))message('Source saved. Refresh Settings to review the current configuration.','error');
      return receipt;
    },
    showDialog,formRequest,acceptOperation,message,
  },
});
const views=['library-page','settings'];
const navigation={'library-page':'library',settings:'settings'};
const transitions=new Map(views.map(view=>[view,new SurfaceTransition($('s-'+view),$('s-'+view),180,180)]));
window.allfoldLayout.create({root:settingsPage});
const configurationDirty=()=>Boolean(saved && draft && !same(saved,draft));
const explicitDirty=()=>Boolean(saved && draft && (draft.monitor.workspace!==saved.monitor.workspace || ['pubmed','openalex'].some(provider=>draft.monitor[provider+'KeyAction']!=='keep') || casDirty() || institutionInputInvalid));
const casPasswordAction=()=>casDraft.password===keyMask?'keep':casDraft.password?'replace':casSaved.configured?'clear':'keep';
const casDirty=()=>Boolean(casAPI && (casDraft.username.trim()!==casSaved.username || casPasswordAction()!=='keep'));
const dirty=()=>configurationDirty() || casDirty() || institutionInputInvalid || autosaveStatus.dirty;

function message(text,tone='normal') {$('s-message').textContent=text;$('s-message').dataset.tone=tone;$('s-message').hidden=!text;}
function updateDirty() {
  $('s-files').disabled=operationPending;
  for(const button of $('s-file-menu').querySelectorAll('[data-file-action]'))button.disabled=loading && button.dataset.fileAction!=='reload';
  const explicit=explicitDirty();
  const status=loading?'Loading':autosaveStatus.status;
  for(const node of document.querySelectorAll('[data-autosave-status]'))node.textContent=autosaveStatus.storageError || (explicit && !autosaveStatus.dirty?'Pending explicit confirmation':status);
  $('s-dirty').textContent=autosaveStatus.storageError || (explicit && !autosaveStatus.dirty?'Pending confirmation':status);$('s-dirty').dataset.dirty=String(dirty());
  $('s-autosave-retry').hidden=!['Failed','Pending'].includes(status) || !autosaveStatus.dirty;
  $('s-autosave-reconcile').hidden=!reconcileRequired && !['Conflict','Partial'].includes(status);
  const unsaved=dirty();
  $('settings-open').setAttribute('aria-label',unsaved?'Settings · Pending changes':'Settings');
  $('s-workspace-apply').disabled=loading || maintenance || operationPending || draft?.monitor.workspace===saved?.monitor.workspace;
  workspaceRebuild.hidden=!serverState?.repository_rebuildable;
  workspaceRebuild.disabled=loading || maintenance || operationPending;
  for(const button of document.querySelectorAll('#s-cas-save,[data-secret-provider]'))button.disabled=maintenance || operationPending;
  const logging=serverState?.logging;
  $('s-log-help').textContent=`${logging?`当前采集级别：${logging.effective_level.toUpperCase()}${logging.environment_override?'（ALLFOLD_LOG_LEVEL 控制）':''}。`:''}级别修改后重启应用生效；运行记录与关键结果始终保留。`;
  window.workspaceNavigation.refresh();
}
document.addEventListener('focusout',event=>{if(event.target.matches('#s-provider-alias,#s-entity-name,[data-service-field]'))void autosave?.flush();});
function changed({immediate=false}={}) {revision++;if(autosave && !loading)autosave.edit(ordinaryValues(),{immediate});updateDirty();renderProviderSettings();}
function setOperationPending(value) {
  operationPending=value;root.dataset.busy=String(value);
  $('s-library-page').inert=value || loading;
  root.querySelector('.s-content').inert=loginAccess.inert=value || loading;updateDirty();
  if(!value){resumeSettingsObservation();if(credentialsRefreshDeferred)queueMicrotask(refreshCredentialAvailability);}
}
function casErrorText(code) {
  return ({cas_encryption_unavailable:'系统安全存储不可用，未保存或自动填写凭据。',
    cas_store_unreadable:'机构登录凭据无法读取或解密；请重新填写用户名和密码以替换。',
    cas_store_write_failed:'机构登录凭据保存失败，原有密文保留。',cas_store_clear_failed:'机构登录凭据未能清除。',
    cas_revision_conflict:'机构凭据已改变，请重新读取状态后核对。',cas_store_busy:'机构凭据正在提交，请稍候。',cas_school_unsupported:'请选择厦门大学后再保存自动登录凭据。',cas_task_active:'机构访问正在维护，草稿保留。',cas_credentials_required:'首次配置必须同时填写用户名和密码。',cas_invalid_credentials:'请填写有效的用户名和密码。'})[code]
    || '机构登录凭据操作未完成，草稿保留，请确认 Electron 仍在运行后重试。';
}
function renderCAS() {
  $('s-institution-auth').hidden=!casAPI;
  $('s-cas-username').value=casDraft.username;$('s-cas-password').value=casDraft.password;
  $('s-cas-password').placeholder=casSaved.configured?'清空后可明确确认删除密码':'选填';
  $('s-cas-status').textContent=casError;$('s-cas-status').hidden=!casError;
}
async function loadCASStatus({resetDraft=true,background=false}={}) {
  if(!casAPI)return;
  const readVersion=++casReadVersion,editVersions={...casEditVersions};
  let result;
  try {result=await casAPI.casStatus();}catch {result={ok:false};}
  if(readVersion!==casReadVersion)return;
  const next={configured:result?.ok && result.configured===true,username:result?.ok?result.username || '':'',revision:typeof result?.revision==='string'?result.revision:null};
  const initial=!casHasBaseline;
  if(background && !initial && casDirty()) {
    if(!same(next,casSaved))casError='凭据可用性已改变；未提交输入保留，请重新读取状态后核对。';
    renderCAS();return;
  }
  casSaved=next;
  casHasBaseline=next.revision!==null;
  if(resetDraft)for(const [field,value] of Object.entries({username:casSaved.username,password:casSaved.configured?keyMask:''}))
    if(editVersions[field]===casEditVersions[field] && !(background && initial && editVersions[field]))casDraft[field]=value;
  casError=result?.ok?(resetDraft?'':'安全存储状态已重新读取；未提交输入保留，请核对后明确确认。'):
    casErrorText(result?.error)+(resetDraft?'':' 未提交输入保留。');
  renderCAS();updateDirty();renderProviderSettings();
}
for(const field of ['username','password'])$('s-cas-'+field).addEventListener('input',()=>{
  casDraft[field]=$('s-cas-'+field).value;casEditVersions[field]++;changed();
});
renderCAS();
function showDialog(title,body,choices) {
  if(dialog.open)dialog.close();
  const version=++dialogVersion;
  dialogFocus=document.activeElement;$('s-dialog-title').textContent=title;$('s-dialog-body').innerHTML=body;
  $('s-dialog-actions').replaceChildren();
  for(const {label,run,primary=false,disabled=false} of choices) {
    const button=document.createElement('button');button.className='s-button'+(primary?' s-primary':'');button.textContent=label;
    button.disabled=disabled;
    button.addEventListener('click',async()=>{button.disabled=true;try {if(await run?.()!==false && dialogVersion===version && dialog.open)dialog.close();}catch(error){message(error.message,'error');}finally{button.disabled=false;}});$('s-dialog-actions').append(button);
  }
  dialog.showModal();window.workspaceNavigation.refresh();
}
const cancel={label:'Cancel'};
dialog.addEventListener('close',()=>{
  if(dialog.open)return;
  const target=dialogFocus?.isConnected && !dialogFocus.disabled && !dialogFocus.closest('[hidden]')?dialogFocus:$('settings-open');
  if(!shell.hidden && (document.activeElement===document.body || dialog.contains(document.activeElement)))target.focus({preventScroll:true});
  window.workspaceNavigation.refresh();
});
function confirm(title,text,run,label='Confirm') {showDialog(title,`<p>${esc(text)}</p>`,[cancel,{label,primary:true,run}]);return dialogVersion;}
function memberList(items) {return `<ul>${items.map(name=>`<li>${esc(name)}</li>`).join('')}</ul>`;}
function closeMenu() {
  if($('s-file-menu').matches(':popover-open'))$('s-file-menu').hidePopover();
  $('s-files').setAttribute('aria-expanded','false');
}
$('s-file-menu').addEventListener('toggle',event=>$('s-files').setAttribute('aria-expanded',String(event.newState==='open')));
settingsMain.addEventListener('scroll',closeMenu);
window.addEventListener('resize',closeMenu);
const scrollPositions=new Map();
function pageScrollers() {
  const panel=$('s-'+view);
  return [panel,...panel.querySelectorAll('.s-directory-list,.s-grid-viewport,.sidebar-scroll,.s-settings-main')];
}
function rememberScroll() {
  // A hidden previous root reports zero scroll after top-level presentation changes.
  if(!root.hidden && !preview && window.workspaceNavigation.current()===navigation[view])for(const node of pageScrollers())scrollPositions.set(node,[node.scrollLeft,node.scrollTop]);
}
function restoreScroll() {
  for(const node of pageScrollers()){
    const position=scrollPositions.get(node);if(position){node.scrollLeft=position[0];node.scrollTop=position[1];}
  }
}
function switchView(next,instant=false) {
  if(preview || next===view)return;
  rememberScroll();transitions.get(view).dispose();$('s-'+view).hidden=true;
  view=next;
  transitions.get(view).show(instant || reduced());closeMenu();
}
export function configurationAvailable() {return !dialog.open && !preview && !operationPending;}
function openSettings(next='settings',instant=false) {
  if(!configurationAvailable())return false;
  const page=navigation[next],samePage=window.workspaceNavigation.current()===page;
  if(!window.workspaceNavigation.go(page,{instant,...(page==='library'?{section:'sources'}:{})}))return false;
  if(samePage){switchView(next,instant);restoreScroll();window.workspaceNavigation.refresh();}
  return true;
}
const libraryNavigation=mountLibraryNavigation(librarySources);
for(const page of ['library','settings'])window.workspaceNavigation.register(page,{
  canEnter:configurationAvailable,canLeave:configurationAvailable,
  leave:()=>{
    if(page==='library')window.workspaceList.rememberReadingPosition();
    rememberScroll();transitions.get(view).dispose();closeMenu();if(page==='settings')showAppearance(false);
  },
  enter:({instant})=>{
    const next=page==='library'?'library-page':page;
    if(page==='library')$('s-library-page').querySelector('.s-journal-add')?.append(files);else dataGroup.prepend(files);
    if(next===view)transitions.get(view).show(instant || reduced());else switchView(next,instant);
    updateDirty();restoreScroll();
  },
  select:page==='library'?libraryNavigation:selectSettingsSection,
});
for(const surface of [root,shell])surface.addEventListener('keydown',event=>{
  if(event.key!=='Escape' || dialog.open)return;
  if(preview)closePreview();
  else if($('s-file-menu').matches(':popover-open')){closeMenu();$('s-files').focus({preventScroll:true});}
});
function moveDirectoryIndex(container,delta) {
  const rows=[...container.querySelectorAll(':scope > button:not(:disabled):not([hidden])')];
  if(!rows.length)return false;
  const current=rows.findIndex(row=>row.getAttribute('aria-current')==='true');
  const next=current<0?(delta>0?0:rows.length-1):(current+delta+rows.length)%rows.length;
  // Reuse selection handlers, then resolve the row again after their render.
  rows[next].click();
  const selected=container.querySelector('button[aria-current=true]');
  selected?.focus({preventScroll:true});
  selected?.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
  return true;
}
$('s-providers').addEventListener('keydown',event=>{
  if(event.defaultPrevented || !['ArrowUp','ArrowDown'].includes(event.key))return;
  if(moveDirectoryIndex(event.currentTarget,event.key==='ArrowUp'?-1:1))event.preventDefault();
});
$('s-files').addEventListener('click',()=>{
  const menu=$('s-file-menu');
  if(menu.matches(':popover-open')){closeMenu();return;}
  const anchor=$('s-files').getBoundingClientRect();
  menu.style.top=`${anchor.bottom+8}px`;
  menu.style.left=`${Math.max(18,Math.min(anchor.left,innerWidth-318))}px`;
  menu.style.maxHeight=`${Math.max(80,innerHeight-anchor.bottom-26)}px`;
  menu.showPopover();$('s-files').setAttribute('aria-expanded','true');menu.querySelector('button').focus();
});
document.addEventListener('pointerdown',event=>{if(!event.target.closest('.s-files'))closeMenu();});

function syncMonitor() {
  document.querySelectorAll('[data-monitor]').forEach(input=>{const value=draft.monitor[input.dataset.monitor];if(input.type==='checkbox')input.checked=value;else input.value=value ?? '';});
  syncInstitution();
  for(const provider of ['pubmed','openalex'])syncKey(provider);
  renderProviderSettings();
}
document.querySelectorAll('[data-monitor]').forEach(input=>input.addEventListener(input.tagName==='SELECT' || input.type==='checkbox'?'change':'input',()=>{
  if(input.dataset.monitor==='institutionName')return;
  draft.monitor[input.dataset.monitor]=input.type==='checkbox'?input.checked:input.value;
  for(const provider of ['pubmed','openalex'])if(input.dataset.monitor===provider+'Key')syncKey(provider);
  changed({immediate:input.tagName==='SELECT' || input.type==='checkbox'});
}));
const institutionLabel=row=>`${row.name}（${row.name_en}）`;
function syncInstitution() {
  closeInstitutionPopup();
  if(!draft)return;
  const row=institutions.find(item=>item.idp_entity_id===draft.monitor.idp);
  $('s-institution-query').value=row?institutionLabel(row):draft.monitor.institutionName || draft.monitor.idp || '';
  $('s-institution-query').setCustomValidity('');institutionInputInvalid=false;
  $('s-institution-help').textContent=institutionCatalogMessage || (!row && (draft.monitor.institutionName || draft.monitor.idp)
    ?'当前机构未收录，原配置保留；可搜索并选择其他机构。':'');
}
async function loadInstitutionCatalog() {
  try {
    const response=await fetch('/static/ui/carsi-institutions.json');
    if(!response.ok)throw new Error('Institution catalog unavailable');
    institutions=await response.json();
    institutionCatalogMessage='';
  } catch {institutionCatalogMessage='本地机构名录无法加载，原配置保留；请重新加载页面。';}
  if(!institutionInputInvalid)syncInstitution();
}
const institutionInput=$('s-institution-query'),institutionPopup=$('s-institution-popup'),institutionList=$('s-institutions');
let institutionMatches=[],institutionActive=-1,institutionComposing=false;
function closeInstitutionPopup() {
  if(institutionPopup.matches(':popover-open'))institutionPopup.hidePopover();
  institutionInput.setAttribute('aria-expanded','false');institutionInput.removeAttribute('aria-activedescendant');
  institutionActive=-1;
}
function showInstitutionMatches() {
  const query=institutionInput.value.trim().toLocaleLowerCase();
  if(!query || institutionComposing){closeInstitutionPopup();return;}
  const rank=row=>{
    const names=[row.name,row.name_en].map(name=>(name || '').toLocaleLowerCase());
    return names.some(name=>name===query)?0:names.some(name=>name.startsWith(query))?1:names.some(name=>name.includes(query))?2:3;
  };
  const matches=institutions.map(row=>({row,rank:rank(row)})).filter(item=>item.rank<3).sort((a,b)=>a.rank-b.rank);
  institutionMatches=matches.slice(0,8).map(item=>item.row);institutionActive=-1;
  institutionList.replaceChildren(...institutionMatches.map((row,index)=>{
    const option=document.createElement('div');option.id=`s-institution-option-${index}`;option.className='s-institution-option';
    option.setAttribute('role','option');option.setAttribute('aria-selected','false');
    const name=document.createElement('span'),english=document.createElement('small');name.textContent=row.name;english.textContent=row.name_en;
    option.append(name,english);option.addEventListener('pointerdown',event=>event.preventDefault());
    option.addEventListener('click',()=>selectInstitution(index));return option;
  }));
  $('s-institution-results').textContent=matches.length>8?'仅显示前 8 项，请继续输入以缩小范围。':matches.length?'':'没有匹配的机构。';
  const rect=institutionInput.getBoundingClientRect();
  institutionPopup.style.left=`${rect.left}px`;institutionPopup.style.top=`${rect.bottom}px`;institutionPopup.style.bottom='auto';
  institutionPopup.style.width=`${Math.min(rect.width,window.innerWidth-rect.left-8)}px`;
  const above=window.innerHeight-rect.bottom<280 && rect.top>window.innerHeight-rect.bottom;
  if(above){institutionPopup.style.top='auto';institutionPopup.style.bottom=`${window.innerHeight-rect.top}px`;}
  institutionPopup.style.maxHeight=`${Math.max(0,Math.min(280,(above?rect.top:window.innerHeight-rect.bottom)-8))}px`;
  if(!institutionPopup.matches(':popover-open'))institutionPopup.showPopover();
  institutionInput.setAttribute('aria-expanded','true');institutionInput.removeAttribute('aria-activedescendant');
}
function selectInstitution(index) {
  const row=institutionMatches[index];if(!row)return;
  institutionInput.value=institutionLabel(row);institutionInput.dispatchEvent(new Event('input',{bubbles:true}));
  closeInstitutionPopup();institutionInput.focus();
}
institutionInput.addEventListener('focus',()=>{
  const selected=institutions.find(row=>row.idp_entity_id===draft?.monitor.idp);
  if(institutionInput.value && institutionInput.value!==institutionLabel(selected || {name:'',name_en:''}))showInstitutionMatches();
});
institutionInput.addEventListener('compositionstart',()=>{institutionComposing=true;closeInstitutionPopup();});
institutionInput.addEventListener('compositionend',()=>{institutionComposing=false;showInstitutionMatches();});
institutionInput.addEventListener('keydown',event=>{
  if(event.isComposing || institutionComposing)return;
  if(event.key==='Escape'){closeInstitutionPopup();return;}
  if(!institutionPopup.matches(':popover-open'))return;
  if(event.key==='ArrowDown' || event.key==='ArrowUp'){
    if(!institutionMatches.length)return;
    event.preventDefault();institutionActive=institutionActive<0?(event.key==='ArrowDown'?0:institutionMatches.length-1):(institutionActive+(event.key==='ArrowDown'?1:-1)+institutionMatches.length)%institutionMatches.length;
    institutionList.querySelectorAll('[role=option]').forEach((option,index)=>option.setAttribute('aria-selected',String(index===institutionActive)));
    const active=$(`s-institution-option-${institutionActive}`);institutionInput.setAttribute('aria-activedescendant',active.id);active.scrollIntoView({block:'nearest'});
  } else if(event.key==='Enter' && institutionActive>=0){event.preventDefault();selectInstitution(institutionActive);}
});
institutionInput.addEventListener('blur',closeInstitutionPopup);
document.addEventListener('pointerdown',event=>{if(event.target!==institutionInput && !institutionPopup.contains(event.target))closeInstitutionPopup();});
window.addEventListener('resize',closeInstitutionPopup);
window.addEventListener('scroll',event=>{if(!institutionPopup.contains(event.target))closeInstitutionPopup();},true);
$('s-institution-query').addEventListener('input',()=>{
  const input=$('s-institution-query'),text=input.value.trim();
  const row=institutions.find(item=>institutionLabel(item)===text);
  const current=institutions.find(item=>item.idp_entity_id===draft.monitor.idp);
  const unchanged=text===(current?institutionLabel(current):draft.monitor.institutionName || draft.monitor.idp || '');
  institutionInputInvalid=!!text && !row && !unchanged;
  if(!text || row){
    if((row?.idp_entity_id || '')!==draft.monitor.idp || (row?.name || '')!==draft.monitor.institutionName){
      for(const key of ['productTenant','galeLocation','institutionResource']){
        draft.monitor[key]='';
        document.querySelector('[data-monitor="'+key+'"]').value='';
      }
    }
    draft.monitor.institutionName=row?.name || '';draft.monitor.idp=row?.idp_entity_id || '';
  }
  document.querySelector('[data-monitor="idp"]').value=draft.monitor.idp;
  input.setCustomValidity(institutionInputInvalid?'请从候选列表选择机构，或清空选择。':'');
  $('s-institution-help').textContent=institutionInputInvalid?input.validationMessage:institutionCatalogMessage;
  changed();
  if(!institutionComposing && document.activeElement===input)showInstitutionMatches();
});
function syncKey(provider) {
  const input=document.querySelector(`[data-monitor="${provider}Key"]`),value=draft.monitor[provider+'Key'];
  const configured=!!serverState?.values[provider+'_key_configured'];
  draft.monitor[provider+'KeyAction']=value===keyMask?'keep':value?'replace':configured?'clear':'keep';
  input.placeholder=configured?'清空后可明确确认删除 Key':'选填';
  $('s-'+provider+'-key-status').textContent=serverState?.values[provider+'_key_error'] ||
    (draft.monitor[provider+'KeyAction']==='clear'?'待清除 API Key。':configured?'已配置本地 Key；输入新值替换，清空以删除。':'未配置本地 API Key。')+' 使用下方按钮明确确认替换或清除。';
}
const providerOrder=()=>draft?.monitor.providerOrder || Object.keys(providerDefaults);
const providerName=id=>draft?.monitor.aliases[id] || providerDefaults[id];
function renderProviderDetails() {
  const order=providerOrder();
  for(const button of $('s-providers').children)button.setAttribute('aria-current',String(button.dataset.provider===selectedProvider));
  const position=order.indexOf(selectedProvider);
  $('s-provider-up').disabled=position<=0;$('s-provider-down').disabled=position<0 || position===order.length-1;
  const alias=$('s-provider-alias');
  if(document.activeElement!==alias || alias.dataset.providerId!==selectedProvider)alias.value=providerName(selectedProvider) || '';
  alias.dataset.providerId=selectedProvider;
  for(const group of providerPanel.querySelectorAll('[data-provider-settings]'))group.hidden=group.dataset.providerSettings!==selectedProvider;
}
function renderProviderSettings() {
  if(!draft)return;
  const order=providerOrder(),focusedProvider=document.activeElement?.dataset.provider;
  if(!order.includes(selectedProvider))selectedProvider=order[0];
  $('s-providers').innerHTML=order.map(id=>`<button type="button" class="s-button" data-provider="${id}">${esc(providerName(id))}</button>`).join('');
  if(focusedProvider)$('s-providers').querySelector(`[data-provider="${focusedProvider}"]`)?.focus({preventScroll:true});
  renderProviderDetails();
}
$('s-providers').addEventListener('click',event=>{
  const button=event.target.closest('[data-provider]');
  if(button && button.dataset.provider!==selectedProvider){selectedProvider=button.dataset.provider;renderProviderDetails();}
});
const openAccess=()=>window.workspaceNavigation.go('settings',{instant:true,section:'access',focus:'login'});
$('s-wos-access').addEventListener('click',openAccess);
$('s-provider-alias').addEventListener('change',()=>{
  const id=selectedProvider;if(!id)return;
  const input=$('s-provider-alias'),value=input.value.trim();
  if(!value || value.length>120 || /[\x00-\x1f]/.test(value)){message('Display alias 必须为 1–120 个可打印字符。','error');input.value=providerName(id);return;}
  if(value===providerDefaults[id])delete draft.monitor.aliases[id];else draft.monitor.aliases[id]=value;
  changed({immediate:true});
});
function moveProvider(direction) {
  const order=providerOrder(),index=order.indexOf(selectedProvider),to=index+direction;
  if(index<0 || to<0 || to>=order.length)return;
  [order[index],order[to]]=[order[to],order[index]];changed({immediate:true});
}
$('s-provider-up').addEventListener('click',()=>moveProvider(-1));
$('s-provider-down').addEventListener('click',()=>moveProvider(1));
function closePreview() {
  preview=null;$('s-file-preview').hidden=true;$('s-'+view).hidden=false;
  updateDirty();restoreScroll();window.workspaceNavigation.refresh();$('s-files').focus({preventScroll:true});
}
function beginPreview(kind,title,filename,summary,columns,choices) {
  rememberScroll();transitions.get(view).dispose();$('s-'+view).hidden=true;
  preview={kind,revision};$('s-file-preview').hidden=false;
  window.workspaceNavigation.refresh();
  $('s-preview-title').textContent=title;$('s-preview-file').textContent=filename;$('s-preview-summary').textContent=summary;
  $('s-preview-columns').innerHTML=columns.map(({title,text})=>`<div><h3>${esc(title)}</h3><pre>${esc(text)}</pre></div>`).join('');
  $('s-preview-columns').style.gridTemplateColumns=columns.length===1?'minmax(0,1fr)':'';
  $('s-preview-actions').replaceChildren();
  for(const choice of choices){const button=document.createElement('button');button.className='s-button'+(choice.primary?' s-primary':'');button.textContent=choice.label;button.addEventListener('click',async()=>{button.disabled=true;try{await choice.run();}catch(error){message(error.message,'error');}finally{button.disabled=false;}});$('s-preview-actions').append(button);}
  updateDirty();$('s-preview-title').tabIndex=-1;$('s-preview-title').focus({preventScroll:true});
}
function selectImport() {
  showDialog('Import Research Scope','<label>Markdown file<input id="s-import-file" type="file" accept=".md,text/markdown"></label><label><input id="s-import-query" type="checkbox"> 对缺少有效 Service 的 Journal 查询 GOKB（可选）</label><p class="s-help">支持 Journals 名称列表或表格。Preview 后选择身份、补充名称/ISSN 或 Service，再确认增量添加。</p><p id="s-import-error" role="alert"></p>',[cancel,{label:'Preview',primary:true,run:async()=>{
    const file=$('s-import-file').files[0];if(!file){$('s-import-error').textContent='请选择 .md 文件。';return false;}
    await openImport(file,{},$('s-import-query').checked);
  }}]);
}
function importChoices() {
  return readImportChoices($('s-preview-columns'));
}
async function openImport(file,choices={},query=false) {
  if(!await window.allfoldAutosave?.flush()){message('普通配置尚未落盘，请先处理保存状态。','error');return;}
  const data=await formRequest(libraryPath+'/import/preview',
    {markdown_file:file,import_choices:JSON.stringify(choices),query_gokb:query?'yes':'no'}, {readOnly:true});
  showIssues(data);
  if(!data.import_plan)return false;
  const p=data.import_plan;
  beginPreview('import','Import Research Scope Preview',data.import_filename,p.changes.join('\n') || '没有待添加的已识别 Journal；可补充或选择候选。',[],[
    {label:'Cancel Import',run:closePreview},
    {label:'Update Preview',run:()=>openImport(file,importChoices(),$('s-preview-query').checked)},
    {label:'Confirm Import',primary:true,run:confirmImport}]);
  Object.assign(preview,{data,file,choices,query});
  $('s-preview-columns').innerHTML=`<div><label><input type="checkbox" id="s-preview-query" ${query?'checked':''}> 对缺少有效 Service 的 Journal 查询 GOKB</label>${p.services.map(s=>`<p>${esc(s.name)} · ${esc(s.status)} · ${esc(s.message)}</p>`).join('')}${renderImportRows(p,choices)}</div>`;
  const confirmButton=$('s-preview-actions').lastElementChild;
  $('s-preview-columns').addEventListener('input',()=>{confirmButton.disabled=true;$('s-preview-summary').textContent='Selections changed. Choose Update Preview before Confirm.';},{once:true});
  return true;
}
async function executeImport(discard=false) {
  const current=preview;if(!current || current.kind!=='import')return;
  const data=await formRequest(libraryPath+'/import/confirm',{
    markdown_import_payload:current.data.import_payload,markdown_import_filename:current.data.import_filename,
    markdown_import_proof:current.data.import_proof,confirm_full_import:'yes',...(discard?{import_discard:'yes'}:{})});
  if(await acceptOperation(data) && discard)await loadCASStatus();
}
function confirmImport() {
  if(!dirty())return executeImport();
  showDialog('Resolve unsaved Settings','<p>Import 将增量添加到当前配置。明确 Discard 会丢弃全部 Settings 草稿；已保存的其他 Journal 保留。</p>',[
    cancel,{label:'Save & refresh Preview',run:async()=>{const {file,choices,query}=preview;dialog.close();await saveDraft(()=>openImport(file,choices,query));}},
    {label:'Discard all Draft & Import',primary:true,run:()=>executeImport(true)},
  ]);
}
async function exportFile(discard=false) {
  if(!discard && !await window.allfoldAutosave?.flush()){message('普通配置尚未落盘，请先处理保存状态。','error');return;}
  if(dirty() && !discard){
    showDialog('Resolve unsaved Settings','<p>导出只使用已保存配置。请选择 Save、丢弃全部 Settings 草稿或 Cancel。</p>',[cancel,
      {label:'Save & export',run:async()=>{dialog.close();await saveDraft(()=>exportFile());}},
      {label:'Discard all Draft & export',primary:true,run:()=>exportFile(true)}]);return;
  }
  const result=await formRequest(libraryPath+'/export',discard?{export_discard:'yes'}:{},{download:true,readOnly:true});
  if(!result.blob){showIssues(result);return;}
  if(discard){await loadSettings();}
  const text=await result.blob.text();
  beginPreview('export','Export User Data',result.filename,'当前配置已保存的期刊与 Service；不含凭据和外部缓存。',[{title:'Saved file',text}],[
    {label:'Return',run:closePreview},{label:'Download',primary:true,run:()=>{const url=URL.createObjectURL(result.blob),link=document.createElement('a');link.href=url;link.download=result.filename;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}}]);
}
function reloadSettings() {
  if(!draft){void loadSettings();return;}
  showDialog('Reload Settings from Disk','<p>丢弃全部未保存配置并重新读取文件。独立 Cover 资源保留。</p><label>Type RELOAD<input id="s-reload-word" autocomplete="off" spellcheck="false"></label><p id="s-reload-error" role="alert"></p>',[cancel,{label:'Reload / discard draft',primary:true,run:async()=>{
    if($('s-reload-word').value!=='RELOAD'){$('s-reload-error').textContent='请输入完整的 RELOAD。';return false;}
    await autosave?.pause();
    try{if(await acceptOperation(await formRequest('/settings/reload',{reload_step:'confirm',reload_word:'RELOAD'})))await loadCASStatus();}
    finally{autosave?.resume();}
  }}]);$('s-reload-word').focus();
}
root.querySelectorAll('[data-file-action]').forEach(button=>button.addEventListener('click',()=>{
  closeMenu();if(preview || operationPending){message('请先完成或退出当前操作。');return;}
  const actions={import:selectImport,export:()=>exportFile(),reload:reloadSettings};
  Promise.resolve(actions[button.dataset.fileAction]()).catch(error=>message(error.message,'error'));
}));

function project(data) {
  const v=data.values,order=v.provider_order,journals=v.library;
  if(!Array.isArray(order) || order.length!==Object.keys(providerDefaults).length || new Set(order).size!==order.length || order.some(id=>!Object.hasOwn(providerDefaults,id)))throw new Error('provider_order 必须完整且不重复地列出所有支持的 Provider；请修正 YAML 后 Reload。');
  return {monitor:{name:v.name,aliases:{...(v.provider_aliases || {})},providerOrder:[...order],crossrefMailto:v.crossref_mailto || "",pubmedKeyAction:"keep",pubmedKey:v.pubmed_key_configured?keyMask:"",openalexKeyAction:"keep",openalexKey:v.openalex_key_configured?keyMask:"",
    workspace:v.output_dir,log:v.log_level,
    ...Object.fromEntries(pageLimitFields.map(([name,key])=>[key,v[name]])),institutionName:v.institution_name,
    idp:v.institution_idp_entity_id,useShibboleth:v.institution_use_shibboleth ?? false,
    productTenant:v.institution_product_tenant_id || '',galeLocation:v.institution_gale_location_id || '',
    institutionResource:v.institution_resource_url || ''},
    revisions:{pubmed_key_revision:v.pubmed_key_revision || "missing",openalex_key_revision:v.openalex_key_revision || "missing",monitor_revision_exists:v.monitor_revision_exists,monitor_revision_digest:v.monitor_revision_digest,
      library_revision_exists:v.library_revision_exists,library_revision_digest:v.library_revision_digest},
    library:{journals:journals.journals.map(j=>({id:j.issn || j.eissn,name:j.name,issn:j.issn || null,eissn:j.eissn || null,
        serviceId:j.access_service_id || null})),
      services:journals.access_services.map(s=>({id:s.id,name:s.name,url:s.access_url,method:s.access_method}))}};
}
const ordinaryMonitorFields={name:'name',log_level:'log',crossref_mailto:'crossrefMailto',provider_aliases:'aliases',provider_order:'providerOrder',...Object.fromEntries(pageLimitFields.map(([name,key])=>[name,key])),institution_name:'institutionName',institution_idp_entity_id:'idp',institution_use_shibboleth:'useShibboleth',institution_product_tenant_id:'productTenant',institution_gale_location_id:'galeLocation',institution_resource_url:'institutionResource'};
const libraryRevisionFields=['library_revision_exists','library_revision_digest'];
const ordinaryLibraryFields=['access_services','journals'];
function ordinaryValues(source=draft) {
  const monitor=Object.fromEntries(Object.entries(ordinaryMonitorFields).map(([field,key])=>[field,copy(source.monitor[key])]));
  return {
    ...monitor,
    'library.access_services':source.library.services.map(service=>({id:service.id,name:service.name,access_url:service.url,access_method:service.method})),
    'library.journals':source.library.journals.map(journal=>({name:journal.name,issn:journal.issn || '',eissn:journal.eissn || '',access_service_id:journal.serviceId || ''})),
  };
}
function packOrdinaryFields(values) {
  const packed={...values},library={};
  for(const field of ordinaryLibraryFields){
    const key='library.'+field;
    if(!Object.hasOwn(packed,key))continue;
    library[field]=packed[key];delete packed[key];
  }
  if(Object.keys(library).length)packed.library=library;
  return packed;
}
function ordinaryData(data) {
  return {base:Object.fromEntries(['monitor_revision_exists','monitor_revision_digest',...libraryRevisionFields].map(key=>[key,data.values[key]])),values:ordinaryValues(project(data))};
}
function applyOrdinaryValues(values) {
  for(const [field,key] of Object.entries(ordinaryMonitorFields))draft.monitor[key]=copy(values[field]);
  const projected=project({...serverState,values:{...serverState.values,...packOrdinaryFields(values)}});
  const libraryChanged=!same(draft.library,projected.library);
  if(libraryChanged)draft.library=projected.library;
  for(const input of document.querySelectorAll('[data-monitor]')){
    if(document.activeElement===input || !Object.values(ordinaryMonitorFields).includes(input.dataset.monitor))continue;
    const value=draft.monitor[input.dataset.monitor];if(input.type==='checkbox')input.checked=value;else if(input.value!==String(value??''))input.value=value??'';
  }
  if(libraryChanged){librarySources.render();}
}
function initializeAutosave(data,{restore=false}={}) {
  if(!autosave) {
    let storage;try{storage=localStorage;}catch{}
    autosave=createAutosave({storage,key:'allfold.library-settings-draft:'+data.config_path,
      write:async patch=>{
        const context=window.businessState.currentContext();
        const response=await fetch('/api/ui/settings/autosave',{method:'POST',cache:'no-store',headers:{Accept:'application/json','Content-Type':'application/json'},body:JSON.stringify({...patch,changes:packOrdinaryFields(patch.changes),csrf_token:allfoldUI.csrf_token})});
        const result=await response.json();if(!response.ok)throw Error(result.message || 'Autosave failed');
        if(context!==window.businessState.currentContext()) {
          reconcileRequired=true;
          message(result.saved?'配置提交已完成。Repository 已变化，请核对保留的草稿。':result.message,'error');
          return {...result,saved:false,outcome:'REVISION_CONFLICT'};
        }
        if(!result.saved){message(result.message || result.outcome,result.outcome==='TASK_ACTIVE'?'normal':'error');if(result.outcome==='INVALID_DRAFT')showIssues(result);return result;}
        return {...result,...ordinaryData(result),response:result};
      },
      onSaved:(result,values)=>{
        const data=result.response;setServerState(data);saved=project(data);draft.revisions=copy(saved.revisions);
        applyOrdinaryValues(values);
        reconcileRequired=false;updateDirty();renderProviderSettings();
        if(!window.businessState.connected()){window.businessState.invalidate('library');librarySources.invalidate();}
        clearValidationIssues();message('');
      },
      onRestore:values=>{applyOrdinaryValues(values);},
      onState:state=>{autosaveStatus=state;updateDirty();resumeSettingsObservation();},
    });
    window.allfoldAutosave={flush:async()=>{
      if(loading || operationPending || explicitDirty())return false;
      return await autosave.flush();
    },get status(){return autosave.status;},get dirty(){return autosave.dirty || explicitDirty();},get busy(){return autosave.busy || operationPending;}};
  }
  autosave.initialize(ordinaryData(data),{restore});
}
async function applyExplicit(source,approval={}, {skipFlush=false}={}) {
  if(operationPending || (!skipFlush && !await autosave?.flush()))return false;
  const retained=copy(draft.monitor),previous=copy(saved.monitor);
  source.revisions=copy(draft.revisions);
  const data=await formRequest('/settings/save',approval, {source});
  if(data.deletion_plan){
    const lines=data.deletion_plan.services.map(service=>'Service: '+service.name);
    for(const [id,members] of data.deletion_plan.service_members)for(const journal of members)lines.push(`${journal.name} → Unassigned (${id})`);
    showDialog('Confirm saved Service removal',`<p>影响由当前磁盘版本计算；Repository 和 Zotero 数据保留。</p>${memberList(lines)}`,[cancel,{label:'Confirm removal',primary:true,run:()=>applyExplicit(source,{confirm_settings_deletions:'yes',settings_deletion_proof:data.deletion_proof},{skipFlush:true})}]);return false;
  }
  if(!data.saved){showIssues(data);if(['PARTIAL_SAVE','REVISION_CONFLICT'].includes(data.save?.outcome))reconcileRequired=true;return false;}
  if(data.staleState){showIssues(data);return true;}
  setServerState(data);saved=project(data);draft=copy(saved);
  for(const key of ['workspace','pubmedKey','pubmedKeyAction','openalexKey','openalexKeyAction'])
    if(!same(retained[key],source.monitor[key]) || same(source.monitor[key],previous[key]))draft.monitor[key]=retained[key];
  initializeAutosave(data);syncMonitor();librarySources.render();updateDirty();showIssues(data);return true;
}
async function saveProviderKey(provider) {
  if(!await autosave?.flush())return false;
  const source=copy(saved);source.monitor[provider+'KeyAction']=draft.monitor[provider+'KeyAction'];source.monitor[provider+'Key']=draft.monitor[provider+'Key'];
  return applyExplicit(source);
}
for(const provider of ['pubmed','openalex']) {
  const button=document.createElement('button');button.type='button';button.className='s-button';button.textContent='Review API Key change';button.dataset.secretProvider=provider;
  $(`s-${provider}-key-status`).parentElement.append(button);
  button.addEventListener('click',()=>{
    const action=draft.monitor[provider+'KeyAction'];if(action==='keep'){message('API Key 没有待提交的修改。');return;}
    confirm(action==='clear'?'Clear API Key':'Replace API Key',`${providerName(provider)}：${action==='clear'?'删除本地 API Key。':'替换本地 API Key。'}凭据单独提交，不进入普通配置恢复存储。`,()=>saveProviderKey(provider));
  });
}
$('s-workspace-apply').addEventListener('click',()=>{
  const next=draft.monitor.workspace;
  confirm('Change Repository Path',`当前：${saved.monitor.workspace}。更改为：${next}。后续任务将读取新目录；原 Repository 文件保留。`,async()=>{
    if(!await autosave?.flush())return false;
    const source=copy(saved);source.monitor.workspace=next;return applyExplicit(source);
  });
});
workspaceRebuild.addEventListener('click',async()=>{
  const route='/api/ui/settings/repository-rebuild';
  let preview;
  setOperationPending(true);
  try {preview=await allfoldUI.request(route);}
  catch(error) {message(error.message,'error');return;}
  finally {setOperationPending(false);}
  confirm('Rebuild Repository',
    `永久清空 ${preview.path} 中的科研记录和 ${preview.original_count} 份已确认的原件，并在原目录建立空的 Repository。`,
    async()=>{
      setOperationPending(true);
      try {
        const result=await allfoldUI.request(route,{rebuild_token:preview.rebuild_token},{businessSnapshot:true});
        setServerState({...serverState,repository_rebuildable:false});
        message([`Repository 已重建。已清理 ${result.deleted_originals} 份原件。`,...(result.warnings || [])].join(' '),
          result.warnings?.length?'error':'normal');
      }finally {setOperationPending(false);}
    },'清空并重建');
});
const casSaveButton=document.createElement('button');casSaveButton.id='s-cas-save';casSaveButton.className='s-button';casSaveButton.textContent='Review credential change';$('s-institution-auth').append(casSaveButton);
const casRefresh=document.createElement('button');casRefresh.className='s-button';casRefresh.textContent='Re-read credential status';$('s-institution-auth').append(casRefresh);
casRefresh.addEventListener('click',async()=>{if(casAPI && !operationPending)await loadCASStatus({resetDraft:false});});
casSaveButton.addEventListener('click',()=>{
  const action=casPasswordAction();
  if(!casDirty()){message('机构凭据没有待提交的修改。');return;}
  if(casSaved.revision===null){casError='安全存储版本无法读取，草稿保留；请先重新读取状态。';renderCAS();return;}
  confirm(action==='clear'?'Clear CARSI credentials':'Replace CARSI credentials',action==='clear'?'清除 Electron 安全存储中的机构用户名与密码。':'仅替换 Electron 安全存储中的机构凭据。当前页面不会显示已保存密码。',async()=>{
    if(!await autosave?.flush())return false;
    if(action!=='clear' && (!casDraft.username.trim() || (!casSaved.configured && action!=='replace'))){casError=casErrorText('cas_credentials_required');renderCAS();return false;}
    setOperationPending(true);
    try {
      const response=await fetch('/api/ui/settings/credentials',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({csrf_token:allfoldUI.csrf_token,operation:action==='clear'?'clear':'save',username:casDraft.username.trim(),password:action==='replace'?casDraft.password:'',expected_revision:casSaved.revision})});
      const result=await response.json();
      if(!response.ok || !result.ok){credentialsRefreshDeferred=true;casError=casErrorText(result.error);renderCAS();message(result.message || casError,'error');return false;}
      casReadVersion++;casHasBaseline=true;casSaved={configured:result.configured,username:result.username,revision:result.revision};casDraft={username:result.username,password:result.configured?keyMask:''};casError='';renderCAS();updateDirty();
      if(result.message)message(result.message,'error');
      return true;
    }catch{credentialsRefreshDeferred=true;casError='凭据提交结果无法确认；草稿保留，请重新读取安全存储状态后核对。';renderCAS();return false;}
    finally{setOperationPending(false);}
  });
});
$('s-autosave-retry').addEventListener('click',()=>void autosave?.retry());
$('s-autosave-reconcile').addEventListener('click',async()=>{
  if(autosave?.busy)return;
  try {
    const actual=await allfoldUI.request('/api/ui/settings');
    const actualData=ordinaryData(actual);
    const lines=Object.entries(ordinaryValues()).filter(([field,value])=>!same(value,actualData.values[field])).map(([field])=>field);
    showDialog('Review saved configuration',`<p>磁盘已重新读取。保留草稿与磁盘不同的字段：</p>${memberList(lines)}<p>重新应用会以当前磁盘版本再次验证；Reload 将丢弃草稿。</p>`,[cancel,{label:'Reload / discard draft',run:reloadSettings},{label:'Reapply retained draft',primary:true,run:async()=>{
      setServerState(actual);saved=project(actual);draft.revisions=copy(saved.revisions);reconcileRequired=false;autosave.rebase(actualData);return await autosave.flush();
    }}]);
  }catch(error){message(error.message,'error');}
});
for(const input of document.querySelectorAll('[data-monitor]'))if(!['workspace','pubmedKey','openalexKey'].includes(input.dataset.monitor))input.addEventListener('blur',()=>{if(!institutionInputInvalid)void autosave?.flush();});
window.addEventListener('beforeunload',event=>{if(dirty() || autosave?.busy){event.preventDefault();event.returnValue='仍有待提交的配置；普通草稿可在恢复后核对，凭据不会进入恢复存储。';}});

function adoptState(data) {
  const firstLoad=!serverState;setServerState(data);allfoldUI.csrf_token=data.csrf_token;saved=project(data);draft=copy(saved);revision++;
  loading=false;reconcileRequired=false;initializeAutosave(data,{restore:firstLoad});syncMonitor();librarySources.render();setOperationPending(operationPending);
}
function resumeSettingsObservation() {
  if(!deferredSettings || settingsObservationQueued || operationPending || autosave?.busy)return;
  settingsObservationQueued=true;
  // The form request's caller applies its ACK after the request releases its
  // busy flag. Wait for that continuation before comparing the socket echo.
  queueMicrotask(()=>queueMicrotask(()=>{
    settingsObservationQueued=false;
    if(!deferredSettings || operationPending || autosave?.busy)return;
    const echoed=deferredSettings;
    deferredSettings=null;
    if(!same(echoed.values,serverState?.values))window.businessState.invalidate('settings');
  }));
}
function observeSettings(data,{error}={}) {
  if(error && loading){message(error.message,'error');return;}
  if(data===null){deferredSettings=null;return;}
  if(!data)return;
  maintenance=data.maintenance===true;
  if(!saved) {
    adoptState(data);void loadCASStatus({background:true});
    if(data.issues?.length)message(data.issues.map(i=>`${i.message}${i.path?' · '+i.path:''}`).join('\n'),'error');
    return;
  }
  if(operationPending || autosave?.busy) {
    deferredSettings=data;
    updateDirty();return;
  }
  const next=project(data);
  if(same(saved,next)) {
    setServerState(data);updateDirty();return;
  }
  if(!autosave.observe(ordinaryData(data),{protect:autosave.dirty || explicitDirty() || !!preview || dialog.classList.contains('s-crop-dialog') || reconcileRequired})) {
    reconcileRequired=true;updateDirty();return;
  }
  const libraryChanged=!same(saved.library,next.library);
  setServerState(data);saved=next;draft=copy(saved);revision++;
  syncMonitor();
  if(libraryChanged){librarySources.render();}
  updateDirty();
}
function refreshCredentialAvailability() {
  if(operationPending){credentialsRefreshDeferred=true;return;}
  credentialsRefreshDeferred=false;
  void loadCASStatus({background:true});
}
function submission(source=draft) {
  if(institutionInputInvalid)throw new Error('请从候选列表选择机构，或清空选择。');
  for(const provider of ['pubmed','openalex'])syncKey(provider);
  const form=new FormData(),m=source.monitor;
  for(const [field,key] of Object.entries({name:'name',crossref_mailto:'crossrefMailto',pubmed_key_action:'pubmedKeyAction',openalex_key_action:'openalexKeyAction',
    output_dir:'workspace',log_level:'log',...Object.fromEntries(pageLimitFields.map(([name,key])=>[name,key])),
    institution_name:'institutionName',institution_idp_entity_id:'idp'}))form.set(field,String(m[key]??''));
  for(const id of m.providerOrder)form.append('provider_order',id);
  for(const [id,alias] of Object.entries(m.aliases))form.set('provider_alias_'+id,alias);
  form.set('institution_use_shibboleth',m.useShibboleth?'1':'');
  form.set('institution_product_tenant_id',m.productTenant);
  form.set('institution_gale_location_id',m.galeLocation);
  form.set('institution_resource_url',m.institutionResource);
  for(const [key,value] of Object.entries(source.revisions))form.set(key,value);
  const journals=source.library.journals;
  journals.forEach((j,i)=>{for(const [key,value] of Object.entries({journal_name:j.name,journal_issn:j.issn || '',journal_eissn:j.eissn || '',
    journal_access_service_id:j.serviceId || '',journal_order:String(i)}))form.append(key,value);});
  for(const s of source.library.services)for(const [key,value] of Object.entries({service_id:s.id,service_name:s.name,service_access_url:s.url,service_access_method:s.method}))form.append(key,value);
  return form;
}
async function formRequest(path,extra={},options={}) {
  if(operationPending)throw new Error('当前操作尚未结束。');
  const form=options.draft===false?new FormData():submission(options.source || draft);
  if(path==='/settings/save')for(const provider of ['pubmed','openalex'])if((options.source || draft).monitor[provider+'KeyAction']==='replace')form.set(provider+'_api_key',(options.source || draft).monitor[provider+'Key']);
  form.set('csrf_token',allfoldUI.csrf_token || '');for(const [key,value] of Object.entries(extra))form.set(key,value);
  const business=window.businessState,dispatchedContext=business.currentContext(),dispatchedGeneration=business.currentGeneration();
  const libraryRequest=path.startsWith(libraryPath+'/'),headers={Accept:'application/json'};
  if(libraryRequest && dispatchedContext)headers['X-Allfold-State-Context']=dispatchedContext;
  setOperationPending(true);
  try {
    let response;
    try {response=await fetch(path,{method:'POST',headers,body:form,cache:'no-store'});}
    catch {if(path==='/settings/save')reconcileRequired=true;throw new Error('无法连接 Allfold；草稿保留，请确认服务仍在运行。');}
    const stamp=response.headers.get('X-Allfold-State-Context');
    const superseded=()=>{
      if(libraryRequest && dispatchedGeneration!==business.currentGeneration())return true;
      if(stamp && !business.observeContext(stamp))return true;
      return (!stamp || libraryRequest) && dispatchedContext!==business.currentContext();
    };
    if(options.download && response.ok && response.headers.get('Content-Disposition')){
      const filename=response.headers.get('Content-Disposition').match(/filename="([^"]+)"/)?.[1] || 'research-scope.md';
      const blob=await response.blob();
      if(superseded())throw allfoldUI.staleResponse('Library');
      return {blob,filename};
    }
    let data;
    try{data=await response.json();}catch{if(path==='/settings/save')reconcileRequired=true;throw new Error('服务响应无法读取；请 Reload 核对磁盘状态，当前草稿保留。');}
    if(superseded()){
      if(options.readOnly)throw allfoldUI.staleResponse('Library');
      // A write can have committed before its returned configuration became stale.
      data.staleState=true;
    }
    if(!response.ok){const error=new Error(data.message || data.reset_error || `请求失败 (${response.status})`);error.state=data;throw error;}
    return data;
  } finally {setOperationPending(false);}
}
function clearValidationIssues() {
  document.querySelectorAll('.s-validation-error').forEach(node=>node.remove());
  document.querySelectorAll('[data-monitor]').forEach(input=>input.setAttribute('aria-invalid','false'));
}
function showIssues(data) {
  const issues=data.issues || [],validation=data.validation?.issues || [];
  const all=[...new Map([...issues,...validation].map(i=>[JSON.stringify([i.field,i.message]),i])).values()];
  const texts=[...new Set(all.map(i=>i.message))];
  message([data.message,...texts].filter(Boolean).join(' '),data.saved?'normal':'error');
  const fields={pubmed_api_key:'pubmedKey',openalex_api_key:'openalexKey',name:'name',crossref_mailto:'crossrefMailto',pubmed_key_action:'pubmedKeyAction',openalex_key_action:'openalexKeyAction',output_dir:'workspace',
    log_level:'log',...Object.fromEntries(pageLimitFields.map(([name,key])=>[name,key])),
    'institution.name':'institutionName','institution.idp_entity_id':'institutionName',
    'institution.use_shibboleth':'useShibboleth','institution.product_tenant_id':'productTenant','institution.gale_location_id':'galeLocation','institution.institution_resource_url':'institutionResource','institution':'institutionName',workflow:'managedPageGlobalLimit'};
  clearValidationIssues();
  let first;
  for(const issue of all){const key=fields[issue.field];if(!key)continue;const input=document.querySelector(`[data-monitor="${key}"]`);if(!input)continue;input.setAttribute('aria-invalid','true');
    const hint=document.createElement('span');hint.className='s-field-error s-validation-error';hint.textContent=issue.message;input.parentElement.append(hint);first ||= input;}
  if(all.length){if(preview)closePreview();if(dialog.open)dialog.close();}
  const aliasIssue=all.find(issue=>issue.field?.startsWith('provider_aliases'));
  if(!first && aliasIssue){
    const provider=aliasIssue.field.split('.').at(-1);
    if(providerOrder().includes(provider))selectedProvider=provider;
    if(openSettings('settings',true)){settingsPage.querySelector('[data-settings-open="application"]').click();renderProviderDetails();$('s-provider-alias').focus();}
  }
  if(!first && all.some(issue=>/library|journal|access_service/.test(issue.field || '')))openSettings('library-page',true);
  if(first){
    if(loginAccess.contains(first)){
      if(!openAccess())return;
      $('login-access').open=true;
    }else{
      if(!openSettings('settings',true))return;
      settingsPage.querySelector('[data-settings-open="application"]')?.click();
      const provider=first.closest('[data-provider-settings]')?.dataset.providerSettings;
      if(provider){selectedProvider=provider;renderProviderDetails();}
    }
    first.focus();
  }
}
async function acceptOperation(data) {
  if(data.saved){if(preview)closePreview();if(!data.staleState)adoptState(data);showIssues(data);return true;}
  if(data.save?.outcome==='PARTIAL_SAVE')reconcileRequired=true;
  showIssues(data);updateDirty();return false;
}
async function saveDraft(after=()=>{}) {
  if(operationPending || loading || explicitDirty()) {message('凭据和 Repository Path 修改须先独立确认；普通配置草稿保留。','error');return false;}
  if(!await autosave?.flush())return false;
  await after();return true;
}

const healthRefresh=$('s-health-refresh'), healthResult=$('s-health-result');
healthRefresh.addEventListener('click',async()=>{
  healthRefresh.disabled=true;
  try {
    const data=await allfoldUI.request('/api/ui/settings/diagnostics/health');
    healthResult.textContent=data.health_config_error ||
      (data.health_repository?.initialized?'Repository 已就绪。':'Repository 尚未初始化。');
  }catch(error){healthResult.textContent=error.message;}
  finally {healthRefresh.disabled=false;}
});
$('s-browser-session-reset').addEventListener('click',()=>{
  confirm('Browser Session Reset','结束正在执行的 Browser 操作，关闭页面并清除 Cookie、站点数据和缓存。',async()=>{
    try {
      await allfoldUI.request('/api/browser/session/reset',{confirmation:'reset'});
      const result=$('s-browser-session-result');result.textContent='Browser Session 已重置。';result.hidden=false;
      return true;
    }catch(error){allfoldUI.notice(error.message);return false;}
  });
});
let resetPreviewQueue=Promise.resolve();
function resetControl(section) {
  const scope=section.dataset.resetScope;
  const review=section.querySelector('[data-reset-confirm]'),status=section.querySelector('[role="status"]');
  let plan=null,version=0,confirmationVersion=0;
  const available=()=>section.open;
  function clear() {
    version++;plan=null;review.disabled=true;
    if(confirmationVersion===dialogVersion && dialog.open)dialog.close();
    confirmationVersion=0;
  }
  function refresh() {
    clear();
    if(!available())return;
    const requestedVersion=version;
    const current=()=>requestedVersion===version && available();
    status.textContent='正在确认目标…';
    // Confirm only the newest preview requested by this dialog.
    resetPreviewQueue=resetPreviewQueue.then(async()=>{
      if(!current())return;
      try {
        const data=await allfoldUI.request('/api/ui/settings/reset-preview?scope='+scope);
        if(!current())return;
        plan=data;status.textContent=data.reset_error || resetImpact(data.reset_plan);
        review.disabled=!data.reset_token;
      }catch(error){if(current())status.textContent=error.message;}
    });
  }
  section.addEventListener('toggle',refresh);
  section.querySelector('[data-reset-cancel]').addEventListener('click',()=>{clear();section.open=false;});
  review.addEventListener('click',()=>{
    if(!available() || !plan?.reset_token)return;
    const selected=plan;
    const opened=confirm('Confirm Logs Reset',resetImpact(selected.reset_plan),async()=>{
      if(!available() || plan!==selected || !dialog.open || opened!==dialogVersion)return false;
      try {
        const result=await formRequest(`/settings/${scope}-reset`,{reset_token:selected.reset_token},{draft:false});
        if(plan===selected)status.textContent=resetReport(result);
      }catch(error){
        if(plan===selected)status.textContent=error.state?resetReport(error.state):error.message;
      }finally{if(plan===selected)clear();}
    },'清除 Logs');
    confirmationVersion=opened;
  });
  return {section,refresh,clear};
}
const resetControls=Array.from(settingsPage.querySelectorAll('[data-reset-scope]'),resetControl);
function setServerState(data) {
  const resetChanged=serverState && serverState.values.monitor_revision_digest!==data.values.monitor_revision_digest;
  serverState=data;
  if(resetChanged)for(const control of resetControls)control.refresh();
}
function resetReport(data) {
  const producers=data?.reset_result;
  const values=[producers?.native,producers?.python].filter(Boolean);
  return [data?.reset_error,values.length?`日志文件：已删除 ${values.reduce((n,p)=>n+(p.deleted || 0),0)}；未删除 ${values.reduce((n,p)=>n+(p.failed || 0),0)}。`:''].filter(Boolean).join(' ');
}
$('s-export-diagnostics').addEventListener('click',async()=>{
  const button=$('s-export-diagnostics');button.disabled=true;
  $('s-export-diagnostics-status').textContent='正在生成本地诊断包…';
  try {await window.allfoldHistory.exportTask();$('s-export-diagnostics-status').textContent='诊断包已生成，仅在本地下载。';}
  catch(error){$('s-export-diagnostics-status').textContent=error.message;}
  finally {button.disabled=false;}
});
async function loadSettings() {
  try {
    const data=await window.businessState.refresh('settings');
    if(data && saved){adoptState(data);await loadCASStatus();}
  }catch(error){message(error.message,'error');}
}
const developerModeToggle=$('s-developer-mode');
function syncDeveloperMode() {developerModeToggle.checked=window.visualDebug.enabled;}
syncDeveloperMode();
window.addEventListener('developer-mode-change',syncDeveloperMode);
developerModeToggle.addEventListener('change',()=>{
  const enabled=developerModeToggle.checked;
  window.visualDebug.setEnabled(enabled);
  window.dispatchEvent(new Event('developer-mode-change'));
  try{localStorage.setItem(window.visualDebug.developerModeKey,String(enabled));}
  catch{message('Developer Mode 已切换，但浏览器不允许保存该设置。','error');}
});
const presentationPreferences=[
  {id:'s-skip-startup-intro',read:'skipStartupIntro',write:'setSkipStartupIntro'},
];
function syncPresentationPreferences() {
  for(const {id,read} of presentationPreferences)$(id).checked=window.allfoldUIPreferences[read]();
}
syncPresentationPreferences();
for(const {id,write} of presentationPreferences)$(id).addEventListener('change',()=>{
  try {window.allfoldUIPreferences[write]($(id).checked);}
  catch {message('界面偏好已切换，但本机不允许保存该设置。','error');}
});
window.addEventListener('ui-preferences-changed',syncPresentationPreferences);
void loadInstitutionCatalog();
root.querySelector('.s-content').inert=loginAccess.inert=true;
$('s-library-page').inert=true;
window.businessState.watch('settings',(data,metadata)=>{
  try {observeSettings(data,metadata);}catch(error){message(error.message,'error');}
});
window.businessState.onChange('credentials',refreshCredentialAvailability);
window.addEventListener('pagehide',event=>{

  if(!event.persisted)autosave?.dispose();
});
