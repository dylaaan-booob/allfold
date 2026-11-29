'use strict';
window.createPaperUpdates = ({sync, apply, report}) => {
  const business = window.businessState;
  const store = window.paperStore;
  const batchSize = 64, pendingLimit = 256;
  let active, scheduled = false, enabled = false, failure;
  let full = true, initializationHint = false, selection;
  let pending = new Set(), availabilityPending = false, availability;

  function hasWork() {
    return full || (!uiNext.libraryIdentity && initializationHint) ||
      (uiNext.libraryIdentity && (pending.size || availabilityPending || availability));
  }

  function schedule() {
    if (active || scheduled || !enabled || !business.connected() || failure || !hasWork()) return;
    scheduled = true;
    queueMicrotask(() => {
      scheduled = false;
      void drive().catch(() => {});
    });
  }

  function queueIds(ids) {
    for (const id of ids) {
      pending.add(id);
      if (pending.size > pendingLimit) {
        pending.clear();
        full = true;
      }
    }
  }

  function invalidate(id) {
    queueIds([id]);
    if (!uiNext.libraryIdentity) initializationHint = true;
    schedule();
  }

  function recover() {
    failure = undefined;
    schedule();
  }

  async function read(operation, request) {
    try {return await operation();}
    catch (error) {
      if (!error.retryable || active !== request || request.controller.signal.aborted || !business.connected()) throw error;
      return operation();
    }
  }

  async function flush(request) {
    const {signal} = request.controller;
    if (full || initializationHint && !uiNext.libraryIdentity) {
      request.syncing = true;
      full = initializationHint = false;
      const requestedSelection = selection;
      selection = undefined;
      try {await read(() => sync(requestedSelection, signal), request);}
      catch (error) {if (!signal.aborted) full = true;throw error;}
      finally {request.syncing = false;}
      return;
    }
    if (signal.aborted || !uiNext.libraryIdentity) return;

    const workspaceId = uiNext.libraryIdentity;
    const queued = pending;
    pending = new Set();
    let ids = new Set();
    try {
      if (availabilityPending && !availability) {
        availabilityPending = false;
        availability = store.ids();
      }
      // Read one window of shared availability per cycle. Targeted hints keep
      // their own queue so a large library cannot delay newer Paper progress.
      do {
        for (const id of queued) {
          ids.add(id);
          queued.delete(id);
          if (ids.size === batchSize) break;
        }
        if (availability && !request.availabilityRead) {
          for (let index = ids.size; index < batchSize; index++) {
            const next = availability.next();
            if (next.done) {availability = undefined;break;}
            ids.add(next.value);
          }
          request.availabilityRead = true;
        }
        if (!ids.size) break;
        const query = new URLSearchParams({workspace_id: workspaceId});
        for (const id of ids) query.append('paper_id', id);
        const result = await read(() => uiNext.request(`/api/papers?${query}`, undefined, {signal}), request);
        if (signal.aborted) return;
        await apply(result);
        ids = new Set();
      } while (!signal.aborted && queued.size);
    } catch (error) {
      if (!signal.aborted) {
        queueIds(ids);
        queueIds(queued);
      }
      throw error;
    }
  }

  function drive() {
    if (active) return active.promise;
    if (failure) return Promise.reject(failure);
    if (!enabled || !business.connected() || !hasWork()) return Promise.resolve();
    const request = {controller: new AbortController()};
    active = request;
    request.promise = Promise.resolve().then(() => flush(request)).catch(error => {
      if (request.controller.signal.aborted) return;
      failure = error;
      if (!error.stale) report(error);
      throw error;
    }).finally(() => {
      if (active === request) active = undefined;
      schedule();
    });
    return request.promise;
  }

  function stop() {
    const request = active;
    active = undefined;
    request?.controller.abort();
    availability = undefined;
  }

  business.onChange('paper', ({resources, resync, reason}) => {
    if (reason !== 'change') return;
    if (resync) full = true;
    queueIds(resources);
    if (resources.length && !uiNext.libraryIdentity) initializationHint = true;
    schedule();
  });
  business.onChange('paper-availability', ({reason}) => {
    if (reason !== 'change') return;
    availabilityPending = true;
    schedule();
  });
  business.onChange('workspace-structure', ({resources, resync, reason}) => {
    if (reason !== 'change') {
      stop();
      full = true;
      recover();
      return;
    }
    if (!resync && resources.length && resources.every(value => value === 'library-initialized')) {
      initializationHint = true;
    } else {
      full = true;
    }
    schedule();
  });
  window.addEventListener('business-workspace-context', () => {
    stop();
    pending.clear();
    availabilityPending = initializationHint = false;
    selection = undefined;
    full = true;
    recover();
  });
  window.addEventListener('business-connection', event => {
    if (event.detail.connected) recover();
    else stop();
  });
  window.addEventListener('focus', recover);
  store.onConflict(invalidate);

  return {
    invalidate,
    async initialize() {
      await business.whenReady();
      enabled = true;
      do {
        if (!business.connected()) await new Promise(resolve => {
          const reconnect = event => {
            if (!event.detail.connected) return;
            window.removeEventListener('business-connection', reconnect);
            resolve();
          };
          window.addEventListener('business-connection', reconnect);
        });
        await drive();
      } while (uiNext.libraryIdentity === undefined);
    },
    async synchronize(nextSelection) {
      if (nextSelection !== undefined) selection = nextSelection;
      if (!active?.syncing) full = true;
      failure = undefined;
      await drive();
      if (full) await drive();
    },
    async drain() {
      failure = undefined;
      await drive();
      // Confirm hints that arrived during the already active read. More changes
      // remain subscribed and do not hold the foreground Run open.
      if (hasWork()) await drive();
    },
  };
};
