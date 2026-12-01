# Workspace layout

Window Chrome and Status reserve space outside Workbench Content. A mounted host lays out the components that exist in that view.

| Workspace | Left rail and Sidebar | Content | Right Sidebar and rail |
| --- | --- | --- | --- |
| Workspace | Paper states and Index | Paper Reader | Paper Info and fixed Action Bar |
| Library | Layout controls and Group, Service and Label directory | ARRAY, ROOM and GRID | Journal File |
| Browser | New page and grouped Tabs | Address toolbar and native webpage | — |
| Settings | Application, Data and Developer navigation | Settings fields | System and Diagnostics |
| Workflows | — | Login and Discover in one scroll area | — |
| Style | — | ARRAY CASE, ROOM CASE, COLOUR SCHEME, DISPLAY and PRESETS | — |

## Ownership and sizes

The [layout model](../frontend/ui/workspace-layout-model.js) defines the Workbench targets. The [controller](../frontend/ui/workspace-layout.js) owns expansion, active panel and resize gestures for each mounted host. Business controllers keep the same selections, form instances and Reader throughout layout changes.

| Parameter | Source default and range |
| --- | --- |
| `railWidth` | 48 px, allowed 36–72 px |
| `flyoutPreferredWidth` | Left Sidebar, 280 px, allowed 220–480 px |
| `sidebarPreferredWidth` | Right Sidebar, 320 px, allowed 260–560 px |
| `sidebarMode` | Docked. The Inspector can set Docked or Overlay globally. |

The two modes share expansion and width targets. An expanded Docked Sidebar consumes layout space on its side. Folding it restores that space to Content. An Overlay covers part of Content and leaves its rectangle intact. Only present rails occupy space. Resize and host zoom affect actual geometry while keeping the chosen mode and targets. The Reader restores its visible Abstract position by source character when a width change rewraps the text. GRID sizes its covers to its measured scroll viewport. ARRAY and ROOM measure that container and size their Canvas at device pixel ratio. Allfold starts in a 1440 × 920 window.

## Interaction and preferences

- The left Sidebar starts open on pages with a directory. Right tools start folded. Activate a trigger to toggle its current panel or switch to another panel on the same side. Directory arrow keys move focus. Enter and Space activate buttons. Each open panel also has a close button.
- In Overlay, a pointer click outside a panel and its triggers closes that panel and leaves focus with the destination. The Inspector and its launcher keep the current Sidebars available while editing layout. An unhandled Escape closes the focused or most recently opened Overlay and returns focus to its trigger. Modal interfaces and internal controls can consume Escape first.
- Docked expansion follows its triggers and close button. Selecting a Paper, Journal, category or Browser Page updates business content. An open Info or Journal File panel shows an empty state when selection is cleared. Directory rows accept Journal drops to assign a Group or Service. Group ordering stays in the directory.
- Leaving a view hides its host and retains Docked expansion in the Renderer session. Open Overlays can close on departure. Turning Developer Mode off returns to Docked and keeps the session working set.
- Drag the inside edge of either Sidebar, or focus its separator and use the arrow keys, Home and End. Ordinary edits save the corresponding width independently. Developer gestures change the matching working override. Ending or interrupting the gesture settles the edit.

## Library GRID

GRID shows each filtered Journal once in its configured Group, followed by Ungrouped. Section counts reflect the current filter. All sections use the same columns and square crop. Hover or focus a cover to identify the Journal. GRID DENSITY selects a target of 12, 24 (default), 48 or 80 covers per viewport. Group headings and short rows affect the actual count. Large and Standard include captions. Compact includes them when space allows, and Dense reserves the space for covers. Density is a local Appearance preference independent of presets.

With focus on a cover, Left and Right select adjacent Journals. Up and Down follow the displayed rows across Group boundaries. Page Up and Page Down move about one viewport. Home and End select the first and last filtered Journals. Enter and Space select the focused Journal for Journal File.

Drag a cover to the leading or trailing edge of a target to insert the Journal at that position in the full Library order. The target supplies the Group, including Ungrouped. Other Journals retain their relative order, including those hidden by a filter. Group and position autosave together. ARRAY and ROOM use that same order within their shelves. The Library Undo button reverses the most recent valid position or assignment edit. A change that invalidates its expected Journal order or classification discards that Undo.

## Journal File and Paper Reader

Select a Journal in ARRAY, ROOM or GRID to inspect the same File. A shelf can position its cursor before a Journal is selected. File stays empty in that case and when a filter removes the selected Journal. Its title and identifiers precede the cover and registry profile. Organization edits use the Library draft and autosave. Remove Journal unfollows the Journal and preserves its Papers, cover assets and registered Groups and Labels. Crop opens the original image. File, GRID and Inspection display the saved square crop or the centered square when no crop is saved.

In Workspace, the Reader scrolls the title, authors, Journal or Conference, ordinary dates, independent Preprint date and abstract together. The column is centered, capped at 720 CSS pixels and leaves 24 CSS pixels of horizontal padding on each side of the Reader. In Developer Mode the Inspector can adjust the cap and padding. A missing abstract reads **Unknown**. Collection status and retry eligibility remain visible in Info.

Open **Info** to read the publication date, indexed terms, identifiers, source records and Preprint evidence. The **Paper Action Bar** stays below the scrolling evidence. It provides the position in the filtered Index, Previous and Next, Paper and PDF actions, collection and download feedback, and eligible Retry and Cancel controls. Selection and progress updates keep the Reader mounted. Closing Info gives its space back to the Reader in Docked mode. Reopen it from the same rail.

## Appearance

**Style** has its own top-level navigation and Quick Open command. Each group shows its own preview near the controls. Cards preview on hover or keyboard focus and apply on activation. Use Right Arrow from a card to reach Retry when its preview fails. The renderer saves ordinary choices locally.

- **ARRAY CASE** offers 11 built-in cases and CUSTOM. WHITE is the default. Activate CUSTOM to edit and preview a base colour, an accent colour and a pattern. Apply commits the recipe after its Hero and shelf images are ready. Switching cases keeps the Journal selection. A failed stage can be retried in place.
- **ROOM CASE** offers FROST, GLASS, WHITE and BLACKOUT. FROST is the default. **ROOM light** appears for WHITE and BLACKOUT, each of which remembers its light. WHITE starts at TOP LIGHT and BLACKOUT at WARM KEY. Previews and the scene use the effective Light or Dark mode.
- **COLOUR SCHEME** offers eight built-in palettes plus CUSTOM. CUSTOM records the background, foreground and accent of both Light and Dark, and derives the other semantic colours from them.
- **DISPLAY** starts with Geist Mono for the interface, Source Sans 3 for reading, Frost on and Follow system motion. System Sans uses the platform stack. Interface text, abstract text, ARRAY scale and Inspection scale each default to 100%. Abstract size applies to paragraphs and subsection headings independently of interface text size. ARRAY and Inspection zoom respect pane space. Turning Frost off makes the cases and covers clear while distance fading continues.
- **PRESETS** saves the ordinary palette, mode, ARRAY case and ROOM case and light. A CUSTOM colour scheme captures both sets of source colours. A CUSTOM ARRAY case captures its recipe at the time of saving. Built-in combinations keep the current mode. Presets saved before ROOM and built-in combinations keep the current ROOM preferences. Restoring the default applies CLASSIC Light, WHITE in ARRAY and FROST in ROOM. Fonts, text sizes, zoom, Frost, motion and layout preferences remain independent.

**System** resolves light or dark as the OS changes. **Reduce motion** and the OS reduced-motion preference both settle active transitions. Discover progress and elapsed time continue while visual motion is reduced.

The Header wordmark, startup Intro wordmark and ordinary welcome text use the bundled Source Sans 3 at weight 700, independently of the interface and reading font preferences.

## Library shelves and Inspection

ARRAY and ROOM lay out the current Group, Service or Label filter results in Library Group order. A Group joins the current shelf when it fits. An underfilled shelf can take a prefix of the next Group. The rest of a long Group is split evenly across as few shelves as possible. By default the physical shelves hold 10–30 slots. ARRAY rails extend to the minimum length while cases appear only for Journals.

### ARRAY

The ordinary scene starts at 37% of the center pane and 87 CSS px from its bottom. A central pane more than twice as wide as it is tall spreads the visible shelves horizontally. The shelf range uses the available space, scale and longest physical shelf. Selection scrolls within its rail as needed. In a wide scene it keeps the current range when possible and keeps the trailing range filled at the end.

Hover outlines the case under the pointer and lifts it and nearby cases. Click a visible case on any shelf to select its Journal in Journal File. Click the selected case again, press Enter on the Canvas, or use **Inspect** to open the Inspection. The ruler selects within a shelf. Up and Down step through its Journals and Left and Right turn shelves while the Canvas has focus. A vertical wheel or trackpad gesture steps Journals and a horizontal gesture turns shelves.

Inspection starts with a 180 ms lift and a 420 ms turn by default. If its frames are still loading, the case holds its lifted pose and resumes when they arrive. Reduced motion shows the front pose when the frames are available. Retry and Return remain available during a failed load. Escape or **Return to ARRAY** brings the same Journal back to its shelf.

### ROOM

The scene fills the central Content area. Its camera projects cases onto the
pre-rendered room. Shelves move under the selected Journal and nearby cases
rise with the selection and pointer. FROST and GLASS use distance levels.
WHITE and BLACKOUT blend nearby lighting samples. Frost affects the clarity
of unselected covers.

Left and Right step through Journals and Up and Down move between shelves.
Horizontal scrolling and Shift + wheel move between shelves. The ruler and
vertical wheel select along a shelf. Empty cases participate in hover and
occlusion. A click past either end of a Journal shelf selects its first or
last Journal. The same rule applies to backfill at the position of a shelf
outside the visible Journal range. Fill beyond the catalogue leaves the
selection intact.

Click the selected Journal, use **Inspect**, or press Enter to start a 180 ms
Press followed by a 220 ms Fade into the scene's front image. The case holds
its pressed pose if the front image is delayed. Retry and Return remain
available if it fails. With reduced motion, the settled Inspection appears
as soon as the front is available. Return reverses the sequence. Switching
layouts ends Inspection and retains the valid Journal selection in Journal File.

## Developer Inspector

Enable **Developer Mode** in Settings and use **Inspector** in the header. The panel floats over the workspace. Drag its title bar, collapse individual groups or the whole panel, or hide it and reopen it from the same button. The panel retains its session position and collapsed groups. The Inspector works in Browser and suspends the native View when its visible rectangle covers the webpage. Foreground fullscreen Run and modal dialogs temporarily hide the Inspector. ARRAY handles and Library Replay follow the active context and artwork readiness.

- Workbench Layout includes Sidebar mode and both preferred widths. These parameters stay available in ARRAY while artwork loads. Resizing a Sidebar in Developer Mode changes its override, including during **Preview**.
- **Shelf capacity** sets the common ARRAY and ROOM slot limits once the input finishes and Inspection settles. ARRAY fields show geometry, timing and positions. **Edit Layout** exposes pointer handles and arrow-key adjustments. Automatic size and position fields show **Auto**. Positions stay normalized to their containers.
- GRID fields control cover gap, horizontal inset and section gap. GRID density also accepts an Appearance override with Inherit.
- ROOM fields cover material and its available light, wave height and radii, lifts, and Press and Fade durations. Inspection accepts timing changes at a settled transition boundary. Scene metadata supplies camera and lighting geometry.
- Appearance fields share Style’s palette, case, mode, font, size, zoom and motion definitions. The visible color controls edit the resolved palette and mode. For example, `appearance.palette.classic.dark.bg` affects only CLASSIC Dark. Ordinary settings continue saving while a developer override is active. Inherit resumes the current ordinary preference.
- Save, Revert, Defaults and file exchange cover the full set of defined parameters, including groups outside the current view. Paper Developer Tools retain their independent entry and permissions.

Normal rendering resolves source defaults with the user's appearance and Sidebar preferences. Developer Mode adds the session's sparse working overrides. Closing the panel or turning off Developer Mode keeps those overrides in memory. Only the last successful snapshot initializes the next session. Workbench reads preferred sizes and the resolved mode. Measurements report the resulting DOM bounds.

**Undo** and **Redo** act on a single drag, numeric edit, keyboard step or Inspector value action at a time. A drag or numeric edit previews the accepted value as it changes. Ending or interrupting the edit records its final value together with any linked changes. A new value operation after Undo replaces the Redo branch. The bounded history lasts through panel collapse, workspace navigation and Developer Mode changes in the same Renderer session. Reloading starts a fresh history.

**Save** writes the working overrides to the version 2 `allfold.developer-snapshot` local record and keeps history available. **Revert** restores the last successful snapshot. **Defaults** sets explicit source defaults, including ARRAY's automatic dimensions and positions. **Inherit** clears selected overrides and resumes their inherited values. Revert, Defaults, Inherit and confirmed Import can be undone. The unsaved indicator compares the working overrides with the last successful snapshot. Storage failures leave working values and the successful baseline available.

The left and right ordinary width preferences are stored separately from developer overrides in `allfold.workbench-layout`. A fresh working set inherits ordinary preferences and source defaults. Window geometry, Inspector presentation, business data and ordinary appearance choices stay outside the snapshot and its undo history.

### Measurements and component bounds

Open **Measurements** to read the Renderer viewport and the current Content area in CSS pixels. Device pixel ratio comes from `devicePixelRatio`. The visual viewport scale is `visualViewport.scale` when available. Electron host zoom is a separate value used by Browser Presentation. Reader reports the actual reading column width. The Journal File viewport and Paper Action Bar report their visible bounds in the corresponding workspace. Library Content is the shared central container. GRID reports the scroll viewport, target density, columns, cover side and number of at least partially visible covers. Canvas reports its CSS size and draws at device pixel ratio. ARRAY reports composition, resolved case scale, origin, shelf and case offsets, and the visible range at rest. ROOM reports the active scene, asset mode, cover-fit scale and visible Journal and empty case counts.

Workbench measurements show each existing rail and Sidebar. An expanded Sidebar reports its displayed width and a folded Sidebar reports **Closed**. Pages with no Sidebar still report their Content rectangle. In **Edit Layout**, the component selector highlights visible rails, Sidebars, Content or ARRAY controls in the active host. Bounds use viewport-relative CSS pixels. Scroll overflow reports content beyond the scroll box. **Preview** clears the outline. Measuring and highlighting leave overrides, layout and pointer input intact.

### Replaying a Journal Inspection

Enter a Journal from ARRAY or ROOM Browse and wait for Inspection to settle. Choose **Replay Inspection** to show the current Journal returning to its shelf and moving back into Inspection. Replay uses the active scene and the normal drawing phases. The Inspector and workspace navigation remain available during playback. The File continues to show the selected Journal.

To compare adjustments, edit ARRAY **Lift end** or **Total duration**, or ROOM **Press duration** or **Fade duration**, then replay the same Journal. **Stop Replay** returns immediately to the settled Journal Inspection. Changes to layout, assets or visual parameters, hiding the Inspector, an overlay or loss of the current Journal end playback. When reduced motion is enabled the Inspector reports that continuous playback is skipped. Replay and Stop leave the working set, history and saved snapshot untouched.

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
3. Turn Developer Mode off and verify the normal rendering path at a standard desktop size. Use an isolated profile or controlled test preferences to check source defaults because an ordinary Sidebar preference can take precedence. Check existing snapshot restoration separately with Developer Mode on. An old explicit override still wins there. Leave user preferences and snapshots intact and apply an earlier export only through an explicit Import.

### Connecting an existing parameter

1. Give a tunable parameter a stable ID and a named component owner. Define its consumer domain, display group, type, unit, range and step where applicable. Put its formal default in one owning definition. Workbench descriptors read `defaults`, `limits` and the Sidebar mode choices from the [layout model](../frontend/ui/workspace-layout-model.js). ARRAY uses descriptor defaults in [visual parameter state](../frontend/ui/visual-debug-state.js). A missing override inherits the normal preference or source default. An explicit override equal to the source default still takes precedence over a user preference in Developer Mode. `null` is an explicit Auto value for dimensions and positions. Current ARRAY dimensions use a positive height in CSS pixels, positions use normalized `{x, y}` coordinates in `[0, 1]`, and timing uses integer milliseconds with Total duration greater than Lift end.
2. Add the descriptor to the static `groups` in `visual-debug-state.js`. These groups supply `parameters` and the `definitions` lookup. Display grouping and dispatch have separate wiring. **ARRAY positions** uses the `arrayPositions` display group and the `array` consumer domain. If a new domain is needed, add a set in `subscribers` and update `resolve()`, `resolvedValue()`, dispatch in `publish()` and the Inspector's value binding and context handling. The [Inspector](../frontend/ui/developer-inspector.js) provides stepped numeric inputs, option selectors and color inputs. Dimensions and normalized positions are read-only outputs there and use the ARRAY handles for editing. The [renderer entry](../frontend/ui/index.html) loads the layout model and parameter state before consumers, and loads the Inspector after its component adapters.
3. Read `visualDebug.values(domain)` and subscribe with `visualDebug.subscribe(domain, callback)`. Treat the returned values as read-only. The component applies responsive constraints and updates its own CSS, layout or drawing. Route Inspector edits and direct developer controls through `visualDebug.update()`. Keep snapshots, history and exchange in the shared state. A discrete edit uses the default completion path of `update(patch)`.
4. For a continuous gesture, capture `owner = visualDebug.begin()`, preview with `visualDebug.update(patch, 'input', owner)` and end with `visualDebug.finish(ids, owner)`. Handle normal completion, cancellation, lost pointer capture and loss of the relevant context. Clear local gesture state, release capture and discard late events when the owner is no longer valid. Developer Mode changes also end pending edits. The shared operation groups linked values into one history entry. A `finish` notification can carry IDs with `changed: false` after earlier previews. Use the completion phase for expensive work that can wait.
5. Keep the unsubscribe function for subscriptions owned by a component that can unmount. On destruction, unsubscribe, remove listeners, disconnect observers, release pointer capture and cancel component-owned frames or previews. The current Workbench hosts, ARRAY and Inspector stay mounted for the renderer session. Inactive views and hidden panels release the interaction and observation resources they suspend and resume them when available. For example, the Inspector disconnects measurement observers, cancels its queued measurement frame and hides the outline while measurements are inactive. ARRAY handles follow Edit Layout, Inspector visibility and the active Library context. Add observation, outlines, direct manipulation or replay where the component needs them.

#### Existing examples

- **Workbench Sidebar** reads `visualDebug.values('workbench')`. Both separators use the same resize handler and resolve one width each. The handler sends ordinary edits to `setSidebarPreference()` and developer edits to `update()`. CSS uses these targets for layout. Inspector reads resulting sizes from the active DOM. [Workbench host](../frontend/ui/workspace-layout.js) · [Layout model](../frontend/ui/workspace-layout-model.js)
- **ARRAY geometry, height and positions** use the same parameter update path. The renderer observes the actual Library Content container and applies Canvas dimensions at its device pixel ratio. Position-only changes update the relevant Browse or Inspection controls. Slot limits wait for a finished edit and a settled transition. [ARRAY handles](../frontend/ui/array-debug.js) · [ARRAY renderer](../frontend/ui/library-array.js)
- **Inspection animation** accepts Lift end and Total duration at a stable transition boundary. Replay finishes pending edits, captures the accepted values and feeds a temporary playhead to the drawing phase. Stop, completion and loss of the selected Journal clear the playhead and restore interaction. [ARRAY renderer](../frontend/ui/library-array.js)

#### Principles for UI01–UI08

- Expose parameters with a concrete manual tuning use. Keep their stable IDs and formal defaults with the owning definitions. The appearance module owns the product preferences and design tokens used by Style. The Inspector references those definitions and layers Working Overrides over normal resolution. Theme values, Tokens and user presets have one owner each.
- Normal settings write user preferences. Inspector edits and direct developer gestures write Working Overrides. For a shared control, define both write paths and the value that resolves when Developer Mode is off. The appearance module resolves Style preferences beneath Inspector overrides.
- DOM, Canvas and animation share parameter validation, history and exchange. Components own their rendering and responsive constraints. Measurements are observations. Preserve local updates and on-demand frames, and keep Paper actions, task state, the Reader lifecycle and configuration drafts with their existing owners.

## Workspace ownership and retained boundaries

Workspace reads and edits the [SQLite Paper database](paper-library.md).
Candidate, Downloaded and Trash each list Papers in state order across the selected source filter.
The source selector at the top of Index applies to the Index, Reader and Previous / Next. Up and Down on an Index row move focus. Enter or Space opens the focused Paper. The Reader retains its native scrolling and selection. Identity-only rows show their reliable IDs.
Ordinary updates retain valid selection, filter and reading position.
Download acceptance releases the short request lock; it does not hold
`decisionPending` for the transfer. Collection, Download and cleanup changes
arrive through [business subscriptions](http.md#workspace-paper-reads) and
bounded reads into one Paper Store. Task progress belongs to the matching
attempt. Candidate→Downloaded retains the same UUID/Reader and moves to its real
classification. The Reader stays mounted when pages change. Counts follow current body/metadata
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
| Workflows | Login and Discover remain mounted in one scroll area. Quick Open and Open Login focus the corresponding section. Institution and credential controls live in Login. Discover keeps global inputs, Run, results and the selected Provider's details in view order. Fullscreen Run can minimize into its inline status. | Synthetic checks cover task handoff, editing during active Run, save and credential boundaries. |
| Browser | Docked Tabs resize the webpage area beneath the toolbar. Overlapping Overlay Tabs, Inspector and trusted popovers suspend native display along with modal dialogs. The same Page resumes after coverage clears. | Loopback fixtures check identity, coverage, input, focus, resize and host zoom. |
| Settings | Application, Data and Developer switch through the left rail. System and Diagnostics use the right Sidebar. | File and Reset operations retain their previews and confirmation. |
| Library | ARRAY, ROOM and GRID use one filtered Journal catalogue and one Journal File. The Canvas follows the central container. Journal Inspection can open a Journal without Papers. | Chromium fixtures cover shared selection, ROOM lights and assets, normal Replay and reduced motion. |
| CSS/build | Window variables remain in shell rules and workspace dimensions stay local. The build bundles the LIST Reader controller and the standalone startup Intro. | The fullscreen Run uses its packaged opening, idle loop and poster. |

## Verification boundaries

`electron/tests/workspace-layout.test.cjs` covers typed modes, history, width preference isolation and snapshot restoration. `electron/tests/visual-debug-exchange.test.cjs` checks the exchange format, read-only environment fields, strict validation and atomic application. `workspace-layout-dom.test.cjs` uses Electron/Chromium with temporary profiles and synthetic HTTP responses. It checks geometry, component outlines, Inspector editing and local file exchange, retained editor and Reader nodes, independent Library and Workspace updates, and a synthetic Browser round trip. It also exercises continuous Inspection replay in a focused normal-motion scenario alongside the reduced-motion layout fixture. Build the UI before running the fixtures. Optional `ALLFOLD_LAYOUT_SCREENSHOTS=<directory>` saves local rendered fixtures outside the source artifacts.

`electron/tests/array-scene.test.cjs` covers ordered allocation and wide viewport limits. The Library and Style Chromium fixtures cover cross-shelf clicks in both compositions, idle lift while a frame is delayed, and generated CUSTOM artwork in Browse and Inspection. The Style fixture checks buffer alpha and representative masked pixels, staging failure and retry, preset restore and profile reload.

`electron/tests/room-scene.test.cjs` checks ROOM projection, face fit,
distance levels, lighting interpolation and the complete asset matrix. The
ROOM Chromium fixture exercises representative lights, resource failure and
retry, shared selection, Inspector edits and Press/Fade Replay. For desktop
review, use a disposable profile with cover artwork. Compare FROST or GLASS
with two lights of WHITE or BLACKOUT, switch Light/Dark, resize a Sidebar,
and check hover, real and empty case hits, Inspection Return and Replay.

For a visual check at a standard desktop size, use an isolated profile with Papers across Candidate, Downloaded and Trash and a followed Journal without Papers. Visit the three Paper states, apply each source filter and click a non-first Index row. Check that ARRAY and GRID show the same filtered Journals and Journal File. Inspect the zero-Paper Journal, compare Light and Dark and both scale controls, and confirm that **Return** restores the shelf.

### UI00 manual acceptance

Use an isolated app profile, a followed Journal with cover artwork and a disposable Workspace with sample Papers. Open Info in Workspace or Journal File in Library.

1. With Developer Mode off, give the Sidebar an ordinary preferred width distinct from the source default so inheritance is visible. Note normal Sidebar and ARRAY geometry at a comfortable window size. Turn Developer Mode on. Open, move, collapse, hide and reopen the Inspector. Check that Content retains the same bounds as the Inspector moves, opens and closes. Toggle Sidebar mode with both sides expanded.
2. Edit the Sidebar width with a continuous numeric input. In ARRAY, choose **Edit Layout** and drag a size or position handle through several values. Check that the target and presented geometry agree where space permits, and use Measurements and the component outline to compare actual bounds. Undo and redo each complete edit with one press. Try an arrow-key adjustment. Leave one ARRAY size on Auto, shrink the window and restore it. Preferred and Auto stay as set while Effective values follow the window.
3. Save a known working set as a checkpoint. In Workbench, choose **Defaults** and confirm the Sidebar shows the explicit source width. Choose **Inherit** and confirm it returns to the ordinary preference. **Revert** returns the saved set. Make another edit and **Export** without saving. Change a value, then **Import** that file, inspect the preview and choose **Apply Import**. The exported working set returns and remains unsaved.
4. Turn Developer Mode off and compare with the normal layout at the same window size as step 1. Turn it on again and verify in-session edits and Undo are still available. Reload without saving again. The saved checkpoint returns and history starts fresh.
5. In Library, open a settled Journal Inspection and run **Replay Inspection**. Edit **Lift end** or **Total duration** and replay again. Stop midway with **Stop Replay** or Escape. Hide the Inspector during another replay. Check that the Journal selection and File persist and normal interaction resumes. Enable reduced motion and confirm continuous replay is skipped.

The fixtures establish synthetic layout and interaction evidence. Confirm pointer feel, keyboard navigation and the apparent lift, turn and panel movement on the actual app. Record any steps left unobserved.

### Other workspace checks

Select additional real-UI checks for affected behavior the fixtures cannot cover. Browser control, external accounts, real user-data edits and system PDF operations require separate task-specific authorization.

1. Activate both Sidebars with the pointer and keyboard. Check outside dismissal and Escape in Overlay and edit both widths. Switch between Workspace, Library, Workflows and Style and observe focus and retained state.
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
  actual viewport bounds with Docked Tabs, resize, zoom, loading, long messages,
  host reload, trusted overlays and background updates while a tab button has focus.
- `browser-workspaces-dom.fixture.cjs` loads the built UI with synthetic APIs.
  It checks the five navigation entries, keyboard Quick Open for local records
  and commands, CARSI/Service/Other groups, collapse and focus, Inspector and
  Overlay coverage, Search/History suspension, and Discover task-page handoff.
The shipped Browser fixture checks both macOS scrollbar preferences in isolated processes. Run the fixtures serially after building the UI.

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

Library manages followed Journals. Reader shows the bibliographic source,
authors, ordinary date set and independent verified Preprint date. Info holds the
bibliographic publication date, reliable identities, source provenance and Preprint
version-family proof. No Received/Accepted/Published columns or Enrich question buttons remain.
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
provides a real scroll check alongside the existing resize and Sidebar assertions.
The wrapper uses disposable profiles, libraries and output files and deletes
them afterward. It adds no HTTP payload fields, UI controls or HTML rendering.

Run result fixtures retain selected-source counts, failures and WoS batch/date
hints. WF08 keeps foreground busy/Last Run separate from continuing Paper work.
Collection status and single-Paper Retry use the shared Reader and server
qualification.
Shared maintenance and access changes refresh command availability at the same
Paper revision. The Paper Store owns the Workspace's display records. Workspace derives membership, ordering, search and the Index. Reader
resolves its selection by ID. Background updates patch the affected rows and
fields while retaining selection, scroll anchors, filters, Sidebar expansion, text
selection and editor drafts. Progress updates leave unchanged abstract nodes
and unrelated Paper rows in place. A successful field-save acknowledgement
can settle its editor even if a newer projection has already arrived; its older
Paper projection still cannot overwrite that newer state. Normal completed/empty
work stops loading. Queued/running labels take precedence over conservative
resource occupancy; terminal cleanup still disables Retry. Idle developer field
tools refresh their editable snapshot after Abstract/Authors/Date changes, while
open drafts and pending saves retain their captured revision until they settle.
Candidate title or date updates change Index labels and order. Library stays available after the last Candidate for a Journal is processed. These rendered/synthetic results do not establish real
Provider/Session acceptance. The WF10 rendered fixture additionally checks
Download/progress without locking Reject/Run, same-UUID classification change and retained Reader scroll. Public stream mechanism evidence
and qualified original DownloadItem adoption with its accepted cancellation risk
are documented in [body downloads](body-downloads.md); these are separate from
real-site acceptance.
See [Provider contracts](providers.md).
