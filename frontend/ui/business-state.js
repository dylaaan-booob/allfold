'use strict';
(() => {
  const paths = {
    login: '/api/login/state',
    library: '/api/ui/library',
    'library-sources': '/api/ui/library/sources',
    'library-cover-search': '/api/ui/library/covers/search',
    settings: '/api/ui/settings?accepted=true',
    history: '/api/history',
    'browser-services': '/api/ui/browser-services',
    'research-workspace': '/api/research/workspaces',
  };
  const domains = new Map(Object.keys(paths).map(domain => [domain, {listeners: new Set(), dirty: true}]));
  const changes = new Map();
  const retryMin = 250, retryMax = 8000, deadline = 5000;
  let connection, retryTimer, retryDelay = retryMin, paused = false;
  let stream, context, sequence = -1, generation = 0;
  let readyOnce;
  const initialReady = new Promise(resolve => {readyOnce = resolve;});

  function connectionState(connected) {
    window.dispatchEvent(new CustomEvent('business-connection', {detail: {connected}}));
  }

  function notify(callback, ...args) {
    try {callback(...args);} catch(error) {window.reportError?.(error);}
  }

  function deliver(entry, value, metadata) {
    for (const listener of entry.listeners) {
      if (value === null || listener.active()) {
        listener.delivered = value;
        notify(listener.callback, value, metadata);
      }
    }
  }

  function supersede(clear) {
    generation++;
    for (const entry of domains.values()) {
      entry.request?.controller.abort();
      entry.request = null;
      entry.dirty = true;
      if (clear) {
        entry.value = undefined;
        deliver(entry, null);
      }
    }
  }

  function dispatchChange(domain, detail) {
    for (const callback of changes.get(domain) || []) notify(callback, detail);
  }

  function resync(reason, {clear = false} = {}) {
    supersede(clear);
    if (clear) window.dispatchEvent(new Event('business-workspace-context'));
    for (const domain of changes.keys()) dispatchChange(domain, {resources: [], resync: true, reason});
    for (const domain of domains.keys()) schedule(domain);
  }

  function observeContext(stamp) {
    if (!stream || typeof stamp !== 'string') return false;
    const prefix = stream + '.';
    if (!stamp.startsWith(prefix) || !/^\d+$/.test(stamp.slice(prefix.length))) return false;
    const next = Number(stamp.slice(prefix.length));
    if (!Number.isSafeInteger(next) || next < context) return false;
    if (next > context) {
      context = next;
      resync('context', {clear: true});
    }
    return true;
  }

  function schedule(domain) {
    const entry = domains.get(domain);
    if (!entry || entry.scheduled || !connection?.ready || paused) return;
    entry.scheduled = true;
    queueMicrotask(() => {
      entry.scheduled = false;
      if (entry.dirty && connection?.ready && [...entry.listeners].some(listener => listener.active())) {
        void read(domain).catch(() => {});
      }
    });
  }

  function read(domain, force = false) {
    const entry = domains.get(domain);
    if (force) entry.dirty = true;
    if (entry.request) return entry.request.promise;
    if (paused) return Promise.resolve(undefined);
    const request = {controller: new AbortController()};
    const current = generation;
    entry.request = request;
    // Start after this turn so simultaneous invalidations and explicit confirmations share the read.
    request.promise = Promise.resolve().then(async () => {
      let retried = false;
      while (current === generation && entry.dirty) {
        entry.dirty = false;
        let value;
        try {
          value = await allfoldUI.request(paths[domain], undefined, {
            signal: request.controller.signal, businessSnapshot: true,
          });
        } catch (error) {
          if (current !== generation) return undefined;
          if (entry.dirty) continue;
          if (!retried && error.retryable && connection?.ready) {
            // One confirmation for a failed transfer of this invalidation.
            retried = true;
            entry.dirty = true;
            continue;
          }
          entry.failed = true;
          if (!error.stale) deliver(entry, entry.value, {error});
          throw error;
        }
        if (current !== generation) return undefined;
        // The previous read has already finished. Publish this same-context
        // snapshot even during continuous progress, and keep its queued reread.
        retried = false;
        entry.failed = false;
        entry.value = value;
        deliver(entry, value);
      }
      return entry.value;
    }).finally(() => {
      if (entry.request === request) entry.request = null;
      if (entry.dirty) schedule(domain);
    });
    return request.promise;
  }

  function activate(domain) {
    const entry = domains.get(domain);
    if (entry.failed) entry.dirty = true;
    if (!entry.dirty && entry.value !== undefined) {
      for (const listener of entry.listeners) {
        if (listener.active() && listener.delivered !== entry.value) {
          listener.delivered = entry.value;
          notify(listener.callback, entry.value);
        }
      }
    }
    schedule(domain);
  }

  function stop(current, retry) {
    if (connection !== current) return;
    connection = null;
    clearTimeout(current.timer);
    current.controller.abort();
    current.socket?.close();
    if (current.ready) {
      supersede(false);
      connectionState(false);
    }
    if (retry && !paused) {
      retryTimer = setTimeout(() => {
        retryTimer = null;
        connect();
      }, retryDelay);
      retryDelay = Math.min(retryMax, retryDelay * 2);
    }
  }

  function receive(current, raw) {
    if (connection !== current) return;
    let frame;
    try {frame = JSON.parse(raw);} catch {stop(current, true); return;}
    if (!frame || typeof frame.stream !== 'string' || !frame.stream ||
        !Number.isSafeInteger(frame.context) || frame.context < 0 ||
        !Number.isSafeInteger(frame.sequence) || frame.sequence < 0) {
      stop(current, true);
      return;
    }
    if (!current.ready) {
      if (frame.type !== 'ready') {stop(current, true); return;}
      const reconnect = stream !== undefined;
      const clear = reconnect && (stream !== frame.stream || context !== frame.context);
      ({stream, context, sequence} = frame);
      current.ready = true;
      allfoldUI.csrf_token = current.token;
      clearTimeout(current.timer);
      retryDelay = retryMin;
      if (reconnect) resync('reconnect', {clear});
      else for (const domain of domains.keys()) schedule(domain);
      connectionState(true);
      readyOnce();
      return;
    }
    if (stream !== frame.stream || !['changed', 'resync'].includes(frame.type) ||
        (frame.type === 'changed' && !Array.isArray(frame.changes))) {
      stop(current, true);
      return;
    }
    if (frame.sequence <= sequence || frame.context < context) return;
    sequence = frame.sequence;
    if (frame.context !== context) {
      context = frame.context;
      resync('context', {clear: true});
      return;
    }
    if (frame.type === 'resync' && frame.reason !== 'context') {
      resync('overflow');
      return;
    }
    // If an HTTP receipt already advanced the context, apply just the hints
    // collected after the switch. Other domains are already being resynced.
    const grouped = new Map();
    for (const {domain, resource} of frame.changes || []) {
      if (domains.has(domain)) {
        domains.get(domain).dirty = true;
        schedule(domain);
      }
      if (changes.has(domain)) {
        if (!grouped.has(domain)) grouped.set(domain, {resources: [], resync: false, reason: 'change'});
        const detail = grouped.get(domain);
        if (typeof resource === 'string') detail.resources.push(resource);
        else detail.resync = true;
      }
    }
    for (const [domain, detail] of grouped) dispatchChange(domain, detail);
  }

  async function connect() {
    if (paused || connection || retryTimer) return;
    const current = {controller: new AbortController()};
    connection = current;
    current.timer = setTimeout(() => stop(current, true), deadline);
    try {
      const {token} = await allfoldUI.request('/api/business/bootstrap', undefined, {signal: current.controller.signal});
      if (connection !== current) return;
      const url = new URL('/api/business/ws', window.location.href);
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
      current.token = token;
      const socket = current.socket = new WebSocket(url);
      socket.addEventListener('open', () => {
        if (connection === current) socket.send(JSON.stringify({type: 'auth', token}));
      });
      socket.addEventListener('message', event => receive(current, event.data));
      socket.addEventListener('close', () => stop(current, true));
      socket.addEventListener('error', () => stop(current, true));
    } catch {
      stop(current, true);
    }
  }

  window.businessState = {
    watch(domain, callback, {active = () => true} = {}) {
      const entry = domains.get(domain);
      const listener = {callback, active};
      entry.listeners.add(listener);
      activate(domain);
      return () => entry.listeners.delete(listener);
    },
    onChange(domain, callback) {
      if (!changes.has(domain)) changes.set(domain, new Set());
      const listeners = changes.get(domain);
      listeners.add(callback);
      return () => listeners.delete(callback);
    },
    activate,
    invalidate(domain) {domains.get(domain).dirty = true; schedule(domain);},
    peek(domain) {return domains.get(domain).value;},
    refresh(domain) {return read(domain, true);},
    whenReady() {return initialReady;},
    connected() {return Boolean(connection?.ready);},
    currentGeneration() {return generation;},
    currentContext() {return stream === undefined ? null : stream + '.' + context;},
    observeContext,
    invalidateRepository() {resync('identity', {clear: true});},
  };

  window.addEventListener('pagehide', event => {
    paused = true;
    clearTimeout(retryTimer);
    retryTimer = null;
    if (connection) stop(connection, false);
    supersede(false);
    if (!event.persisted) {
      changes.clear();
      for (const entry of domains.values()) entry.listeners.clear();
    }
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted) {paused = false; void connect();}
  });
  void connect();
})();
