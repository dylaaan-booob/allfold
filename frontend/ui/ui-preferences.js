'use strict';
// Local presentation preferences are independent of configuration and task state.
window.allfoldUIPreferences=(()=>{
  // Retire exactly the replaced presentation keys when this profile next opens.
  try{
    for(const key of ['inbox-rhine.archive-debug','inbox-rhine.developer-mode'])
      localStorage.removeItem(key);
  }catch{ /* Preferences are still usable when storage is unavailable. */ }
  const keys={fullscreenDisabled:'allfold.ui.fullscreen-disabled',skipStartupIntro:'allfold.ui.skip-startup-intro'};
  const values={fullscreenDisabled:false,skipStartupIntro:false};
  for(const name of Object.keys(keys)){
    try {
      const saved=localStorage.getItem(keys[name]);
      if(saved==='true' || saved==='false')values[name]=saved==='true';
    }catch { /* Keep usable session defaults when local storage is unavailable. */ }
  }
  function set(name,value) {
    if(typeof value!=='boolean')throw new TypeError('UI preference must be boolean');
    const changed=values[name]!==value;
    values[name]=value;
    let failure;
    try {localStorage.setItem(keys[name],String(value));}catch(error){failure=error;}
    if(changed)window.dispatchEvent(new CustomEvent('ui-preferences-changed',{detail:{name,value}}));
    if(failure)throw failure;
  }
  return Object.freeze({
    fullscreenDisabled:()=>values.fullscreenDisabled,
    setFullscreenDisabled:value=>set('fullscreenDisabled',value),
    skipStartupIntro:()=>values.skipStartupIntro,
    setSkipStartupIntro:value=>set('skipStartupIntro',value),
  });
})();
