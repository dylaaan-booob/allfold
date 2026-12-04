'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const navigation = $('research-navigation'), panel = $('research-view'), content = $('research-content');
  const status = $('research-result');
  const path = '/api/research/workspaces';
  const selected = new Map(), drafts = new Map();
  let target, tab = 'literature', view = 'reader', offset = 0, searchId, results = 'current_results';
  let version = 0, reading, again = false, pending = false, notice = '';
  let contextForm;

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  }
  function button(text, click, disabled = false) {
    const element = node('button', text, 's-button');
    element.type = 'button';
    element.disabled = disabled;
    element.addEventListener('click', click);
    return element;
  }
  function actions(...buttons) {
    const row = node('div', undefined, 'research-actions');
    row.append(...buttons);
    return row;
  }
  function effectiveView() {
    if (tab === 'literature') return view;
    if (tab === 'context') return 'context';
    return searchId ? results : 'search_history';
  }
  function active() {
    return target && window.workspaceNavigation.current() === 'workspace' && effectiveView() !== 'reader';
  }
  function read(scope, extra = {}, signal) {
    const params = new URLSearchParams({scope, ...target, ...extra});
    return allfoldUI.request(path + '/views/read?' + params, undefined, {signal});
  }
  function report(error) {
    if (!error.stale) status.textContent = error.message;
  }
  function navigate(update) {
    update();
    offset = 0;
    selected.clear();
    contextForm = undefined;
    notice = '';
    repaint();
  }
  function repaint() {
    version++;
    reading?.controller.abort();
    reading = undefined;
    again = false;
    navigation.hidden = !target;
    panel.hidden = !target || effectiveView() === 'reader';
    $('list-content').toggleAttribute('data-research-panel', !panel.hidden);
    $('research-literature-tabs').hidden = tab !== 'literature';
    for (const item of navigation.querySelectorAll('[data-research-tab]')) {
      item.setAttribute('aria-pressed', String(item.dataset.researchTab === tab));
    }
    for (const item of navigation.querySelectorAll('[data-research-view]')) {
      item.setAttribute('aria-pressed', String(item.dataset.researchView === view));
    }
    content.replaceChildren();
    status.textContent = '';
    void refresh();
  }
  function observeTarget() {
    const repository_id = allfoldUI.repositoryId, workspace_id = researchWorkspaces.selectedId();
    const next = repository_id && workspace_id ? {repository_id, workspace_id} : undefined;
    if (target?.repository_id === next?.repository_id && target?.workspace_id === next?.workspace_id) return;
    navigate(() => {target = next; tab = 'literature'; view = 'reader'; searchId = undefined;});
  }
  async function refresh() {
    if (!active() || pending) return;
    if (reading) {
      again = true;
      return;
    }
    const request = {controller: new AbortController(), version};
    reading = request;
    const scope = effectiveView(), positions = {offset};
    if (searchId && tab === 'history') positions.search_id = searchId;
    try {
      const data = await read(scope, positions, request.controller.signal);
      if (reading !== request) return;
      status.textContent = notice;
      if (scope === 'context') renderContext(data);
      else if (scope === 'search_history') renderHistory(data);
      else renderLiterature(scope, data);
    } catch (error) {
      if (reading === request) report(error);
    } finally {
      if (reading === request) {
        reading = undefined;
        if (again) {
          again = false;
          void refresh();
        }
      }
    }
  }
  function page(data) {
    return actions(
      button('Previous', () => {offset = Math.max(0, offset - 40); selected.clear(); void refresh();}, offset === 0),
      button('Next', () => {offset = data.next_offset; selected.clear(); void refresh();}, data.next_offset === null),
    );
  }
  function ref(item) {
    return item.staging_id ? {staging_id: item.staging_id} : {paper_id: item.paper_id};
  }
  function itemKey(item) {
    return item.staging_id ?? item.paper_id ?? item.exclusion_id ?? item.id;
  }
  function rowDetail(item) {
    const title = item.title || item.identity?.value || item.identities?.[0]?.value || 'Unavailable record';
    if (!item.staging_id && !item.paper_id) return node('span', title);
    const detail = node('details', undefined, 'research-row');
    detail.append(node('summary', title));
    const source = [item.source_name, item.publication_date].filter(Boolean).join(' · ');
    if (source) detail.append(node('div', source, 'research-secondary'));
    let loaded = false;
    detail.addEventListener('toggle', async () => {
      if (!detail.open || loaded) return;
      loaded = true;
      const current = version;
      try {
        const parameters = new URLSearchParams({scope: 'paper', ...target, ...ref(item)});
        parameters.append('fields', 'abstract');
        const {paper} = await allfoldUI.request(path + '/views/read?' + parameters);
        if (current !== version || !detail.isConnected) return;
        const authors = paper.metadata?.authors?.map(author => author.name).join(', ');
        if (authors) detail.append(node('p', authors));
        detail.append(node('p', paper.metadata?.abstract || 'No saved abstract.'));
        if (item.paper_id) detail.append(button('Open Paper', () => window.workspaceList?.openPaper(item.paper_id)));
      } catch (error) {
        loaded = false;
        if (current === version && detail.isConnected) report(error);
      }
    });
    return detail;
  }
  function renderLiterature(scope, data) {
    const returns = data.search;
    const choices = new Map(data.items.map(item => [itemKey(item), item]));
    for (const key of selected.keys()) {
      if (!choices.has(key)) selected.delete(key);
    }
    const toolbar = actions();
    const staging = scope === 'staging';
    if (returns) {
      content.replaceChildren(searchFacts(returns));
      toolbar.append(
        button('Search History', () => navigate(() => {searchId = undefined;})),
      );
      for (const [scope, label] of [['current_results', 'Current Results'], ['new_records', 'New Records']]) {
        const change = button(label, () => {
          if (scope !== results) navigate(() => {results = scope;});
        });
        change.setAttribute('aria-pressed', String(scope === results));
        toolbar.append(change);
      }
      if (returns.ended_at === null && returns.state !== 'interrupted') {
        toolbar.append(button('Cancel Search', () => void mutate('cancel', {search_id: returns.id}), returns.state === 'cancelling'));
      }
    } else content.replaceChildren();

    const rows = node('ul', undefined, 'research-list');
    const screenAction = (action, items) => mutate('screen', {screening: {action, ...items}});
    const select = button('Select', () => void screenAction('select', {records: [...selected.values()].map(ref)}));
    const exclude = button('Exclude', () => void screenAction('exclude', {records: [...selected.values()].map(ref)}));
    const undo = button('Undo Exclusion', () => void screenAction('undo_exclusion',
      {exclusion_ids: [...selected.keys()]}));
    const updateControls = () => {
      select.disabled = exclude.disabled = undo.disabled = pending || !selected.size;
    };
    if (staging || scope === 'library_papers') toolbar.append(select);
    if (staging || scope === 'papers') toolbar.append(exclude);
    if (scope === 'exclusions') toolbar.append(undo);
    if (staging) {
      toolbar.append(button('Reset Staging', () => {
        if (window.confirm('Clear Staging for this Workspace?')) void screenAction('reset_staging', {});
      }, pending));
    }
    updateControls();
    for (const item of data.items) {
      const row = node('li');
      const key = itemKey(item);
      if (key && !returns) {
        const checkbox = node('input');
        checkbox.type = 'checkbox';
        checkbox.checked = selected.has(key);
        checkbox.disabled = pending;
        checkbox.setAttribute('aria-label', item.title ?? 'Select record');
        checkbox.addEventListener('change', () => {
          if (checkbox.checked) selected.set(key, item);
          else selected.delete(key);
          updateControls();
        });
        row.append(checkbox);
      }
      row.append(rowDetail(item));
      rows.append(row);
    }
    content.append(toolbar, rows);
    if (!data.items.length) content.append(node('p', 'No records in this view.'));
    if (offset || data.next_offset !== null) content.append(page(data));
  }
  function searchLabel(search) {
    const reason = search.reason || search.state;
    const end = reason === 'waiting_for_authentication' ? 'Complete login or verification in Browser' : reason.replaceAll('_', ' ');
    return search.query.provider + ' · ' + end;
  }
  function searchFacts(search) {
    const {query} = search;
    const section = node('section');
    section.append(node('h2', searchLabel(search)));
    const facts = node('dl', undefined, 'research-facts');
    const rows = [
      ['Query', query.effective_expression || query.expression || query.identifiers?.join(', ')],
      ['Started', new Date(search.started_at).toLocaleString()],
      ['Ended', search.ended_at ? new Date(search.ended_at).toLocaleString() : null],
      ['Scope', query.issns ? query.issns.join(', ') || 'No followed ISSNs' : query.namespace],
      ['Dates', query.from_date || query.to_date ? [query.from_date || 'Any', query.to_date || 'Any'].join(' – ') : null],
      ['Corpus', query.corpus],
      ['Acquisition', query.query_type === 'exact' ? 'Explicit identifiers' : query.limit ?? 'All accessible'],
      ['Matched', search.matched_count ?? 'Unknown'], ['Retrieved', search.retrieved_count],
      ['Identified', search.identified_count], ['New', search.new_count],
      ['Result', search.finding?.replaceAll('_', ' ')], ['Details', search.issue],
    ];
    for (const [label, value] of rows) {
      if (value === null || value === undefined) continue;
      facts.append(node('dt', label), node('dd', value));
    }
    section.append(facts);
    return section;
  }
  function renderHistory(data) {
    const rows = node('ul', undefined, 'research-list');
    for (const search of data.items) {
      const row = node('li');
      const query = search.query.expression || search.query.identifiers?.join(', ') || '';
      row.append(button(searchLabel(search), () => navigate(() => {searchId = search.id; results = 'current_results';})),
        node('span', query, 'research-row'));
      rows.append(row);
    }
    content.replaceChildren(rows);
    if (!data.items.length) content.append(node('p', 'No searches yet.'));
    if (offset || data.next_offset !== null) content.append(page(data));
  }
  function field(label, value, lines = false) {
    const wrapper = node('label', label);
    const field = node(lines ? 'textarea' : 'input');
    if (lines) field.rows = 3;
    field.value = value;
    wrapper.append(field);
    return [wrapper, field];
  }
  function lines(value) {
    return value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  }
  function renderContext(data) {
    const id = target.workspace_id;
    const entry = drafts.get(id);
    if (entry?.dirty) {
      if (entry.revision !== data.revision) status.textContent = 'Context changed elsewhere. Reload saved Context before submitting.';
      if (contextForm?.isConnected) return;
    } else if (entry?.revision === data.revision && contextForm?.isConnected) return;
    const draft = entry?.dirty ? entry : {revision: data.revision, values: {
      topic: data.context.topic ?? '', questions: data.context.questions.join('\n'),
      concepts: data.context.concepts.map(concept => ({
        name: concept.name, terms: concept.terms.join('\n'),
        identifiers: concept.database_identifiers.map(item => item.database + ': ' + item.term_id).join('\n'),
      })),
    }, dirty: false};
    drafts.set(id, draft);
    const form = node('form', undefined, 'research-context');
    contextForm = form;
    const [topicLabel, topic] = field('Research Topic', draft.values.topic);
    const [questionLabel, questions] = field('Research questions (one per line)', draft.values.questions, true);
    const concepts = node('div', undefined, 'research-context');
    const sync = () => {
      draft.dirty = true;
      draft.values = {
        topic: topic.value, questions: questions.value,
        concepts: [...concepts.children].map(group => ({
          name: group.querySelector('[data-concept-name]').value,
          terms: group.querySelector('[data-concept-terms]').value,
          identifiers: group.querySelector('[data-concept-ids]').value,
        })),
      };
      save.disabled = pending;
    };
    const add = (value = {name: '', terms: '', identifiers: ''}) => {
      const group = node('fieldset', undefined, 'research-concept');
      const [nameLabel, name] = field('Concept', value.name);
      const [termLabel, terms] = field('Terms (one per line)', value.terms, true);
      const [idLabel, ids] = field('Vocabulary identifiers (database: identifier)', value.identifiers, true);
      name.dataset.conceptName = ''; name.required = true;
      terms.dataset.conceptTerms = ''; ids.dataset.conceptIds = '';
      group.append(nameLabel, termLabel, idLabel, button('Remove concept', () => {group.remove(); sync();}));
      concepts.append(group);
      return name;
    };
    const save = node('button', 'Save Context', 's-button s-primary');
    save.type = 'submit'; save.disabled = !draft.dirty || pending;
    const reload = button('Reload saved Context', () => {
      drafts.delete(id); contextForm = undefined; void refresh();
    });
    draft.values.concepts.forEach(add);
    form.append(topicLabel, questionLabel, concepts, actions(
      button('Add concept', () => {add().focus(); sync();}), save, reload));
    form.addEventListener('input', sync);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (pending || !draft.dirty) return;
      const context = {topic: topic.value.trim() || null, questions: lines(questions.value), concepts: []};
      for (const concept of draft.values.concepts) {
        const database_identifiers = [];
        for (const value of lines(concept.identifiers)) {
          const colon = value.indexOf(':');
          if (colon <= 0 || !value.slice(colon + 1).trim()) {
            status.textContent = 'Enter each vocabulary identifier as database: identifier.';
            return;
          }
          database_identifiers.push({database: value.slice(0, colon).trim(), term_id: value.slice(colon + 1).trim()});
        }
        context.concepts.push({name: concept.name.trim(), terms: lines(concept.terms), database_identifiers});
      }
      const payload = {update: {revision: draft.revision, context}};
      for (const element of form.elements) element.disabled = true;
      try {
        if (await mutate('context', payload)) {
          drafts.delete(id); contextForm = undefined; void refresh();
        }
      } finally {
        for (const element of form.elements) element.disabled = false;
      }
    });
    content.replaceChildren(form);
  }
  async function mutate(action, payload) {
    if (pending || !target) return false;
    const current = version;
    reading?.controller.abort();
    reading = undefined;
    pending = true;
    try {
      const result = await allfoldUI.request(path + '/actions/' + action, {target, ...payload});
      if (current !== version) return true;
      const outcomes = result.items || [];
      const issues = outcomes.flatMap(item => item.issue ? [item.issue] : []);
      notice = issues.join(' · ');
      selected.clear();
      if (payload.screening?.action === 'reset_staging') offset = 0;
      return true;
    } catch (error) {
      if (current === version) {
        notice = error.stale ? '' : error.message;
        report(error);
      }
      return false;
    } finally {
      pending = false;
      void refresh();
    }
  }
  for (const item of navigation.querySelectorAll('[data-research-tab]')) {
    item.addEventListener('click', () => navigate(() => {tab = item.dataset.researchTab;}));
  }
  for (const item of navigation.querySelectorAll('[data-research-view]')) {
    item.addEventListener('click', () => navigate(() => {view = item.dataset.researchView;}));
  }
  window.researchPanel = {showPapers() {
    if (tab !== 'literature' || view !== 'reader') navigate(() => {tab = 'literature'; view = 'reader';});
  }};
  window.addEventListener('research-workspace-selection', observeTarget);
  window.addEventListener('business-workspace-context', () => {drafts.clear(); observeTarget();});
  window.addEventListener('workspace-navigation-state', () => {void refresh();});
  for (const domain of ['research-workspace', 'research-search', 'paper']) {
    window.businessState.onChange(domain, ({resources, resync}) => {
      if (resync || domain === 'paper' || resources.includes(target?.workspace_id)) void refresh();
    });
  }
})();
