# Architecture

Allfold is one desktop product: an Electron host, a Python application and a Web UI. Electron owns startup and shutdown; Python is not an independently supported Web service.

## Runtime data flow

```mermaid
flowchart LR
    UI[Web UI] -->|commands and snapshots over local HTTP| WEB[FastAPI adapters]
    WEB -->|business invalidations over WebSocket| UI
    WEB --> APP[Python application workflows]
    APP -->|BrowserGateway| BRIDGE[ElectronBridge]
    BRIDGE <-->|authenticated WebSocket| MAIN[Electron Main]
    UI -->|restricted Preload| MAIN
    MAIN --> BROWSER[Native browser and Session]
    APP --> DATA[SQLite Paper database and configuration]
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
| `frontend/ui/` | Workspace, Workflows, Library, Style and Settings UI, source assets and notices |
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
independent of the Workspace collection registry. WoS retains the parent Run's
exact workflow/task loan across Query and Export. Its final
`release_workflow_pages` request follows native settlement, including
cancellation or input loss. Shutdown stops admission and drains Run and its
native stage, Login, Covers and the Workspace host before closing shared resources.

The application uses the local Journal Registry for Library snapshots. Explicit identity lookup can use online OpenAlex after a successful local miss. WoS export parsing continues to reuse safe file-reading helpers.

Paper native requests release their temporary pages/items before Main sends the
terminal DTO. Their Python owners await that actual terminal and do not send a
second workflow-loan release; only WoS retains a loan across requests. Main sends
Paper results before final diagnostic I/O, and Python does not duplicate those
terminal logs on its receive loop.

FastAPI composes these implementations. Workspace UUIDs and captured Paper eligibility belong to the application; HTTP accepts UUIDs and Workspace identity rather than arbitrary paths. Provider normalization uses shared identifiers rather than application workflow helpers.

## Business state subscriptions

The Python process owns a bounded invalidation publisher shared by its workers,
request handlers and authenticated native callbacks. State owners publish at the
actual change. Foreground execution publishes cancellation requests, business
terminal state and confirmed resource release independently. Run and WoS
publish worker progress and Browser activity. Login publishes Service changes,
page invalidation and Session Reset. Cover publishes task and asset occupancy
and identifies the Journal when an image or crop is saved. Accepted configuration,
maintenance, native availability and visible History changes publish from
their corresponding owners. History completion runs separately from foreground
settlement. Paper transactions hand off the committed ID set from the bound
library. The Workspace Registry and Host publish live Paper and shared
availability invalidations at their own state changes.

Each authorized connection owns a bounded set of pending invalidations. Repeated
changes for a domain and resource merge, and producers share one scheduled
wakeup for the event loop. Overflow requires a snapshot resync. A transport
sequence is a delivery watermark. Gaps from merging are normal. The stream
identifier is process-local, and the context changes when the accepted
Workspace changes or Reset invalidates it. Both are separate from database UUIDs,
Paper revisions, task authority and the History reset generation.

One connection per renderer page authenticates before the first subscription
snapshot. A shared cache reads only affected domains, coalesces concurrent
invalidations and reads again when changes arrive during a request. Context and
connection changes fence old responses. Mutations report their command outcomes
and request confirmation through the shared snapshot path. Reconnection
bootstraps again, restores current state and leaves task, Session and command
lifetimes under their existing owners. History can defer reads while hidden.
Run elapsed time and inactivity use snapshot timestamps and a local display
clock. Run, Login, Cover, Settings Run availability and History use this path
for routine state updates.

Coordinator and Host snapshots own transient task and admission facts. Accepted
configuration owns next Run inputs, the saved Service directory and the
configuration observed by subscriptions. The Workspace's last result, managed
cover assets and bounded History remain in their existing stores. The renderer
refreshes a Journal cover locally and coalesces full Workspace sync for context
and structural changes. The Paper Store holds one canonical display record per
Workspace Paper, with derived membership and presentation indexes. It receives
complete snapshots, bounded ID reads and command projections. Full reads cover
initialization, explicit Sync, context or structural changes, reconnect and
overflow. Ordinary progress, field changes and Run discoveries use affected IDs.
The [Paper HTTP contract](http.md#workspace-paper-reads) defines version checks,
command receipts and repeated invalidations. The [safety guide](safety.md)
describes authority and resource boundaries.

## Browser Service associations

Python snapshots saved Journals and Access Services for each invocation. The bridge
carries canonical configuration scope, configuration revision and User State
revision alongside the saved Service ID. ISSN/eISSN matching assigns complete
Papers to Journals and Services; source names do not confer membership. These
snapshots describe the captured association. Prepare uses the captured institution
entry, authentication authorization and selected Service. The host tracks access
changes separately from configuration/User State revisions. WoS keeps the parent
Run input snapshot and the actual Query→Export Document binding.

Login starts the first selected available CARSI Service and waits for its final
result. Its saved UUID anchors preparation and business access. Each Service
prepares through the selected WAYFless URL from SQLite or its own CARSI Portal
flow. Portal search, detail and Visit establish the local target. Both entry
paths use the shared page readiness checks. Manual Visit is explicit.

Main applies a short shared delay immediately before new Service entry
navigation, after page admission and cooldown. Once the first Service is ready,
successive entries use uniform 0–1 second gaps and may remain active together.
BrowserRuntime coalesces in-progress recovery by Service and resumes the affected
business step within its parent deadline. Query and Export retain the actual
results Document and native download ownership across the WoS workflow.

Browser Runtime reopens one stable disk-backed business Session on launch.
[Session storage and ownership](browser-session.md)

PDF discovery separates qualified rules, exact-target source facts and a
result-driven P1–P5 coordinator. Run and necessary API responses project reusable
OpenAlex/Crossref facts before bibliography normalization; the existing increment
path persists them in SQLite. Collection reads page clues without following PDF
candidates. PDF-only refresh lets Download reuse the coordinator without reopening
completed metadata collection. [Source rules](pdf-source-discovery.md) own platform
applicability and research evidence; [body downloads](body-downloads.md) owns public
Session/original-response transfer, files, local operations and the accepted native
cancellation limit. Download captures the saved Service inputs at admission and
binds them to the operation that uses the context; its parent retains Workspace/Paper/attempt authority
while independent candidates use the normal Session.

[One Session event owner](browser-session.md) composes native hooks for Browser,
identity, Covers, WoS and body transfer. Request association, shared cooldown and
actual item settlement belong there; physical page admission/retention belongs to
[Browser pages](browser-pages.md). Rules do not install independent native listeners.

Keep/Import/Enrich have no product HTTP/IPC or native dispatch path. Zotero Local
API, attachment writes and full Translator assembly are retired. Setup no longer
fetches translation-only sources; ignored vendor checkouts stay untouched and
retained adaptations keep their [third-party notices](third-party.md).

## History and diagnostics

Python coordinators publish bounded business history independently of their
Workspace result snapshots. The unified Run exposes selected-source counts, statistics, issues and retrieval observations through `RunFacts`; its Integrated snapshot uses v6. Old Integrated v4/v5 reads return unsupported and require a new Run, without migration or Reset. Legacy WoS snapshots remain untouched and are not reconstructed into unified results. Electron and Python write separately owned, rotating
JSONL under a common configuration scope and startup runtime ID. Explicit workflow,
task and request identities link native observations with coordinator-confirmed
results. Page association snapshots are descriptive evidence, never browser or
credential authority. A versioned data-only schema validates producer events and
independently filters exports; neither arbitrary log messages nor raw exceptions
enter this store.

The Web adapter exposes recent history, local diagnostic ZIP export and guarded
Logs Reset. Reset coordinates the native writer, preserves existing Workspace
safety checks and marks surviving history when Workspace is reset. See
[logging](logging.md) for storage limits, field meanings and evidence boundaries.

`bindTaskPage` and explicit `navigate(..., {tab})` control task targets. `select` presents a page in the main-window Browser pane; task navigation and WoS handoff do not select tabs. Background creation does not select even the first page, open Browser or focus a webpage. Task pages remain available for explicit manual login or inspection until their owner finishes; only explicit bounded access contexts survive completion. Service associations confer no document, task or institution-credential authority. Page/frame identity, task signals, navigation recovery and native-save settlement remain separate checks.

## Configuration editing

One configuration controller owns the saved revisions and ordinary drafts across
Workflows, Library and Settings. A shared scheduler serializes safe field patches;
responses acknowledge the submitted snapshot without replacing later edits.
Server-side admission coordinates writes with task starts, retaining the existing
Compare-and-Write and Workspace lock protections. Ordinary edits can save while
Run is active, and its already captured input continues through collection
handoff. `WorkspaceTaskHost` compares candidates with its accepted in-memory
configuration, which is updated at settings writes, Reload and independent task
admission. Settings queries project saved state without accepting changes.
Subscription and reconnect observations preserve unsaved ordinary, Workspace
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
Its business workspaces are Workspace, Workflows, Library, Style and Settings.
Workflows keeps Login and Discover in one scrollable view. Each is a focus destination for commands and error recovery.
Browser, Quick Open and History are shared header tools. Quick Open reads the current
local Paper, Journal, saved Service and native tab projections, dispatching each
selection to its owning controller. It ranks names by fuzzy match, with exact
substring matches in existing details and keywords also eligible. It retains
the best eight per source, ranks them together, and preserves the selected
source and object ID on refresh. A `>` prefix searches the full command registry.
Browser fills Workbench Content while the business surface retains its state.
The address toolbar and left navigation rail occupy trusted DOM space outside
the native webpage rectangle.

Workspace, Library, Browser and Settings share a presentation controller for their
mounted rails, Sidebars and Content. Hosts retain per-side expansion and content
with one resolved Docked or Overlay mode. Workflows and Style mount Content
without Sidebars. Width targets and rendered bounds stay separate. Library
shares one configuration draft across ARRAY, GRID and Journal File. Workspace owns
the mounted Reader and the Paper commands in its Info Sidebar. See [workspace layout](workspace-layout.md)
for ownership, preference and acceptance details.

The renderer initializes appearance before the business and visual consumers. The top-level Style page writes the appearance module’s ordinary preferences. That module owns eight built-in palettes, the two CUSTOM source branches, four font roles, type sizes, independent ARRAY and Inspection scales, Frost and ARRAY case. Named presets capture the ordinary palette, mode and case combinations, including any CUSTOM palette colours and case recipe. Developer selections take precedence in Developer Mode. The current OS mode selects the palette branch when System is active. CSS and Canvas consume the same result. A font or abstract size change reflows the mounted Reader.

On the first load of a main-window page session, the startup entry reads UI Preferences and effective Appearance. A session marker covers playback and pre-skipped launches across renderer reloads. When playback is enabled, the entry opens a skippable modal before importing the 2D scene. A single animation-frame clock advances from 1.76 to 21.92. Workspace loads underneath and continues to own its static loading, ready and error states. Finishing or dismissing the modal releases the scene and its clock. Settings stores the startup skip flag separately from Appearance and the Run fullscreen preference.

Workspace and Run initialize from Paper state independently of Library. Library lists followed Journals, including Journals without Papers. ARRAY draws the shelves and Inspection in the central Canvas. GRID and shelves project the filtered Journal array into the same ordered logical Groups. GRID owns its DOM sections and viewport geometry. A GRID drop repositions one Journal in the full Library draft and adopts the target Group in one autosave edit. GRID and Journal File use the same cover crop in original image coordinates. A Journal selection updates File and the active layout. Collection and classification changes update the affected directory and layout projections. ARRAY loads 60 Inspection frames during its lift. A worker colours WHITE artwork for CUSTOM in memory. The bounded Hero and shelf cache is keyed by validated recipe and asset revision. Each stage retries failures in the affected view.

The Developer Inspector is a renderer-only floating panel. Visual parameter state
loads before the layout consumers and resolves normal preferences and session overrides
through shared validation. ARRAY owns its Canvas geometry and timing parameters.
Workbench owns mounted host geometry. The Inspector reads actual layout and observes
component bounds while retaining its own position and visibility. Library Inspection replay uses
the same drawing phases with a temporary visual playhead. The playhead uses the current Journal and only affects the Library scene.

BrowserRuntime owns physical pages, task associations and their shared Session. Browser Presentation owns attaching, showing, hiding, sizing and explicitly focusing a selected WebContentsView on the main window. The trusted renderer reports its measured webpage body in CSS pixels through a restricted, sequenced IPC. Main converts with the host's actual Zoom Factor to Electron logical pixels, independently of display DPR, and validates sender, main frame, command, Page ID and rectangle against the host content bounds. Docked Tabs change the measured webpage rectangle. Covering Overlays, the Inspector, popovers and modal dialogs suspend display while the Page and its operations keep their owners. Fullscreen task surfaces can be suspended for explicit Browser interaction and resumed without restarting their player or changing task state.

One Tabs Sidebar groups Page IDs under CARSI, a scoped saved Service, or Other.
A Service group is keyed by scope ID and saved Service ID; saved names supply
labels. Unassigned and shared pages use explicit roles and recorded provenance.
The directory uses the shared layout controller for width, activation and keyboard navigation.
Grouping grants no task, document or authentication authority.

Fullscreen task presentation is a local UI preference. Paper links such as `/?paper=<uuid>` enter Workspace and reveal the Paper in its current state, adjusting the source filter when it hides the target. An absent or invisible Paper produces a missing-target message. Login and Discover keep their existing coordinators. Discover captures its display preference at start. Login retains their progress and controls in Workflows independently of Browser visibility.

## Resources and third-party code

The UI build copies sources into Python's ignored static delivery tree. Served UI URLs and API endpoints do not depend on the editable source directory.

Electron package metadata and scripts remain at the package root. `src/shared/paths.cjs` resolves project, native UI, Preload and native UI locations. Existing official vendor checkouts stay pristine in ignored directories. They are
not setup/build inputs after translation-only Runtime retirement. See
[third-party sources](third-party.md).

## Data ownership

Local YAML owns monitor settings and explicit Registry and cover paths. The private `.allfold/user-data.sqlite` owns the Library collection of followed Journals, Groups, Labels, direct Access Services and default Service assignments, scoped by the canonical configuration path. New scopes start empty. Research Scope import and Library editing use the existing configuration write coordination.

Each Library snapshot enriches the accepted collection with reliable local
Registry matches and reports lookup errors alongside the available details.
Cover Assets validates the manifest once per snapshot and checks each referenced
image against its recorded digest before returning its crop and revision.

The Workspace projection reads only minimal source identities from that configuration. The [SQLite Paper database](paper-library.md) owns stable UUID/direct
identities, explicit primary identity, metadata, exclusions and one optional body
association at `Workspace/papers.sqlite`. HTTP handlers and workers open separate
thread-confined connections. Read-only uninitialized views create nothing; Run
performs explicit initialization. Current-attempt, branch and body-output facts
are bounded. Writes use schema v5 and transactionally advance valid v4 and
supported v3 databases, preserving content and unknown historical body
provenance. Corrupt, retired and unknown formats fail without replacement.

The Workspace revision identifies a durable Paper snapshot. The Library revision guards concurrent changes to the configured Journal collection. Paper revisions order durable
content for the same ID, and process-local observation order tracks the live
projection independently. WriteToken remains captured asynchronous eligibility,
with separate abstract generation.
Reject persists exclusion before exact-Paper cancellation outside write locks;
restoration cannot revive old work. Clearing metadata waits for actual cleanup.
See [identity](paper-identity.md) and [Workspace runtime](collection-runtime.md).

The bundled `carsi-catalog.sqlite` holds CARSI products, default entry templates,
stopped products and public entry evidence. The process loads its read-only
directory once, keyed by exact `production`. Prepare and passive recovery
substitute active institution values when building a Service entry. UserState
owns saved Service UUIDs and Journal associations. The Journal Resolver queries
GOKB on demand and matches complete Journal → TIPP → Platform evidence against
the directory. A unique reliable result proposes a Service through the ordinary
choice path. The import Confirm writes its already verified plan.

The bundled CARSI catalog and Journal Registry are independent static data.
The read-only Registry retains OpenAlex Sources, raw titles, aliases, ISSN-L and all valid ISSN relationships. Saved Journal keys and the two configured identifier columns own the Provider query scope.
Within the project, configurations in subdirectories use the same application
data directory. Their canonical paths identify separate user scopes. The Paper
library belongs to its Workspace. Browser handles and scheduler queues are
transient. Paper SQLite owns collection qualification and branch completion.
UI delivery files are rebuilt from frontend sources.

[Safety](safety.md) states the cross-module invariants. Types, parsers and validators in code define fields and interfaces; [development](development.md) defines preparation and verification. Historical plans and investigations are not current implementation authority.

## Foreground Run and Paper collection

The Python application process owns Provider cooldowns across clients, keyed by
actual HTTP origin and authentication context. Short-lived clients retain active
cooldowns until they expire or the process exits. Application-owned pacing is
injected into current Run and independent attempt clients;
request/response caches and mutable client state remain operation-local.

Provider adapters emit operation-local `ProviderWorkEvidence`; canonicalization groups
explicit strong identities and selects missing metadata in a fixed order.
`RunCoordinator` owns admission and calls `run_integrated()` for every Run.
Selected PubMed, WoS and OpenAlex journal Discovery overlap under the parent
slot and workflow identity. PubMed batches ESearch History/EFetch. OpenAlex
merges native source-ISSN filters. Verified API pages and native WoS batches
feed DOI targets into shared exact Work lookup. Provider clients share
operation-local capability caches, in-flight full Work details and host pacing.
A bounded queue coalesces DOI inputs while sources remain active and drains the
final short batch after every producer settles. Work responses enrich discovered
roots. Formal PubMed identity remains separate from a merged Work’s potentially
preprint PMID. The native WoS stage uses the parent's configuration, Workspace
and cancellation signal. It returns source facts to the parent, which owns
Paper writes, the latest result and History.

After Discovery and Work lookup settle, Run deduplicates and excludes saved Papers
including Rejected. Necessary batched PubMed article-ID lookup confirms missing
direct formal PMIDs before first creation. Original responses retain qualifying
formal bibliography, dates, abstracts and source facts. Ordinary missing fields
never schedule a generic Completion request. Retained client/lookup/batch/binding
helpers share operation-local evidence indexes. The indexes retain input positions
so each expansion follows the original record order and repeated observations
still reach the Collection plan.
Native publication-date filters determine its range; subsequent evidence never
rejudges inclusion. Run and its derived Collection plans use captured business
input, including Journal ISSN scope/Service allocation and request contact.
The selected WoS Service remains captured through the native stage. Network
work checks in-process authorization, cancellation and deadline. Run captures
saved UUIDs, exclusion, metadata presence and write tokens at startup. Discovery,
Work queue and admission checks independently look up the current candidate keys
and the saved aliases of matched Papers. Before a possible PubMed DOI lookup,
Run captures the narrow saved identity view needed to check newly returned IDs
at the original observation point. The read transaction ends before the request.
Existing full matches preserve their metadata and acquire any new verified direct
aliases. Excluded matches stop avoidable follow-up
work; a cleared unexcluded placeholder can be rebuilt only from a real Run hit,
using its existing UUID. Final short transactions recheck identity conflicts and
captured Workspace/database eligibility. Run snapshots/logs use repository UUIDs,
not temporary Provider IDs or Markdown paths. `ProductionCollectionService`
composes the entire stable `document` and `necessary-api` plan. Registry admission
atomically creates/matches base metadata and queued qualification with original
tokens; registration runs outside the Run commit boundary. A matched complete
`not_started` Paper is admitted on this actual hit, independently of unknown-only
helper suppression. Active work is reused, normal completion never reopens, and
failed/cancelled work requires explicit retry.

Run finishes after all base results are registered or explicitly failed and its
own queries/native Futures/clients/snapshot have ended. Workspace owns transferred
tasks and cancellation independently, allowing another foreground Run. Source Run
IDs are diagnostic labels; cancelling Run B does not cancel A or Papers already
handed over by B. History/Last Run describe only foreground retrieval, identity,
created/matched/excluded and admission outcomes; background writes do not change
those results or their completion time.

The internal necessary-query service has a separate request planner. Ordinary
abstract, author and event-date gaps do not create requests. It consumes verified
capability-labelled facts, resolves explicit identity/Preprint relationships and
queries known native version families with execution-owned clients. Formal
increments and independent Preprint proof are separate; a new `first_public_at`
is offered only after all applicable relationship/native work and every known
family settle successfully. Production plans explicitly declare Providers,
records, complete/partial capability facts and required purposes. They transfer
immutable evidence, never Run clients/caches or replay callbacks. Base metadata
cannot seal partial native proof; truly complete foreground proof may be reused.

Ordinary dates are independent normalized month/day sets. Bibliographic
publication date retains its explicit source. Preprint evidence preserves version
families, verified first-version proof and unresolved relations; it never becomes
a formal direct identity or an ordinary date solely through association. Reader
and Info display these new library projections without old event/source columns
or active Enrich buttons. Production collection uses Document and necessary API
branches. Info's standalone query is retired; saved proof and read-only historical
results remain. See [Providers](providers.md#preprint-evidence).

## Workspace collection runtime

FastAPI composes one `WorkspaceTaskHost`, its shared Provider pacing/factory and
the current Workspace registry. Run, Login batches and Cover search compose the
same foreground execution mechanism for identity, worker startup, rollback,
cancellation and completion. The Host registers their exact cancellation and
wait targets. Login can register before the Paper database exists, with separately
registered Service operations. Run retains the slot used by Logs Reset. Each owner
determines when its actual resources have settled. Workspace switching/Reset
first reserves admission,
revokes the old lifecycle and drains outside short configuration/Paper/SQLite
locks, then revalidates the save/deletion target. Ordinary input edits do not stop
independent collection; sensitive access changes drain only affected scopes.
Application shutdown joins owned work before closing the common factory, while
the authenticated bridge continues to deliver native resource terminal results.

The Workspace-owned `WorkspaceRegistry` has an immutable Workspace UUID,
path/inode identity and lifecycle ID. Reliable identity create/match/rebuild and
queued collection admission commit together before registration. Parent and leaf
schedulers permit independent Paper and same-Paper branch execution. Each leaf
owns its thread-confined repository, client/cache scope and native identity.

One Paper gate coordinates collection, body work and destructive
local actions. Run cancellation does not cancel transferred Paper tasks; reader
selection has no ownership effect. Startup marks interrupted attempts without
queue/network replay. Retry retains successful branch facts and checks only the
original Paper lifetime and failed attempt at admission. Necessary API work binds
each Provider's already captured credential when used; revocation of an active
Provider request group leaves independent sources running.
Finished work releases occupancy even when terminal storage or diagnostics fail.
The application assembles the shared Paper response from read-only SQLite facts
and finite runtime observations. The registry matches attempts to the same
physical library and keeps real occupancy independent of write qualification.
Run separately projects current execution and result, accepted Workspace history
and next accepted inputs. Run and Cover report business terminal state before
an unconfirmed native release can reopen admission. Run and Settings read the
same renderer Run snapshot.
See [runtime interfaces](collection-runtime.md).

## Physical Browser resource lifetime

One Session-wide `PageBudget` jointly admits global and trusted Service/public
capacity before native page creation. Task execution, retained access resources
and user ownership are separate; actual WebContents destruction and native-item
cleanup return slots. WoS keeps an exact workflow/Document loan between native operations. Main waits physical cleanup before the
shared Session event entry is disposed. See [page counts, retention and live
configuration](browser-pages.md), including user-page bounds and rollback.
