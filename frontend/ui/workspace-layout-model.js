'use strict';
// Target sizes are preferences; measured sizes never flow back into them.
window.allfoldLayoutModel=(()=>{
  const defaults=Object.freeze({railWidth:48,flyoutPreferredWidth:280,sidebarPreferredWidth:320});
  const limits=Object.freeze({
    railWidth:Object.freeze([36,72]),
    flyoutPreferredWidth:Object.freeze([220,480]),
    sidebarPreferredWidth:Object.freeze([260,560]),
  });
  const minOperationalSize=Object.freeze({array:360,journals:320,sidebar:260});
  function validateTarget(name,value) {
    const [min,max]=limits[name];
    if(Number.isFinite(value) && value>=min && value<=max)return Math.round(value);
  }
  function targets(stored) {
    const value={...defaults};
    for(const name of Object.keys(limits))value[name]=validateTarget(name,stored?.[name])??defaults[name];
    return value;
  }
  function measure(width,preferred,contentMinimum,expanded) {
    const available=Math.max(0,width-2*preferred.railWidth);
    const docked=available>=contentMinimum+minOperationalSize.sidebar;
    const sidebarEffectiveWidth=expanded?Math.min(preferred.sidebarPreferredWidth,docked?available-contentMinimum:available):0;
    return {sidebarMode:!expanded?'closed':docked?'docked':'overlay',sidebarEffectiveWidth,
      contentWidth:available-(expanded && docked?sidebarEffectiveWidth:0),
      flyoutEffectiveWidth:Math.min(preferred.flyoutPreferredWidth,available)};
  }
  return Object.freeze({defaults,limits,minOperationalSize,validateTarget,targets,measure});
})();
