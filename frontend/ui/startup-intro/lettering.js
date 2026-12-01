// Draw the upstream authored cells at their supplied advances. A changed
// phrase (such as the Allfold session line) uses ordinary text.
const svgNS='http://www.w3.org/2000/svg';
export function bindLettering(host,artwork) {
  const plain=document.createTextNode('');
  host.append(plain);
  const phrases=artwork.map(art=>{
    const phrase=document.createElement('span');
    phrase.className='phrase';
    phrase.hidden=true;
    const cells=art.letters.map(letter=>{
      const cell=document.createElement('span');
      cell.className='letter';
      cell.style.width=letter.width+'em';
      if(letter.path){
        const svg=document.createElementNS(svgNS,'svg'),path=document.createElementNS(svgNS,'path');
        svg.setAttribute('viewBox',`0 0 ${letter.width*art.units} ${art.units}`);
        path.setAttribute('d',letter.path);
        svg.append(path);cell.append(svg);
      }
      phrase.append(cell);
      return cell;
    });
    host.append(phrase);
    return {text:art.text,phrase,cells};
  });
  let previous;
  return value=>{
    if(value===previous)return;
    previous=value;
    const active=value && phrases.find(row=>row.text.startsWith(value));
    plain.data=active?'':value;
    for(const row of phrases){
      row.phrase.hidden=row!==active;
      if(row===active)row.cells.forEach((cell,i)=>{cell.hidden=i>=value.length;});
    }
  };
}
