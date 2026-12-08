# Architecture

Allfold is one desktop product: an Electron host, a Python application and a
Web UI. Electron owns startup and shutdown; the supported deployment runs
Python under Electron. This guide describes the current
implementation and ownership boundaries; evolve them with the product and
update the affected documentation. Preserve the applicable product contracts
and [data and execution safety](safety.md) invariants.

## Runtime data flow

```mermaid
flowchart LR
    UI[Web UI] -->|commands and snapshots over local HTTP| WEB[FastAPI adapters]
    WEB -->|business invalidations over WebSocket| UI
    MCP[Local MCP client] -->|Streamable HTTP| WEB
    WEB --> APP[Python application workflows]
    APP -->|BrowserGateway| BRIDGE[ElectronBridge]
    BRIDGE <-->|authenticated WebSocket| MAIN[Electron Main]
    UI -->|restricted Preload| MAIN
    MAIN --> BROWSER[Native browser and Session]
    APP --> DATA[SQLite Repository and application configuration]
    APP --> PROVIDERS[Provider adapters]
```

Main starts one Python process on the loopback origin at port 18767. The
renderer uses HTTP for commands, snapshots and explicit refresh. Its shared
business WebSocket carries invalidations from Python. The separately
authenticated ElectronBridge WebSocket carries native execution, progress,
cancellation, results, resource release and Solver submessages. Restricted
preload IPC connects the trusted renderer to native UI and Browser controls.
Remote pages have no Node or host IPC capabilities.

## Ownership

| Source | Responsibility |
| --- | --- |
| `frontend/ui/` | Workspace, Library, Browser and Settings UI, source assets and notices |
| `src/allfold/application/` | Use cases, guarded operations and process-local workflow coordination |
| `src/allfold/providers/` | Provider retrieval, queries and source-specific formats |
| `src/allfold/persistence/` | Production SQLite Paper storage and projections, safe file operations, Registry and local state |
| `src/allfold/integrations/` | Credential and Pydoll adapters |
| `src/allfold/web/` | HTTP adaptation, display formatting, validation, composition and renderer/native WebSocket transports |
| `src/allfold/http_client.py` | Shared synchronous Python HTTP client, proxy parsing, bypass rules and per-request transport routing; independent of Chromium Session |
| `electron/src/main.cjs` | Application lifecycle, trusted IPC and native dispatch |
| `electron/src/browser/` | Native pages, main-window presentation, document identity, navigation and shared Session |
| `electron/src/auth/` | Task-scoped institution authentication and credentials |
| `electron/src/workflows/` | Login, Service preparation, Covers and WoS native page operations |
| `electron/src/preload/`, `native-ui/` | Restricted capabilities and local native-window UI |

Models, configuration definitions, identifiers and query primitives remain shared
Python modules. Application code uses `BrowserGateway` for native admission,
resource settlement, execution and exact workflow/task cancellation.
`ElectronBridge` implements that interface. Each request ID owns its operation
context, progress, cancellation, page claims and terminal result.
`BrowserTaskLock` admits shared saved-Service use while keeping overlapping
controls and exact physical Page claims exclusive. Browser admission is
independent of the Repository task registry. WoS retains the explicit operation's
exact workflow/task loan across Query and Export. Its final
`release_workflow_pages` request follows native settlement, including
cancellation or input loss. Shutdown stops admission and drains Login, Covers and the Repository task host before closing shared resources.

The application uses the local Source Registry for Library metadata. The full OpenAlex directory supports explicit lookup by title, alias, Source ID and ISSN. A successful local miss permits online OpenAlex lookup. Journal verification and Research Scope use Journal candidates and explicit ISSN ranges. WoS export parsing continues to reuse safe file-reading helpers.

Paper native requests release their temporary pages/items before Main sends the
terminal DTO. Their Python owners await that actual terminal and do not send a
second workflow-loan release; only WoS retains a loan across requests. Main sends
Paper results before final diagnostic I/O, and Python does not duplicate those
terminal logs on its receive loop.

FastAPI composes the application. Research mutations name the target Workspace UUID. Shared operations use Repository and Paper UUIDs instead of arbitrary paths. Provider normalization uses shared identifiers rather than application workflow helpers.

Research MCP starts Search and shares local Research Read and Workspace
controls with the renderer HTTP adapters. Search work registers a foreground
owner in the Repository task host. Searches that produce Paper records or
relation facts commit evidence and History in short transactions. Concept
Lookup and aggregations return directly. MCP's ASGI transport runs in the
FastAPI lifespan. The renderer tracks Search History and Workspace resources
through business invalidations. See [Research Search](research.md).

Conference Keyword Search scopes OpenAlex Works by configured conference
Sources. Targeted Exact Lookup and Metadata Completion can verify a
PMLR Location against the issuer's article and proceedings evidence before
Repository admission or version matching. The saved publisher record carries
the exact Body candidate into the existing discovery and transfer workflow.

## Business state subscriptions

The Python process owns a bounded invalidation publisher shared by its workers,
request handlers and authenticated native callbacks. Login publishes Service
changes and Session Reset. Cover tasks and asset saves report their affected
Journal. Accepted configuration, maintenance, native availability and task
History publish from their owners. Repository transactions identify committed
Paper and Research Workspace resources independently. The task Host publishes
live Paper and shared availability at the corresponding change.

Each authorized connection owns a bounded set of pending invalidations. Repeated
changes for a domain and resource merge, and producers share one scheduled
wakeup for the event loop. Overflow requires a snapshot resync. A transport
sequence is a delivery watermark. Gaps from merging are normal. The stream
identifier is process-local, and the context changes when the accepted
Repository path changes. Both are separate from database UUIDs,
Paper revisions, task authority and the History reset generation.

One connection per renderer page authenticates before the first subscription
snapshot. A shared cache reads only affected domains, coalesces concurrent
invalidations and reads again when changes arrive during a request. Context and
connection changes fence old responses. Mutations report their command outcomes
and request confirmation through the shared snapshot path. Reconnection
bootstraps again, restores current state and leaves task, Session and command
lifetimes under their existing owners. History can defer reads while hidden.
Login, Cover, Settings, Workspace and History refresh from their own invalidations.

The accepted configuration owns the global Service and Library directory.
The Paper Store holds one canonical display record per Repository Paper. The
Workspace projection filters membership IDs independently. Repository
snapshots, bounded ID reads and command projections update shared content.
Paper commits and task observations use affected IDs. Context advance,
reconnect and overflow recover from current snapshots.
The [Paper HTTP contract](http.md#workspace-paper-reads) defines version checks,
command receipts and repeated invalidations. The [safety guide](safety.md)
describes authority and resource boundaries.

Research Note reads and saves use the Research Service for both MCP and HTTP.
The Repository owns Markdown, revision checks and the per-Repository key for
authenticating exact prior reads. Merge candidates are computed from the
captured texts after the SQLite transaction. Notes use the owning Workspace or
Paper invalidation. The desktop editor keeps a draft and its exact Base while
delivering newer snapshots through the read view. [Research Notes](research.md#research-notes).

## Browser Service associations

Python snapshots saved Journals and Access Services for each invocation. The bridge
carries canonical configuration scope, configuration revision and User State
revision alongside the saved Service ID. Paper access requires actual ISSN/eISSN
evidence and excludes a carrier when accepted Source IDs conflict. The Paper
Store indexes the resulting candidate Service IDs for scoped invalidations,
including candidates when the tasks have no unique Service. These
snapshots describe the captured association. Prepare uses the captured institution
entry, authentication authorization and selected Service. The host tracks access
changes separately from configuration/User State revisions. WoS keeps the captured
application access and the actual Query→Export Document binding.

When changing source associations, search scope or Service eligibility, use the
applicable [Library Sources regressions](../tests/test_library_sources.py) for
alternate ISSNs or eISSNs of the same Source and for a shared ISSN or eISSN with
conflicting verified Source IDs. Check the affected Paper association, default
or explicit search scope, and Service eligibility against their existing contracts.

Settings Access and MCP submit selected saved Service UUIDs to the same Login
workflow and read its current state. Prepare belongs to the application
configuration. A selection with CARSI Services starts with its first available
CARSI entry and waits for its final result. CARSI uses the selected WAYFless
URL from SQLite or the Portal search, detail and Visit flow. A Direct Service
opens its saved URL. Both use the shared page readiness checks. Business tasks
can open the applicable entry on demand and qualify their own live Documents.

Main paces Direct and CARSI entry navigation after page admission and cooldown.
After the first entry, successive entries use uniform 0–1 second gaps and may
remain active together.
BrowserRuntime coalesces in-progress recovery by Service and resumes the affected
business step within its parent deadline. Query and Export retain the actual
results Document and native download ownership across the WoS workflow.

Browser Runtime reopens one stable disk-backed business Session on launch.
[Session storage and ownership](browser-session.md)

PDF discovery separates qualified rules, exact-target source facts and a
result-driven P1–P5 coordinator. The Provider normalizers project reusable
OpenAlex/Crossref facts before bibliography normalization. Formal Paper admission
and qualified metadata increments can persist them in SQLite. Web Completion reads page clues without following PDF
candidates. PDF-only refresh lets Download reuse the coordinator without reopening
completed Metadata Completion. [Source rules](pdf-source-discovery.md) own platform
applicability and research evidence; [body downloads](body-downloads.md) owns public
Session/original-response transfer, files, local operations and the accepted native
cancellation limit. Download captures the saved Service inputs at admission and
binds them to the operation that uses the context; its parent retains Workspace/Paper/attempt authority
while independent candidates use the normal Session.

[One Session event owner](browser-session.md) composes native hooks for Browser,
identity, Covers, WoS and body transfer. Request association, shared cooldown and
actual item settlement belong there; physical page admission/retention belongs to
[Browser pages](browser-pages.md). Rules do not install independent native listeners.

## Task History and diagnostics

Python coordinators publish bounded business task history. Electron and Python
write separately owned rotating JSONL with a common configuration scope and
startup runtime ID. Workflow, task and request identities link native and Python
observations. Page association snapshots are descriptive evidence. A versioned
data-only schema validates events and filters exports.

The Web adapter exposes recent Task History, local diagnostic ZIP export and
guarded Logs Reset. Workspace Search History stays in the Repository. See
[logging](logging.md) for storage, privacy and limits.

`bindTaskPage` and explicit `navigate(..., {tab})` control task targets. `select` presents a page in the main-window Browser pane; task navigation and WoS handoff do not select tabs. Background creation does not select even the first page, open Browser or focus a webpage. Task pages remain available for explicit manual login or inspection until their owner finishes; only explicit bounded access contexts survive completion. Service associations confer no document, task or institution-credential authority. Page/frame identity, task signals, navigation recovery and native-save settlement remain separate checks.

## Configuration editing

Settings owns global drafts and Library Sources owns source and Service
configuration. The autosave scheduler serializes safe field patches. Responses
acknowledge the submitted snapshot while preserving later edits.
Server-side admission coordinates writes with task starts, retaining the existing
Compare-and-Write and managed-root lock protections. Ordinary writes preserve task inputs already captured. `WorkspaceTaskHost` compares candidates with its accepted in-memory
configuration, which is updated at settings writes, Reload and independent task
admission. Settings queries project saved state without accepting changes.
Subscription and reconnect observations preserve unsaved ordinary, Repository Path
and credential fields alongside the submitted patch and later edits. A matching
save acknowledgment and its invalidation share one saved baseline. A different
accepted revision stays subject to existing conflict and reconciliation before
drafts can be submitted against it. Import Preview and Cover Crop retain their
own editor state.
Journal resolution and draft validation finish before taking write admission.
A validated change invalidates affected Service, Provider or authentication
authorizations under short admission. Exact owners cancel and drain outside that
boundary. Actual retained-Page destruction releases the matching Python handle.
Failed or partial writes are reconciled against valid persisted state.
Provider secrets, CARSI credentials and high-impact operations use explicit
submission rather than ordinary autosave. CARSI mutations settle through the
authenticated native bridge and compare encrypted-store revisions. Preflight checks
the draft and encrypted-store revision before the host revokes authority. The
native pause stays active through the confirmed write and settlement. The bridge wait
runs outside the configuration write lock. Cover assets commit under the short
configuration/asset guards and compares its target Journal, asset-tree identity and
exact target cover record/image, preserving unrelated edits while refusing replaced
Journal or cover assets.

## Workbench and task presentation

The main Window contains Chrome, a flexible Workbench Content region and Status.
Its main destinations are Workspace, Library, Browser and Settings. Settings
Access owns Login, Prepare and Institution configuration. Quick Open reads the
current local Paper, Source, saved Service and native tab projections and dispatches
selections to their owning controllers. It ranks names by fuzzy match, with exact
substring matches in existing details and keywords also eligible. It retains
the best eight per source, ranks them together, and preserves the selected
source and object ID on refresh. A `>` prefix searches the full command registry.
Browser fills Workbench Content while the business surface retains its state.
The address toolbar and left navigation rail occupy trusted DOM space outside
the native webpage rectangle.

Workspace, Library, Browser and Settings share a presentation controller for their
mounted rails, Sidebars and Content. Hosts retain per-side expansion and content
with one resolved Docked or Overlay mode. Width targets and rendered bounds stay
separate. ARRAY, GRID and Source File share source selection. One mounted Paper
Index, Reader and Info Sidebar serves Workspace and Library Papers. See
[workspace layout](workspace-layout.md) for ownership, preference and acceptance details.

The renderer initializes appearance before the business and visual consumers. Settings Appearance writes the appearance module's ordinary preferences. That module owns eight built-in palettes, the two CUSTOM source branches, four font roles, type sizes, independent ARRAY and Inspection scales, Frost and ARRAY case. Named presets capture the ordinary palette, mode and case combinations, including any CUSTOM palette colours and case recipe. Developer selections take precedence in Developer Mode. The current OS mode selects the palette branch when System is active. CSS and Canvas consume the same result. A font or abstract size change reflows the mounted Reader.

On the first load of a main-window page session, the startup entry reads UI Preferences and effective Appearance. A session marker covers playback and pre-skipped launches across renderer reloads. When playback is enabled, the entry opens a skippable modal before importing the 2D scene. A single animation-frame clock advances from 1.76 to 21.92. Workspace loads underneath and continues to own its static loading, ready and error states. Finishing or dismissing the modal releases the scene and its clock. Settings stores the startup skip flag separately from Appearance.

Workspace initializes from Research Workspace and Repository snapshots
independently of Library. Library Sources projects configured sources, actual
Paper sources and built-in platforms, using the same identity and associations
as Library Papers. ARRAY draws shelves and Inspection in the central Canvas.
GRID owns its DOM sections and viewport geometry. Both derive their source
groups from Service. GRID and Source File use the same cover crop in original
image coordinates. ARRAY loads 60 Inspection frames during its lift. A worker
colours WHITE artwork for CUSTOM in memory. The bounded Hero and shelf cache
uses the validated recipe and asset revision. Each stage retries failures in
the affected view.

The Developer Inspector is a renderer-only floating panel. Visual parameter state
loads before the layout consumers and resolves normal preferences and session overrides
through shared validation. ARRAY owns its Canvas geometry and timing parameters.
Workbench owns mounted host geometry. The Inspector reads actual layout and observes
component bounds while retaining its own position and visibility. Library Inspection replay uses
the same drawing phases with a temporary visual playhead. The playhead uses the current Journal and only affects the Library scene.

BrowserRuntime owns physical pages, task associations and their shared Session. Browser Presentation owns attaching, showing, hiding, sizing and explicitly focusing a selected WebContentsView on the main window. The trusted renderer reports its measured webpage body in CSS pixels through a restricted, sequenced IPC. Main converts with the host's actual Zoom Factor to Electron logical pixels, independently of display DPR, and validates sender, main frame, command, Page ID and rectangle against the host content bounds. Docked Tabs change the measured webpage rectangle. Covering Overlays, the Inspector, popovers and modal dialogs suspend display while the Page and its operations keep their owners. Returning from Browser keeps the current business view and task state.

One Tabs Sidebar groups Page IDs under CARSI, a scoped saved Service, or Other.
A Service group is keyed by scope ID and saved Service ID; saved names supply
labels. Unassigned and shared pages use explicit roles and recorded provenance.
The directory uses the shared layout controller for width, activation and keyboard navigation.
Grouping grants no task, document or authentication authority.

Quick Open locates a Paper in the current Workspace or Library Papers and leaves
the selected Workspace intact. Source File opens Library Papers in the source's
actual scope. An absent Paper produces a missing-target message. Login retains
task progress in Settings Access while Browser presents the native page.

## Resources and third-party code

The UI build copies sources into Python's ignored static delivery tree. Served UI URLs and API endpoints do not depend on the editable source directory.

Electron package metadata and scripts remain at the package root.
`src/shared/paths.cjs` resolves project, preload and native UI locations.
Build inputs and third-party adaptations are documented in
[third-party sources](third-party.md).

## Data ownership

| Scope | Owner |
| --- | --- |
| Repository | Accepted storage root, SQLite lifecycle and shared Paper identities |
| Research Workspace | Topic, vocabulary, memberships, exclusions, Staging and Search History |
| Paper | Bibliography, research relations, identity, metadata completion and body history |
| Material | Original file identity, source version facts and generation for its current result |
| Application | Library, Registry, Provider configuration and pacing, Access Services, authentication and Browser Session |
| Renderer | Workspace selection, filtering, reading position, layout and preferences |

Formal admission matches direct identities and writes membership atomically.
Active and Removed Workspaces retain Papers through their formal memberships.
Staging can refer to an existing shared record. Permanent deletion clears that
link while preserving the Staging record. See
[Repository data](paper-library.md) and [Paper identity](paper-identity.md).

The canonical configuration path still selects one authoritative Library scope.
Research Workspace identity is absent from provider, credential, Library and
Access Service resource selectors. Source configuration supplies the default
journal search range and applicable access mappings. Removing it clears that
mapping while keeping shared Papers and their actual source evidence.

## Shared task authority

One application host owns Repository tasks and their immutable captures,
attempts, cancellations, progress and actual resource settlement. Paper
metadata writes and original publication check their captured Repository and
Paper authority. Body association records a durable acquisition fact.
Confirmation of a missing original updates current availability while retaining
that fact. Research Workspace deletion, exclusion and selection leave shared
tasks free to finish under their original authority.

Material association records pending processing for each PDF. The task host
owns a serial local subprocess queue. Each child reads a pinned original and
writes its own staging group. Main verifies the child's actual end, exact
original and output objects before associating a result. [Document Processing](document-processing.md)

A genuine storage path change drains the affected host binding before advancing
the renderer's Repository context. Provider credentials, authentication,
Access Service and Browser changes keep their existing targeted cancellation
and drain scopes. Startup settles interrupted attempts without replay.
See [safety](safety.md) and [body downloads](body-downloads.md).

## Physical Browser resource lifetime

One Session-wide `PageBudget` jointly admits global and trusted Service/public
capacity before native page creation. Task execution, retained access resources
and user ownership are separate; actual WebContents destruction and native-item
cleanup return slots. WoS keeps an exact workflow/Document loan between native operations. Main waits physical cleanup before the
shared Session event entry is disposed. See [page counts, retention and live
configuration](browser-pages.md), including user-page bounds and rollback.
