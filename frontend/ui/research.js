'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const navigation = $('research-navigation'), panel = $('research-view'), content = $('research-content');
  const status = $('research-result'), noteRoot = $('workspace-note');
  const path = '/api/research/workspaces', pageSize = 40;
  let target, tab = 'literature', view = 'reader', offset = 0, searchId, results = 'current_results';
  let version = 0, reading, again = false, pending = false, notice = '';
  let workspaceVisible = true;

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
    if (tab === 'workspace_note') return tab;
    return searchId ? results : 'search_history';
  }
  function active() {
    return workspaceVisible && target && window.workspaceNavigation.current() === 'workspace' && effectiveView() !== 'reader';
  }
  function read(scope, extra = {}, signal) {
    const params = new URLSearchParams({scope, ...target, ...extra});
    return allfoldUI.request(path + '/views/read?' + params, undefined, {signal});
  }
  function report(error) {
    if (!error.stale) status.textContent = error.message;
  }
  function navigate(update) {
    if(workspaceVisible)window.workspaceList?.rememberReadingPosition();
    update();
    offset = 0;
    notice = '';
    repaint();
  }
  function renderVisibility() {
    navigation.hidden = !workspaceVisible || !target;
    panel.hidden = navigation.hidden || effectiveView() === 'reader';
    $('list-content').toggleAttribute('data-research-panel', !panel.hidden);
    noteRoot.hidden = panel.hidden || tab !== 'workspace_note';
    content.hidden = status.hidden = !noteRoot.hidden;
  }
  function repaint() {
    version++;
    reading?.controller.abort();
    reading = undefined;
    again = false;
    renderVisibility();
    if(workspaceVisible)window.workspaceList?.restoreReadingPosition();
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
    if (tab === 'workspace_note') {
      window.workspaceNote.setTarget(target);
      void window.workspaceNote.refresh();
      return;
    }
    if (reading) {
      again = true;
      return;
    }
    const request = {controller: new AbortController()};
    reading = request;
    const scope = effectiveView(), positions = {offset, limit: pageSize};
    if (searchId && tab === 'history') positions.search_id = searchId;
    try {
      const data = await read(scope, positions, request.controller.signal);
      if (reading !== request) return;
      status.textContent = notice;
      if (scope === 'search_history') renderHistory(data);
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
      button('Previous', () => {offset = Math.max(0, offset - pageSize); void refresh();}, offset === 0),
      button('Next', () => {offset = data.next_offset; void refresh();}, data.next_offset === null),
    );
  }
  function ref(item) {
    return item.staging_id ? {staging_id: item.staging_id} : {paper_id: item.paper_id};
  }
  function identifiers(values) {
    return values.map(({namespace, value}) => `${namespace}: ${value}`).join(' · ');
  }
  const bodyLabels = {available: 'PDF available', missing: 'PDF missing', not_acquired: 'PDF not acquired'};
  function renderAvailability(group, item) {
    const pdf = bodyLabels[item.body_status];
    group.hidden = !pdf;
    if (!pdf) return;
    const indicators = [
      ['PDF', item.body_status, pdf],
      ['MD', item.processed_available ? 'available' : 'absent', item.processed_available ? 'Processed available' : 'No processed result'],
      ['Note', item.note_available ? 'available' : 'absent', item.note_available ? 'Paper Note available' : 'Paper Note empty'],
    ];
    indicators.forEach(([label, state, description], index) => {
      let marker = group.children[index];
      if (!marker) {
        marker = node('span');
        marker.setAttribute('role', 'img');
        group.append(marker);
      }
      if (marker.dataset.state === state) return;
      marker.dataset.state = state;
      marker.textContent = state === 'missing' ? label + '!' : label;
      marker.setAttribute('aria-label', description);
      marker.title = description;
    });
  }
  function materialEvidence(item) {
    function file(label, available, version) {
      const state = available === true ? 'readable' : available === false ? 'missing' : 'uncheckable';
      return `${label} ${state} (${version || 'version unknown'})`;
    }
    const facts = [file('Original', item.available, item.source_version)], processing = item.processing;
    if (processing?.result_id) facts.push(file('Markdown', processing.result_available, processing.result_source_version));
    return facts;
  }
  function rowDetail(item) {
    const title = item.title || item.identity?.value || item.identities?.[0]?.value || 'Unavailable record';
    const identity = identifiers(item.identities ?? (item.identity ? [item.identity] : []));
    if (!item.staging_id && !item.paper_id) {
      const record = node('div', undefined, 'research-row');
      record.append(node('div', title));
      if (identity) record.append(node('div', identity, 'research-secondary'));
      return record;
    }
    const detail = node('details', undefined, 'research-row');
    const summary = node('summary', title), availability = node('span', undefined, 'paper-evidence');
    renderAvailability(availability, item);
    summary.append(availability);
    detail.append(summary);
    const source = [item.source_name, item.publication_date, identity].filter(Boolean).join(' · ');
    if (source) detail.append(node('div', source, 'research-secondary'));
    let loaded = false;
    detail.addEventListener('toggle', async () => {
      if (!detail.open || loaded) return;
      loaded = true;
      const current = version;
      try {
        const parameters = new URLSearchParams({scope: 'paper', ...target, ...ref(item), limit: pageSize});
        parameters.append('fields', 'abstract');
        const {paper} = await allfoldUI.request(path + '/views/read?' + parameters);
        if (current !== version || !detail.isConnected) return;
        const authors = paper.metadata?.authors?.map(author => author.name).join(', ');
        if (authors) detail.append(node('p', authors));
        detail.append(node('p', paper.metadata?.abstract || 'No saved abstract.'));
        const body = paper.materials?.items.find(item => item.kind === 'body');
        if (body) detail.append(node('p', materialEvidence(body).join(' · '), 'research-secondary'));
        const paperId = paper.summary?.paper_id;
        if (paperId) detail.append(button('Open Paper', () => window.workspaceList?.openPaper(paperId)));
      } catch (error) {
        loaded = false;
        if (current === version && detail.isConnected) report(error);
      }
    });
    return detail;
  }
  function renderLiterature(scope, data) {
    const returns = data.search;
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
        toolbar.append(button('Cancel Search', () => void mutate('cancel', {search_id: returns.id}), pending || returns.state === 'cancelling'));
      }
    } else content.replaceChildren();

    const rows = node('ul', undefined, 'research-list');
    if (staging) {
      toolbar.append(button('Reset Staging', () => {
        if (!pending && window.confirm('Clear Staging for this Workspace?')) void mutate('reset-staging');
      }, pending));
    }
    for (const item of data.items) {
      const row = node('li');
      row.append(rowDetail(item));
      rows.append(row);
    }
    if (toolbar.childElementCount) content.append(toolbar);
    content.append(rows);
    if (!data.items.length) content.append(node('p', 'No records in this view.'));
    if (offset || data.next_offset !== null) content.append(page(data));
  }
  function searchLabel(search) {
    const reason = search.reason || search.state;
    const end = reason === 'waiting_for_authentication' ? 'Complete login or verification in Browser' : reason.replaceAll('_', ' ');
    return search.query.provider + ' · ' + end;
  }
  function searchQueryText(query) {
    const filters = [...(query.keyword_ids ?? []), ...(query.topic_ids ?? []), ...(query.primary_topic_ids ?? [])];
    const seed = query.identifier ? [query.namespace, query.identifier].join(' · ') : null;
    return query.effective_expression || query.expression || query.identifiers?.join(', ') || seed ||
      query.category || filters.join(', ');
  }
  function searchFacts(search) {
    const {query} = search;
    const section = node('section');
    section.append(node('h2', searchLabel(search)));
    const facts = node('dl', undefined, 'research-facts');
    const rows = [
      ['Query', searchQueryText(query)], ['Direction', query.direction?.replaceAll('_', ' ')],
      ['Started', new Date(search.started_at).toLocaleString()],
      ['Ended', search.ended_at ? new Date(search.ended_at).toLocaleString() : null],
      ['Scope', query.scope], ['ISSNs', query.issns ? query.issns.join(', ') || 'None' : null],
      ['Dates', query.from_date || query.to_date ? [query.from_date || 'Any', query.to_date || 'Any'].join(' – ') : null],
      ['Corpus', query.corpus], ['Category', query.category], ['Service', query.service_id],
      ['Keywords', query.keyword_ids?.join(', ')], ['Topics', query.topic_ids?.join(', ')],
      ['Primary topics', query.primary_topic_ids?.join(', ')],
      ['Sort', query.sort || [query.sort_by, query.sort_order].filter(Boolean).join(' · ')],
      ['Acquisition', query.query_type === 'exact' ? 'Explicit identifiers' : query.limit ?? 'All accessible'],
      ['Matched', search.matched_count ?? 'Unknown'], ['Relation entries', search.relation_count],
      ['Retrieved', search.retrieved_count],
      ['Identified', search.identified_count], ['New', search.new_count],
      ['Result', search.finding?.replaceAll('_', ' ')], ['Details', search.issue],
    ];
    for (const [label, value] of rows) {
      if (value === null || value === undefined || value === '') continue;
      facts.append(node('dt', label), node('dd', value));
    }
    section.append(facts);
    return section;
  }
  function renderHistory(data) {
    const rows = node('ul', undefined, 'research-list');
    for (const search of data.items) {
      const row = node('li');
      const query = searchQueryText(search.query);
      row.append(button(searchLabel(search), () => navigate(() => {searchId = search.id; results = 'current_results';})));
      if (query) row.append(node('span', query, 'research-row'));
      rows.append(row);
    }
    content.replaceChildren(rows);
    if (!data.items.length) content.append(node('p', 'No searches yet.'));
    if (offset || data.next_offset !== null) content.append(page(data));
  }
  async function mutate(action, payload) {
    if (pending || !target) return;
    const current = version;
    reading?.controller.abort();
    reading = undefined;
    pending = true;
    try {
      const result = await allfoldUI.request(path + '/actions/' + action, {target, ...payload});
      if (current !== version) return;
      if (action === 'reset-staging') {
        offset = 0;
        notice = 'Staging cleared.';
      } else if (result.cancellation_requested) notice = 'Cancellation requested.';
    } catch (error) {
      if (current === version) {
        notice = error.stale ? '' : error.message;
        report(error);
      }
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
  window.researchPanel = {
    renderAvailability, materialEvidence,
    showPapers() {
      if (tab !== 'literature' || view !== 'reader') navigate(() => {tab = 'literature'; view = 'reader';});
    },
    setWorkspaceVisible(visible) {
      workspaceVisible = visible;
      renderVisibility();
      void refresh();
    },
  };
  window.addEventListener('research-workspace-selection', observeTarget);
  window.addEventListener('business-workspace-context', observeTarget);
  window.addEventListener('workspace-navigation-state', () => {void refresh();});
  for (const domain of ['research-workspace', 'research-search', 'paper']) {
    window.businessState.onChange(domain, ({resources, resync}) => {
      if (resync || domain === 'paper' && tab !== 'workspace_note' || resources.includes(target?.workspace_id)) void refresh();
    });
  }
})();
