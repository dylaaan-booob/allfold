'use strict';
// Existing width IDs also identify the left and right targets in saved snapshots.
window.allfoldLayoutModel=(()=>{
  const sidebarWidths=Object.freeze({left:'flyoutPreferredWidth',right:'sidebarPreferredWidth'});
  const modes=Object.freeze([
    Object.freeze({value:'docked',label:'Docked'}),
    Object.freeze({value:'overlay',label:'Overlay'}),
  ]);
  const defaults=Object.freeze({railWidth:48,flyoutPreferredWidth:280,sidebarPreferredWidth:320,sidebarMode:'docked'});
  const limits=Object.freeze({
    railWidth:Object.freeze([36,72]),
    flyoutPreferredWidth:Object.freeze([220,480]),
    sidebarPreferredWidth:Object.freeze([260,560]),
  });
  function validateTarget(name,value) {
    if(name==='sidebarMode')return modes.find(option=>option.value===value)?.value;
    const [min,max]=limits[name];
    if(Number.isFinite(value) && value>=min && value<=max)return Math.round(value);
  }
  return Object.freeze({defaults,limits,sidebarWidths,modes,validateTarget});
})();
