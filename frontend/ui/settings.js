// RhinE / RhineLabUI MIT adaptation; see SOURCES.md and licenses/.
import {groupJournals} from './library-groups.js';
import {createLibraryGrid} from './library-grid.js';
import {createAutosave} from './settings-autosave.js';
import {renderRunResult} from './run-results.js';
import {readImportChoices,renderImportRows} from './research-scope-import.js';
import {providerNames as providerDefaults} from './business-results.js';
import {resetImpact} from './history-view.js';
const keyMask='••••••••',libraryPath='/api/ui/library';
const root=document.getElementById('configuration-workspace');
const markup=document.createElement('template');
markup.innerHTML=`<header class="s-header">
<div class="s-header-actions">
<span id="s-dirty" class="s-dirty">Saved baseline</span>
<button id="s-undo" class="s-button" disabled>UNDO</button>
<button id="s-autosave-retry" class="s-button" hidden>Retry</button><button id="s-autosave-reconcile" class="s-button" hidden>Review saved state</button>
</div>
</header>
<p id="s-message" class="s-message" role="status" aria-live="polite" hidden>
</p>
<div class="s-content">
<section id="s-settings" class="s-panel workbench-layout" hidden aria-labelledby="settings-open">
<div class="s-settings-main">
<fieldset class="s-setting-group">
<legend>Monitor</legend>
<label class="s-setting-row" data-field="name">
<span class="s-setting-label">Monitor Name</span>
<input type="text" data-monitor="name" >
</label>
</fieldset>
<fieldset class="s-setting-group">
<legend>Workflow</legend>
<label class="s-setting-row s-field-wide" data-field="workspace">
<span class="s-setting-label">Output Workspace</span>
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
<p class="s-help">开启后从顶部 INSPECTOR 调节界面。开发模式下拖动 Sidebar 只修改开发覆盖，关闭后恢复普通偏好。Paper 工具仍在底栏。</p>
<label class="s-setting-row s-check s-field-wide">
<input id="s-disable-fullscreen" type="checkbox">
<span class="s-setting-label">禁用全屏运行界面</span>
</label>
<p class="s-help">Discover 在 Workflows 中显示进度。设置对下次任务生效。</p>
      <details>
<summary>Workspace Health</summary>
<div class="s-diagnostic">
<p id="s-health-result">Not checked. 使用已保存路径。</p>
<button data-diagnostic="health" class="s-button">Refresh</button>
</div>
</details>
      <details>
<summary>Diagnostics</summary>
<div class="s-diagnostic">
<p class="s-help">导出当前配置中保留的最近诊断，不含网页正文、凭据或 Workspace 文件。仅在本地下载，不自动上传。</p>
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
<details class="s-reset" name="settings-reset" data-reset-scope="workspace" hidden>
<summary>Workspace Reset</summary>
<div class="s-reset-confirm">
<div class="s-actions">
<button type="button" class="s-button" data-reset-cancel>Cancel</button>
<button type="button" class="s-button s-primary" data-reset-confirm disabled>Review Workspace Reset</button>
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
<section id="s-run" class="workflow-section" aria-labelledby="discover-heading">
<header class="workflow-heading"><h2 id="discover-heading" tabindex="-1">Discover</h2></header>
<fieldset id="s-run-inputs" class="s-setting-group" aria-label="Search configuration">
<label class="s-setting-row s-field-wide" data-field="expression">
<span class="s-setting-label">Keyword expression</span>
<textarea data-monitor="expression" rows="5" spellcheck="false">
</textarea>
<span class="s-help">AND / OR、括号、精确短语 &quot;…&quot;、词尾 *（至少 4 字符）；不支持 NOT 或邻近查询。</span>
</label>
<label class="s-setting-row" data-field="from">
<span class="s-setting-label">Start Month</span>
<input type="month" data-monitor="from" >
</label>
<label class="s-setting-row" data-field="to">
<span class="s-setting-label">End Month</span>
<input type="month" data-monitor="to" >
</label>
</fieldset>
<div id="s-run-operations" class="s-run-operations">
<fieldset class="s-setting-group"><legend>Journal Discovery</legend><div id="s-discovery-providers"></div></fieldset>
<div class="s-run-operation"><button class="s-button" data-run-start disabled>Run ↗</button><p class="s-help" id="s-run-reason"></p></div>
<p class="s-help">Run 完成检索、必要身份确认与基础 Paper 登记后结束；日期、摘要、PDF 线索与必要预印本查询由 Workspace 独立采集。</p>
</div>
<div id="s-run-inline-host"></div>
<section class="s-run-history" aria-label="Run results">
<div class="s-context-title">LAST RUN</div>
<div id="s-run-records"><p class="s-help">正在读取最近运行结果…</p></div>
<p id="s-run-feedback" class="s-help" role="status" aria-live="polite"></p>
<div class="s-actions"><button id="s-run-retry" class="s-button" hidden>Retry Workspace refresh</button>
<button id="s-run-refresh" class="s-button">Refresh</button></div>
</section>
<section class="s-provider-settings" aria-labelledby="s-provider-heading">
<h3 id="s-provider-heading">Providers</h3>
<div id="s-providers" role="group" aria-label="Provider"></div>
<div id="s-run-provider">
<div class="s-provider-tools">
<label class="s-provider-alias"><span>Provider name</span><input id="s-provider-alias" maxlength="120" autocomplete="off"></label>
<div class="s-directory-order">
<button id="s-provider-up" class="s-button" aria-label="Move Provider up">↑</button><button id="s-provider-down" class="s-button" aria-label="Move Provider down">↓</button>
</div>
</div>
<div class="s-run-query">
<span class="s-eyebrow">SEARCH EXPRESSION / READ ONLY</span>
<pre id="s-run-expression" aria-live="polite">
</pre>
<p id="s-run-expression-error" class="s-field-error" role="status">
</p>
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
<fieldset data-provider-settings="europe_pmc" class="s-setting-group" aria-label="Europe PMC role" hidden><p class="s-help">Europe PMC 仅按已确认的正式 PMID 定向补全 PPR 关联；不执行期刊 Discovery。</p></fieldset>
<fieldset data-provider-settings="crossref" class="s-setting-group" aria-label="Crossref settings" hidden>
<label class="s-setting-row" data-field="crossrefMailto">
<span class="s-setting-label">Contact Email</span>
<input type="email" data-monitor="crossrefMailto" >
</label>
</fieldset>

<section data-provider-settings="wos" hidden>
<p id="s-wos-access-status" class="s-help">Web of Science 使用 Login 中已准备的 Service 页面。</p>
<button id="s-wos-access" class="s-button">Open Login</button>
</section>
</div>
</section>
</section>
<section id="s-library-page" class="s-panel workbench-layout" aria-labelledby="library-open" hidden>
<nav class="navigation-rail" aria-label="Library navigation"><div id="s-journal-scope" class="rail-group" role="group" aria-label="Journal scope"><button class="rail-button" data-sidebar-trigger="subject" title="GROUP" aria-label="Group"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 5h7l2 3h9v12H3z"/></svg></button><button class="rail-button" data-sidebar-trigger="access" title="SERVICE" aria-label="Service"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 10h16v11H4zM8 10V7a4 4 0 0 1 8 0v3M12 14v3"/></svg></button><button class="rail-button" data-sidebar-trigger="custom" title="LABEL" aria-label="Label"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 3 9 1 9 9-8 8-9-9z"/><circle cx="8" cy="8" r="1"/></svg></button></div><div id="s-journal-layout" class="rail-group" role="group" aria-label="Journal layout"><button class="rail-button" data-layout="array" title="ARRAY" aria-label="ARRAY"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 15l6-9h10l-6 9zM4 15v3h10l6-9V6M14 15v3"/></svg></button><button class="rail-button" data-layout="grid" title="GRID" aria-label="GRID"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"/></svg></button></div></nav><aside id="journal-directory-sidebar" class="workspace-sidebar" data-sidebar="left" aria-label="Journal directory" tabindex="-1" hidden><div class="sidebar-resize" role="separator" tabindex="0" aria-label="Resize Directory" aria-orientation="vertical"></div><div class="sidebar-heading"><span id="journal-directory-title">GROUP</span><button data-sidebar-close aria-label="Close Directory">×</button></div>
<div id="s-entities" class="s-directory-list" data-sidebar-list></div>
<div class="s-directory-order"><button id="s-edit-entity" class="s-button" title="Edit Group" aria-label="Edit Group">Edit</button><button id="s-new-entity" class="s-button">+</button><button id="s-delete-entity" class="s-button" disabled>−</button><button id="s-entity-up" class="s-button">↑</button><button id="s-entity-down" class="s-button">↓</button></div>
<div id="s-entity-detail" hidden></div>
</aside>
<div class="s-browser workspace-content" tabindex="-1"><div class="s-browser-head s-journals-head"><h2 id="s-journals-title" data-journal-title>All Journals</h2>
<div class="s-journal-add"><button id="s-add-journal" class="s-button">+ JOURNAL</button></div></div>
<p id="s-library-feedback" class="s-help" role="status" hidden></p>
<div id="library-center"><div id="s-journals" class="s-journal-grid" hidden></div></div></div>
<aside id="journal-sidebar" class="workspace-sidebar" data-sidebar="right" aria-label="Journal File" hidden>
<div class="sidebar-resize" role="separator" tabindex="0" aria-label="Resize Journal File" aria-orientation="vertical"></div>
<div class="sidebar-heading"><span>JOURNAL FILE</span><button data-sidebar-close aria-label="Close Journal File">×</button></div>
<div class="sidebar-scroll">
<p id="s-journal-file-empty" class="s-help">选择 Journal 查看资料。</p>
<article id="s-journal-file" hidden>
<header>
<p class="s-file-context">Library / <span id="s-file-group"></span></p>
<h2 id="s-file-title"></h2><p id="s-file-identifiers"></p>
</header>
<section aria-labelledby="s-file-cover-heading"><h3 id="s-file-cover-heading">Cover</h3>
<div id="s-file-cover" class="s-card-art" hidden></div>
<p id="s-file-cover-status" class="s-cover-status" role="status"></p>
<div class="s-cover-controls"><button data-cover="search" class="s-button">Search</button>
<button data-cover="upload" class="s-button">Upload</button><button data-cover="crop" class="s-button">Crop</button>
</div></section>
<section aria-labelledby="s-file-profile-heading" hidden><h3 id="s-file-profile-heading">Profile</h3><dl id="s-journal-publication"></dl></section>
<section aria-labelledby="s-file-organization-heading"><h3 id="s-file-organization-heading">Organization</h3>
<label>Group<select id="s-journal-group"></select></label>
<label>Service<select id="s-journal-service"></select></label>
<button id="s-journal-service-choice" class="s-button">Discover / choose Service</button>
<div class="s-label-field"><span id="s-label-caption">Label</span><details id="s-journal-labels" class="s-label-select">
<summary aria-labelledby="s-label-caption s-label-summary"><span id="s-label-summary"></span></summary>
<div class="s-label-options" role="group" aria-label="Label assignments"></div></details></div></section>
<section aria-labelledby="s-file-actions-heading"><h3 id="s-file-actions-heading">Actions</h3>
<button id="s-remove-journal" class="s-button">Remove Journal</button></section>
</article></div></aside><nav class="tool-rail" aria-label="Library tools"><button class="rail-button" data-sidebar-trigger="file" aria-controls="journal-sidebar" title="Journal File" aria-label="Journal File"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 3h16v18H4zM8 7h8M8 12h8M8 17h4"/></svg></button></nav></section>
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
for(const [panel,page]of [['s-library-page','library-view'],['s-run','workflows-content'],['s-settings','settings-view']]){
  $(page).append(markup.content.querySelector('#'+panel));
}
root.querySelector('.s-content').append(markup.content.querySelector('#s-file-preview'));
document.body.append(markup.content.querySelector('#s-dialog'));
const shell=$('settings-shell'),header=markup.content.querySelector('.s-header');

shell.append(markup.content.querySelector('#s-message'),header.querySelector('.s-header-actions'));header.remove();
const settingsPage=$('s-settings');

for(const button of root.querySelectorAll('[data-diagnostic]')){
 const summary=button.closest('details').querySelector('summary'),name=document.createElement('span'),status=document.createElement('span');
 name.className='s-diagnostic-name';name.textContent=summary.textContent;status.id=`s-${button.dataset.diagnostic}-summary`;status.className='s-diagnostic-summary';status.textContent='Not checked';summary.replaceChildren(name,status);
}
// Reparent the existing controls; one controller and one saved source own them.
const icon=(path)=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>`;
function rail(label,buttons,tool=false) {
  const node=document.createElement('nav');node.className=tool?'tool-rail':'navigation-rail';node.setAttribute('aria-label',label);node.innerHTML=buttons;return node;
}
const runPanel=$('s-run'),loginAccess=$('login-access-settings');
const monitorName=settingsPage.querySelector('[data-field="name"]');
$('s-run-inputs').prepend(monitorName);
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
settingsPage.querySelector('.s-settings-main').querySelector('fieldset').remove();
const applicationGroup=settingsPage.querySelector('.s-settings-main fieldset');applicationGroup.querySelector('legend').textContent='Application';applicationGroup.dataset.settingsSection='application';
const workspaceApply=document.createElement('button');workspaceApply.id='s-workspace-apply';workspaceApply.className='s-button';workspaceApply.textContent='Review Workspace change';applicationGroup.append(workspaceApply);
const pageLimitsGroup=concurrencyGroup(pageLimitFields,'Browser pages');pageLimitsGroup.dataset.settingsSection='application';settingsPage.querySelector('.s-settings-main').append(pageLimitsGroup);
const developerGroup=document.createElement('fieldset');developerGroup.className='s-setting-group';developerGroup.dataset.settingsSection='developer';developerGroup.innerHTML='<legend>Developer</legend>';
for(const [id,group] of [['s-disable-fullscreen',applicationGroup],['s-developer-mode',developerGroup]]){const label=$(id).closest('label'),help=label.nextElementSibling;group.append(label);if(help?.matches('.s-help'))group.append(help);}
const dataGroup=document.createElement('section');dataGroup.dataset.settingsSection='data';dataGroup.innerHTML='<h2>Data</h2>';
const workspaceReset=settingsPage.querySelector('[data-reset-scope="workspace"]');
const files=$('s-files').closest('.s-files');
dataGroup.append(files,settingsPage.querySelector('[data-reset-scope="logs"]'),$('s-browser-session-controls'));
developerGroup.append(workspaceReset);
settingsPage.querySelector('.s-settings-main').append(dataGroup,developerGroup);
for(const node of settingsPage.querySelectorAll('[data-settings-section]'))node.hidden=node.dataset.settingsSection!=='application';
const settingsMain=settingsPage.querySelector('.s-settings-main');settingsMain.classList.add('workspace-content');settingsMain.tabIndex=-1;
const settingsButtons=['application','data','developer'].map((name,index)=>`<button class="rail-button" data-settings-open="${name}" title="${name[0].toUpperCase()+name.slice(1)}" aria-label="${name[0].toUpperCase()+name.slice(1)}">${icon(['M4 4h16v16H4zM8 8h8M8 12h8M8 16h4','M4 5h16v14H4zM8 9h8M8 13h8','M8 5 2 12l6 7M16 5l6 7-6 7M14 3l-4 18'][index])}</button>`).join('');
settingsPage.prepend(rail('Settings navigation',settingsButtons));
settingsPage.append(rail('Settings tools',`<button class="rail-button" data-sidebar-trigger="system" title="System / Diagnostics" aria-label="System / Diagnostics">${icon('M4 4h16v16H4zM12 10v7M12 7v1')}</button>`,true));
for(const button of settingsPage.querySelectorAll('[data-settings-open]'))button.addEventListener('click',()=>{for(const node of settingsPage.querySelectorAll('[data-settings-section]'))node.hidden=node.dataset.settingsSection!==button.dataset.settingsOpen;for(const entry of settingsPage.querySelectorAll('[data-settings-open]'))entry.setAttribute('aria-pressed',String(entry===button));});
settingsPage.querySelector('[data-settings-open="application"]').setAttribute('aria-pressed','true');
for(const host of [$('s-run-inputs'),settingsMain,$('s-institution')]){const status=document.createElement('p');status.className='s-help s-domain-save-status';status.dataset.autosaveStatus='';host.append(status);}
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const copy=value=>structuredClone(value);
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const reduced=()=>window.allfoldAppearance.current.reducedMotion;
const views=['library-page','settings'];
const navigation={'library-page':'library',settings:'settings'};
const transitions=new Map(views.map(view=>[view,new SurfaceTransition($('s-'+view),$('s-'+view),180,180)]));
let saved=null,draft=null,view='settings',preview=null,revision=0,loading=true,operationPending=false;
let serverState=null,reconcileRequired=false,autosave=null;
let deferredSettings=null,settingsObservationQueued=false,credentialsRefreshDeferred=false,maintenance=false;
let autosaveStatus={status:'Saved',dirty:false,busy:false,storageError:''};
let institutions=[],institutionInputInvalid=false,institutionCatalogMessage='正在加载本地机构名录。';
const casAPI=typeof window.allfoldDesktop?.casStatus==='function'?window.allfoldDesktop:null;
let casSaved={configured:false,username:'',revision:null},casDraft={username:'',password:''},casError='',casReadVersion=0,casHasBaseline=false;
const casEditVersions={username:0,password:0};
let selectedProvider,queryPreview=null,runState=null,expressionTimer,expressionVersion=0;
let libraryLayout='array',gridDirty=true,shelvesDirty=true;
let journalTitleScroll=null;
const ui={scope:'subject',directory:{subject:'all',access:'all',custom:'all'},journal:null};
let assignmentUndo=null;
const covers=new Map();
let libraryState=null,journalMetadata={};
const identifiers=j=>[j.issn,j.eissn].filter(Boolean);
let coverJob={phase:'Idle',journal_key:null,busy:false,supported:false};
const coverReads=new Map();
const coverChanges=new Set();
const dialog=$('s-dialog');let dialogFocus=null,dialogVersion=0;
let entityEditor=null;
const libraryLayoutHost=window.allfoldLayout.create({root:$('s-library-page'),onViewChange:(_,scope)=>setLibraryScope(scope)});
libraryShelves.mount($('library-center'),selectJournal);
const journalGrid=createLibraryGrid($('s-journals'),{select:selectJournal,coverOf:j=>covers.get(j.id),coverStyle});
window.allfoldLayout.create({root:settingsPage});
let cropEditor=null;
const configurationDirty=()=>Boolean(saved && draft && !same(saved,draft));
const explicitDirty=()=>Boolean(saved && draft && (draft.monitor.workspace!==saved.monitor.workspace || ['pubmed','openalex'].some(provider=>draft.monitor[provider+'KeyAction']!=='keep') || casDirty() || institutionInputInvalid));
const casPasswordAction=()=>casDraft.password===keyMask?'keep':casDraft.password?'replace':casSaved.configured?'clear':'keep';
const casDirty=()=>Boolean(casAPI && (casDraft.username.trim()!==casSaved.username || casPasswordAction()!=='keep'));
const dirty=()=>configurationDirty() || casDirty() || institutionInputInvalid || autosaveStatus.dirty;

const library=()=>draft.library;
const sources=()=>library().journals;
const sourceName=()=>'Journals';
const journal=id=>library().journals.find(j=>j.id===id);
const group=id=>library().groups.find(g=>g.id===id);
const groupName=id=>group(id)?.name || 'Ungrouped';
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
  for(const button of document.querySelectorAll('#s-cas-save,[data-secret-provider]'))button.disabled=maintenance || operationPending;
  $('s-undo').hidden=window.workspaceNavigation.current()!=='library';
  $('s-undo').disabled=loading || operationPending || reconcileRequired || Boolean(preview) || !assignmentUndo;
  const logging=serverState?.logging;
  $('s-log-help').textContent=`${logging?`当前采集级别：${logging.effective_level.toUpperCase()}${logging.environment_override?'（ALLFOLD_LOG_LEVEL 控制）':''}。`:''}级别修改后重启应用生效；运行记录与关键结果始终保留。`;
  window.workspaceNavigation.refresh();window.dispatchEvent(new Event('settings-draft-changed'));
}
document.addEventListener('focusout',event=>{if(event.target.matches('#s-provider-alias,#s-entity-name,[data-service-field]'))void autosave?.flush();});
function changed({immediate=false}={}) {revision++;if(autosave && !loading)autosave.edit(ordinaryValues(),{immediate});updateDirty();renderRun();}
function setOperationPending(value) {
  operationPending=value;root.dataset.busy=String(value);
  $('s-library-page').inert=value || loading;
  root.querySelector('.s-content').inert=runPanel.inert=loginAccess.inert=value || loading;updateDirty();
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
  renderCAS();updateDirty();renderRun();
}
for(const field of ['username','password'])$('s-cas-'+field).addEventListener('input',()=>{
  casDraft[field]=$('s-cas-'+field).value;casEditVersions[field]++;changed();
});
renderCAS();
function showDialog(title,body,choices) {
  closeLabelPicker();
  clearCropEditor();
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
function clearCropEditor() {
  cropEditor?.instance?.destroy();cropEditor=null;dialog.classList.remove('s-crop-dialog');
}
dialog.addEventListener('cancel',event=>{if(cropEditor?.pending)event.preventDefault();});
dialog.addEventListener('close',()=>{
  if(dialog.open)return;
  clearCropEditor();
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
function configurationAvailable() {return !dialog.open && !preview && !operationPending;}
function openSettings(next='settings',instant=false) {
  if(!configurationAvailable())return false;
  const page=navigation[next],samePage=window.workspaceNavigation.current()===page;
  if(!window.workspaceNavigation.go(page,{instant}))return false;
  if(samePage){switchView(next,instant);restoreScroll();window.workspaceNavigation.refresh();}
  return true;
}
for(const page of ['library','settings'])window.workspaceNavigation.register(page,{
  canEnter:configurationAvailable,canLeave:configurationAvailable,
  leave:()=>{rememberScroll();stopJournalTitleScroll();closeLabelPicker();transitions.get(view).dispose();closeMenu();},
  enter:({instant})=>{
    const next=page==='library'?'library-page':page;
    if(page==='library')$('s-library-page').querySelector('.s-journal-add')?.append(files);else dataGroup.prepend(files);
    if(next===view)transitions.get(view).show(instant || reduced());else switchView(next,instant);
    if(page==='library' && draft && (libraryLayout==='grid'?gridDirty:shelvesDirty))presentLibraryLayout();
    updateDirty();restoreScroll();syncLibraryLayoutControls();
  },
});
function syncLibraryLayoutControls(){
  for(const button of $('s-journal-layout').querySelectorAll('[data-layout]'))button.setAttribute('aria-pressed',String(button.dataset.layout===libraryLayout));
}
// Reveal overflowing Journal titles once while hovered.
function stopJournalTitleScroll() {
  if(!journalTitleScroll)return;
  const {node,frame}=journalTitleScroll;
  cancelAnimationFrame(frame);node.scrollLeft=0;node.style.removeProperty('text-overflow');
  journalTitleScroll=null;
}
function startJournalTitleScroll(node) {
  stopJournalTitleScroll();
  if(node.scrollWidth<=node.clientWidth || reduced())return;
  node.style.textOverflow='clip';
  const state={node,frame:0};let started=null;
  journalTitleScroll=state;
  const step=now=>{
    started??=now;
    const distance=Math.max(0,node.scrollWidth-node.clientWidth);
    const travel=Math.max(0,now-started-400)*.04;
    node.scrollLeft=Math.min(distance,travel);
    state.frame=travel<distance?requestAnimationFrame(step):0;
  };
  state.frame=requestAnimationFrame(step);
}
function bindJournalTitleScroll(node) {
  node.addEventListener('pointerenter',()=>startJournalTitleScroll(node));
  node.addEventListener('pointerleave',()=>{if(journalTitleScroll?.node===node)stopJournalTitleScroll();});
}
bindJournalTitleScroll($('s-journals-title'));
window.addEventListener('resize',stopJournalTitleScroll);
window.allfoldAppearance.subscribe(({motionChanged,fontsChanged,uiTextSizeChanged})=>{
  if((motionChanged && reduced()) || fontsChanged || uiTextSizeChanged)stopJournalTitleScroll();
});
function closeLabelPicker() {const picker=$('s-journal-labels');if(picker)picker.open=false;}
function setLibraryLayout(layout) {
  if(!['array','grid'].includes(layout) || layout===libraryLayout)return;
  stopJournalTitleScroll();libraryLayout=layout;
  if(draft){
    presentLibraryLayout();
    if(layout==='grid')journalGrid.reveal(ui.journal);
  }
  syncLibraryLayoutControls();
}
function setLibraryScope(scope) {
  if(!['subject','access','custom'].includes(scope) || scope===ui.scope)return;
  const previous=ui.scope;
  ui.scope=scope;entityEditor=null;
  if(draft){renderDirectory();renderFilterChange(previous,ui.directory[previous]);}
}
for(const button of $('s-journal-layout').querySelectorAll('[data-layout]'))button.addEventListener('click',()=>setLibraryLayout(button.dataset.layout));
syncLibraryLayoutControls();
for(const surface of [root,shell])surface.addEventListener('keydown',event=>{
  if(event.key==='Escape' && !dialog.open){if($('s-journal-labels')?.open){event.preventDefault();closeLabelPicker();$('s-journal-labels').querySelector('summary').focus({preventScroll:true});}else if(preview)closePreview();else if($('s-file-menu').matches(':popover-open')){closeMenu();$('s-files').focus({preventScroll:true});}}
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
document.addEventListener('pointerdown',event=>{if(!event.target.closest('.s-files'))closeMenu();if(!event.target.closest('.s-label-field'))closeLabelPicker();});

workspaceSearch.register('library',{
  label:'Journal',get:id=>draft && journal(id),
  items:()=>draft?.library.journals.map(j=>{
    const metadata=journalMetadata[j.id];
    return {id:j.id,name:j.name,detail:identifiers(j).join(' / '),
      keywords:[metadata?.name,...(metadata?.aliases || []).map(alias=>alias.name)].filter(Boolean).join(' ')};
  }) || [],
  select:item=>{
    if(!draft || !journal(item.id) || !window.workspaceNavigation.go('library',{instant:true}))return false;
    if(!matchesEntity(journal(item.id))){
      ui.directory[ui.scope]='all';entityEditor=null;ui.journal=item.id;
      updateDirectorySelection();renderFilteredJournals();
    }else selectJournal(item.id);
    const target=libraryLayout==='grid'?journalGrid.card(item.id):libraryShelves.canvas;
    target?.focus({preventScroll:true});if(libraryLayout==='grid')journalGrid.reveal(item.id);
    return true;
  },
});
function syncMonitor({previewExpression=true}={}) {
  document.querySelectorAll('[data-monitor]').forEach(input=>{const value=draft.monitor[input.dataset.monitor];if(input.type==='checkbox')input.checked=value;else input.value=value ?? '';});
  syncInstitution();
  for(const provider of ['pubmed','openalex'])syncKey(provider);
  if(previewExpression)scheduleExpressions();else renderRun();
}
document.querySelectorAll('[data-monitor]').forEach(input=>input.addEventListener(input.tagName==='SELECT' || input.type==='checkbox'?'change':'input',()=>{
  if(input.dataset.monitor==='institutionName')return;
  draft.monitor[input.dataset.monitor]=input.type==='checkbox'?input.checked:input.value;
  for(const provider of ['pubmed','openalex'])if(input.dataset.monitor===provider+'Key')syncKey(provider);
  changed({immediate:input.tagName==='SELECT' || input.type==='checkbox'});
  if(['expression'].includes(input.dataset.monitor))scheduleExpressions();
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
function runBlockReason() {
  return loading?'正在加载配置。':operationPending?'正在提交明确确认的修改。':preview?'请先结束文件 Preview。':reconcileRequired || ['Conflict','Partial'].includes(autosaveStatus.status)?'保存存在冲突，请核对磁盘状态。':explicitDirty()?'凭据或 Workspace 修改需要独立确认。':'';
}
function scheduleExpressions() {
  clearTimeout(expressionTimer);const version=++expressionVersion;
  queryPreview=null;renderRun();
  expressionTimer=setTimeout(async()=>{
    try {
      const data=await allfoldUI.request('/api/ui/run-expression',{keyword_expression:draft.monitor.expression});
      if(version===expressionVersion){queryPreview=data;renderRun();window.dispatchEvent(new Event('settings-draft-changed'));}
    }catch(error){if(version===expressionVersion){queryPreview={error:error.message,expressions:{}};renderRun();}}
  },300);
}
function renderProviderDetails() {
  const order=providerOrder();
  for(const button of $('s-providers').children)button.setAttribute('aria-current',String(button.dataset.provider===selectedProvider));
  const position=order.indexOf(selectedProvider);
  $('s-provider-up').disabled=position<=0;$('s-provider-down').disabled=position<0 || position===order.length-1;
  const alias=$('s-provider-alias');
  if(document.activeElement!==alias || alias.dataset.providerId!==selectedProvider)alias.value=providerName(selectedProvider) || '';
  alias.dataset.providerId=selectedProvider;
  $('s-run-provider').querySelector('.s-run-query').hidden=!['pubmed','openalex','wos'].includes(selectedProvider);
  const expression=queryPreview?.expressions[selectedProvider];
  $('s-run-expression').textContent=expression?.expression || (!queryPreview?'正在生成表达式…':'');
  $('s-run-expression-error').textContent=queryPreview?.error || expression?.error || '';
  for(const group of runPanel.querySelectorAll('[data-provider-settings]'))group.hidden=group.dataset.providerSettings!==selectedProvider;
}
function renderRun() {
  if(!draft)return;
  const order=providerOrder(),focusedProvider=document.activeElement?.dataset.provider;
  if(!order.includes(selectedProvider))selectedProvider=order[0];
  $('s-providers').innerHTML=order.map(id=>`<button type="button" class="s-button" data-provider="${id}">${esc(providerName(id))}</button>`).join('');
  if(focusedProvider)$('s-providers').querySelector(`[data-provider="${focusedProvider}"]`)?.focus({preventScroll:true});
  renderProviderDetails();
  const discovery=new Set(['pubmed','wos','openalex']);
  const choices=order.filter(id=>discovery.has(id)).map(id=>`<label class="s-setting-row s-check"><input type="checkbox" data-discovery-provider="${id}" ${draft.monitor.enabledProviders.includes(id)?'checked':''}><span class="s-setting-label">${esc(providerName(id))}</span></label>`).join('');
  const providers=$('s-discovery-providers'),focusedChoice=document.activeElement?.dataset.discoveryProvider;
  providers.innerHTML=choices;
  if(focusedChoice)providers.querySelector(`[data-discovery-provider="${focusedChoice}"]`)?.focus({preventScroll:true});
  updateRunButtons();
}
function updateRunButtons() {
  const button=runPanel.querySelector('[data-run-start]'),entry=runState?.next_run;
  if(!button)return;
  const reason=runBlockReason() || (window.uiRun?.active()?'已有 Run 正在运行。':'') || queryPreview?.error ||
    (!queryPreview?'正在生成表达式…':'') || (!window.workspaceRun?.available()?'Workspace 或当前操作尚未就绪。':'') || (!entry?.available?entry?.message || '正在读取运行状态。':'');
  button.disabled=!!reason;button.title=reason || 'Run';button.dataset.blockReason=reason;
  const hint=$('s-run-reason');hint.textContent=reason;hint.hidden=!reason;
}
function renderRunRecords() {
  if(!runState){$('s-run-records').innerHTML='<p class="s-help">正在读取最近运行结果…</p>';return;}
  const key=node=>node.closest('[data-run-record]').dataset.runRecord+'/'+node.dataset.resultDetail;
  const expanded=new Set([...$('s-run-records').querySelectorAll('details[open]')].map(key));
  const {current_result:current,latest_result:latest}=runState;
  const separate=current && (latest.availability!=='available' || current.finished_at!==latest.finished_at);
  $('s-run-records').innerHTML=`<section class="s-run-record" data-run-record="latest">${renderRunResult(latest)}</section>
    ${separate?`<section class="s-run-record" data-run-record="current"><div class="s-context-title">THIS RUN</div>${renderRunResult(current)}</section>`:''}`;
  for(const node of $('s-run-records').querySelectorAll('details'))node.open=expanded.has(key(node));
}
async function refreshRun() {
  try {await window.businessState.refresh('run');}
  catch(error){$('s-run-feedback').textContent=error.message;}
}
$('s-run-operations').addEventListener('change',event=>{
  const id=event.target.dataset.discoveryProvider;if(!id)return;
  const selected=new Set(draft.monitor.enabledProviders);
  if(event.target.checked)selected.add(id);else selected.delete(id);
  draft.monitor.enabledProviders=providerOrder().filter(provider=>selected.has(provider));
  changed({immediate:true});
});
$('s-providers').addEventListener('click',event=>{
  const button=event.target.closest('[data-provider]');
  if(button && button.dataset.provider!==selectedProvider){selectedProvider=button.dataset.provider;renderProviderDetails();}
});
const openWorkflow=section=>window.workspaceNavigation.go('workflows',{instant:true,section});
$('s-wos-access').addEventListener('click',()=>openWorkflow('login'));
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
$('s-run-refresh').addEventListener('click',()=>void refreshRun());
$('s-run-retry').addEventListener('click',()=>void window.uiRun?.retry());
runPanel.querySelector('[data-run-start]').addEventListener('click',({currentTarget:button})=>{if(!button.disabled)void window.uiRun?.start(button);});
window.uiRunPage={
  canRun:()=>!runBlockReason() && !!queryPreview && !queryPreview.error && runState?.next_run.available===true,
  selectedProviders:()=>[...draft.monitor.enabledProviders],refresh:refreshRun,updateButtons:updateRunButtons,
  open:()=>openWorkflow('discover'),
  report:(text,details=[],retry=false)=>{$('s-run-feedback').textContent=[text,...details].join('\n');$('s-run-retry').hidden=!retry;},
};
window.workspaceNavigation.register('workflows',{canEnter:configurationAvailable,canLeave:configurationAvailable});
window.addEventListener('settings-draft-changed',updateRunButtons);
// refreshWorkspace releases snapshotApplying before renderEnrich emits this event.
window.addEventListener('paper-reading-state',updateRunButtons);

function entityName(value,labels=false) {
  if(typeof value!=='string' || !value.trim() || /[|\p{C}\u2028\u2029]/u.test(value) || (labels && value.includes(';')))throw new Error('名称不能为空，不能包含竖线、换行、控制字符；标签还不能包含分号。');
  return value.trim();
}
function labelName(value) {return entityName(value,true);}
const labelKey=name=>'label:'+name;
function scopeInfo(scope=ui.scope) {
  return scope==='subject'?{items:library().groups,entity:'Group',empty:'Ungrouped',kind:'group'}:
    scope==='access'?{items:library().services,entity:'Service',empty:'Unassigned',kind:'service'}:
      {items:library().labels,entity:'Label',empty:'Unlabeled',kind:'label'};
}
function matchesEntity(j,id=ui.directory[ui.scope],scope=ui.scope) {
  if(id==='all')return true;
  if(scope==='subject')return id==='none'?!j.groupId:j.groupId===id;
  if(scope==='access')return id==='none'?!j.serviceId:j.serviceId===id;
  return id==='none'?!j.labels.length:j.labels.some(name=>labelKey(name)===id);
}
function entityMembers(id=ui.directory[ui.scope],scope=ui.scope) {
  return sources().filter(j=>matchesEntity(j,id,scope));
}
function selectedEntity(scope=ui.scope) {return scopeInfo(scope).items.find(item=>item.id===ui.directory[scope]);}
const directoryRail=count=>Math.round(6+18*Math.log10(count+1)/Math.log10(Math.max(10,sources().length)+1))+'px';
function directoryRow(id,name,count,index,kind) {
  return `<button class="list-manager-row s-directory-row" data-entity="${esc(id)}" data-kind="${kind}" title="${esc(name)}" style="--index-rail:${directoryRail(count)}" ${kind==='group' && !['all','none'].includes(id)?'draggable="true"':''}><span class="rhine-index-number">${String(index).padStart(2,'0')}</span><span class="rhine-index-name">${esc(name)}</span><span class="rhine-index-count">${count}</span></button>`;
}
function renderDirectory() {
  const info=scopeInfo(ui.scope),container=$('s-entities'),scroll=container.scrollTop,horizontal=container.scrollLeft,focused=document.activeElement?.dataset.entity;
  const entries=[{id:'all',name:'All '+sourceName()},{id:'none',name:info.empty},...info.items];
  container.innerHTML=entries.map((item,i)=>directoryRow(item.id,item.name,entityMembers(item.id,ui.scope).length,i,info.kind)).join('');
  container.scrollTop=scroll;container.scrollLeft=horizontal;
  if(focused)container.querySelector(`[data-entity="${CSS.escape(focused)}"]`)?.focus({preventScroll:true});
  updateDirectorySelection();
}
function updateDirectorySelection() {
  const info=scopeInfo(),id=ui.directory[ui.scope];
  for(const row of $('s-entities').children)row.setAttribute('aria-current',String(row.dataset.entity===id));
  const index=info.items.indexOf(selectedEntity(ui.scope));
  $('s-edit-entity').disabled=$('s-delete-entity').disabled=index<0;
  $('s-entity-up').disabled=index<=0;$('s-entity-down').disabled=index<0 || index===info.items.length-1;
  for(const [button,action] of [['s-edit-entity','Edit'],['s-new-entity','New'],['s-delete-entity','Delete'],['s-entity-up','Move up'],['s-entity-down','Move down']]){
    $(button).setAttribute('aria-label',`${action} ${info.entity}`);$(button).title=`${action} ${info.entity}`;
  }
  $('journal-directory-title').textContent={subject:'GROUP',access:'SERVICE',custom:'LABEL'}[ui.scope];
  renderEntityEditor();
}
function coverOf(j) {return covers.get(j.id) || {image:null,phase:'Generated'};}
function coverStyle(cover) {
  const crop=libraryCanvas.coverCrop(cover.width,cover.height,cover.crop);
  return `width:${cover.width/crop.size*100}%;left:${-crop.x/crop.size*100}%;top:${-crop.y/crop.size*100}%`;
}
function presentLibraryLayout() {
  if(window.workspaceNavigation.current()!=='library')return;
  const grid=libraryLayout==='grid';
  $('s-journals').hidden=!grid;
  if(grid)libraryShelves.show('grid');
  if(grid && !gridDirty){journalGrid.select(ui.journal);return;}
  if(!grid && !shelvesDirty){libraryShelves.show(libraryLayout,ui.journal);return;}
  const items=entityMembers(),emptyMessage=sources().length?'没有符合筛选的期刊。':'关注列表为空，请添加期刊。';
  if(grid){
    journalGrid.update({groups:library().groups,journals:items,selected:ui.journal,emptyMessage});gridDirty=false;
  }else{
    const journals=items.map(j=>({key:j.id,name:j.name,issn:j.issn,eissn:j.eissn,groupId:j.groupId,cover:covers.get(j.id)}));
    libraryShelves.update({groups:groupJournals(library().groups,journals),selectedKey:ui.journal,emptyMessage,layout:libraryLayout});
    shelvesDirty=false;
  }
}
function assignmentOf(j) {return {groupId:j.groupId,serviceId:j.serviceId,labels:[...j.labels]};}
function clearAssignmentUndo() {assignmentUndo=null;}
function applyJournalEdit(j,before,after,positionChanged=false) {
  Object.assign(j,copy(after));changed({immediate:true});
  for(const row of $('s-entities').children){
    const id=row.dataset.entity;
    if(matchesEntity(before,id)===matchesEntity(j,id))continue;
    const count=entityMembers(id).length;
    row.querySelector('.rhine-index-count').textContent=count;
    row.style.setProperty('--index-rail',directoryRail(count));
  }
  const visible=matchesEntity(j);
  if(visible!==matchesEntity(before)){renderFilteredJournals();return;}
  if(visible && (positionChanged || before.groupId!==j.groupId)){
    gridDirty=shelvesDirty=true;
    presentLibraryLayout();
  }
  if(ui.journal===j.id && !same(before,after))renderJournalFile();
}
function changeJournalAssignment(j,patch) {
  const before=assignmentOf(j),after={...before,...patch};
  if(same(before,after))return;
  assignmentUndo={id:j.id,before,after};applyJournalEdit(j,before,after);
}
function moveJournal(j,target,from,to) {
  const items=sources(),before=assignmentOf(j),after={...before,groupId:target.groupId};
  items.splice(from,1);items.splice(to,0,j);
  assignmentUndo={id:j.id,before,after,from,expectedOrder:items.map(item=>item.id)};
  applyJournalEdit(j,before,after,from!==to);
}
function validJournalUndo({id,before,after,expectedOrder}) {
  const j=journal(id);
  return j && same(assignmentOf(j),after) &&
    (!before.groupId || group(before.groupId)) &&
    (!before.serviceId || library().services.some(service=>service.id===before.serviceId)) &&
    before.labels.every(name=>library().labels.some(label=>label.name===name)) &&
    (!expectedOrder || same(sources().map(item=>item.id),expectedOrder));
}
function undoJournalEdit() {
  if(loading || operationPending || preview || reconcileRequired || !assignmentUndo)return;
  const edit=assignmentUndo;
  clearAssignmentUndo();
  if(!validJournalUndo(edit)){updateDirty();return;}
  const {id,before,after,from,expectedOrder}=edit,j=journal(id),items=sources();
  if(expectedOrder){items.splice(items.indexOf(j),1);items.splice(from,0,j);}
  applyJournalEdit(j,after,before,Boolean(expectedOrder));
}
$('s-undo').addEventListener('click',undoJournalEdit);
function renderPublicationInfo(j) {
  const metadata=j && journalMetadata[j.id];
  const source=metadata?.identity_source;
  const attribution=source && [source.provider,source.source_id,source.snapshot].filter(Boolean).join(' · ');
  const node=$('s-journal-publication');
  node.parentElement.hidden=!metadata?.publisher && !attribution;
  node.innerHTML=(metadata?.publisher?`<div><dt>Publisher</dt><dd>${esc(metadata.publisher)}</dd></div>`:'')+
    (attribution?`<div><dt>Identity source</dt><dd>${esc(attribution)}</dd></div>`:'');
}
function renderEntityEditor() {
  const scope=ui.scope,entity=selectedEntity(scope),editor=$('s-entity-detail');
  const current=entity && entityEditor?.scope===scope && entityEditor.id===entity.id;
  editor.hidden=!current;
  if(!current){editor.replaceChildren();return;}
  // Keep inputs intact while observing unrelated changes.
  if(editor.dataset.entityScope===scope && editor.dataset.entityId===entity.id && editor.contains(document.activeElement))return;
  editor.dataset.entityScope=scope;
  editor.dataset.entityId=entity.id;
  editor.innerHTML=`<label>${scopeInfo(scope).entity} name<input id="s-entity-name" value="${esc(entity.name)}" autocomplete="off"></label>${scope==='access'?`<label>Access Method<select data-service-field="method"><option value="carsi">CARSI</option><option value="manual">Manual Login</option></select></label><label>Service URL<input data-service-field="url" value="${esc(entity.url)}" type="url" placeholder="Optional public HTTP(S) URL"></label>`:''}`;
  const target=()=>scopeInfo(scope).items.find(item=>item.id===entity.id);
  $('s-entity-name').addEventListener('change',event=>{
    const row=target();if(row)renameEntity(row,event.target.value);
  });
  if(scope==='access'){
    const method=editor.querySelector('[data-service-field=method]'),url=editor.querySelector('[data-service-field=url]');
    method.value=entity.method;
    url.readOnly=entity.method==='carsi';
    method.addEventListener('change',()=>{
      const row=target();if(!row || row.method===method.value)return;
      row.method=method.value;url.readOnly=row.method==='carsi';changed({immediate:true});
    });
    url.addEventListener('input',()=>{
      const row=target();if(!row || url.readOnly || row.url===url.value)return;
      row.url=url.value;changed();
    });
  }
}
function syncAssignmentOptions(select,items,empty,value) {
  if(select.options.length!==items.length+1 || items.some(({id,name},index)=>{
    const option=select.options[index+1];
    return option.value!==id || option.text!==name;
  }))select.replaceChildren(new Option(empty,''),...items.map(({id,name})=>new Option(name,id)));
  select.value=value || '';
}
function renderJournalFile() {
  const j=journal(ui.journal),file=$('s-journal-file'),picker=$('s-journal-labels');
  file.hidden=!j;$('s-journal-file-empty').hidden=Boolean(j);
  const changedJournal=file.dataset.journalKey!==j?.id;
  if(changedJournal){
    picker.open=false;
    picker.querySelector('.s-label-options').scrollTop=0;
    file.parentElement.scrollTop=0;
  }
  if(!j){delete file.dataset.journalKey;return;}
  file.dataset.journalKey=j.id;
  $('s-file-group').textContent=groupName(j.groupId);
  if(changedJournal || $('s-file-title').textContent!==j.name){
    $('s-file-title').textContent=j.name;renderPublicationInfo(j);
  }
  $('s-file-identifiers').textContent=[j.issn && 'ISSN '+j.issn,j.eissn && 'eISSN '+j.eissn].filter(Boolean).join(' · ');
  syncAssignmentOptions($('s-journal-group'),library().groups,'Ungrouped',j.groupId);
  syncAssignmentOptions($('s-journal-service'),library().services,'Unassigned',j.serviceId);
  const labels=library().labels,options=picker.querySelector('.s-label-options'),inputs=options.querySelectorAll('input');
  if(!options.childElementCount || labels.length!==inputs.length || labels.some(({name},i)=>inputs[i].dataset.journalLabel!==name)){
    const focused=options.contains(document.activeElement)?document.activeElement.dataset.journalLabel:null;
    options.innerHTML=labels.map(({name})=>`<label class="s-check"><input type="checkbox" data-journal-label="${esc(name)}">${esc(name)}</label>`).join('') || '<p class="s-help">在 LABEL 目录中添加标签。</p>';
    if(focused)options.querySelector(`[data-journal-label="${CSS.escape(focused)}"]`)?.focus({preventScroll:true});
  }
  for(const input of options.querySelectorAll('input'))input.checked=j.labels.includes(input.dataset.journalLabel);
  $('s-label-summary').textContent=j.labels.join('; ') || 'Unlabeled';
  renderCoverControls();
}
$('s-journal-file').addEventListener('change',event=>{
  const j=journal(ui.journal),input=event.target;
  if(!j)return;
  if(input.id==='s-journal-group')changeJournalAssignment(j,{groupId:input.value || null});
  else if(input.id==='s-journal-service')changeJournalAssignment(j,{serviceId:input.value || null});
  else if(input.hasAttribute('data-journal-label'))assignLabel(j,input.dataset.journalLabel,input.checked);
});
$('s-journal-service-choice').addEventListener('click',()=>{
  const j=journal(ui.journal);
  if(j)void journalResources(j).catch(error=>message(error.message,'error'));
});
function renderCoverControls() {
  const j=draft && journal(ui.journal);
  if(!j || $('s-journal-file').dataset.journalKey!==j.id)return;
  const cover=coverOf(j),art=$('s-file-cover'),isSaved=saved.library.journals.some(row=>row.id===j.id);
  const current=coverJob.journal_key===j.id,busy=coverJob.busy;
  art.hidden=!cover.image;
  if(cover.image){
    let img=art.firstElementChild;
    if(!img || img.getAttribute('src')!==cover.image){
      img=document.createElement('img');img.src=cover.image;art.replaceChildren(img);
    }
    img.alt=j.name+' cover';img.style.cssText=coverStyle(cover);
  }else art.replaceChildren();
  $('s-file-cover-status').textContent=cover.phase+(current && coverJob.message?' · '+coverJob.message:'')+
    (isSaved?'':' · Save Journal before Cover operations');
  const controls=$('s-journal-file').querySelector('.s-cover-controls');
  controls.querySelector('[data-cover=search]').disabled=!isSaved || busy || !coverJob.supported || coverJob.admission_open===false;
  controls.querySelector('[data-cover=upload]').disabled=!isSaved || busy;
  controls.querySelector('[data-cover=crop]').disabled=!isSaved || busy || !cover.image;
  const requestId=current && coverJob.phase==='Running'?coverJob.request_id:null;
  let cancelButton=controls.querySelector('[data-cover=cancel]');
  if(cancelButton && cancelButton.dataset.requestId!==requestId){cancelButton.remove();cancelButton=null;}
  if(requestId){
    if(!cancelButton){
      cancelButton=document.createElement('button');cancelButton.className='s-button';cancelButton.textContent='Cancel';
      cancelButton.dataset.cover='cancel';cancelButton.dataset.requestId=requestId;controls.append(cancelButton);
    }
    cancelButton.disabled=coverJob.cancel_requested;
  }
  $('s-journal-service-choice').disabled=!isSaved;
}
$('s-journal-file').addEventListener('click',event=>{
  const button=event.target.closest('[data-cover]'),j=journal(ui.journal);
  if(!button || button.disabled || !j)return;
  switch(button.dataset.cover){
    case 'search':startCovers(j.id);break;
    case 'upload':uploadCover(j);break;
    case 'crop':cropCover(j);break;
    case 'cancel':
      if(coverJob.journal_key===j.id && coverJob.request_id===button.dataset.requestId && coverJob.phase==='Running')
        void coverAction(libraryPath+'/covers/search/cancel',{request_id:button.dataset.requestId});
  }
});
function carsiOptions(resources) {
  return '<option value="">Choose a resource</option>'+resources.map(r=>
    `<option value="${esc(r.production)}">${esc(r.production)}${r.unavailable_reason?' (Unavailable)':''}</option>`).join('');
}
async function journalResources(j) {
  const context=window.businessState.currentContext(),version=dialogVersion;
  const stillSelected=()=>window.workspaceNavigation.current()==='library' && ui.journal===j.id && !$('journal-sidebar').hidden &&
    saved.library.journals.some(row=>row.id===j.id) && context===window.businessState.currentContext() && version===dialogVersion;
  if(!await window.allfoldAutosave?.flush()){message('配置尚未保存，草稿保留；请重试或处理冲突。','error');return;}
  if(!stillSelected())return;
  const base=libraryPath+'/journals/'+encodeURIComponent(j.id);
  const catalog=await formRequest(libraryPath+'/catalog',{}, {draft:false,readOnly:true});
  if(!stillSelected())return;
  const {resources}=catalog,current=library().services.find(s=>s.id===journal(j.id).serviceId);
  const choice=async(method)=>{
    if(context!==window.businessState.currentContext() || !journal(j.id)){message('期刊状态已更新，请重新打开 Service。','error');return false;}
    const extra={selection_method:method};
    if(method==='carsi'){
      extra.selection_name=$('s-resource-catalog').value;
      if(!extra.selection_name){$('s-resource-status').textContent='请先选择 CARSI 资源。';return false;}
    }else if(method==='manual'){
      extra.selection_name=$('s-resource-name').value;
      extra.selection_url=$('s-resource-url').value;
    }
    return await acceptOperation(await formRequest(base+'/service',extra));
  };
  showDialog('Journal Service · '+j.name,`<p>当前默认：${esc(current?.name || 'Unresolved')}</p><label>CARSI Resource<select id="s-resource-catalog">${carsiOptions(resources)}</select></label><label>Manual Service name<input id="s-resource-name"></label><label>Manual public HTTP(S) URL<input id="s-resource-url" type="url"></label><p id="s-resource-status" role="status"></p><details id="s-resource-evidence" hidden><summary>GOKB evidence</summary><pre></pre></details>`,[
    cancel,
    {label:'Discover GOKB',run:async()=>{
      const select=$('s-resource-catalog'),status=$('s-resource-status'),evidence=$('s-resource-evidence');
      const original=select.value;
      status.textContent='正在查询 GOKB…';evidence.hidden=true;
      try {
        const result=await formRequest(base+'/resolve',{}, {draft:false,readOnly:true});
        if(context!==window.businessState.currentContext() || !dialog.open || !select.isConnected)return false;
        const candidate=result.unique_candidate?.resource.production;
        const preselected=select.value===original && candidate && resources.some(r=>r.production===candidate);
        if(preselected)select.value=candidate;
        status.textContent={
          unique:preselected?'已选中 GOKB 匹配的 CARSI 资源，可保存或改选。':'GOKB 找到唯一匹配，已保留当前选择。',
          ambiguous:'GOKB 找到多个可能匹配，请选择 CARSI 资源。',
          no_results:'GOKB 未找到该 Journal，可直接选择 CARSI 资源。',
          unresolved:'GOKB 未找到可靠的单一匹配，可直接选择 CARSI 资源。',
          unavailable:result.error || 'GOKB 查询失败，可直接选择 CARSI 资源。',
        }[result.status];
        if(result.gokb){
          evidence.querySelector('pre').textContent=JSON.stringify({gokb:result.gokb,candidates:result.candidates},null,2);
          evidence.hidden=false;
        }
      }catch(error){if(dialog.open && status.isConnected)status.textContent=error.message;}
      return false;
    }},
    {label:'Save CARSI',primary:true,run:()=>choice('carsi')},
    {label:'Save Manual',run:()=>choice('manual')},
    {label:'Keep Unresolved',run:()=>choice('unresolved')},
  ]);
  if(current?.method==='carsi' && resources.some(r=>r.production===current.name))$('s-resource-catalog').value=current.name;
}
function renderFilterTitle() {
  stopJournalTitleScroll();
  const id=ui.directory[ui.scope];
  $('s-journals-title').textContent=$('s-journals-title').title=id==='all'?'All '+sourceName():id==='none'?scopeInfo().empty:selectedEntity()?.name || 'All '+sourceName();
}
function renderFilterChange(previousScope,previousId) {
  if(previousId==='all' && ui.directory[ui.scope]==='all')return;
  if(sources().some(j=>matchesEntity(j,previousId,previousScope)!==matchesEntity(j)))renderFilteredJournals();
  else renderFilterTitle();
}
function renderFilteredJournals() {
  renderFilterTitle();
  const current=journal(ui.journal);
  if(!current || !matchesEntity(current))ui.journal=null;
  gridDirty=shelvesDirty=true;
  presentLibraryLayout();renderJournalFile();
}
function renderLibrary({searchChanged=true}={}) {
  if(assignmentUndo && !validJournalUndo(assignmentUndo)){clearAssignmentUndo();updateDirty();}
  reconcileSelections();renderDirectory();renderFilteredJournals();
  if(searchChanged)workspaceSearch.refresh();
}
function assignLabel(j,name,assigned) {
  if(!library().labels.some(label=>label.name===name))return;
  const labels=assigned?[...new Set([...j.labels,name])]:j.labels.filter(label=>label!==name);
  changeJournalAssignment(j,{labels});
}
function renameEntity(entity,value) {
  const info=scopeInfo();let name;
  try{name=entityName(value,ui.scope==='custom');}catch(error){message(error.message,'error');renderEntityEditor();return;}
  if(name===entity.name)return;
  const target=info.items.find(row=>row.id!==entity.id && (ui.scope==='custom'?row.name===name:row.name.toLowerCase()===name.toLowerCase()));
  if(target && ui.scope!=='custom'){message('名称重复。','error');renderEntityEditor();return;}
  const previous=entity.id,oldName=entity.name;
  if(ui.scope==='subject'){
    entity.id=groupKey(name);
    for(const j of library().journals)if(j.groupId===previous)j.groupId=entity.id;
    if(assignmentUndo)for(const snapshot of [assignmentUndo.before,assignmentUndo.after])if(snapshot.groupId===previous)snapshot.groupId=entity.id;
  }else if(ui.scope==='custom'){
    const replace=labels=>[...new Set(labels.map(label=>label===oldName?name:label))];
    for(const j of library().journals)j.labels=replace(j.labels);
    if(assignmentUndo)for(const snapshot of [assignmentUndo.before,assignmentUndo.after])snapshot.labels=replace(snapshot.labels);
    if(target)library().labels=library().labels.filter(row=>row.id!==previous);else entity.id=labelKey(name);
  }
  entity.name=name;ui.directory[ui.scope]=target?.id || entity.id;
  entityEditor={scope:ui.scope,id:ui.directory[ui.scope]};
  changed({immediate:true});renderLibrary({searchChanged:false});$('s-entity-name')?.focus({preventScroll:true});
}
function reorderEntity(from,to) {
  const items=scopeInfo().items;
  if(from<0 || to<0 || to>=items.length || from===to)return;
  const [entity]=items.splice(from,1);items.splice(to,0,entity);changed({immediate:true});
  const directory=$('s-entities'),rowFor=id=>directory.querySelector(`[data-entity="${CSS.escape(id)}"]`);
  directory.moveBefore(rowFor(entity.id),items[to+1]?rowFor(items[to+1].id):null);
  // The directory numbers its All and unassigned rows before the configured entities.
  for(let i=Math.min(from,to);i<=Math.max(from,to);i++)
    rowFor(items[i].id).querySelector('.rhine-index-number').textContent=String(i+2).padStart(2,'0');
  updateDirectorySelection();renderJournalFile();
  if(ui.scope==='subject'){
    gridDirty=shelvesDirty=true;
    presentLibraryLayout();
  }
}
function moveEntity(direction) {
  const from=scopeInfo().items.indexOf(selectedEntity());reorderEntity(from,from+direction);
}
function deleteEntity() {
  const entity=selectedEntity();if(!entity)return;
  const info=scopeInfo(),scope=ui.scope,members=library().journals.filter(j=>ui.scope==='subject'?j.groupId===entity.id:ui.scope==='custom'?j.labels.includes(entity.name):j.serviceId===entity.id);
  const effect=scope==='subject'?'将移至 Ungrouped，保留 Custom Labels。':scope==='access'?'将成为 Unassigned。':'将移除此标签的全部分配。';
  showDialog(`Delete ${info.entity}`,`<p>${esc(entity.name)}${scope==='access'?' / '+esc(entity.id):''}</p><p>${members.length} Journals ${effect}</p>${memberList(members.map(j=>j.name))}`,[cancel,{label:`Delete ${info.entity}`,primary:true,run:async()=>{
    if(!info.items.includes(entity) || !scopeInfo(scope).items.includes(entity)){message('分类已更新，请重新确认删除。','error');return false;}
    if(scope==='access'){
      if(!await autosave?.flush())return false;
      const source=copy(saved);source.library.services=source.library.services.filter(row=>row.id!==entity.id);
      for(const journal of source.library.journals)if(journal.serviceId===entity.id)journal.serviceId=null;
      return applyExplicit(source,{}, {skipFlush:true});
    }
    const refers=snapshot=>scope==='subject'?snapshot.groupId===entity.id:scope==='access'?snapshot.serviceId===entity.id:snapshot.labels.includes(entity.name);
    if(assignmentUndo && [assignmentUndo.before,assignmentUndo.after].some(refers))clearAssignmentUndo();
    for(const j of members){if(scope==='subject')j.groupId=null;else if(scope==='access')j.serviceId=null;else j.labels=j.labels.filter(label=>label!==entity.name);}
    if(scope==='subject')library().groups=library().groups.filter(row=>row.id!==entity.id);
    else if(scope==='access')library().services=library().services.filter(row=>row.id!==entity.id);
    else library().labels=library().labels.filter(row=>row.id!==entity.id);
    ui.directory[scope]='none';entityEditor=null;changed({immediate:true});renderLibrary({searchChanged:false});
  }}]);
}
async function createEntity() {
  const scope=ui.scope,{entity:entityLabel}=scopeInfo(scope);
  const access=scope==='access',version=dialogVersion,context=window.businessState.currentContext();
  const catalog=access?await formRequest(libraryPath+'/catalog',{}, {draft:false,readOnly:true}):{resources:[]};
  if(context!==window.businessState.currentContext() ||
      scope!==ui.scope || version!==dialogVersion || window.workspaceNavigation.current()!=='library')return;
  const {resources}=catalog;
  const nameField=`<label>${entityLabel} name<input id="s-new-entity-name" autocomplete="off"></label>`;
  showDialog(`New ${entityLabel}`,`${access?`<label>Access Method<select id="s-new-service-method"><option value="carsi">CARSI</option><option value="manual">Manual Login</option></select></label><label>CARSI Resource<select id="s-new-service-catalog">${carsiOptions(resources)}</select></label>`:''}${nameField}${access?'<label>Service URL<input id="s-new-service-url" type="url"></label>':''}<p id="s-entity-error" role="alert"></p>`,[cancel,{label:'Create',primary:true,run:()=>{
    const method=access?$('s-new-service-method').value:null;
    let name;
    try{name=entityName(method==='carsi'?$('s-new-service-catalog').value:$('s-new-entity-name').value,scope==='custom');}catch(error){$('s-entity-error').textContent=error.message;return false;}
    const items=scopeInfo(scope).items;
    if(items.some(item=>scope==='custom'?item.name===name:item.name.toLowerCase()===name.toLowerCase())){$('s-entity-error').textContent='名称重复。';return false;}
    const entity=access?{id:'svc_'+crypto.randomUUID().replaceAll('-',''),name,url:method==='manual'?$('s-new-service-url').value.trim():'',method}:{id:scope==='subject'?groupKey(name):labelKey(name),name};
    items.push(entity);ui.directory[scope]=entity.id;entityEditor={scope,id:entity.id};
    changed({immediate:true});renderLibrary({searchChanged:false});
    dialog.addEventListener('close',()=>{
      if(dialog.open || window.workspaceNavigation.current()!=='library' || entityEditor?.id!==entity.id)return;
      libraryLayoutHost.open('left',scope);
      $('s-entity-name')?.focus({preventScroll:true});
    },{once:true});
  }}]);
  if(access){
    const method=$('s-new-service-method'),catalog=$('s-new-service-catalog'),name=$('s-new-entity-name'),url=$('s-new-service-url');
    const sync=()=>{
      const carsi=method.value==='carsi';
      catalog.closest('label').hidden=!carsi;
      name.closest('label').hidden=url.closest('label').hidden=carsi;
    };
    method.addEventListener('change',sync);sync();catalog.focus();
  }else $('s-new-entity-name').focus();
}
$('s-edit-entity').addEventListener('click',()=>{

  const entity=selectedEntity();if(!entity)return;
  entityEditor={scope:ui.scope,id:entity.id};
  renderEntityEditor();
  $('s-entity-name').focus({preventScroll:true});
});
$('s-new-entity').addEventListener('click',()=>{void createEntity().catch(error=>message(error.message,'error'));});
$('s-entity-up').addEventListener('click',()=>{moveEntity(-1);});$('s-entity-down').addEventListener('click',()=>{moveEntity(1);});
$('s-delete-entity').addEventListener('click',()=>{deleteEntity();});
$('s-entities').addEventListener('click',event=>{const row=event.target.closest('[data-entity]');if(!row)return;
  const previous=ui.directory[ui.scope];
  ui.directory[ui.scope]=row.dataset.entity;entityEditor=null;updateDirectorySelection();
  if(previous!==row.dataset.entity)renderFilterChange(ui.scope,previous);});
function selectJournal(id) {
  const j=journal(id);
  if(!j || !matchesEntity(j) || ui.journal===id)return;
  ui.journal=id;
  if(libraryLayout==='grid')journalGrid.select(id);else libraryShelves.select(id);
  renderJournalFile();
}
$('s-remove-journal').addEventListener('click',()=>removeJournal(journal(ui.journal)));
function removeJournal(j) {
  if(!j)return;
  confirm('Remove Journal',`${j.name} / ${identifiers(j).join(' / ')}。仅从监测名单移除；保留 Workspace Papers、封面资产、Group 和 Label 注册项。`,()=>{
    if(assignmentUndo?.id===j.id)clearAssignmentUndo();
    library().journals=library().journals.filter(row=>row.id!==j.id);
    if(ui.journal===j.id)ui.journal=null;
    changed({immediate:true});renderLibrary();
  },'Remove from list');
}
$('s-add-journal').addEventListener('click',()=>{
  let candidates=[],lookup=0;
  const context=window.businessState.currentContext();
  showDialog('Add Journal','<label>Name / ISSN / eISSN<input id="s-add-query" autocomplete="off"></label><div id="s-add-results"></div><p id="s-add-error" role="alert"></p>',[
    cancel,
    {label:'Search',run:async()=>{
      const input=$('s-add-query'),results=$('s-add-results'),status=$('s-add-error'),version=++lookup;
      const query=input.value.trim();
      const current=()=>dialog.open && input.isConnected && version===lookup && context===window.businessState.currentContext();
      candidates=[];results.replaceChildren();status.textContent='';
      if(!query){status.textContent='请输入期刊名称、ISSN 或 eISSN。';return false;}
      try {
        const data=await allfoldUI.request(libraryPath+'/journals/search?q='+encodeURIComponent(query),undefined,{businessSnapshot:true});
        if(!current())return false;
        candidates=data.candidates.flatMap(source=>{
          if(!source.follow_options.length){
            const reason=source.identifiers.length?'当前刊名和号码无法可靠保存。请尝试完整刊名或别名。':'无有效 ISSN，无法关注。';
            return [{name:source.name,detail:[source.source_id,...source.identifiers,reason,
              ...(source.aliases || []).map(alias=>alias.name)].join(' · ')}];
          }
          return source.follow_options.map(({name,identifier})=>({
            name,issn:identifier,detail:[identifier,source.source_id,name===source.name?null:source.name,source.publisher,
              source.identifiers.length>1?'仅关注所选 ISSN':null].filter(Boolean).join(' · '),
          }));
        });
        results.innerHTML=candidates.map((c,i)=>`<label class="s-lookup-candidate"><input type="radio" name="journal-candidate" value="${i}" ${c.issn?'':'disabled'}><span><strong>${esc(c.name)}</strong><small>${esc(c.detail)}</small></span></label>`).join('');
        if(!candidates.length)status.textContent='未找到匹配的期刊。';
      }catch(error){if(current())status.textContent=error.message;}
      return false;
    }},
    {label:'Add to Draft',primary:true,run:()=>{
      if(context!==window.businessState.currentContext()){$('s-add-error').textContent='配置状态已更新，请重新打开 Add Journal。';return false;}
      const chosen=$('s-add-results').querySelector('input:checked:enabled');
      if(!chosen){$('s-add-error').textContent='请选择一条候选记录。';return false;}
      const c=candidates[Number(chosen.value)];
      if(library().journals.some(j=>identifiers(j).includes(c.issn))){
        $('s-add-error').textContent='候选标识与已有 Journal 重叠；请检查身份冲突，不会自动合并。';return false;
      }
      const id=c.issn;
      const added={id,name:c.name,issn:id,eissn:null,serviceId:ui.scope==='access'?(selectedEntity()?.id || null):null,groupId:ui.scope==='subject'?(selectedEntity()?.id || null):null,labels:ui.scope==='custom' && selectedEntity()?[selectedEntity().name]:[]};
      library().journals.push(added);
      ui.journal=id;changed({immediate:true});renderLibrary();libraryLayoutHost.open('right','file');message('Journal 已加入 Draft。');
    }}
  ]);
  $('s-add-query').addEventListener('input',()=>{lookup++;candidates=[];$('s-add-results').replaceChildren();});
  $('s-add-query').focus();
});

// Only the local drag session grants an edit. The transfer payload carries no authority.
let drag=null,dropMarker=null;
function markDrop(node=null,side='true') {
  if(dropMarker!==node)dropMarker?.removeAttribute('data-drop');
  dropMarker=node;
  if(node)node.dataset.drop=side;
}
function endDrag(){drag=null;markDrop();}
function canDrag(){
  return draft && !loading && !operationPending && !preview && !reconcileRequired && !dialog.open &&
    window.workspaceNavigation.current()==='library';
}
root.addEventListener('dragstart',event=>{
  endDrag();
  const node=event.target.closest('[data-journal],[data-entity][draggable]');
  if(!node || !canDrag())return;
  const kind=node.dataset.journal?'journal':'group',id=node.dataset.journal || node.dataset.entity;
  drag={kind,id,revision,library:library(),context:window.businessState.currentContext(),
    scope:ui.scope,filter:ui.directory[ui.scope],layout:libraryLayout};
  event.dataTransfer.setData('text/plain',JSON.stringify({kind,id}));event.dataTransfer.effectAllowed='move';
});
function dropTarget(event) {
  if(!drag || !canDrag() || drag.revision!==revision || drag.library!==library() ||
    drag.context!==window.businessState.currentContext() || drag.layout!==libraryLayout ||
    drag.scope!==ui.scope || drag.filter!==ui.directory[ui.scope])return null;
  const node=event.target.closest('[data-journal],[data-entity]');
  if(!node)return null;
  if(drag.kind==='group'){
    if(ui.scope==='subject' && node.dataset.entity!==drag.id && group(node.dataset.entity) && group(drag.id))return {node};
    return null;
  }
  const j=journal(drag.id);
  if(!j || !matchesEntity(j) || libraryLayout!=='grid')return null;
  if(node.dataset.entity){
    const id=node.dataset.entity;
    if(!['subject','access'].includes(ui.scope) || (id!=='none' && !scopeInfo().items.some(item=>item.id===id)))return null;
    const key=ui.scope==='subject'?'groupId':'serviceId',value=id==='none'?null:id;
    return j[key]===value?null:{node,j,patch:{[key]:value}};
  }
  const target=journal(node.dataset.journal);
  if(!target || target===j || !matchesEntity(target) || node!==journalGrid.card(target.id))return null;
  const rect=node.getBoundingClientRect(),after=event.clientX>=rect.left+rect.width/2;
  const items=sources(),from=items.indexOf(j),at=items.indexOf(target),to=at+(after?1:0)-(from<at?1:0);
  if(from===to && j.groupId===target.groupId)return null;
  return {node,j,target,from,to,side:after?'after':'before'};
}
root.addEventListener('dragover',event=>{
  const drop=dropTarget(event);markDrop(drop?.node,drop?.side);
  if(drop){event.preventDefault();event.dataTransfer.dropEffect='move';}
});
root.addEventListener('dragleave',event=>{
  if(dropMarker && !dropMarker.contains(event.relatedTarget))markDrop();
});
root.addEventListener('drop',event=>{
  const drop=dropTarget(event),source=drag;
  endDrag();
  if(!drop || event.dataTransfer.getData('text/plain')!==JSON.stringify({kind:source.kind,id:source.id}))return;
  event.preventDefault();
  if(drop.target)moveJournal(drop.j,drop.target,drop.from,drop.to);
  else if(drop.patch)changeJournalAssignment(drop.j,drop.patch);
  else{
    const items=library().groups;
    reorderEntity(items.findIndex(g=>g.id===source.id),items.findIndex(g=>g.id===drop.node.dataset.entity));
  }
});
root.addEventListener('dragend',endDrag);

async function coverAction(path,extra={},journalKey=null) {
  try {await formRequest(path,extra,{draft:false});return true;}
  catch(error){message(error.message,'error');return false;}
  finally {
    if(!window.businessState.connected()) {
      if(journalKey)refreshCoverImage(journalKey);
      void window.businessState.refresh('library-cover-search').catch(()=>{});
    }
  }
}
function startCovers(id) {
  if(typeof id!=='string' || !id.trim())return;
  void coverAction(libraryPath+'/covers/search',{journal_key:id});
}

function cropCover(j) {
  const cover=coverOf(j);
  if(!cover.image || !cover.revision || coverJob.busy)return;
  const editor={instance:null,ready:false,pending:false};
  showDialog('Crop Cover',`<div class="s-crop-stage"><img id="s-crop-image" src="${esc(cover.image)}" alt="${esc(j.name)} cover"></div><label class="s-crop-zoom">Zoom<input id="s-crop-zoom" type="range" step="any" disabled></label><p class="s-help">拖动图片或裁剪框，调整边角改变裁剪区域。Apply 立即保存。</p><p id="s-crop-error" class="s-field-error" role="alert"></p>`,[cancel,{label:'Apply',primary:true,disabled:true,run:async()=>{
    if(!editor.ready || editor.pending)return false;
    editor.pending=true;cancelButton.disabled=zoom.disabled=true;error.textContent='';editor.instance.disable();
    try {
      const data=editor.instance.getData(),epsilon=Math.max(cover.width,cover.height)*1e-7;
      const edge=(value,limit)=>value<0 && value>=-epsilon?0:value>limit && value<=limit+epsilon?limit:value;
      const size=edge(Math.min(data.width,data.height),Math.min(cover.width,cover.height));
      await formRequest(libraryPath+'/covers/'+encodeURIComponent(j.id)+'/crop',{
        cover_revision:cover.revision,x:edge(data.x,cover.width-size),y:edge(data.y,cover.height-size),size,
      },{draft:false});
      if(!window.businessState.connected())refreshCoverImage(j.id);
      return true;
    } catch(failure){error.textContent=failure.message;return false;}
    finally {editor.pending=false;cancelButton.disabled=zoom.disabled=false;editor.instance.enable();}
  }}]);
  cropEditor=editor;dialog.classList.add('s-crop-dialog');
  const img=$('s-crop-image'),zoom=$('s-crop-zoom'),error=$('s-crop-error');
  const cancelButton=$('s-dialog-actions').firstElementChild,apply=$('s-dialog-actions').lastElementChild;
  const active=()=>cropEditor===editor && dialog.open;
  zoom.addEventListener('input',()=>editor.instance?.zoomTo(Number(zoom.value)));
  void img.decode().then(()=>{
    if(!active())return;
    if(img.naturalWidth!==cover.width || img.naturalHeight!==cover.height)throw new Error('封面已更换，请重新打开 Crop。');
    const crop=libraryCanvas.coverCrop(cover.width,cover.height,cover.crop);
    editor.instance=new window.Cropper(img,{
      aspectRatio:1,viewMode:1,dragMode:'move',autoCropArea:1,
      movable:true,cropBoxMovable:true,cropBoxResizable:true,zoomable:true,
      rotatable:false,scalable:false,checkOrientation:false,checkCrossOrigin:false,toggleDragModeOnDblclick:false,
      data:{x:crop.x,y:crop.y,width:crop.size,height:crop.size},
      ready(){
        if(!active())return;
        const data=this.cropper.getImageData(),ratio=data.width/data.naturalWidth;
        zoom.min=ratio/4;zoom.max=ratio*8;zoom.value=ratio;
        editor.ready=true;apply.disabled=zoom.disabled=false;
      },
      zoom(event){if(editor.ready)zoom.value=event.detail.ratio;},
    });
  }).catch(failure=>{if(active()){error.textContent='无法初始化裁剪：'+failure.message;apply.disabled=true;}});
}
function uploadCover(j) {
  showDialog('Upload Cover','<label>Image file<input id="s-upload-file" type="file" accept="image/*"></label><p id="s-upload-error" role="alert"></p>',[cancel,{label:'Upload',primary:true,run:async()=>{
    const file=$('s-upload-file').files[0];if(!file){$('s-upload-error').textContent='请选择图片。';return false;}
    return await coverAction(libraryPath+'/covers/'+encodeURIComponent(j.id)+'/upload',{file},j.id);
  }}]);
}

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
  beginPreview('export','Export User Data',result.filename,'当前配置已保存的 Journal、Group、Label、Service 与顺序；不含凭据和外部缓存。',[{title:'Saved file',text}],[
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

function reconcileSelections() {
  for(const [scope,items] of [['subject',library().groups],['access',library().services],['custom',library().labels]]){
    const id=ui.directory[scope];if(!['all','none'].includes(id) && !items.some(item=>item.id===id))ui.directory[scope]='all';
  }
  if(ui.journal && !journal(ui.journal))ui.journal=null;
}

// Group keys are derived from names and are never a persisted identity.
function groupKey(name) {return 'group:'+name;}
function project(data) {
  const v=data.values,order=v.provider_order,journals=v.library;
  if(!Array.isArray(order) || order.length!==Object.keys(providerDefaults).length || new Set(order).size!==order.length || order.some(id=>!Object.hasOwn(providerDefaults,id)))throw new Error('provider_order 必须完整且不重复地列出所有支持的 Provider；请修正 YAML 后 Reload。');
  return {monitor:{name:v.name,expression:v.keyword_expression,enabledProviders:[...(v.enabled_providers || [])],aliases:{...(v.provider_aliases || {})},providerOrder:[...order],crossrefMailto:v.crossref_mailto || "",pubmedKeyAction:"keep",pubmedKey:v.pubmed_key_configured?keyMask:"",openalexKeyAction:"keep",openalexKey:v.openalex_key_configured?keyMask:"",from:v.from_month,to:v.to_month,
    workspace:v.output_dir,log:v.log_level,
    ...Object.fromEntries(pageLimitFields.map(([name,key])=>[key,v[name]])),institutionName:v.institution_name,
    idp:v.institution_idp_entity_id,useShibboleth:v.institution_use_shibboleth ?? false,
    productTenant:v.institution_product_tenant_id || '',galeLocation:v.institution_gale_location_id || '',
    institutionResource:v.institution_resource_url || ''},
    revisions:{pubmed_key_revision:v.pubmed_key_revision || "missing",openalex_key_revision:v.openalex_key_revision || "missing",monitor_revision_exists:v.monitor_revision_exists,monitor_revision_digest:v.monitor_revision_digest,
      library_revision_exists:v.library_revision_exists,library_revision_digest:v.library_revision_digest},
    library:{journals:journals.journals.map(j=>({id:j.issn || j.eissn,name:j.name,issn:j.issn || null,eissn:j.eissn || null,
        serviceId:j.access_service_id || null,groupId:j.group?groupKey(j.group):null,labels:j.labels?j.labels.split(';').map(labelName):[]})),
      services:journals.access_services.map(s=>({id:s.id,name:s.name,url:s.access_url,method:s.access_method})),
      groups:journals.groups.map(name=>({id:groupKey(name),name})),
      labels:journals.custom_labels.map(name=>({id:labelKey(name),name}))}};
}
function setCoverDetail(id,detail) {
  const previous=covers.get(id),next=detail?{...detail,
    image:['Uploaded','Downloaded'].includes(detail.state)?libraryPath+'/covers/'+encodeURIComponent(id)+'/image?revision='+detail.sha256:null,
    phase:detail.state+(detail.message?' · '+detail.message:'')}:undefined;
  if(same(previous,next))return;
  if(next)covers.set(id,next);else covers.delete(id);
  libraryShelves.updateCover(id,next);
  const item=draft && journal(id);
  if(!item)return;
  if(libraryLayout==='grid' && window.workspaceNavigation.current()==='library')journalGrid.updateCover(item);else gridDirty=true;
  if(ui.journal===id)renderCoverControls();
}
const libraryRevisionFields=['library_revision_exists','library_revision_digest'];
function syncLibraryResources() {
  if(!saved || !libraryState || !libraryRevisionFields.every(key=>libraryState[key]===saved.revisions[key]))return;
  const savedCovers=libraryState.covers || {};
  for(const [id,detail] of Object.entries(savedCovers))if(!coverChanges.has(id))setCoverDetail(id,detail);
  for(const id of covers.keys())if(!Object.hasOwn(savedCovers,id) && !coverReads.has(id)) {
    setCoverDetail(id,undefined);coverChanges.delete(id);
  }
  const next=libraryState.journal_metadata || {};
  if(same(journalMetadata,next))return;
  const current=ui.journal;
  const currentChanged=!same(journalMetadata[current],next[current]);
  journalMetadata=next;
  if(draft && current && currentChanged)renderPublicationInfo(journal(current));
  workspaceSearch.refresh();
}
function observeLibrary(data,{error}={}) {
  const status=$('s-library-feedback');
  if(error){
    status.textContent=error.message;status.hidden=false;
    return;
  }
  libraryState=data;
  if(!data)return;
  status.textContent=(data.issues || []).map(issue=>issue.message).join(' ');
  status.hidden=!status.textContent;
  syncLibraryResources();
}
function refreshCoverImage(id) {
  coverChanges.add(id);
  if(coverReads.has(id)) {coverReads.get(id).dirty=true;return;}
  const read={dirty:true,controller:new AbortController()},context=window.businessState.currentContext();
  coverReads.set(id,read);
  void (async()=>{
    let retried=false;
    while(read.dirty && context===window.businessState.currentContext() && coverReads.get(id)===read) {
      read.dirty=false;
      try {
        const data=await allfoldUI.request(libraryPath+'/covers/'+encodeURIComponent(id)+'/detail',undefined,{businessSnapshot:true,signal:read.controller.signal});
        retried=false;
        if(context===window.businessState.currentContext() && coverReads.get(id)===read && !read.dirty)setCoverDetail(id,data.cover);
      } catch(error){
        if(coverReads.get(id)!==read || read.dirty || error.stale)continue;
        if(error.retryable && !retried){retried=true;read.dirty=true;}
        else coverChanges.delete(id);
      }
    }
  })().finally(()=>{if(coverReads.get(id)===read)coverReads.delete(id);});
}
function clearCoverReads() {
  for(const read of coverReads.values())read.controller.abort();
  coverReads.clear();coverChanges.clear();
}
const ordinaryMonitorFields={name:'name',keyword_expression:'expression',from_month:'from',to_month:'to',log_level:'log',enabled_providers:'enabledProviders',crossref_mailto:'crossrefMailto',provider_aliases:'aliases',provider_order:'providerOrder',...Object.fromEntries(pageLimitFields.map(([name,key])=>[name,key])),institution_name:'institutionName',institution_idp_entity_id:'idp',institution_use_shibboleth:'useShibboleth',institution_product_tenant_id:'productTenant',institution_gale_location_id:'galeLocation',institution_resource_url:'institutionResource'};
const ordinaryLibraryFields=['groups','custom_labels','access_services','journals'];
function ordinaryValues(source=draft) {
  const monitor=Object.fromEntries(Object.entries(ordinaryMonitorFields).map(([field,key])=>[field,copy(source.monitor[key])]));
  return {
    ...monitor,
    'library.groups':source.library.groups.map(group=>group.name),
    'library.custom_labels':source.library.labels.map(label=>label.name),
    'library.access_services':source.library.services.map(service=>({id:service.id,name:service.name,access_url:service.url,access_method:service.method})),
    'library.journals':source.library.journals.map(journal=>({name:journal.name,issn:journal.issn || '',eissn:journal.eissn || '',group:source.library.groups.find(group=>group.id===journal.groupId)?.name || '',labels:journal.labels.join('; '),access_service_id:journal.serviceId || ''})),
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
  if(libraryChanged){renderLibrary();}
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
          message(result.saved?'配置提交已完成。Workspace 已变化，请核对保留的草稿。':result.message,'error');
          return {...result,saved:false,outcome:'REVISION_CONFLICT'};
        }
        if(!result.saved){message(result.message || result.outcome,result.outcome==='TASK_ACTIVE'?'normal':'error');if(result.outcome==='INVALID_DRAFT')showIssues(result);return result;}
        return {...result,...ordinaryData(result),response:result};
      },
      onSaved:(result,values)=>{
        const data=result.response;setServerState(data);saved=project(data);draft.revisions=copy(saved.revisions);
        applyOrdinaryValues(values);syncLibraryResources();
        renderCoverControls();
        reconcileRequired=false;updateDirty();renderRun();
        if(!window.businessState.connected())window.businessState.invalidate('library');
        clearValidationIssues();message('');
      },
      onRestore:values=>{applyOrdinaryValues(values);},
      onState:state=>{autosaveStatus=state;updateDirty();updateRunButtons();resumeSettingsObservation();},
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
    showDialog('Confirm saved Service removal',`<p>影响由当前磁盘版本计算；Workspace 和 Zotero 数据保留。</p>${memberList(lines)}`,[cancel,{label:'Confirm removal',primary:true,run:()=>applyExplicit(source,{confirm_settings_deletions:'yes',settings_deletion_proof:data.deletion_proof},{skipFlush:true})}]);return false;
  }
  if(!data.saved){showIssues(data);if(['PARTIAL_SAVE','REVISION_CONFLICT'].includes(data.save?.outcome))reconcileRequired=true;return false;}
  if(data.staleState){showIssues(data);return true;}
  setServerState(data);saved=project(data);draft=copy(saved);
  for(const key of ['workspace','pubmedKey','pubmedKeyAction','openalexKey','openalexKeyAction'])
    if(!same(retained[key],source.monitor[key]) || same(source.monitor[key],previous[key]))draft.monitor[key]=retained[key];
  initializeAutosave(data);syncLibraryResources();syncMonitor();renderLibrary();updateDirty();showIssues(data);return true;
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
  confirm('Change Output Workspace',`当前：${saved.monitor.workspace}。更改为：${next}。后续任务将读取新目录；原 Workspace 文件保留。`,async()=>{
    if(!await autosave?.flush())return false;
    const source=copy(saved);source.monitor.workspace=next;return applyExplicit(source);
  });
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
  closeLabelPicker();
  const firstLoad=!serverState;clearAssignmentUndo();setServerState(data);allfoldUI.csrf_token=data.csrf_token;saved=project(data);draft=copy(saved);revision++;
  loading=false;reconcileRequired=false;initializeAutosave(data,{restore:firstLoad});syncLibraryResources();syncMonitor();renderLibrary();setOperationPending(operationPending);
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
  if(!autosave.observe(ordinaryData(data),{protect:autosave.dirty || explicitDirty() || !!preview || !!cropEditor || reconcileRequired})) {
    reconcileRequired=true;updateDirty();return;
  }
  const libraryChanged=!same(saved.library,next.library);
  const previewExpression=saved.monitor.expression!==next.monitor.expression;
  setServerState(data);saved=next;draft=copy(saved);revision++;
  syncMonitor({previewExpression});
  syncLibraryResources();
  if(libraryChanged){clearAssignmentUndo();renderLibrary();}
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
  for(const [field,key] of Object.entries({name:'name',keyword_expression:'expression',crossref_mailto:'crossrefMailto',pubmed_key_action:'pubmedKeyAction',openalex_key_action:'openalexKeyAction',from_month:'from',to_month:'to',
    output_dir:'workspace',log_level:'log',...Object.fromEntries(pageLimitFields.map(([name,key])=>[name,key])),
    institution_name:'institutionName',institution_idp_entity_id:'idp'}))form.set(field,String(m[key]??''));
  for(const id of m.providerOrder)form.append('provider_order',id);
  for(const id of m.enabledProviders)form.append('enabled_providers',id);
  for(const [id,alias] of Object.entries(m.aliases))form.set('provider_alias_'+id,alias);
  form.set('institution_use_shibboleth',m.useShibboleth?'1':'');
  form.set('institution_product_tenant_id',m.productTenant);
  form.set('institution_gale_location_id',m.galeLocation);
  form.set('institution_resource_url',m.institutionResource);
  for(const [key,value] of Object.entries(source.revisions))form.set(key,value);
  for(const g of source.library.groups)form.append('settings_group',g.name);
  for(const label of source.library.labels)form.append('settings_custom_label',label.name);
  const journals=source.library.journals;
  journals.forEach((j,i)=>{for(const [key,value] of Object.entries({journal_name:j.name,journal_issn:j.issn || '',journal_eissn:j.eissn || '',
    journal_group:source.library.groups.find(group=>group.id===j.groupId)?.name || '',journal_access_service_id:j.serviceId || '',journal_labels:j.labels.join('; '),journal_order:String(i)}))form.append(key,value);});
  for(const s of source.library.services)for(const [key,value] of Object.entries({service_id:s.id,service_name:s.name,service_access_url:s.url,service_access_method:s.method}))form.append(key,value);
  return form;
}
async function formRequest(path,extra={},options={}) {
  if(operationPending)throw new Error('当前操作尚未结束。');
  closeLabelPicker();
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
  const fields={pubmed_api_key:'pubmedKey',openalex_api_key:'openalexKey',name:'name',keyword_expression:'expression',crossref_mailto:'crossrefMailto',pubmed_key_action:'pubmedKeyAction',openalex_key_action:'openalexKeyAction',from_month:'from',to_month:'to',output_dir:'workspace',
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
    if(openWorkflow('discover')){renderProviderDetails();$('s-provider-alias').focus();}
  }
  if(!first && all.some(issue=>/library|journal|access_service|groups|custom_labels/.test(issue.field || '')))openSettings('library-page',true);
  if(first){
    if(runPanel.contains(first)){
      const provider=first.closest('[data-provider-settings]')?.dataset.providerSettings;
      if(provider){selectedProvider=provider;renderProviderDetails();}
      if(!openWorkflow('discover'))return;
    }else if(loginAccess.contains(first)){
      if(!openWorkflow('login'))return;
      $('login-access').open=true;
    }else{
      if(!openSettings('settings',true))return;
      settingsPage.querySelector('[data-settings-open="application"]')?.click();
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
  if(operationPending || loading || explicitDirty()) {message('凭据和 Workspace 修改须先独立确认；普通配置草稿保留。','error');return false;}
  if(!await autosave?.flush())return false;
  await after();return true;
}

async function refreshDiagnostic(kind) {
  const button=root.querySelector(`[data-diagnostic="${kind}"]`);button.disabled=true;
  try {
    const data=await allfoldUI.request('/api/ui/settings/diagnostics/'+kind);
    const summary=data.health_config_error || `${data.health_workspace?.issues?.length || 0} Workspace issues`;
    $('s-'+kind+'-summary').textContent=summary;$('s-'+kind+'-result').textContent=JSON.stringify(data,null,2);
  } catch(error){$('s-'+kind+'-summary').textContent='Unavailable';$('s-'+kind+'-result').textContent=error.message;}
  finally {button.disabled=false;}
}
root.querySelectorAll('[data-diagnostic]').forEach(button=>button.addEventListener('click',()=>void refreshDiagnostic(button.dataset.diagnostic)));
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
  const scope=section.dataset.resetScope,workspace=scope==='workspace';
  const review=section.querySelector('[data-reset-confirm]'),status=section.querySelector('[role="status"]');
  let plan=null,version=0,confirmationVersion=0;
  const available=()=>section.open && (!workspace || window.visualDebug.enabled);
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
    // Both scopes share the server's latest confirmation slot. Keep requests ordered.
    resetPreviewQueue=resetPreviewQueue.then(async()=>{
      if(!current())return;
      try {
        const data=await allfoldUI.request('/api/ui/settings/reset-preview?scope='+scope);
        if(!current())return;
        plan=data;status.textContent=data.reset_error || resetImpact(scope,data.reset_plan);
        review.disabled=!data.reset_token;
      }catch(error){if(current())status.textContent=error.message;}
    });
  }
  section.addEventListener('toggle',refresh);
  section.querySelector('[data-reset-cancel]').addEventListener('click',()=>{clear();section.open=false;});
  review.addEventListener('click',()=>{
    if(!available() || !plan?.reset_token)return;
    const selected=plan;
    const opened=confirm(`Confirm ${workspace?'Workspace':'Logs'} Reset`,resetImpact(scope,selected.reset_plan),async()=>{
      if(!available() || plan!==selected || !dialog.open || opened!==dialogVersion)return false;
      try {
        const result=await formRequest(`/settings/${scope}-reset`,{reset_token:selected.reset_token},{draft:false});
        if(plan===selected)status.textContent=resetReport(result);
        if(workspace && result.reset_success)await refreshDiagnostic('health');
      }catch(error){
        if(plan===selected)status.textContent=error.state?resetReport(error.state):error.message;
        if(workspace && error.state?.reset_result?.workspace_invalidated)await refreshDiagnostic('health');
      }finally{if(plan===selected)clear();}
    },workspace?'永久删除 Workspace':'清除 Logs');
    confirmationVersion=opened;
  });
  return {section,refresh,clear};
}
const resetControls=Array.from(settingsPage.querySelectorAll('[data-reset-scope]'),resetControl);
const developerReset=resetControls.find(control=>control.section===workspaceReset);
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
function syncDeveloperReset() {
  workspaceReset.hidden=!window.visualDebug.enabled;
  developerModeToggle.checked=!workspaceReset.hidden;
  if(workspaceReset.hidden){developerReset.clear();workspaceReset.open=false;}
}
syncDeveloperReset();
window.addEventListener('developer-mode-change',syncDeveloperReset);
developerModeToggle.addEventListener('change',()=>{
  const enabled=developerModeToggle.checked;
  window.visualDebug.setEnabled(enabled);
  window.dispatchEvent(new Event('developer-mode-change'));
  try{localStorage.setItem(window.visualDebug.developerModeKey,String(enabled));}
  catch{message('Developer Mode 已切换，但浏览器不允许保存该设置。','error');}
});
const presentationPreferences=[
  {id:'s-skip-startup-intro',read:'skipStartupIntro',write:'setSkipStartupIntro'},
  {id:'s-disable-fullscreen',read:'fullscreenDisabled',write:'setFullscreenDisabled'},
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
root.querySelector('.s-content').inert=runPanel.inert=loginAccess.inert=true;
$('s-library-page').inert=true;
window.businessState.watch('library',observeLibrary);
window.businessState.watch('settings',(data,metadata)=>{
  try {observeSettings(data,metadata);}catch(error){message(error.message,'error');}
});
window.businessState.watch('run',state=>{runState=state;updateRunButtons();renderRunRecords();});
window.businessState.watch('library-cover-search',state=>{
  coverJob=state || {phase:'Idle',journal_key:null,busy:false,supported:false};renderCoverControls();
});
window.businessState.onChange('library-cover-image',({resources,resync,reason})=>{
  if(resync){clearCoverReads();if(reason==='change')window.businessState.invalidate('library');}
  for(const id of resources)refreshCoverImage(id);
});
window.businessState.onChange('credentials',refreshCredentialAvailability);
window.addEventListener('pagehide',event=>{
  clearCoverReads();clearTimeout(expressionTimer);expressionVersion++;
  if(!event.persisted)autosave?.dispose();
});
window.addEventListener('pageshow',event=>{if(event.persisted && draft && !queryPreview)scheduleExpressions();});
