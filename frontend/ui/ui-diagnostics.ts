// Only the main Allfold document has this preload capability. Resource errors do not bubble here.
import {
  ui_exception_fields as fields, ui_exception_fingerprint, ui_exception_limit,
} from '../../src/allfold/diagnostic_schema.json';

function read(getter) {
  try { return getter(); } catch { return undefined; }
}
const deliver = read(() => window.allfoldDesktop?.reportUIException);
if (typeof deliver === 'function') {
  const seen = new Set();
  let collecting = false;
  function position(value, rule) {
    return Number.isSafeInteger(value) && value >= rule.minimum && value <= rule.maximum ? value : undefined;
  }
  function location(filename, line, column) {
    const prefix = window.location.origin + '/static/ui/';
    if (typeof filename !== 'string' || filename.length > 512 || !filename.startsWith(prefix)) return;
    const script = filename.slice(prefix.length);
    if (!fields.ui_script.enum.includes(script)) return;
    const result = {ui_script: script};
    if (position(line, fields.ui_line)) {
      result.ui_line = line;
      if (position(column, fields.ui_column)) result.ui_column = column;
    }
    return result;
  }
  function stackLocation(error) {
    const stack = error?.stack;
    if (typeof stack !== 'string') return;
    for (const line of stack.slice(0, 4096).split('\n', 12).slice(1)) {
      const match = /^\s*at (?:[^()]* \()?([^()\s]+):(\d{1,7}):(\d{1,7})\)?$/.exec(line);
      if (match) {
        const frame = location(match[1], Number(match[2]), Number(match[3]));
        if (frame) return frame;
      }
    }
  }
  function environment() {
    const view = read(() => {
      if (window.allfoldLayout?.browserVisible()) return 'browser';
      return window.workspaceNavigation?.current();
    });
    const layout = view === 'workspace' ? 'list' : view === 'library'
      ? read(() => document.getElementById('library-papers-view')?.hidden === false
        ? 'list' : document.querySelector('#s-journal-layout [aria-pressed="true"]')?.dataset.layout) : undefined;
    const appearance = read(() => window.allfoldAppearance?.current);
    return {
      ui_view: view, ui_layout: layout, ui_palette: read(() => appearance?.palette),
      ui_mode: read(() => appearance?.resolvedMode), ui_reduced_motion: read(() => appearance?.reducedMotion),
      ui_viewport_width: read(() => window.innerWidth), ui_viewport_height: read(() => window.innerHeight),
    };
  }
  function report(category, getError, event) {
    if (collecting || seen.size >= ui_exception_limit) return;
    collecting = true;
    try {
      const reason = read(getError);
      const error = read(() => reason instanceof Error) ? reason : undefined;
      const name = read(() => error?.name);
      const direct = event && read(() => location(event.filename, event.lineno, event.colno));
      const details = {
        ui_category: category, ui_error_type: fields.ui_error_type.enum.includes(name) ? name : 'Unknown',
        ...(direct ?? read(() => stackLocation(error))),
      };
      const fingerprint = JSON.stringify(ui_exception_fingerprint.map(key => details[key] ?? null));
      if (seen.has(fingerprint)) return;
      seen.add(fingerprint);
      // Enum indexes and bounded primitives are the only payload the sandbox preload can send.
      const wire = {};
      for (const [key, value] of Object.entries({...details, ...environment()})) {
        const rule = fields[key];
        if (rule.enum) {
          const index = rule.enum.indexOf(value);
          if (index >= 0) wire[key] = index;
        } else if (rule.type === 'boolean' ? typeof value === 'boolean' : position(value, rule) !== undefined) {
          wire[key] = value;
        }
      }
      Promise.resolve(deliver(wire)).catch(() => {});
    } catch { /* Collection and delivery cannot affect the original failure. */ }
    finally { collecting = false; }
  }
  window.addEventListener('error', event => {
    if (event instanceof ErrorEvent) report('runtime', () => event.error, event);
  });
  window.addEventListener('unhandledrejection', event => report('unhandled_rejection', () => event.reason));
  window.allfoldUIDiagnostics = Object.freeze({introFailure: error => report('intro_failure', () => error)});
}
