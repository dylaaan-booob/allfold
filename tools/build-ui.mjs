import {build} from 'esbuild';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const projectRoot=fileURLToPath(new URL('../',import.meta.url));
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
    file!==introSource && file!==path.join(source,'workspace-list.js')});
  await build({entryPoints:[path.join(source,'ui-diagnostics.ts')],outfile:path.join(output,'ui-diagnostics.js'),
    bundle:true,format:'iife',target:'es2022'});
  await build({entryPoints:[path.join(source,'workspace-list.js')],outfile:path.join(output,'workspace-list-app.js'),
    bundle:true,format:'esm',target:'es2022',legalComments:'eof',external:['*.woff2'],
    banner:{js:'// RhinE MIT + Blog Theme MIT adaptation. See SOURCES.md and licenses/.'}});
  await build({entryPoints:[path.join(source,'workspace-search.js')],outfile:path.join(output,'workspace-search.js'),
    bundle:true,format:'iife',target:'es2022',legalComments:'eof',
    banner:{js:'// Includes cmdk command-score. See SOURCES.md and licenses/{cmdk-MIT,command-score-MIT}.txt.'}});
  await build({entryPoints:[path.join(introSource,'scene.js')],outfile:path.join(output,'startup-intro-app.js'),
    bundle:true,format:'esm',target:'es2022',loader:{'.css':'text','.html':'text'},legalComments:'eof',
    banner:{js:'// Blog Theme MIT adaptation. See SOURCES.md and licenses/Blog-Theme-boot-lettering-notice.txt.'}});
}
if(process.argv[1] && path.resolve(process.argv[1])===fileURLToPath(import.meta.url))await buildUI();
