import {build} from 'esbuild';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const projectRoot=fileURLToPath(new URL('../',import.meta.url));
const uiDependencies=path.join(projectRoot,'tools/node_modules');
function writeBundledLicenses(output, inputs) {
  const packages=new Set();
  for(const input of Object.keys(inputs)){
    const relative=path.relative(uiDependencies,path.resolve(input));
    if(relative.startsWith('..'+path.sep) || path.isAbsolute(relative))continue;
    const parts=relative.split(path.sep);
    const start=parts.lastIndexOf('node_modules')+1;
    const end=start+(parts[start]?.startsWith('@')?2:1);
    packages.add(path.join(uiDependencies,...parts.slice(0,end)));
  }
  if(!packages.size)return;
  const notices=[];
  for(const directory of [...packages].sort()){
    const {name,version}=JSON.parse(fs.readFileSync(path.join(directory,'package.json'),'utf8'));
    const license=fs.readdirSync(directory).find(file=>/^licen[cs]e(?:[.-]|$)/i.test(file));
    if(!license)throw Error('UI bundle is missing a license for '+name);
    notices.push(name+' '+version+'\n\n'+fs.readFileSync(path.join(directory,license),'utf8').trimEnd());
  }
  fs.writeFileSync(path.join(output,'licenses','Research-Notes-NPM.txt'),notices.join('\n\n')+'\n');
}
export async function buildUI(root=projectRoot) {
  const source=path.join(root,'frontend/ui');
  const output=path.join(root,'src/allfold/web/static/ui');
  // Only this generated delivery directory is replaced; dangling symlinks are rejected too.
  let stat;
  try {stat=fs.lstatSync(output);} catch(error) {if(error.code!=='ENOENT')throw error;}
  if(stat?.isSymbolicLink())throw Error('UI output must not be a symlink');
  fs.rmSync(output,{recursive:true,force:true});
  const introSource=path.join(source,'startup-intro');
  fs.cpSync(source,output,{recursive:true,filter:file=>!file.endsWith('.ts') &&
    file!==introSource && file!==path.join(source,'workspace-list.js') && file!==path.join(source,'research-notes.js')});
  await build({entryPoints:[path.join(source,'ui-diagnostics.ts')],outfile:path.join(output,'ui-diagnostics.js'),
    bundle:true,format:'iife',target:'es2022'});
  await build({entryPoints:[path.join(source,'workspace-list.js')],outfile:path.join(output,'workspace-list-app.js'),
    bundle:true,format:'esm',target:'es2022',legalComments:'eof',external:['*.woff2'],
    banner:{js:'// RhinE MIT + Blog Theme MIT adaptation. See SOURCES.md and licenses/.'}});
  await build({entryPoints:[path.join(source,'workspace-search.js')],outfile:path.join(output,'workspace-search.js'),
    bundle:true,format:'iife',target:'es2022',legalComments:'eof',
    banner:{js:'// Includes cmdk command-score. See SOURCES.md and licenses/{cmdk-MIT,command-score-MIT}.txt.'}});
  const notes=await build({entryPoints:[path.join(source,'research-notes.js')],outfile:path.join(output,'research-notes-app.js'),
    bundle:true,format:'iife',target:'es2022',legalComments:'eof',assetNames:'assets/katex/[name]',
    nodePaths:[uiDependencies],metafile:true,loader:{'.woff2':'file','.woff':'file','.ttf':'file'}});
  writeBundledLicenses(output,notes.metafile.inputs);
  await build({entryPoints:[path.join(introSource,'scene.js')],outfile:path.join(output,'startup-intro-app.js'),
    bundle:true,format:'esm',target:'es2022',loader:{'.css':'text','.html':'text'},legalComments:'eof',
    banner:{js:'// RhineLabUI MIT adaptation. See SOURCES.md and licenses/RhineLabUI-boot-lettering-notice.txt.'}});
}
if(process.argv[1] && path.resolve(process.argv[1])===fileURLToPath(import.meta.url))await buildUI();
