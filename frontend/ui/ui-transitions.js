// LBEILC Blog Theme SurfaceTransition. MIT; see SOURCES.md.
const enterEase = "cubic-bezier(0.22, 1, 0.36, 1)";
const exitEase = "cubic-bezier(0.4, 0, 1, 1)";

/** Owns the visible lifetime, including a close that interrupts an opening. */
class SurfaceTransition {
  animations = [];
  revision = 0;
  root;
  panel;
  enterDuration;
  exitDuration;

  // Written as plain fields (not parameter properties) so the class can also be
  // loaded by Node's strip-only TypeScript mode in the reader surface tests.
  constructor(root, panel, enterDuration = 300, exitDuration = 200) {
    window.allfoldAppearance.subscribe(({current,motionChanged})=>{
      if (motionChanged && current.reducedMotion) this.finish();
    });
    this.root = root;
    this.panel = panel;
    this.enterDuration = enterDuration;
    this.exitDuration = exitDuration;
  }

  show(reduced) {
    this.run(true, reduced);
  }

  hide(reduced, finished = () => {}) {
    this.run(false, reduced, finished);
  }

  finish() {
    this.animations.forEach((animation) => animation.finish());
  }

  dispose() {
    this.revision++;
    this.animations.forEach((animation) => animation.cancel());
    this.animations = [];
  }

  run(show, reduced, finished) {
    const revision = ++this.revision;
    const hidden = this.root.hidden;
    const opacity = hidden ? "0" : getComputedStyle(this.root).opacity;
    const transform = this.panel
      ? hidden
        ? "translateY(12px)"
        : getComputedStyle(this.panel).transform
      : undefined;
    this.animations.forEach((animation) => animation.cancel());
    this.animations = [];
    this.root.hidden = false;
    this.root.dataset.transition = show ? "opening" : "closing";
    const complete = () => {
      if (revision !== this.revision) return;
      this.root.hidden = !show;
      this.root.dataset.transition = show ? "open" : "closed";
      this.animations.forEach((animation) => animation.cancel());
      this.animations = [];
      finished?.();
    };
    if (reduced || window.allfoldAppearance.current.reducedMotion || (!show && hidden)) {
      complete();
      return;
    }
    const options = {
      duration: show ? this.enterDuration : this.exitDuration,
      easing: show ? enterEase : exitEase,
      fill: "both",
    };
    const fade = this.root.animate(
      [{ opacity }, { opacity: show ? 1 : 0 }],
      options,
    );
    this.animations.push(fade);
    if (this.panel) {
      this.animations.push(
        this.panel.animate(
          [
            { transform },
            { transform: show ? "translateY(0)" : "translateY(8px)" },
          ],
          options,
        ),
      );
    }
    void fade.finished.then(complete).catch(() => {});
  }
}

// Main-window presentation starts independently of the Workspace loading beneath it.
// UI Preferences, Appearance and saved Inspector overrides are available at this entry.
void (async function playStartupIntro() {
  // Electron creates a fresh page session for its main window at each launch.
  const key = 'allfold.startup-intro-seen';
  try {
    if (sessionStorage.getItem(key)) return;
    sessionStorage.setItem(key, '1');
  } catch {
    // Storage can be unavailable. A renderer reload still has a navigation entry.
    if (performance.getEntriesByType('navigation')[0]?.type !== 'navigate') return;
  }
  if (window.allfoldUIPreferences.skipStartupIntro() || window.allfoldAppearance.current.reducedMotion) return;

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
})();
