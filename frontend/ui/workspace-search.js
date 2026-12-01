import {commandScore} from './assets/vendor/cmdk-1.1.1/command-score.ts';
// Sources expose current local records and delegate selection to their workspace.
window.workspaceSearch = (() => {
  const $=id=>document.getElementById(id);
  const dialog=$('workspace-search'),input=$('s-search'),results=$('workspace-search-results');
  const status=$('workspace-search-empty');
  const sources=new Map(),commands=new Map();
  const commandKey=Symbol('commands');
  const commandSource={label:'Command',items:()=>commands.values(),get:id=>commands.get(id),select:item=>item.run()};
  let active=0,rows=[],previousQuery,composing=false;
  const normalized=value=>String(value ?? '').normalize('NFKC').toLocaleLowerCase();
  function matchScore(item,terms) {
    const name=normalized(item.name);
    const text=normalized([item.name,item.detail,item.keywords].filter(Boolean).join(' '));
    let score=0;
    for(const term of terms){
      const part=commandScore(name,term,[]);
      if(part===0 && !text.includes(term))return null;
      score+=part;
    }
    return score;
  }
  const byScore=(left,right)=>right.score-left.score;
  function matches(query) {
    if(!query)return [];
    const commandMode=query.startsWith('>');
    const text=normalized(commandMode?query.slice(1).trim():query);
    // A canonical term order also makes floating-point addition independent of input order.
    const terms=text?text.split(/\s+/).sort():[];
    const groups=commandMode?[[commandKey,commandSource]]:sources;
    const rows=[];
    for(const [key,source] of groups){
      const candidates=[];
      for(const item of source.items()){
        const score=terms.length?matchScore(item,terms):0;
        if(score!==null)candidates.push({key,source,item,score});
      }
      if(commandMode)return candidates.sort(byScore);
      rows.push(...candidates.sort(byScore).slice(0,8));
    }
    return rows.sort(byScore);
  }
  async function choose(row) {
    if(!row)return;
    const source=row.key===commandKey?commandSource:sources.get(row.key);
    const item=source.get?source.get(row.item.id):Array.from(source.items()).find(item=>item.id===row.item.id);
    if(!item){refresh();return;}
    dialog.close();
    try {
      if(await source.select(item)===false)window.allfoldUI.notice('当前操作进行中，暂时无法打开此结果。');
    }catch(error){window.allfoldUI.notice(error.message);}
  }
  function select(index) {
    results.children[active]?.setAttribute('aria-selected','false');
    active=index;
    const option=results.children[active];
    if(option){
      option.setAttribute('aria-selected','true');
      input.setAttribute('aria-activedescendant',option.id);
      option.scrollIntoView({block:'nearest'});
    }else input.removeAttribute('aria-activedescendant');
  }
  function refresh() {
    if(!dialog.open)return;
    const query=input.value.trim(),selected=query===previousQuery?rows[active]:null;
    previousQuery=query;
    rows=matches(query);
    const index=selected?rows.findIndex(row=>row.key===selected.key && row.item.id===selected.item.id):-1;
    results.replaceChildren(...rows.map((row,index)=>{
      const {item,source}=row;
      const button=document.createElement('button'),title=document.createElement('strong'),detail=document.createElement('small');
      button.type='button';button.tabIndex=-1;button.id='workspace-search-option-'+index;
      button.setAttribute('role','option');button.setAttribute('aria-selected','false');
      title.textContent=item.name;detail.textContent=item.detail?`${source.label} · ${item.detail}`:source.label;
      button.append(title,detail);button.addEventListener('pointerdown',event=>event.preventDefault());
      button.addEventListener('click',()=>choose(row));return button;
    }));
    status.hidden=Boolean(rows.length);
    status.textContent=rows.length?'':query?'没有匹配的结果。':'输入名称快速打开，或输入 > 查找命令。';
    input.setAttribute('aria-expanded',String(Boolean(rows.length)));
    select(Math.max(0,index));
  }
  function open() {
    if(dialog.open)return;
    if(document.querySelector('dialog[open]:modal'))return;
    input.value='';composing=false;
    dialog.showModal();refresh();
    input.focus({preventScroll:true});
    window.dispatchEvent(new Event('quick-open-shown'));
  }
  input.addEventListener('input',refresh);
  input.addEventListener('compositionstart',()=>{composing=true;});
  input.addEventListener('compositionend',()=>{composing=false;});
  input.addEventListener('keydown',event=>{
    if(composing || event.isComposing || event.keyCode===229)return;
    const count=results.children.length;if(!count || !['Enter','ArrowDown','ArrowUp'].includes(event.key))return;
    event.preventDefault();
    if(event.key==='Enter')void choose(rows[active]);
    else select((active+(event.key==='ArrowDown'?1:-1)+count)%count);
  });
  dialog.addEventListener('close',()=>{
    if(dialog.open)return;
    input.setAttribute('aria-expanded','false');input.removeAttribute('aria-activedescendant');
  });
  $('search-open').addEventListener('click',open);
  $('search-close').addEventListener('click',()=>dialog.close());
  document.addEventListener('keydown',event=>{
    if(event.defaultPrevented || !(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey || event.key.toLowerCase()!=='k')return;
    event.preventDefault();open();
  });
  return {
    register(name,source){sources.set(name,source);refresh();},
    registerCommand(name,command){commands.set(name,{...command,id:name});refresh();},
    refresh,
  };
})();
