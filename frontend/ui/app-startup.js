import './ui-preferences.js';
import './appearance.js';
import './workspace-layout-model.js';
import './visual-debug-state.js';

// Inspector restores saved Appearance overrides before the first motion decision.
// Page modules initialize underneath the modal. Workspace owns its loading and error UI.
if (!window.allfoldUIPreferences.skipStartupIntro() && !window.allfoldAppearance.current.reducedMotion) {
  void playStartupIntro();
}

async function playStartupIntro() {
  const dialog = document.createElement('dialog');
  const listeners = new AbortController();
  let frame, unsubscribe;

  function finish() {
    if (listeners.signal.aborted) return;
    listeners.abort();
    if (frame !== undefined) cancelAnimationFrame(frame);
    unsubscribe?.();
    if (dialog.open) dialog.close();
    dialog.remove();
  }

  function fail(error) {
    if (listeners.signal.aborted) return;
    finish();
    window.allfoldUIDiagnostics?.introFailure(error);
  }

  try {
    dialog.id = 'startup-intro';
    dialog.setAttribute('aria-label', 'Allfold 启动动画');
    const stage = document.createElement('div');
    const skip = document.createElement('button');
    skip.type = 'button';
    skip.textContent = '跳过';
    dialog.append(stage, skip);
    document.body.append(dialog);
    const options = {signal: listeners.signal};
    skip.addEventListener('click', finish, options);
    dialog.addEventListener('cancel', event => { event.preventDefault(); finish(); }, options);
    window.addEventListener('pagehide', finish, options);
    unsubscribe = window.allfoldAppearance.subscribe(({current}) => {
      if (current.reducedMotion) finish();
    });
    dialog.showModal();

    const {createIntroScene} = await import('./startup-intro-app.js');
    if (listeners.signal.aborted) return;
    const render = createIntroScene(stage);
    const startTime = 1.76, endTime = 21.92;
    const started = performance.now();
    function advance(now) {
      try {
        const appTime = Math.min(endTime, startTime + Math.max(0, now - started) / 1000);
        render(appTime);
        if (appTime === endTime) finish();
        else frame = requestAnimationFrame(advance);
      } catch (error) { fail(error); }
    }
    advance(started);
  } catch (error) { fail(error); }
}
