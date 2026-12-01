export function groupJournals(groups,journals) {
  const byId=new Map(groups.map(({id,name})=>[id,{id,name,journals:[]}]));
  const ungrouped={id:null,name:'Ungrouped',journals:[]};
  for(const journal of journals)(byId.get(journal.groupId)??ungrouped).journals.push(journal);
  return [...byId.values(),ungrouped].filter(section=>section.journals.length);
}
