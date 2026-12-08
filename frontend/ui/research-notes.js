import MarkdownIt from 'markdown-it';
import {katex} from '@mdit/plugin-katex';
import 'katex/dist/katex.min.css';

const markdown = new MarkdownIt({html: false});
markdown.use(katex, {trust: false, throwOnError: false, maxSize: 40});
markdown.renderer.rules.image = (tokens, index) => markdown.utils.escapeHtml(tokens[index].content);
markdown.renderer.rules.link_open = (tokens, index, options, env, renderer) => {
  const link = tokens[index], destination = link.attrGet('href');
  if (/^paper:/i.test(destination)) {
    link.attrs.splice(link.attrIndex('href'), 1);
    link.attrSet('data-paper-reference', destination.slice('paper:'.length).toLowerCase());
    link.attrSet('role', 'link');
    link.attrSet('tabindex', '0');
  } else if (/^https?:\/\//i.test(destination)) {
    link.attrSet('target', '_blank');
    link.attrSet('rel', 'noopener noreferrer');
  } else if (destination !== null) {
    link.attrs.splice(link.attrIndex('href'), 1);
  }
  return renderer.renderToken(tokens, index, options);
};

const path = '/api/research/workspaces';
const template = document.getElementById('research-note-template');
const drafts = new Map();
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const markers = /^<<<<<<< Proposed\r?$|^>>>>>>> Current\r?$/m;

function editMarkdown(markdown, edited, range) {
  // The textarea exposes every newline as LF. Apply its edit to the exact
  // Markdown so untouched CRLF and CR still match the signed Base.
  if (!markdown.includes('\r')) return edited;
  const visible = markdown.replace(/\r\n?/g, '\n');
  if (visible === edited) return markdown;
  let start = range?.start ?? 0;
  let end = range?.end ?? 0;
  if (start === end && edited.length < visible.length) {
    const removed = visible.length - edited.length;
    if (range?.type?.endsWith('Backward')) start = Math.max(0, start - removed);
    if (range?.type?.endsWith('Forward')) end = Math.min(visible.length, end + removed);
  }
  let editedEnd = edited.length - (visible.length - end);
  if (editedEnd < start || visible.slice(0, start) !== edited.slice(0, start) ||
      visible.slice(end) !== edited.slice(editedEnd)) {
    start = 0;
    while (start < visible.length && start < edited.length && visible[start] === edited[start]) start++;
    end = visible.length;
    editedEnd = edited.length;
    while (end > start && editedEnd > start && visible[end - 1] === edited[editedEnd - 1]) {
      end--;
      editedEnd--;
    }
  }
  let exactStart = start, exactEnd = end;
  for (const match of markdown.matchAll(/\r\n/g)) {
    const index = match.index - (exactEnd - end);
    if (index >= end) break;
    if (index < start) exactStart++;
    exactEnd++;
  }
  const prefix = markdown.slice(0, exactStart);
  const rest = edited.slice(start, editedEnd) + markdown.slice(exactEnd);
  // Adjacent CR and LF need two separators if the edit joined their lines.
  return prefix + (prefix.endsWith('\r') && rest.startsWith('\n') ? '\r' : '') + rest;
}

function mountNote(root, scope, close) {
  root.append(template.content.cloneNode(true));
  const reading = root.querySelector('.note-reading'), source = root.querySelector('.note-source');
  const status = root.querySelector('.note-status'), current = root.querySelector('.note-current');
  const edit = root.querySelector('[data-note-edit]'), save = root.querySelector('[data-note-save]');
  const discard = root.querySelector('[data-note-discard]'), review = root.querySelector('[data-note-review]');
  let state, renderedReview, editRange;

  function paint() {
    const draft = state && drafts.get(state.key);
    const editing = Boolean(draft);
    source.hidden = discard.hidden = save.hidden = !editing;
    edit.hidden = editing || !state?.note;
    reading.hidden = editing || !state?.note;
    if (!editing && state?.note && state.rendered !== state.note) {
      state.rendered = state.note;
      if (state.note.markdown.trim()) reading.innerHTML = markdown.render(state.note.markdown);
      else reading.textContent = 'No note yet.';
    }
    save.disabled = !state?.note || draft?.saving || draft?.review || draft?.conflicted && markers.test(draft.markdown);
    source.readOnly = discard.disabled = Boolean(draft?.saving);
    const previous = draft?.review;
    if (previous !== renderedReview) {
      renderedReview = previous;
      current.open = Boolean(previous);
      current.querySelector('pre').textContent = previous?.markdown || 'No note yet.';
    }
    current.hidden = review.hidden = !previous;
    status.textContent = draft?.saving ? 'Saving…' : state?.loadError || state?.message || (editing && state.note?.revision > draft.base.revision ?
      'This note changed in another editor.' : '');
    status.hidden = !status.textContent;
  }

  async function refresh(change) {
    const captured = state;
    if (!captured || root.hidden) return;
    if (change && !change.resync && !change.resources.includes(captured.target.paper_id)) return;
    if (captured.reading) {
      captured.refreshAgain = true;
      return;
    }
    captured.reading = true;
    try {
      const data = await allfoldUI.request(path + '/views/read?' + new URLSearchParams({scope, ...captured.target}));
      if (state !== captured) return;
      const note = scope === 'workspace_note' ? data.note : data.items[0]?.note;
      captured.loadError = '';
      if (!note) {
        captured.note = undefined;
        captured.message = 'This Paper is unavailable.';
      } else if (!captured.note || note.revision > captured.note.revision) {
        captured.note = note;
        if (captured.message === 'Loading…') captured.message = '';
      }
    } catch (error) {
      if (state === captured && !error.stale) captured.loadError = error.message;
    } finally {
      if (state === captured) {
        captured.reading = false;
        paint();
        if (captured.refreshAgain) {
          captured.refreshAgain = false;
          void refresh();
        }
      }
    }
  }

  function setTarget(target) {
    const key = target && JSON.stringify(target);
    if (key === state?.key) return;
    state = key ? {key, target, message: 'Loading…'} : undefined;
    editRange = undefined;
    source.value = drafts.get(key)?.markdown ?? '';
    reading.replaceChildren();
    paint();
  }

  edit.addEventListener('click', () => {
    if (!state?.note) return;
    drafts.set(state.key, {base: state.note, markdown: state.note.markdown});
    source.value = state.note.markdown;
    state.message = '';
    paint();
    source.focus();
  });
  discard.addEventListener('click', () => {
    drafts.delete(state.key);
    state.message = '';
    paint();
    edit.focus();
  });
  source.addEventListener('beforeinput', event => {
    editRange = {start: source.selectionStart, end: source.selectionEnd, type: event.inputType};
  });
  source.addEventListener('input', () => {
    const draft = drafts.get(state?.key);
    if (draft) draft.markdown = editMarkdown(draft.markdown, source.value, editRange);
    editRange = undefined;
    paint();
  });
  review.addEventListener('click', () => {
    const draft = drafts.get(state?.key);
    if (!draft?.review) return;
    draft.base = draft.review;
    delete draft.review;
    state.message = 'Check the draft against the reviewed revision before saving.';
    paint();
    source.focus();
  });
  save.addEventListener('click', async () => {
    const captured = state, draft = drafts.get(captured?.key);
    if (!draft || save.disabled) return;
    draft.saving = true;
    captured.message = '';
    paint();
    try {
      const {outcome, note, merge} = await allfoldUI.request(path + '/actions/save-note', {
        target: captured.target,
        update: {revision: draft.base.revision, markdown: draft.markdown, base: draft.base},
      });
      const view = state?.key === captured.key ? state : captured;
      if (!view.note || note.revision >= view.note.revision) view.note = note;
      if (outcome === 'saved') {
        drafts.delete(captured.key);
        view.message = 'Saved.';
      } else if (outcome === 'merge_required') {
        Object.assign(draft, {base: note, ...merge});
        view.message = merge.conflicted ? 'Resolve the conflict markers before saving.' :
          'Review the merged Markdown before saving.';
        if (state === view) {
          source.value = draft.markdown;
          source.setSelectionRange(0, 0);
          source.scrollTop = 0;
        }
      } else {
        draft.review = note;
        view.message = 'Review the current Markdown before continuing with your draft.';
      }
    } catch (error) {
      if (state?.key === captured.key && !error.stale) state.message = error.message;
    } finally {
      draft.saving = false;
      if (state?.key === captured.key) paint();
    }
  });

  function followReference(event, link) {
    event.preventDefault();
    const id = link.dataset.paperReference;
    if (state?.target.repository_id === allfoldUI.repositoryId && uuid.test(id) && window.workspaceReader?.entry(id) &&
        window.workspaceList?.openPaper(id)) {
      close?.();
      return;
    }
    if (state) state.message = 'This Paper reference is unavailable.';
    paint();
  }
  reading.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (link?.hasAttribute('data-paper-reference')) followReference(event, link);
    else if (link?.target === '_blank') close?.();
  });
  reading.addEventListener('keydown', event => {
    const link = event.target.closest('a[data-paper-reference]');
    if (link && event.key === 'Enter') followReference(event, link);
  });
  return {setTarget, refresh};
}

const workspaceRoot = document.getElementById('workspace-note');
window.workspaceNote = mountNote(workspaceRoot, 'workspace_note');
const dialog = document.getElementById('paper-note-dialog');
const paper = mountNote(dialog.querySelector('.research-note'), 'paper_notes', () => dialog.close());
const paperButton = document.getElementById('paper-note-open');
paperButton.addEventListener('click', () => {
  const paper_id = document.getElementById('paper-detail').dataset.paperId;
  const repository_id = allfoldUI.repositoryId;
  if (!paper_id || !repository_id) return;
  paper.setTarget({repository_id, paper_id});
  dialog.showModal();
  void paper.refresh();
});
dialog.querySelector('[data-note-close]').addEventListener('click', () => dialog.close());
window.addEventListener('business-workspace-context', () => {
  paper.setTarget(undefined);
  if (dialog.open) dialog.close();
});
window.businessState.onChange('paper', change => {
  if (dialog.open) void paper.refresh(change);
});
