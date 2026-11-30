# Workspace layout

LIST, Workflows, Journals and Settings use the same presentation controller and CSS skeleton:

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
| Minimum Content | LIST 360 px; Journals 320 px, including internal padding |
| Minimum Docked Sidebar | 260 px, including its border and padding |
| Docked threshold | Two rail widths + workspace Content minimum + Sidebar minimum |
| Effective Sidebar | Docked: lesser of target and remaining space after Content minimum; Overlay: lesser of target and space between rails |
| Content width | Space between rails minus the Sidebar only when docked |

The host measures its actual root Bounds with ResizeObserver. Its measured sizes are outputs, never preferences. At 48 px rails LIST docks from 716 px and Journals from 676 px. Collapsing a Sidebar returns all space between rails to Content. Overlay leaves Content's width unchanged. Local form/card changes use container sizing; GRID always uses `auto-fill` with a 200 px card minimum constrained to its own container.

The Electron window minimum is 600 × 480 logical pixels. The Chromium fixtures check LIST, Journals and native Browser at this size. Native Browser tests also exercise host zoom at 1.25 with synthetic pages.

## Interaction and preferences

- Hover opens a flyout after 160 ms; leaving its trigger and content closes after 280 ms. Crossing into the content cancels dismissal. Focus and click open it; arrow keys enter and move list focus, Enter applies selection. HTML drag hover also opens a Directory so existing Journal assignment/reordering remains available. Escape closes and restores the trigger without reopening. The host saves each Directory scope and Candidate/Downloaded/Trash Index scroll before hiding or changing preview, then restores it after showing the list.
- Journals previews a `directoryScope` without changing the Controller's active scope/filter. Clicking a category activates it and restores its group. Choosing a group closes Details; **Edit** opens that group's existing editor. LIST/GRID changes only the list rendering, leaving the editor DOM intact.
- Tool icons open on click, toggle the current view closed, or switch an open view. Journal selection opens Details. LIST selection updates Info without changing expansion. Each workspace retains its host and expansion while away. Browser presentation retains the mounted business DOM.
- LIST Reject/Restore, single-Paper Download/Cancel, local open/locate and Trash PDF/metadata actions remain in Content. Workflows contains Login and Discover. Task-page handoff opens the shared Browser while workflow status and controls stay in their original surface.
- Ordinary pointer/keyboard Sidebar resizing stores the preferred width on completion. Shrinking and host Zoom preserve that preference. Messages and dialogs retain their existing overflow and viewport bounds.

## Appearance

**Style** has its own top-level navigation and Quick Open command. Cards preview on hover or keyboard focus and apply on activation. The renderer saves ordinary choices locally.

- **ARRAY CASE** chooses one of 11 cases. WHITE is the default. Style loads Hero previews. ARRAY loads the selected case's shelf images and geometry, then loads its frames for Journal Inspection. Switching the case keeps the Journal and Paper selection. A failed stage can be retried in place.
- **COLOUR SCHEME** offers eight built-in palettes plus CUSTOM. CUSTOM records the background, foreground and accent of both Light and Dark, and derives the other semantic colours from them.
- **DISPLAY** starts with Geist Mono for the interface, Source Sans 3 for reading and Follow system motion. System Sans uses the platform stack. Interface text, abstract text, shelf size and expanded Inspection size each default to 100%. Abstract size applies to paragraphs and subsection headings independently of interface text size. Shelf and Inspection zoom respect the available pane space.
- **PRESETS** saves the ordinary palette, mode and case. A named CUSTOM combination also captures its two sets of source colours. Built-in combinations keep the current mode. Deleting a saved combination leaves the applied appearance in place. Restoring the default applies CLASSIC, Light and WHITE. Fonts, text sizes, zoom, motion and layout preferences remain independent.

**System** resolves light or dark as the OS changes. **Reduce motion** and the OS reduced-motion preference both settle active transitions. Discover progress and elapsed time continue while visual motion is reduced.

## Developer Inspector

Enable **Developer Mode** in Settings and use **Inspector** in the header. The panel floats over the workspace. Drag its title bar, collapse individual groups or the whole panel, or hide it and reopen it from the same button. The panel retains its session position and collapsed groups. Native Browser presentation, fullscreen Run and modal dialogs temporarily hide the panel and the ARRAY handles. Returning restores their previous visibility and leaves the Page or task under its existing owner.

- Workbench layout fields show preferred widths. Ordinary Sidebar resizing in Developer Mode changes the developer override, including during **Preview**.
- ARRAY fields show size targets, timing and positions. **Edit Layout** exposes the existing pointer handles and arrow-key adjustments. Size and position fields show **Auto** for source-driven layout. Positions stay normalized to their containers. ARRAY applies timing changes at a settled transition boundary and applies shelf-capacity changes when an input finishes.
- Appearance fields share Style’s palette, case, mode, font, size, zoom and motion definitions. The visible color controls edit the resolved palette and mode. For example, `appearance.palette.classic.dark.bg` affects only CLASSIC Dark. Ordinary settings continue saving while a developer override is active. Inherit resumes the current ordinary preference.
- Save, Revert, Defaults and file exchange cover the full set of defined parameters, including groups outside the current view. Paper Developer Tools retain their independent entry and permissions.

Normal rendering resolves source defaults with the user's appearance and Sidebar preferences. Developer Mode adds the session's sparse working overrides. Closing the panel or turning off Developer Mode keeps those overrides in memory. Only the last successful snapshot initializes the next session. Responsive allocation reads preferred sizes and produces effective widths, Sidebar mode and content width for display.

**Undo** and **Redo** act on a single drag, numeric edit, keyboard step or Inspector value action at a time. A drag or numeric edit previews the accepted value as it changes. Ending or interrupting the edit records its final value together with any linked changes. A new value operation after Undo replaces the Redo branch. The bounded history lasts through panel collapse, workspace navigation and Developer Mode changes in the same Renderer session. Reloading starts a fresh history.

**Save** writes the working overrides to the version 2 `allfold.developer-snapshot` local record and keeps history available. **Revert** restores the last successful snapshot. **Defaults** sets explicit source defaults, including ARRAY's automatic dimensions and positions. **Inherit** clears selected overrides and resumes their inherited values. Revert, Defaults, Inherit and confirmed Import can be undone. The unsaved indicator compares the working overrides with the last successful snapshot. Storage failures leave working values and the successful baseline available.

Sidebar preferred width is stored separately in `allfold.workbench-layout`. A fresh working set inherits ordinary preferences and source defaults. Window geometry, Inspector presentation, business data and ordinary appearance choices stay outside the snapshot and its undo history.

### Measurements and component bounds

Open **Measurements** to read the Renderer viewport and the current Content area in CSS pixels. Device pixel ratio comes from `devicePixelRatio`. The visual viewport scale is `visualViewport.scale` when available. Electron host zoom is a separate value used by Browser Presentation. In ARRAY, Stage is the full ARRAY area, and Content is the Collection in Browse or the left Inspection area in Journal. Canvas reports its CSS size.

Workbench measurements show displayed rail and Sidebar widths, Sidebar mode, and the Flyout width. A closed Flyout shows the width available to it. ARRAY measurements show the current Stage height and visible Pane or Reader Pane width alongside the target fields in **ARRAY**. The displayed dimensions may be constrained by the window. Resizing the window leaves the preferred widths and Auto settings intact. Closed panels and views without a measurable Content host report their current availability.

In **Edit Layout**, use the component selector to highlight a current rail, panel, Content area, or ARRAY control. Choose **Flyout when open** before opening the Flyout from its rail. The outline follows its normal opening and dismissal. Bounds use CSS pixels relative to the Renderer viewport. Scroll overflow describes content beyond a scroll box, including in containers designed to scroll. ARRAY's normalized position fields remain available for parameter editing through the handles. **Preview** clears the outline. The outline leaves layout and pointer input unchanged. Selecting components and observing measurements leave the working overrides and history intact.

### Replaying a Journal Inspection

Enter a Journal normally from ARRAY Browse and wait for the Inspection to settle. Choose **Replay Inspection** to show the current Journal returning to its shelf pose and moving back into Inspection. The preview uses the loaded ARRAY scene with the same phase, cover and panel rendering as normal navigation. During playback, the ARRAY scene is temporarily unavailable for interaction while the Inspector and workspace navigation remain available. The existing Journal, Paper, Reader and scroll positions stay in place. Background updates still apply as they arrive.

To compare adjustments, complete edits to **Lift end**, **Total duration** or **Panel shift**, then replay the same Journal again. Each replay uses the settings accepted at its start. **Stop Replay** returns immediately to the current reading view. Hiding or collapsing the Inspector, turning off Developer Mode, leaving the ARRAY context, presenting a covering surface, or losing the current Journal also ends playback. When reduced motion is enabled the Inspector reports that continuous playback is skipped. Replay and Stop leave the working set, history and saved snapshot untouched.

### Exchanging visual parameters

**Export** finishes the current edit and offers `allfold-visual-parameters.json` for local saving. The file contains all working overrides, including unsaved edits. **Import** accepts a UTF-8 JSON file up to 64 KiB and previews which overrides it will apply, remove and skip. Choose **Apply Import** to replace the whole working set in one action. An empty set restores inheritance. Save separately to make that set the next session's starting point. Switching context or changing working values cancels an outstanding preview.

| Key | JSON exchange version 2 |
| --- | --- |
| `schemaVersion` | `2`, independently of the local snapshot version. |
| `baseline` | `applicationVersion` and `buildId` are `null` when unavailable. `defaults` maps each exported stable ID to its source default. |
| `overrides` | The sparse working record keyed by stable ID. A missing key inherits. An explicit source default remains present. `null` means Auto for dimensions and positions, and a normalized position is an `{ "x": number, "y": number }` object. |
| `changes` | Each explicit override that differs from its source default, keyed by stable ID with `defaultValue` and `suggestedValue`. |
| `environment` | `viewportWidth` and `viewportHeight` in CSS pixels, `devicePixelRatio`, and `visualViewportScale` when available. `contentWidth` and `contentHeight` appear in CSS pixels when the current Content area is measurable. |
| `dirty` | Whether working overrides differ from the last successfully saved snapshot at export time. |

Import validates known overrides against the current definitions and checks linked timing against the replacement set. It reports unsupported schema versions or invalid known values before confirmation. Unknown IDs are listed and skipped. Source defaults recorded in the file can differ from the current defaults and are shown in the preview when known. Only `overrides` supplies values for import.

### Adopting source defaults

1. Export the working set and explicitly confirm the stable IDs and suggested values to adopt. Use the file as evidence for a reviewed source edit. Treat `changes` as a review list. Compare it with `overrides`, `baseline.defaults` and the current source defaults. Check each confirmed value against current constraints, including linked values. Resolve unknown IDs, invalid values and baseline drift before editing. Record the actual source revision used for adoption. Leave unavailable application version and build metadata as `null`.
2. Edit only the confirmed parameters at their formal default sources and update the affected checks. Ordinary preferences, measured Effective/Content/Viewport values, Inspector position, replay progress and business data are outside the proposals. With a Sidebar preference of `420` and a source default of `320`, an override of `480` proposes `320 → 480`. An explicit `320` still belongs in `overrides` even though `changes` omits it. Removing it would restore the preference of `420`.
3. Turn Developer Mode off and verify the normal rendering path at a size where responsive constraints allow the new target to take effect. Use an isolated profile or controlled test preferences to check source defaults because an ordinary Sidebar preference can take precedence. Check existing snapshot restoration separately with Developer Mode on. An old explicit override still wins there. Leave user preferences and snapshots intact and apply an earlier export only through an explicit Import.

### Connecting an existing parameter

1. Give a tunable parameter a stable ID and a named component owner. Define its consumer domain, display group, type, unit, range and step where applicable. Put its formal default in one owning definition. Workbench descriptors read `defaults` and `limits` from the [layout model](../frontend/ui/workspace-layout-model.js). ARRAY uses descriptor defaults in [visual parameter state](../frontend/ui/visual-debug-state.js). A missing override inherits the normal preference or source default. An explicit override equal to the source default still takes precedence over a user preference in Developer Mode. `null` is an explicit Auto value for dimensions and positions. Current ARRAY dimensions use positive CSS pixels, positions use normalized `{x, y}` coordinates in `[0, 1]`, and timing uses integer milliseconds with Total duration greater than Lift end.
2. Add the descriptor to the static `groups` in `visual-debug-state.js`. These groups supply `parameters` and the `definitions` lookup. Display grouping and dispatch have separate wiring. **ARRAY positions** uses the `arrayPositions` display group and the `array` consumer domain. If a new domain is needed, add a set in `subscribers` and update `resolve()`, `resolvedValue()`, dispatch in `publish()` and the Inspector's value binding and context handling. The [Inspector](../frontend/ui/developer-inspector.js) provides stepped numeric inputs, option selectors and color inputs. Dimensions and normalized positions are read-only outputs there and use the ARRAY handles for editing. The [renderer entry](../frontend/ui/index.html) loads the layout model and parameter state before consumers, and loads the Inspector after its component adapters.
3. Read `visualDebug.values(domain)` and subscribe with `visualDebug.subscribe(domain, callback)`. Treat the returned values as read-only. The component applies responsive constraints and updates its own CSS, layout or drawing. Route Inspector edits and direct developer controls through `visualDebug.update()`. Keep snapshots, history and exchange in the shared state. A discrete edit uses the default completion path of `update(patch)`.
4. For a continuous gesture, capture `owner = visualDebug.begin()`, preview with `visualDebug.update(patch, 'input', owner)` and end with `visualDebug.finish(ids, owner)`. Handle normal completion, cancellation, lost pointer capture and loss of the relevant context. Clear local gesture state, release capture and discard late events when the owner is no longer valid. Developer Mode changes also end pending edits. The shared operation groups linked values into one history entry. A `finish` notification can carry IDs with `changed: false` after earlier previews. Use the completion phase for expensive work that can wait.
5. Keep the unsubscribe function for subscriptions owned by a component that can unmount. On destruction, unsubscribe, remove listeners, disconnect observers, release pointer capture and cancel component-owned frames or previews. The current Workbench hosts, ARRAY and Inspector stay mounted for the renderer session. Inactive views and hidden panels release the interaction and observation resources they suspend and resume them when available. For example, the Inspector disconnects measurement observers, cancels its queued measurement frame and hides the outline while measurements are inactive. ARRAY handles follow Edit Layout and context availability even when the Inspector panel itself is hidden. Add observation, outlines, direct manipulation or replay where the component needs them.

#### Existing examples

- **Workbench Sidebar** reads `visualDebug.values('workbench')`. `resizeSidebar()` routes ordinary edits to `setSidebarPreference()` and Developer Mode edits to `update()`. Ordinary resizing persists on completion. The developer path takes an owner on pointer down and `finishResize()` settles the edit. Keyboard steps use the discrete path. `host.sync()` uses `measure()` to derive Effective width from the Preferred value and mounted bounds, then applies `--sidebar-width` locally. [Workbench host](../frontend/ui/workspace-layout.js) · [Layout model](../frontend/ui/workspace-layout-model.js)
- **ARRAY dimensions and positions** flow from the shared update path used by `arrayDebug` handles. The `array` subscriber checks `ids`, `phase` and `changed`. Size changes go through `resizeArray()` to apply CSS and Canvas bounds, keep the directory by default and request a frame via `wake()`. Position-only changes use `layoutArrayControls()` and `layoutRuler()` in Browse or `layoutJournalControls()` in Inspection. Shelf capacity waits for `finish` and a settled transition. These paths update the scene in place and retain the Reader. [ARRAY handles](../frontend/ui/array-debug.js) · [ARRAY renderer](../frontend/ui/app.js)
- **Inspection animation** accepts durations and panel shift through `applyInspectionTiming()` at a stable transition boundary. `startInspectionReplay()` finishes pending edits and captures the accepted Lift end, Total duration and Panel shift together. The temporary playhead feeds the existing drawing and panel phases. Journal and Paper identity are checked for invalidation, while the normal navigation and Reader owners keep their state. `stopInspectionReplay()` clears the playhead and interaction restriction, restores the settled visual state and schedules any needed repaint. Completion, Stop and loss of context converge on this path. [ARRAY renderer](../frontend/ui/app.js)

#### Principles for UI01–UI08

- Expose parameters with a concrete manual tuning use. Keep their stable IDs and formal defaults with the owning definitions. The appearance module owns the product preferences and design tokens used by Style. The Inspector references those definitions and layers Working Overrides over normal resolution. Theme values, Tokens and user presets have one owner each.
- Normal settings write user preferences. Inspector edits and direct developer gestures write Working Overrides. For a shared control, define both write paths and the value that resolves when Developer Mode is off. The appearance module resolves Style preferences beneath Inspector overrides.
- DOM, Canvas and animation share parameter validation, history and exchange. Components own their rendering and responsive constraints. Measurements are observations. Preserve local updates and on-demand frames, and keep Paper actions, task state, the Reader lifecycle and configuration drafts with their existing owners.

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
| Settings | Application/Data/Developer use one bounded column; System diagnostics open through the Tool Rail. Container rules adapt fields without globally stacking workspace columns. | File, Reset and credential operations retain their own previews/confirmation. |
| ARRAY | Canvas retains its own geometry, Inspection transitions and shared Reader lifecycle. Disable preference and the Index flyout's ARRAY entry remain. | Chromium fixtures cover restoration, normal-motion replay and reduced-motion skip. Visual judgment remains part of manual acceptance. |
| CSS/build | Window variables remain in shell rules; workspace dimensions stay local. The build bundles the retained LIST Reader controller. | Generated resources are rebuilt; the Discover animation retains its existing assets. |

## Verification boundaries

`electron/tests/workspace-layout.test.cjs` covers allocation, history, preference isolation, current-format snapshot restoration, saving, and host interactions. `electron/tests/visual-debug-exchange.test.cjs` checks the exchange format, read-only environment fields, strict validation and atomic application. `workspace-layout-dom.test.cjs` uses Electron/Chromium with temporary profiles and synthetic HTTP responses. It checks geometry, component outlines, Inspector editing and local file exchange, retained editor and Reader nodes, ARRAY restoration, and a synthetic Browser round trip. It also exercises continuous Inspection replay in a focused normal-motion scenario alongside the reduced-motion layout fixture. Build the UI before running the fixtures. Optional `ALLFOLD_LAYOUT_SCREENSHOTS=<directory>` saves local rendered fixtures outside the source artifacts.

Limited computer-use acceptance with synthetic data checked Index/Info, Journal selection across LIST/GRID, group filtering and Details collapse, Escape focus return, Service chooser cancellation, and empty synthetic Browser return. It did not establish native page Session behavior, pointer dragging, exact hover timing, touch or reliable independent scroll behavior.

### UI00 manual acceptance

Use an isolated app profile and a disposable Workspace that already contains an ARRAY Journal with a readable Paper and loaded artwork. Open one Workbench Sidebar, such as LIST Info. Check any subset relevant to the change. These steps use local records and visual state only.

1. With Developer Mode off, give the Sidebar an ordinary preferred width distinct from the source default so inheritance is visible. Note normal Sidebar and ARRAY geometry at a comfortable window size. Turn Developer Mode on. Open, move, collapse, hide and reopen the Inspector at that size and at 600 × 480. Verify its controls remain reachable and Content retains the same size while the panel moves, opens and closes.
2. Edit the Sidebar width with a continuous numeric input. In ARRAY, choose **Edit Layout** and drag a size or position handle through several values. Check that the target and presented geometry agree where space permits, and use Measurements and the component outline to compare actual bounds. Undo and redo each complete edit with one press. Try an arrow-key adjustment. Leave one ARRAY size on Auto, shrink the window and restore it. Preferred and Auto stay as set while Effective values follow the window.
3. Save a known working set as a checkpoint. In Workbench, choose **Defaults** and confirm the Sidebar shows the explicit source width. Choose **Inherit** and confirm it returns to the ordinary preference. **Revert** returns the saved set. Make another edit and **Export** without saving. Change a value, then **Import** that file, inspect the preview and choose **Apply Import**. The exported working set returns and remains unsaved.
4. Turn Developer Mode off and compare with the normal layout at the same window size as step 1. Turn it on again and verify in-session edits and Undo are still available. Reload without saving again. The saved checkpoint returns and history starts fresh.
5. In a settled Journal Inspection, scroll the Reader and run **Replay Inspection**. Finish an edit to **Lift end**, **Total duration** or **Panel shift** and replay again. Stop midway with **Stop Replay** or Escape, and hide the Inspector during another replay. Check that the same Journal, Paper and scroll position remain, with normal interaction restored. Repeat with reduced motion enabled and confirm continuous replay is skipped.

The fixtures establish synthetic layout and interaction evidence. Confirm pointer feel, keyboard navigation and the apparent lift, turn and panel movement on the actual app. Record any steps left unobserved.

### Other workspace checks

Select additional real-UI checks for affected behavior the fixtures cannot cover. Browser control, external accounts, real user-data edits and system PDF operations require separate task-specific authorization.

1. Real pointer hover across trigger/flyout boundaries, delayed dismissal, touch activation, Tab/Shift-Tab and Escape. Drag/keyboard-resize Sidebar at wide/narrow bounds; inspect clipping and focus with long Directory and Details content.
2. Real-data Group/Service/Label edits, destructive confirmations and Cover upload/crop/search. Isolated tests cover ordinary autosave, error/conflict recovery and assignment Undo; real covers and user data are outside those fixtures.
3. Native Browser pages and Session across Allfold return, tasks and dialog suspension; Login and Discover handoff, task-page association, subscription updates, Cancel and completion. Real publisher PDFs and OS default-app/file-manager effects remain separate acceptance; select only the affected [body workflow checks](body-downloads.md#scoped-manual-acceptance) for WF10.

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
Real captured registry writes, disk reopen and `GET /api/ui/workspace`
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
Paper revision. The Paper Store owns the Workspace's display records. LIST and
ARRAY keep derived membership, ordering, search and row indexes. Reader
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
ARRAY rows patch title/date text and date attributes in place, including REST
on the last Paper of a Journal. These rendered/synthetic results do not establish real
Provider/Session acceptance. The WF10 rendered fixture additionally checks
Download/progress without locking Reject/Run, same-UUID classification migration,
Reader scroll and remounting after returning. Public stream mechanism evidence
and qualified original DownloadItem adoption with its accepted cancellation risk
are documented in [body downloads](body-downloads.md); these are separate from
real-site acceptance.
See [Provider contracts](providers.md).
