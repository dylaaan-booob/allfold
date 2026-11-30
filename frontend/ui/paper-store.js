'use strict';
(() => {
  const entries = new Map(), services = new Map();
  let workspaceId, complete, conflict;

  function validStamp(stamp) {
    return Number.isSafeInteger(stamp.revision) && stamp.revision >= 0 &&
      Number.isSafeInteger(stamp.observation) && stamp.observation >= 0;
  }

  function notOlder(incoming, previous) {
    return !previous || (incoming.revision >= previous.revision && incoming.observation >= previous.observation);
  }

  function strictlyNewer(incoming, previous) {
    return notOlder(incoming, previous) &&
      (incoming.revision > previous.revision || incoming.observation > previous.observation);
  }

  function indexService(id, previous, paper) {
    const oldService = previous?.collection?.retry_service_id;
    const service = paper?.collection?.retry_service_id;
    if (oldService === service) return;
    if (oldService) {
      const oldIds = services.get(oldService);
      oldIds.delete(id);
      if (!oldIds.size) services.delete(oldService);
    }
    if (service) {
      if (!services.has(service)) services.set(service, new Set());
      services.get(service).add(id);
    }
  }

  function acceptPaper(raw, scope, changes) {
    if (raw.workspace_id !== workspaceId || typeof raw.id !== 'string' || !validStamp(raw)) return;
    const previous = entries.get(raw.id);
    if (previous?.paper) {
      if (!strictlyNewer(raw, previous)) {
        if (!notOlder(previous, raw)) conflict?.(raw.id);
        return;
      }
    } else if (previous || complete) {
      const absence = previous || complete;
      if (!strictlyNewer({revision: scope.revision, observation: raw.observation}, absence)) return;
    }
    // Observation orders complete projections. Keep it out of the display value
    // so an unchanged reread preserves object identity and has no UI effects.
    const {observation, ...paper} = raw;
    const same = previous?.paper && JSON.stringify(previous.paper) === JSON.stringify(paper);
    entries.set(raw.id, {paper: same ? previous.paper : paper, revision: paper.revision,
      observation, workspaceRevision: scope.revision});
    if (!same) {
      indexService(raw.id, previous?.paper, paper);
      changes.push({id: raw.id, previous: previous?.paper ?? null, paper});
    }
  }

  function acceptMissing(id, scope, changes) {
    if (typeof id !== 'string') return;
    const previous = entries.get(id);
    const known = previous ? {revision: previous.workspaceRevision, observation: previous.observation} : complete;
    if (!notOlder(scope, known)) return;
    if (!previous?.paper && previous && !strictlyNewer(scope, known)) return;
    entries.set(id, {paper: null, workspaceRevision: scope.revision, revision: scope.revision, observation: scope.observation});
    if (previous?.paper) {
      indexService(id, previous.paper, null);
      changes.push({id, previous: previous.paper, paper: null});
    }
  }

  function accept(scope, full) {
    const changes = [];
    if (!scope || !validStamp(scope) || !Object.hasOwn(scope, 'workspace_id')) return changes;
    const id = scope.workspace_id;
    if (full && (workspaceId === undefined || workspaceId === null)) {
      workspaceId = id;
      if (id !== null) complete = undefined;
    }
    if (id !== workspaceId) return changes;
    const papers = scope.papers || (scope.paper ? [scope.paper] : []);
    for (const paper of papers) acceptPaper(paper, scope, changes);
    for (const missing of scope.missing || []) acceptMissing(missing, scope, changes);
    if (full && notOlder(scope, complete)) {
      const present = new Set(papers.map(paper => paper.id));
      for (const [id, entry] of entries) {
        if (entry.paper && !present.has(id)) acceptMissing(id, scope, changes);
      }
      complete = {revision: scope.revision, observation: scope.observation};
    }
    return changes;
  }

  window.paperStore = {
    get(id) {return entries.get(id)?.paper ?? undefined;},
    *ids() {for (const [id, entry] of entries) if (entry.paper) yield id;},
    *idsForService(id) {yield* services.get(id) || [];},
    *values() {for (const entry of entries.values()) if (entry.paper) yield entry.paper;},
    accept(result) {return accept(result, false);},
    acceptSnapshot(snapshot) {return accept(snapshot, true);},
    onConflict(callback) {conflict = callback;},
    clear() {entries.clear();services.clear();workspaceId = complete = undefined;},
  };
})();
