export function mountLibraryNavigation(sources) {
  const navigation=window.workspaceNavigation;
  const tabs={
    sources:document.getElementById('library-sources-tab'),
    papers:document.getElementById('library-papers-tab'),
  };
  const panels=Object.fromEntries(Object.entries(tabs).map(([key,button])=>
    [key,document.getElementById(button.getAttribute('aria-controls'))]));
  let current='sources';
  let filter={};

  for(const [section,button] of Object.entries(tabs)){
    button.addEventListener('click',()=>navigation.go('library',{section}));
  }
  window.addEventListener('allfold:source-papers',({detail:{sourceKey,sourceName}})=>{
    navigation.go('library',{section:'papers',sourceKey,sourceName});
  });

  return function selectLibraryView({section,sourceKey,sourceName}={}) {
    if(Object.hasOwn(panels,section)){
      current=section;
      filter=section==='papers' && sourceKey?{sourceKey,sourceName}:{};
    }
    for(const [key,panel] of Object.entries(panels)){
      panel.hidden=key!==current;
      tabs[key].setAttribute('aria-pressed',String(key===current));
    }
    if(current==='papers')window.workspaceList?.mountLibrary?.(filter);
    else sources.activate();
  };
}
