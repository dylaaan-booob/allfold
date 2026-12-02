const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

export function readImportChoices(container) {
  const choices={};
  container.querySelectorAll('[data-scope-row]').forEach(element=>{
    const choice={skip:element.querySelector('[data-import-skip]').checked};
    for(const field of ['journal','issn','eissn'])choice[field]=element.querySelector(`[data-import-field="${field}"]`).value;
    const candidate=element.querySelector('[data-import-candidate]').value;
    if(candidate)choice.candidate=JSON.parse(candidate);
    const method=element.querySelector('[data-import-method]').value;
    if(method!=='keep') {
      choice['service']=method==='unresolved'?'':element.querySelector('[data-import-service]').value;
      choice['access method']=method==='unresolved'?'carsi':method;
      choice['access url']=element.querySelector('[data-import-url]').value;
      choice.unresolved=method==='unresolved';
    }
    choices[element.dataset.scopeRow]=choice;
  });
  return choices;
}

function candidateOptions(candidate,supplied,selected) {
  const normalize=value=>(value || '').trim().toUpperCase().replaceAll('-','');
  const given=[...new Set([supplied.issn,supplied.eissn].filter(Boolean).map(normalize))];
  const ids=candidate.identifiers;
  const matching=given.every(id=>ids.some(value=>normalize(value)===id));
  // Existing columns travel as supplied, so one choice binds the entire pair.
  const choices=given.length && matching?ids.filter(id=>normalize(id)===given[0]):ids;
  const title=[candidate.name,candidate.source_id,candidate.publisher].filter(Boolean).join(' · ');
  if(!matching || !choices.length || (given.length>1 && ids.length>2)){
    return `<option disabled>${esc(title)} · ${ids.length?'无法核验所给号码':'无有效 ISSN'}</option>`;
  }
  return choices.map(identifier=>{
    const identity={source_id:candidate.source_id,identifier};
    const chosen=selected?.source_id===identity.source_id && selected.identifier===identifier;
    const range=given.length>1?[supplied.issn,supplied.eissn].join(' / '):identifier;
    return `<option value="${esc(JSON.stringify(identity))}" ${chosen?'selected':''}>${esc(title)} · ${esc(range)}</option>`;
  }).join('');
}

export function renderImportRows(p,choices={}) {
  return p.rows.map(row=>{
    const input=(field,label)=>`<label>${label}<input data-import-field="${field}" value="${esc(row.supplied[field] || '')}"></label>`;
    const current=p.proposed.access_services.find(s=>s.id===row.journal?.access_service_id);
    const choice=choices[row.index] || {};
    const method=choice.unresolved?'unresolved':choice['access method'] || 'keep';
    const candidates=row.candidates.map(c=>candidateOptions(c,row.supplied,choice.candidate)).join('');
    const methods=[['keep','Keep supplied Service / Resolver result'],['carsi','Official CARSI production'],
      ['manual','Manual Service'],['unresolved','Unresolved']].map(([value,label])=>
        `<option value="${value}" ${method===value?'selected':''}>${label}</option>`).join('');
    return `<fieldset data-scope-row="${row.index}"><legend>${esc(row.supplied.journal || row.supplied.issn || 'Journal')} · ${esc(row.status)}</legend><p>${row.messages.map(esc).join(' · ')} · Service: ${esc(row.service_status)}</p><p>Group: ${esc(row.supplied.group || 'Ungrouped')} · Labels: ${esc(row.supplied.label || '(none)')}</p><label><input type="checkbox" data-import-skip ${choices[row.index]?.skip?'checked':''}> Skip this row</label>${input('journal','Name')}${input('issn','ISSN')}${input('eissn','eISSN')}<label>Identity candidate<select data-import-candidate><option value="">Automatic exact match / correct fields above</option>${candidates}</select></label><details><summary>Identity / Resolver evidence</summary><pre>${esc(JSON.stringify({candidates:row.candidates,resolution:row.resolution},null,2))}</pre></details><label>Service choice<select data-import-method>${methods}</select></label><label>Service name<input data-import-service value="${esc(current?.name || row.supplied.service || '')}"></label><label>Manual access URL<input data-import-url value="${esc(current?.access_url || row.supplied['access url'] || '')}"></label></fieldset>`;
  }).join('');
}
