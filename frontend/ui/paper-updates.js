'use strict';
window.createPaperUpdates = ({sync, apply, report}) => {
  const business = window.businessState;
  const store = window.paperStore;
  const batchSize = 64, pendingLimit = 256, firstRecoveryDelay = 250, maxRecoveryDelay = 8000;
  let active, scheduled = false, enabled = false, failure;
  let recoveryTimer, recoveryDelay = firstRecoveryDelay;
  let full = true, initializationHint = false, selection;
  let pending = new Set(), availabilityPending = false, serviceChanges = new Set(), availability;

  function hasWork() {
    return full || (!allfoldUI.libraryIdentity && initializationHint) ||
      (allfoldUI.libraryIdentity && (pending.size || availabilityPending || serviceChanges.size || availability));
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
    if (!allfoldUI.libraryIdentity) initializationHint = true;
    scheduleChange();
  }

  function scheduleChange() {
    if (active) active.changed = true;
    if (!failure) {schedule();return;}
    if (!enabled || !business.connected() || recoveryTimer !== undefined) return;
    // A new invalidation can recover a failed read without a focus change.
    // Failed attempts themselves schedule no work.
    recoveryTimer = setTimeout(() => {
      recoveryTimer = undefined;
      failure = undefined;
      schedule();
    }, recoveryDelay);
    recoveryDelay = Math.min(maxRecoveryDelay, recoveryDelay * 2);
  }

  function recover() {
    clearTimeout(recoveryTimer);
    recoveryTimer = failure = undefined;
    recoveryDelay = firstRecoveryDelay;
    schedule();
  }

  async function read(operation, request) {
    try {return await operation();}
    catch (error) {
      if (!error.retryable || active !== request || request.controller.signal.aborted || !business.connected()) throw error;
      return operation();
    }
  }

  function* affectedServicePapers(services) {
    for (const service of services) yield* store.idsForService(service);
  }

  async function flush(request) {
    const {signal} = request.controller;
    if (full || initializationHint && !allfoldUI.libraryIdentity) {
      request.syncing = true;
      full = initializationHint = false;
      const requestedSelection = selection;
      selection = undefined;
      try {await read(() => sync(requestedSelection, signal), request);}
      catch (error) {if (!signal.aborted) full = true;throw error;}
      finally {request.syncing = false;}
      return;
    }
    if (signal.aborted || !allfoldUI.libraryIdentity) return;

    const workspaceId = allfoldUI.libraryIdentity;
    const queued = pending;
    pending = new Set();
    let ids = new Set();
    try {
      if (!availability && (availabilityPending || serviceChanges.size)) {
        availability = availabilityPending ? store.ids() : affectedServicePapers(serviceChanges);
        availabilityPending = false;
        serviceChanges = new Set();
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
        const result = await read(() => allfoldUI.request(`/api/papers?${query}`, undefined, {signal}), request);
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
    request.promise = Promise.resolve().then(async () => {
      await flush(request);
      if (!request.controller.signal.aborted) recoveryDelay = firstRecoveryDelay;
    }).catch(error => {
      if (request.controller.signal.aborted) return;
      failure = error;
      if (request.changed) scheduleChange();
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
    clearTimeout(recoveryTimer);
    recoveryTimer = availability = undefined;
  }

  business.onChange('paper', ({resources, resync, reason}) => {
    if (reason !== 'change') return;
    if (resync) full = true;
    queueIds(resources);
    if (resources.length && !allfoldUI.libraryIdentity) initializationHint = true;
    scheduleChange();
  });
  business.onChange('paper-availability', ({resources, resync, reason}) => {
    if (reason !== 'change') return;
    if (!availabilityPending) {
      for (const service of resources) serviceChanges.add(service);
      if (resync || serviceChanges.size > batchSize) {
        availabilityPending = true;
        serviceChanges.clear();
      }
    }
    scheduleChange();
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
    scheduleChange();
  });
  window.addEventListener('business-workspace-context', () => {
    stop();
    pending.clear();
    serviceChanges.clear();
    availabilityPending = initializationHint = false;
    selection = undefined;
    full = true;
    recover();
  });
  window.addEventListener('business-connection', event => {
    if (event.detail.connected) recover();
    else {stop();full = true;}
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
      } while (allfoldUI.libraryIdentity === undefined);
    },
    async synchronize(nextSelection) {
      if (nextSelection !== undefined) selection = nextSelection;
      if (!active?.syncing) full = true;
      recover();
      await drive();
      if (full) await drive();
    },
    async drain() {
      recover();
      await drive();
      // Confirm hints that arrived during the already active read. More changes
      // remain subscribed and do not hold the foreground Run open.
      if (active || hasWork()) await drive();
      if (!business.connected() || full || active?.syncing) throw new Error('Paper 更新等待 Workspace 重新同步。');
    },
  };
};
