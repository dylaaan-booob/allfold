// RhinE 2.4.1 grid.js section layout, density search and spatial navigation.
// MIT, Copyright (c) 2026 the Audio Archive authors. See SOURCES.md.
import {groupJournals} from './library-groups.js';

// Width and height already exclude the viewport padding, controls and first section heading.
export function gridGeometry({width,height,gap,caption,compactMinimum,density}) {
  let best,difference=Infinity;
  const limit=Math.max(1,Math.floor((width+gap)/(56+gap)));
  for(let columns=1;columns<=limit;columns++){
    const side=(width-(columns-1)*gap)/columns;
    const captions=density<=24 || (density===48 && side>=compactMinimum);
    const count=columns*(height+gap)/(side+(captions?caption:0)+gap);
    const error=Math.abs(count-density);
    if(error<difference){best={columns,side,captions};difference=error;}
  }
  return best;
}

export function nextGridId(rows,id,key,viewHeight,rowTop) {
  const y=rows.findIndex(row=>row.includes(id));
  if(y<0)return null;
  const row=rows[y],x=row.indexOf(id);
  switch(key){
    case 'Home':return rows[0][0];
    case 'End':return rows.at(-1).at(-1);
    case 'ArrowLeft':return row[x-1]??rows[y-1]?.at(-1)??id;
    case 'ArrowRight':return row[x+1]??rows[y+1]?.[0]??id;
    case 'ArrowUp':
    case 'ArrowDown':
    case 'PageUp':
    case 'PageDown':{
      const direction=key.endsWith('Up')?-1:1;
      let target=y+direction;
      if(!rows[target])return id;
      if(key.startsWith('Page')){
        const goal=rowTop(row[0])+direction*viewHeight;
        while(rows[target+direction] && Math.abs(rowTop(rows[target+direction][0])-goal)<Math.abs(rowTop(rows[target][0])-goal)){
          target+=direction;
        }
      }
      return rows[target][Math.min(x,rows[target].length-1)];
    }
    default:return null;
  }
}

function element(tag,className) {
  const node=document.createElement(tag);
  node.className=className;
  return node;
}

// Preserve the matching prefix/suffix, including focus on connected nodes during moves.
function arrange(parent,nodes) {
  let cursor=parent.firstElementChild,end=null,last=nodes.length-1;
  function place(node,before){
    if(node.isConnected && parent.isConnected)parent.moveBefore(node,before);
    else parent.insertBefore(node,before);
  }
  for(let i=0;i<=last;){
    if(cursor===nodes[i]){cursor=cursor.nextElementSibling;i++;}
    else if((end?end.previousElementSibling:parent.lastElementChild)===nodes[last])end=nodes[last--];
    else if(cursor===nodes[last]){
      const next=cursor.nextElementSibling;
      place(cursor,end);end=cursor;cursor=next;last--;
    }else place(nodes[i++],cursor??end);
  }
}

export function createLibraryGrid(host,{select,coverOf,coverStyle}) {
  const appearance=window.allfoldAppearance,visual=window.visualDebug;
  host.innerHTML='<div class="s-grid-toolbar"><label for="s-grid-density">GRID DENSITY</label><select id="s-grid-density"></select><span class="s-grid-focus-name" aria-hidden="true" hidden></span></div><div class="s-grid-viewport"><div class="s-grid-sections"></div><p class="s-empty" hidden></p></div>';
  const density=host.querySelector('select'),focusName=host.querySelector('.s-grid-focus-name');
  const viewport=host.querySelector('.s-grid-viewport'),sections=viewport.firstElementChild,empty=viewport.lastElementChild;
  const cards=new Map(),sectionNodes=new Map();
  let groups=[],rows=[],columns=0,current=null,tabStop=null;
  let settledAnchor=null,layoutWidth=0,layoutHeight=0;
  const card=id=>cards.get(id)?.node;
  function updateCover(journal) {
    const entry=cards.get(journal.id);
    if(!entry)return;
    const {art,fallback}=entry,detail=coverOf(journal);
    if(fallback.textContent!==journal.name)fallback.textContent=journal.name;
    if(entry.cover===detail)return;
    entry.cover=detail;
    if(!detail?.image){art.replaceChildren(fallback);return;}
    const img=document.createElement('img');
    img.loading='lazy';img.draggable=false;img.alt='';
    img.style.cssText=coverStyle(detail);
    img.addEventListener('error',()=>img.replaceWith(fallback),{once:true});
    img.src=detail.image;art.replaceChildren(img);
  }
  function cardFor(journal) {
    let entry=cards.get(journal.id);
    if(!entry){
      const node=element('button','s-journal-card'),frame=element('span','s-grid-frame');
      const art=element('span','s-card-art'),fallback=element('span','s-grid-placeholder'),title=element('span','s-grid-caption');
      node.type='button';node.tabIndex=-1;node.draggable=true;
      node.dataset.journal=journal.id;node.dataset.current='false';title.dataset.journalTitle='';
      art.append(fallback);frame.append(art);node.append(frame,title);
      entry={node,title,art,fallback};cards.set(journal.id,entry);
    }
    if(entry.node.title!==journal.name){
      entry.node.title=journal.name;entry.node.setAttribute('aria-label',journal.name);
      entry.title.textContent=journal.name;
    }
    updateCover(journal);
    return entry.node;
  }
  function sectionFor({id,name,journals}) {
    let section=sectionNodes.get(id);
    if(!section){
      section=element('section','s-grid-section');section.dataset.gridGroup=id??'';
      const heading=element('h3','s-grid-heading');
      heading.append(element('span','s-grid-name'),element('span','s-grid-count'));
      section.append(heading,element('div','s-grid-covers'));
      sectionNodes.set(id,section);
    }
    const heading=section.firstElementChild,count=String(journals.length);
    if(heading.firstElementChild.textContent!==name)heading.firstElementChild.textContent=name;
    if(heading.lastElementChild.textContent!==count)heading.lastElementChild.textContent=count;
    arrange(section.lastElementChild,journals.map(cardFor));
    return section;
  }
  function selectCard(id) {
    const next=card(id)??null;
    if(current!==next){
      if(current){current.dataset.current='false';current.removeAttribute('aria-current');}
      if(next){next.dataset.current='true';next.setAttribute('aria-current','true');}
      current=next;
    }
    const stop=current??card(groups[0]?.journals[0].id);
    if(tabStop!==stop){
      if(tabStop)tabStop.tabIndex=-1;
      if(stop)stop.tabIndex=0;
      tabStop=stop;
    }
  }
  function syncFocusName() {
    const focused=document.activeElement,title=focused?.lastElementChild;
    const show=viewport.contains(focused) && focused.matches('.s-journal-card:focus-visible') &&
      (viewport.dataset.captions==='false' || title.scrollWidth>title.clientWidth);
    focusName.hidden=!show;
    if(show)focusName.textContent=focused.title;
  }
  viewport.addEventListener('focusin',syncFocusName);
  viewport.addEventListener('focusout',()=>{focusName.hidden=true;});

  function captureAnchor() {
    if(!rows.length || !viewport.clientHeight)return null;
    const {top,bottom}=viewport.getBoundingClientRect();
    const selected=current?.getBoundingClientRect();
    if(selected && selected.top<bottom && selected.bottom>top)
      return {node:current,offset:selected.top-top,fullyVisible:selected.top>=top && selected.bottom<=bottom};
    // Row bounds are monotone even across headings and incomplete rows.
    let start=0,end=rows.length;
    while(start<end){
      const mid=Math.floor((start+end)/2);
      if(card(rows[mid][0]).getBoundingClientRect().bottom<=top)start=mid+1;else end=mid;
    }
    const node=card(rows[start]?.[0]);
    return node?{node,offset:node.getBoundingClientRect().top-top}:null;
  }
  // ResizeObserver and font notifications arrive after CSS has reflowed. Keep a
  // snapshot of the last presented rows; native scrolling only observes this state.
  function rememberAnchor() {
    if(layoutWidth && viewport.clientWidth===layoutWidth && viewport.clientHeight===layoutHeight)
      settledAnchor=captureAnchor();
  }
  viewport.addEventListener('scroll',rememberAnchor,{passive:true});
  function reveal(id) {
    const node=card(id);
    if(!node || !viewport.clientHeight)return;
    node.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
    rememberAnchor();
  }
  function layout(anchor) {
    if(!viewport.clientWidth || !viewport.clientHeight)return;
    const {gap,inset,sectionGap}=visual.values('grid');
    host.style.setProperty('--grid-gap',gap+'px');
    host.style.setProperty('--grid-inset',inset+'px');
    host.style.setProperty('--grid-section-gap',sectionGap+'px');
    const style=getComputedStyle(viewport),section=sections.firstElementChild;
    const title=section?.querySelector('[data-journal-title]'),titleStyle=title && getComputedStyle(title);
    const heading=section?.firstElementChild;
    const head=heading?heading.getBoundingClientRect().height+parseFloat(getComputedStyle(heading).marginBottom):0;
    const width=viewport.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight);
    const height=viewport.clientHeight-parseFloat(style.paddingTop)-parseFloat(style.paddingBottom)-head;
    const geom=gridGeometry({width:Math.max(1,width),height:Math.max(1,height),gap,
      caption:titleStyle?parseFloat(titleStyle.lineHeight)+parseFloat(titleStyle.marginTop):0,
      compactMinimum:titleStyle?parseFloat(titleStyle.fontSize)*7:0,density:appearance.current.gridDensity});
    viewport.dataset.captions=String(geom.captions);
    viewport.dataset.columns=String(geom.columns);
    viewport.style.setProperty('--grid-columns',String(geom.columns));
    if(columns!==geom.columns){
      columns=geom.columns;rows=[];
      for(const {journals} of groups){
        for(let i=0;i<journals.length;i+=columns)rows.push(journals.slice(i,i+columns).map(j=>j.id));
      }
    }
    layoutWidth=viewport.clientWidth;layoutHeight=viewport.clientHeight;
    if(anchor && viewport.contains(anchor.node)){
      const box=anchor.node.getBoundingClientRect();
      const offset=anchor.fullyVisible?Math.max(0,Math.min(anchor.offset,layoutHeight-box.height)):Math.max(anchor.offset,1-box.height);
      viewport.scrollTop+=box.top-viewport.getBoundingClientRect().top-offset;
    }
    rememberAnchor();
    syncFocusName();
    window.dispatchEvent(new Event('grid-layout-change'));
  }
  function update({groups:registry,journals,selected,emptyMessage}) {
    const anchor=captureAnchor()??settledAnchor,focused=document.activeElement;
    groups=groupJournals(registry,journals);
    const ids=new Set(journals.map(j=>j.id));
    for(const [id,{node}] of cards)if(!ids.has(id)){node.remove();cards.delete(id);}
    const groupIds=new Set(groups.map(({id})=>id));
    arrange(sections,groups.map(sectionFor));
    for(const [id,node] of sectionNodes)if(!groupIds.has(id)){node.remove();sectionNodes.delete(id);}
    empty.hidden=journals.length>0;empty.textContent=emptyMessage;
    selectCard(selected);
    if(focused?.dataset.journal && document.activeElement!==focused && viewport.contains(focused))focused.focus({preventScroll:true});
    rows=[];columns=0;
    layout(anchor);
  }
  for(const {value,label} of appearance.selections.find(p=>p.name==='gridDensity').options)density.add(new Option(label,String(value)));
  density.value=String(appearance.preference('gridDensity'));
  density.addEventListener('change',()=>appearance.setPreference('gridDensity',Number(density.value)));
  function reflow(){layout(settledAnchor);}
  appearance.subscribe(({gridDensityChanged,fontsChanged,uiTextSizeChanged})=>{
    density.value=String(appearance.preference('gridDensity'));
    if(gridDensityChanged || fontsChanged || uiTextSizeChanged)reflow();
  });
  visual.subscribe('grid',reflow);
  new ResizeObserver(reflow).observe(viewport);
  document.fonts.addEventListener('loadingdone',reflow);
  viewport.addEventListener('click',event=>{
    const node=event.target.closest('[data-journal]');
    if(node)select(node.dataset.journal);
  });
  viewport.addEventListener('keydown',event=>{
    const node=event.target;
    if(event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || !node.matches('[data-journal]'))return;
    // Buttons supply Enter and Space activation natively.
    const next=nextGridId(rows,node.dataset.journal,event.key,viewport.clientHeight,id=>card(id).getBoundingClientRect().top);
    if(!next)return;
    event.preventDefault();select(next);card(next).focus({preventScroll:true});reveal(next);
  });
  return {update,select(id){selectCard(id);rememberAnchor();},card,updateCover,reveal};
}
