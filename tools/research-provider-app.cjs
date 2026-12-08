'use strict';
// Start normal Allfold Main with a new config, Workspace and Electron profile.
const {app}=require('electron');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {PROJECT_ROOT}=require('../electron/src/shared/paths.cjs');

if(process.argv.includes('--config'))throw Error('Provider acceptance creates its own configuration');
// The source runtime requires the configuration to live in the source checkout.
const runs=path.join(PROJECT_ROOT,'.work');
fs.mkdirSync(runs,{recursive:true});
const run=fs.mkdtempSync(path.join(runs,'research-provider-'));
const profile=path.join(run,'profile'),config=path.join(run,'monitor.yaml');
// Repository storage belongs outside the protected development and profile paths.
const workspace=fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()),'allfold-provider-workspace-'));
fs.mkdirSync(profile);
fs.writeFileSync(config,`name: Research provider acceptance\noutput_dir: ${JSON.stringify(workspace)}\n`,{mode:0o600});
app.setPath('userData',profile);
app.setPath('sessionData',profile);
app.setAppLogsPath(path.join(profile,'logs'));
process.env.ALLFOLD_DIAGNOSTICS_ROOT=path.join(profile,'diagnostics');
process.argv.push('--config',config);
console.log(JSON.stringify({config,workspace}));
module.exports={workspace};
require('../electron/src/main.cjs');
