# Workspace layout

ARRAY, Workflows, Journals and Settings use the same presentation controller and CSS skeleton:

```text
Navigation Rail | Content | Functional Sidebar | Tool Rail
                 ↑ Directory / Index flyout overlays Content
```

Window Chrome and Status reserve space outside Workbench Content. Browser fills that container with a left navigation rail, grouped Tabs flyout and a native webpage beneath the address bar. Returning to the business workspace hides the native View while retaining the Page and Session.

## Ownership and sizes

`frontend/ui/workspace-layout-model.js` defines target validation and allocation. `workspace-layout.js` owns each mounted host's flyout, expanded view, geometry and resize interaction. Controllers retain selection, task state and drafts. Hosts never mount, move or close a Reader and never render a Journal editor during resize.

| Size | Source / rule |
| --- | --- |
| `railWidth` | Target 48 px, allowed 36–72 px; two rails allocated first |
| `flyoutPreferredWidth` | Target 280 px, allowed 220–480 px; effective width limited to the space between rails |
| `sidebarPreferredWidth` | Target 320 px, allowed 260–560 px |
| Minimum Content | ARRAY 360 px; Journals 320 px, including internal padding |
| Minimum Docked Sidebar | 260 px, including its border and padding |
| Docked threshold | Two rail widths + workspace Content minimum + Sidebar minimum |
| Effective Sidebar | Docked: lesser of target and remaining space after Content minimum; Overlay: lesser of target and space between rails |
| Content width | Space between rails minus the Sidebar only when docked |

The host measures its actual root Bounds with ResizeObserver. Its measured sizes are outputs, never preferences. At 48 px rails ARRAY docks from 716 px and Journals from 676 px. Collapsing a Sidebar returns all space between rails to Content. Overlay leaves Content's width unchanged. Local form/card changes use container sizing; GRID always uses `auto-fill` with a 200 px card minimum constrained to its own container.

The Electron window minimum is 600 × 480 logical pixels. The Chromium fixtures check ARRAY, Journals and native Browser at this size. Native Browser tests also exercise host zoom at 1.25 with synthetic pages.

## Interaction and preferences

- Hover opens a flyout after 160 ms; leaving its trigger and content closes after 280 ms. Crossing into the content cancels dismissal. Focus and click open it; arrow keys enter and move list focus, Enter applies selection. HTML drag hover also opens a Directory so existing Journal assignment/reordering remains available. Escape closes and restores the trigger without reopening. The host saves each Directory scope and Candidate/Downloaded/Trash Index scroll before hiding or changing preview, then restores it after showing the list.
- Journals previews a `directoryScope` without changing the Controller's active scope/filter. Clicking a category activates it and restores its group. Choosing a group closes Details; **Edit** opens that group's existing editor. ARRAY/GRID changes only the list rendering, leaving the editor DOM intact.
- Tool icons open on click, toggle the current view closed, or switch an open view. Journal selection opens Details. ARRAY selection updates Info without changing expansion. Each workspace retains its host and expansion while away. Browser presentation retains the mounted business DOM.
- ARRAY Reject/Restore, single-Paper Download/Cancel, local open/locate and Trash PDF/metadata actions remain in Content. Workflows contains Login and Discover. Task-page handoff opens the shared Browser while workflow status and controls stay in their original surface.
- Ordinary pointer/keyboard Sidebar resizing stores the preferred width on completion. Shrinking and host Zoom preserve that preference. Messages and dialogs retain their existing overflow and viewport bounds.

## Developer Inspector

Enable **Developer Mode** in Settings and use **Inspector** in the header. The panel floats over the workspace. Drag its title bar, collapse individual groups or the whole panel, or hide it and reopen it from the same button. The panel retains its session position and collapsed groups. Native Browser presentation, fullscreen Run and modal dialogs temporarily hide the panel and the Archive handles. Returning restores their previous visibility and leaves the Page or task under its existing owner.

- Workbench layout fields show preferred widths. Ordinary Sidebar resizing in Developer Mode changes the developer override, including during **Preview**.
- Archive fields show size targets, timing and positions. **Edit Layout** exposes the existing pointer handles and arrow-key adjustments. Size and position fields show **Auto** for source-driven layout. Positions stay normalized to their containers. Archive applies timing changes at a settled transition boundary and applies shelf-capacity changes when an input finishes.
- The Inspector actions cover every registered visual parameter, including groups outside the current view. Paper Developer Tools retain their independent entry and permissions.

Normal rendering resolves source defaults with the user's Sidebar preference. Developer Mode adds the session's sparse working overrides. Closing the panel or turning off Developer Mode keeps those overrides in memory. Only the last successful snapshot initializes the next session. Responsive allocation reads preferred sizes and produces effective widths, Sidebar mode and content width for display.

**Undo** and **Redo** act on a single drag, numeric edit, keyboard step or Inspector value action at a time. A drag or numeric edit previews the accepted value as it changes. Ending or interrupting the edit records its final value together with any linked changes. A new value operation after Undo replaces the Redo branch. The bounded history lasts through panel collapse, workspace navigation and Developer Mode changes in the same Renderer session. Reloading starts a fresh history.

**Save** writes the working overrides to the version 1 `allfold.developer-snapshot` local record and keeps history available. **Revert** restores the last successful snapshot. **Defaults** sets explicit source defaults, including Archive's automatic dimensions and positions. **Inherit** clears the Sidebar override and resumes its normal user preference. Revert, Defaults, Inherit and confirmed Import can be undone. The unsaved indicator compares the working overrides with the last successful snapshot. Storage failures leave working values and the successful baseline available.

When the new snapshot is absent, the first load migrates valid non-default Archive values from `inbox-rhine.archive-debug` and Rail/Flyout values from `allfold.workbench-layout`. Sidebar preferred width remains an ordinary preference in `allfold.workbench-layout`, since the earlier record mixes the sources of Sidebar edits. A saved empty snapshot also completes migration. Failed migration writes leave the legacy values available for retry. Window geometry, the panel's presentation state, and business data stay outside the snapshot.

### Measurements and component bounds

Open **Measurements** to read the Renderer viewport and the current Content area in CSS pixels. Device pixel ratio comes from `devicePixelRatio`. The visual viewport scale is `visualViewport.scale` when available. Electron host zoom is a separate value used by Browser Presentation. In Archive, Stage is the full Archive area, and Content is the Collection in Browse or the left Inspection area in Journal. Canvas reports its CSS size.

Workbench measurements show displayed rail and Sidebar widths, Sidebar mode, and the Flyout width. A closed Flyout shows the width available to it. Archive measurements show the current Stage height and visible Pane or Reader Pane width alongside the target fields in **Archive**. The displayed dimensions may be constrained by the window. Resizing the window leaves the preferred widths and Auto settings intact. Closed panels and views without a measurable Content host report their current availability.

In **Edit Layout**, use the component selector to highlight a current rail, panel, Content area, or Archive control. Choose **Flyout when open** before opening the Flyout from its rail. The outline follows its normal opening and dismissal. Bounds use CSS pixels relative to the Renderer viewport. Scroll overflow describes content beyond a scroll box, including in containers designed to scroll. Archive's normalized position fields remain available for parameter editing through the handles. **Preview** clears the outline. The outline leaves layout and pointer input unchanged. Selecting components and observing measurements leave the working overrides and history intact.

### Replaying a Journal Inspection

Enter a Journal normally from Archive Browse and wait for the Inspection to settle. Choose **Replay Inspection** to show the current Journal returning to its shelf pose and moving back into Inspection. The preview uses the loaded Archive scene with the same phase, cover and panel rendering as normal navigation. During playback, the Archive scene is temporarily unavailable for interaction while the Inspector and workspace navigation remain available. The existing Journal, Paper, Reader and scroll positions stay in place. Background updates still apply as they arrive.

To compare adjustments, complete edits to **Lift end**, **Total duration** or **Panel shift**, then replay the same Journal again. Each replay uses the settings accepted at its start. **Stop Replay** returns immediately to the current reading view. Hiding or collapsing the Inspector, turning off Developer Mode, leaving the Archive context, presenting a covering surface, or losing the current Journal also ends playback. When reduced motion is enabled the Inspector reports that continuous playback is skipped. Replay and Stop leave the working set, history and saved snapshot untouched.

### Exchanging visual parameters

**Export** finishes the current edit and offers `allfold-visual-parameters.json` for local saving. The file contains all working overrides, including unsaved edits. **Import** accepts a UTF-8 JSON file up to 64 KiB and previews which overrides it will apply, remove and skip. Choose **Apply Import** to replace the whole working set in one action. An empty set restores inheritance. Save separately to make that set the next session's starting point. Switching context or changing working values cancels an outstanding preview.

| Key | JSON exchange version 1 |
| --- | --- |
| `schemaVersion` | `1`, independently of the local snapshot version. |
| `baseline` | `applicationVersion` and `buildId` are `null` when unavailable. `defaults` maps each exported stable ID to its source default. |
| `overrides` | The sparse working record keyed by stable ID. A missing key inherits. An explicit source default remains present. `null` means Auto for dimensions and positions, and a normalized position is an `{ "x": number, "y": number }` object. |
| `changes` | Each explicit override that differs from its source default, keyed by stable ID with `defaultValue` and `suggestedValue`. |
| `environment` | `viewportWidth` and `viewportHeight` in CSS pixels, `devicePixelRatio`, and `visualViewportScale` when available. `contentWidth` and `contentHeight` appear in CSS pixels when the current Content area is measurable. |
| `dirty` | Whether working overrides differ from the last successfully saved snapshot at export time. |

Import validates known overrides against the current definitions and checks linked timing against the replacement set. It reports unsupported schema versions or invalid known values before confirmation. Unknown IDs are listed and skipped. Source defaults recorded in the file can differ from the current defaults and are shown in the preview when known. Only `overrides` supplies values for import.

To turn a visual adjustment into a source change, export it and give the file to Codex with the stable IDs you want to adopt. Use `changes` as the review list and `baseline.defaults` to check for drift before editing the current parameter definitions or the defaults they reference. For example, a Sidebar preference of `420` with a source default of `320` has no effect on the exported source comparison. A developer override of `480` proposes `320 → 480`. A developer override of `320` stays in `overrides` and has no entry in `changes`.

### Connecting an existing parameter

`frontend/ui/visual-debug-state.js` owns stable parameter IDs, Archive defaults and validation, effective values, and local snapshots. Workbench definitions use `workspace-layout-model.js` for defaults, limits and measurement. The scripts load before the Archive and Workbench consumers.

For example, the Sidebar host subscribes to `visualDebug.subscribe('workbench', callback)`, reads `visualDebug.values('workbench').sidebarPreferredWidth`, and measures it against the mounted host. In Developer Mode it takes an operation token from `begin()`, previews with `update({'workbench.sidebarPreferredWidth': width}, 'input', token)`, and signals normal or interrupted completion with `finish(['workbench.sidebarPreferredWidth'], token)`. A discrete keyboard adjustment uses one `update` call. Ordinary mode uses `setSidebarPreference` for the same control. Other consumers follow their own group subscription and update affected layout or styles in place.

## Workspace ownership and retained boundaries

Workspace reads and edits the production [SQLite Paper library](paper-library.md).
Candidate retains Journal filtering; Downloaded and Trash list actual Paper UUIDs.
Identity-only records display reliable IDs and have no field-edit actions.
Updates with unchanged classification preserve selection, filter and Reader scroll.
Download acceptance releases the short request lock; it does not hold
`decisionPending` for the transfer. Collection, Download and cleanup changes
arrive through [business subscriptions](http.md#workspace-paper-reads) and
bounded reads into one Paper Store. Task progress belongs to the matching
attempt. Candidate→Downloaded retains the same UUID/Reader and moves to its real
classification; leaving a classification resets its old reader-mount flag so
returning correctly mounts that record again. Counts follow current body/metadata
and exclusion, with Trash first. Historical completed without a body is not a
download-button gate. Identity-only bodies retain open/locate; identity-only with
no body has no fabricated Candidate or retry action.
Workspace and connection changes invalidate old responses. The store checks
Paper `revision` and `observation` for the same ID and uses snapshot revisions
for absence checks. Successful actions acknowledge the command independently of
the accompanying projection. They apply a current projection when available or
request confirmation for that Paper. Full Workspace synchronization covers
initialization, explicit Sync, Reset/Switch, structural changes and resync.

| Area | Container behavior / compatibility | Acceptance boundary |
| --- | --- | --- |
| Discover | Overview and Provider Directory share a Rail/Flyout; provider configuration uses the Functional Sidebar. Fullscreen Run can minimize into the inline status while its original task continues. | Synthetic DOM checks cover normal and constrained layouts and editing during an active Run. Real Provider and WoS results require separate service acceptance. |
| Browser | One grouped Tabs flyout opens from the left rail, with the webpage in Focus. Search and History temporarily suspend the native View. | Rendered fixtures use synthetic pages and check Page identity, overlays, input, focus and host zoom. |
| Settings | Application/Appearance/Data/Developer use one bounded column; System diagnostics open through the Tool Rail. Container rules adapt fields without globally stacking workspace columns. | File, Reset and credential operations retain their own previews/confirmation. |
| Archive | No new rails or visual redesign. Canvas retains its existing window geometry, inspection transitions and shared Reader lifecycle. Disable preference and the Index flyout's ARCHIVE entry remain. | DOM tests check restoration mechanics; the full animated Archive experience is not reaccepted by Browser tests. |
| CSS/build | Window variables remain in shell rules; workspace dimensions stay local. The build bundles the retained ARRAY Reader controller. | Generated resources are rebuilt; the Discover animation retains its existing assets. |

## Verification boundaries

`electron/tests/workspace-layout.test.cjs` covers allocation, history, preference isolation, snapshot migration, saving, and host interactions. `electron/tests/visual-debug-exchange.test.cjs` checks the exchange format, read-only environment fields, strict validation and atomic application. `workspace-layout-dom.test.cjs` uses Electron/Chromium with temporary profiles and synthetic HTTP responses. It checks geometry, component outlines, Inspector editing and local file exchange, retained editor and Reader nodes, Archive restoration, and a synthetic Browser round trip. It also exercises continuous Inspection replay in a focused normal-motion scenario alongside the reduced-motion layout fixture. Build the UI before running the fixtures. Optional `ALLFOLD_LAYOUT_SCREENSHOTS=<directory>` saves local rendered fixtures outside the source artifacts.

Limited computer-use acceptance with synthetic data checked Index/Info, Journal selection across ARRAY/GRID, group filtering and Details collapse, Escape focus return, Service chooser cancellation, and empty synthetic Browser return. It did not establish native page Session behavior, pointer dragging, exact hover timing, touch or reliable independent scroll behavior.

The following real-UI checks are a reference for changes affecting those behaviors, not requirements for every PR. Existing Electron/Chromium fixtures already establish the synthetic results described above and below. Select additional real-UI checks only for affected behavior the fixtures cannot cover. Browser control, external accounts, real user-data edits and system PDF operations require separate task-specific authorization:

1. Real pointer hover across trigger/flyout boundaries, delayed dismissal, touch activation, Tab/Shift-Tab and Escape. Drag/keyboard-resize Sidebar at wide/narrow bounds; inspect clipping and focus with long Directory and Details content.
2. At 600 × 480 and a larger size, drag, collapse, hide and reopen the Inspector. Check title and controls remain reachable, the panel scrolls, and moving it leaves the workspace usable.
3. Real-data Group/Service/Label edits, destructive confirmations and Cover upload/crop/search. Isolated tests cover ordinary autosave, error/conflict recovery and assignment Undo; real covers and user data are outside those fixtures.
4. Native Browser pages and Session across Allfold return, tasks and dialog suspension; Login and Discover handoff, task-page association, subscription updates, Cancel and completion. Real publisher PDFs and OS default-app/file-manager effects remain separate acceptance; select only the affected [body workflow checks](body-downloads.md#scoped-manual-acceptance) for WF10.
5. Observe a Workbench component and an Archive component in **Measurements**. Compare the target and actual sizes with their outlines while using the existing drag and keyboard controls. Open a Journal Inspection and replay it. Repeat after a timing or panel shift edit, then stop a replay mid-motion. Check the lift, turn, panel movement and retained reading position in the actual app. Check that Developer Mode off restores the normal Archive appearance and Sidebar width.
6. In Developer Mode, edit one Workbench layout value and an Archive parameter. Compare the Undo/Redo steps for a continuous numeric edit and a drag. Export the unsaved set, change a value, review and apply the import, then Save and reload to check the restored values and fresh history.

## Task Browser synthetic acceptance

Browser keeps a group for each currently configured Service even when Prepare
failed or its retained page was evicted. Recorded scoped page associations take
precedence. A CARSI descendant without a Service association can display under
the single current Service whose configured access URL has the page's actual
HTTP(S) origin; ambiguous origins remain in CARSI. This display choice never
assigns a native task, prepared access or credential authority.

The Electron fixtures use temporary profiles and loopback HTTP pages. They reject
non-fixture HTTP(S) requests.

- `browser-presentation-dom.fixture.cjs` exercises the production Runtime,
  Presentation, preload and layout controller in a synthetic shell. It checks
  viewport bounds during loading, long messages, zoom, host reload, dialog
  suspension and background updates while a tab button has focus.
- `browser-workspaces-dom.fixture.cjs` loads the built UI with synthetic APIs.
  It checks the four navigation entries, keyboard Quick Open for local records
  and commands, CARSI/Service/Other groups, collapse and focus, Search/History
  suspension, and Discover task-page handoff.
The Browser workspace fixture runs both scrolling-only and always-visible
scrollbar modes using process-local macOS arguments. Run after the UI build:

```sh
node --test --test-concurrency=1 electron/tests/browser-presentation-dom.test.cjs electron/tests/browser-workspaces-dom.test.cjs electron/tests/workspace-layout-dom.test.cjs
```

Optional `ALLFOLD_BROWSER_SCREENSHOTS`, `ALLFOLD_BROWSER_WORKSPACES_SCREENSHOTS`
and `ALLFOLD_LAYOUT_SCREENSHOTS` directories receive local screenshots. Host
capture excludes child Views; Browser `-page.png` captures its viewport separately.

The fixtures use real Chromium input for checkbox, keyboard, scroll and submit
interactions and retain the Page ID, Session, cookie, load token and task identity
across presentation changes. Host reload clears presentation at navigation start
and when the replacement document commits. Real institution login, hCaptcha/MFA,
Publisher permissions and OS PDF effects require separate acceptance; Zotero
attachment import is retired.

## Source categories and Paper dates

Journals manages followed journals. Reader shows the bibliographic source,
ordinary date set and independent verified Preprint date. Info retains authors,
publication date, reliable identities, source provenance and Preprint version-family
proof. No Received/Accepted/Published columns or Enrich question buttons remain.
The standalone Info Preprint query is retired, including its cancel and status
controls. Opening, switching or closing Reader and refreshing Workspace start no
query. DOI-free complete Papers retain reading and local field tools; saved
Preprint dates, version evidence and sources remain visible.

The layout DOM wrapper also exports one fresh Date/Abstract envelope from actual
isolated Main→Browser→DocumentRuntime→preload execution, after normal work-page
cleanup. `tests/document_metadata_pipeline.py` consumes that result through the
native task adapter and separately uses controlled Crossref HTTP/parser results.
Real captured registry writes, disk reopen and `GET /api/ui-next/workspace`
produce complete Paper JSON records supplied to the existing built Reader.
The fixture selects/copies both structured abstracts through the existing copy
handler and checks exact headings/newlines/scientific text. A same-Paper date
refresh retains Reader nodes, position and selection; the long API abstract
provides a real scroll check alongside the existing resize/flyout assertions.
The wrapper uses disposable profiles, libraries and output files and deletes
them afterward. It adds no HTTP payload fields, UI controls or HTML rendering.

Run result fixtures retain selected-source counts, failures and WoS batch/date
hints. WF08 keeps foreground busy/Last Run separate from continuing Paper work.
Collection status and single-Paper Retry use the shared Reader and server
qualification.
Shared maintenance and access changes refresh command availability at the same
Paper revision. The Paper Store owns the Workspace's display records. ARRAY and
Archive keep derived membership, ordering, search and row indexes. Reader
resolves its selection by ID. Background updates patch the affected rows and
fields while retaining selection, scroll anchors, filters, Info expansion, text
selection and editor drafts. Progress updates leave unchanged abstract nodes
and unrelated Paper rows in place. A successful field-save acknowledgement
can settle its editor even if a newer projection has already arrived; its older
Paper projection still cannot overwrite that newer state. Normal completed/empty
work stops loading. Queued/running labels take precedence over conservative
resource occupancy; terminal cleanup still disables Retry. Idle developer field
tools refresh their editable snapshot after Abstract/Authors/Date changes, while
open drafts and pending saves retain their captured revision until they settle.
Archive rows patch title/date text and date attributes in place, including REST
on the last Paper of a Journal. These rendered/synthetic results do not establish real
Provider/Session acceptance. The WF10 rendered fixture additionally checks
Download/progress without locking Reject/Run, same-UUID classification migration,
Reader scroll and remounting after returning. Public stream mechanism evidence
and qualified original DownloadItem adoption with its accepted cancellation risk
are documented in [body downloads](body-downloads.md); these are separate from
real-site acceptance.
See [Provider contracts](providers.md).
