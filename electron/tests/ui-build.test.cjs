'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
function fixture(t) {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'allfold-ui-build-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const source=path.join(root,'frontend/ui'),output=path.join(root,'src/allfold/web/static/ui');
  fs.mkdirSync(source,{recursive:true});
  fs.writeFileSync(path.join(source,'ui-diagnostics.ts'),'window.allfoldUIDiagnostics = {};');
  fs.writeFileSync(path.join(source,'workspace-list.js'),"import './workspace-list.css'; export const ready=true;");
  fs.writeFileSync(path.join(source,'workspace-list.css'),'body { color: orange; }');
  fs.writeFileSync(path.join(source,'research-notes.js'),"import './notes.css'; window.workspaceNote = {};");
  fs.writeFileSync(path.join(source,'notes.css'),'.note-reading { color: purple; }');
  fs.writeFileSync(path.join(source,'workspace-search.js'),'window.workspaceSearch={};');
  fs.mkdirSync(path.join(source,'startup-intro'));
  fs.writeFileSync(path.join(source,'startup-intro/scene.js'),"import css from './scene.css'; export function createIntroScene(){return css;}");
  fs.writeFileSync(path.join(source,'startup-intro/scene.css'),':host { color: var(--fg); }');
  fs.writeFileSync(path.join(source,'index.html'),'<script type="module" src="workspace-list-app.js"></script>');
  fs.writeFileSync(path.join(source,'font.woff2'),'fixture-font-bytes');
  return {root,source,output};
}
test('UI delivery copies unchanged assets and rebuilds JS/CSS without changing source',async t=>{
  const {buildUI}=await import('../../tools/build-ui.mjs'),f=fixture(t);
  const original=fs.readFileSync(path.join(f.source,'workspace-list.js'));
  await buildUI(f.root);
  assert.match(fs.readFileSync(path.join(f.output,'workspace-list-app.js'),'utf8'),/ready/);
  assert.match(fs.readFileSync(path.join(f.output,'workspace-list-app.css'),'utf8'),/orange/);
  assert.equal(fs.readFileSync(path.join(f.output,'font.woff2'),'utf8'),'fixture-font-bytes');
  assert.deepEqual(fs.readFileSync(path.join(f.source,'workspace-list.js')),original);
  assert.ok(!fs.existsSync(path.join(f.output,'workspace-list.js')));
  assert.match(fs.readFileSync(path.join(f.output,'research-notes-app.js'),'utf8'),/workspaceNote/);
  assert.match(fs.readFileSync(path.join(f.output,'research-notes-app.css'),'utf8'),/purple/);
  assert.ok(!fs.existsSync(path.join(f.output,'research-notes.js')));
  assert.match(fs.readFileSync(path.join(f.output,'startup-intro-app.js'),'utf8'),/createIntroScene/);
  assert.ok(!fs.existsSync(path.join(f.output,'startup-intro')));
  assert.ok(!fs.existsSync(path.join(f.output,'startup-intro-app.css')));
});
test('UI build rejects existing and dangling output symlinks without touching their targets',async t=>{
  const {buildUI}=await import('../../tools/build-ui.mjs'),f=fixture(t),target=path.join(f.root,'user-data');
  fs.mkdirSync(path.dirname(f.output),{recursive:true});fs.mkdirSync(target);
  fs.writeFileSync(path.join(target,'paper.md'),'human content');
  fs.symlinkSync(target,f.output);
  await assert.rejects(buildUI(f.root),/symlink/);
  assert.equal(fs.readFileSync(path.join(target,'paper.md'),'utf8'),'human content');
  fs.unlinkSync(f.output);fs.symlinkSync(path.join(f.root,'missing'),f.output);
  await assert.rejects(buildUI(f.root),/symlink/);
});
