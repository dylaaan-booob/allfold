# Python HTTP and proxies

Project-owned synchronous HTTPX callers use `allfold.http_client.create_http_client`.
It returns an owned `httpx.Client`. Use `with` or close it after the operation.
Timeouts, redirects, streaming, request errors and Provider retry/pacing logic stay
with HTTPX and the caller. Each client owns its direct/proxy connection pools and
snapshots its configuration at creation. It changes neither `os.environ` nor user
network settings. A failed proxy request never falls back to direct access.

## Configuration

The default `proxy_policy="environment"` reads `urllib.request.getproxies()` once.
This preserves standard-library environment precedence: lowercase overrides
uppercase, including empty lowercase values; CGI ignores uppercase `HTTP_PROXY`.
It also preserves the macOS system-proxy fallback when no environment map is
available. HTTP and HTTPS use their scheme-specific proxy, then `ALL_PROXY`, then
the macOS system SOCKS proxy, then direct access if none is configured. The system
SOCKS fallback is only initialized when a scheme would otherwise lack a proxy.
CPython's `socks` entry uses an `http://` address wrapper; it is normalized to
SOCKS5 without changing the endpoint or credentials. Scheme-less HTTP/HTTPS/ALL
proxy addresses mean HTTP.

HTTPX handles HTTP/HTTPS proxies and CONNECT. SOCKS5/SOCKS5H require HTTPX's optional
`socksio` dependency, absent from the current lock. Missing SOCKS support and
invalid proxy addresses produce explicit, credential-free configuration errors.
No new dependency, proxy UI, PAC evaluator or proxy discovery service is added.

`NO_PROXY`/`no_proxy` is a comma-separated list:

| Rule | Bypass behavior |
| --- | --- |
| `example.com` or `*example.com` | Domain itself and dot-delimited subdomains |
| `.example.com` or `*.example.com` | Subdomains only, preserving HTTPX semantics |
| `localhost` | Exact host only, preserving HTTPX semantics |
| IPv4, IPv6, `[IPv6]` | Exact address, including equivalent IPv6 spellings |
| `192.168.0.0/16`, `fe80::/10`, `[fc00::]/7` | IP literals inside the network; no DNS lookup for domain targets |
| `host:8080`, `[::1]:8080` | Host rule restricted to the target port (including default 80/443) |
| `http://example.com`, `https://example.com:443` | Exact host and optional port restricted to that scheme; `all://` accepts either scheme; explicit wildcards retain their domain meaning |
| `*` | All targets; `*:443` restricts this to one port |

Names are case-insensitive, IDNA-aware and accept a trailing DNS dot. URL-style
rules may end in a single `/`. Malformed entries (including paths, credentials,
invalid prefixes/ports, scoped CIDRs and arbitrary globs) are skipped individually;
they never become broader bypass rules. CIDRs use `ipaddress` with host bits
normalized, and do not accept port suffixes. Even `NO_PROXY=*` does not hide an
invalid proxy-server configuration.

`proxy_policy="direct"` skips proxy discovery. The retired Zotero Local API no
longer creates a client or exposes a business endpoint.
Other clients retain HTTPX TLS defaults, including `SSL_CERT_FILE`, `SSL_CERT_DIR`
and explicit SSL contexts. `trust_env=False` disables both environmental proxy
discovery and environmental CA handling as in HTTPX. An explicit `transport=`
(including `MockTransport`) bypasses proxy discovery completely and is owned and
closed by the returned client as usual. Standard Client options are forwarded;
`proxy`/`mounts` are excluded to avoid competing routing policies.

## Verification and scope

Run `uv run --locked pytest tests/test_http_client.py tests/test_resource_resolver.py`.
These tests use isolated loopback origins/proxies, a public test-only TLS
certificate, controlled environment variables and transport fixtures. No live
data sources, accounts or Zotero Library are contacted.

This layer applies only to Python. Electron/Chromium has its own Session and
network stack. CARSI first login, SP Cookie expiry and WoS authentication remain
separate manual compatibility checks; this fix makes no claim about their IPv4/
IPv6 behavior. With user authorization, manually check GOKB queries under the
user's proxy and IPv6 CIDRs, direct access where reachable, and record
any Chromium CARSI session failure separately. No particular proxy product or
global IPv6 setting is a prerequisite.

Mechanism references: [HTTPX public transports](https://www.python-httpx.org/advanced/transports/),
[Mistral Vibe explicit proxy transport](https://github.com/mistralai/mistral-vibe/blob/338ad4bf0f73c4dd879d667cf7ab011555ae1751/vibe/utils/http.py),
[HTTPX2 CIDR matching](https://github.com/pydantic/httpx2/pull/1165) and
[invalid-entry handling](https://github.com/pydantic/httpx2/pull/1267).
The [CPython system proxy adapter](https://github.com/python/cpython/blob/v3.12.14/Modules/_scproxy.c)
defines the macOS SOCKS configuration format.
The deadline transport uses HTTPX's asynchronous transport and the already
locked AnyIO [shared blocking portal](https://anyio.readthedocs.io/en/stable/threads.html#starting-an-on-demand-shared-blocking-portal).

## Provider HTTP and native preprint APIs

Provider clients use owned transports and shared application pacing. The
application injects the same pacing state for each independent operation.
Request and adapter caches stay inside the captured operation. Network work
holds no Repository write lock.

Exact identifier batches use capability-aware caches. PubMed EFetch can satisfy
ESummary goals, and ESummary supports date/relationship lookups. OpenAlex full
locations are required for full-detail reuse. Shared host locks reserve pacing
across parallel producers and locators. PubMed uses 0.35-second anonymous or
0.11-second keyed spacing. Keys travel in form POST without redirects. Anonymous
OpenAlex basic first-page access reports incomplete coverage if further cursor
paging needs a key.

Provider discovery primitives, necessary lookups and Download's exact OpenAlex lookup
use one request policy.
Safe reads include PubMed's existing read-only form POST. Connect, read and
write timeouts, ordinary connect/read/write transport failures, and HTTP
429/500/502/503/504 are eligible for regular attempts (three by default). TLS,
permanent DNS, proxy authentication, other protocol/configuration failures,
and invalid Provider data stop the request. Retry delays are 5 and 10 seconds
for ordinary transient failures, or 1 and 2 seconds for a 429 without a valid
Retry-After, plus up to 25% jitter. Waits are cancellable and recheck the
caller's authority.

The Python application process owns in-memory cooldowns across its Provider
clients. The actual request origin and authentication context determine scope.
bioRxiv and medRxiv share their API origin. OpenAlex requests share a cooldown
when they use the same origin and credential. A redirect's scope uses the
headers HTTPX prepared for that hop. HTTP 429
and transient server statuses with a valid Retry-After extend only their scope.
Retry-After accepts delta-seconds and HTTP dates. The deadline can only move
later while active, even if the sender has exhausted its attempts. Responses
already in flight keep their own deadlines. New dispatches recheck the cooldown after
waiting. Expired entries are discarded, and process exit clears the in-memory
state.

Provider HTTP uses the parent deadline when a task supplies one. Otherwise the
logical request has a 90-second default budget covering pacing, backoff,
cooldown, redirects and any final necessary-request check. The accepted
`workflow.provider_http` settings supply `connect_seconds` and `read_seconds`
(default 30 each), `attempts` (default 3), and `recovery_seconds` (default 90 for
requests without a parent deadline). Every transport phase is bounded by the
remaining logical request budget. Provider clients keep synchronous request and
response hooks and opt in to cancellable I/O through HTTPX's async transport.
Connection setup, waiting for headers and blocked body reads use the remaining
time from the same absolute deadline. Expiry cancels the active I/O, releases
the response and prevents another attempt. A cooldown already published from
response headers remains in force. If a cooldown cannot fit, the current
operation ends. Necessary-request settlement can send the exact
failed prepared request once, with its original budget, successful cached
prefixes and the redirect's applied authorization policy. Counts include each
physical dispatch, including redirects and the final check. Cache hits and
attempts stopped before dispatch add no requests.

Access classification prefers the current response's `cf-mitigated: challenge`.
Without it, HTML needs contextual challenge/login structure, such as an explicit
verification page with its controls or an Anubis challenge envelope. HTTP 202,
the word `captcha`, hidden resources and background scripts are not Cloudflare
proof. Ordinary unexpected HTML remains a protocol failure; actual authorization
errors, HTTP failures and 429 cooldown retain their semantics. API/stream responses
never open a browser authentication page or replay POST/login actions for Solver.
Verification-page predicates reject the current invalid response without
latching an access failure onto the client. Later independent identifier requests
can proceed under their own captured authority and request budget. OpenAlex
explicit authorization and quota errors currently stop the standalone client. Ordinary 429 responses remain
transient. Invalid envelopes, Entrez application errors, wrong identities and
shortened pages are explicit failures or incomplete results. Valid empty exact
responses count as no-match.

PDF discovery requests have their own task-scoped capability with its own Provider registry. They reuse host pacing/cooldown and the captured guard,
cancellation and absolute parent deadline. P2 queries only missing identifiers or
fields at the reached stage. Typed existing Crossref landing/resource fields can
supply a qualified article route/internal ID before querying; they never become
PDF fields or override a newer actual content Host. A failed optional API/known
PDF candidate does not suppress a still-missing internal-ID query. Existing IDs
and the first sufficient response still stop that query chain.
An existing Crossref signed-PDF refresh locator can request its exact DOI again
only after reaching P2 and exhausting earlier applicable candidates. A known
platform alone or complete-empty response does not request Crossref. Explicit
actual article URLs outrank cached Document landings. When a reached ID query
confirms a new content Host, its newly applicable DOI template is consumed within
that P2 path, preserving source/fallback semantics without restarting the stages.
If that template fails, an already configured applicable platform API remains
available. Refresh locators use the same P2 DOI/content-type gate as missing
inputs; `unknown` targets can still use qualified P3/P5 without a P2 query.
P5 reuses complete cached locations for the captured direct Work identity,
including a DOI-free Paper. New Work requests continue to require its primary
DOI. Revoked OpenAlex access ends the OpenAlex source; cancellation of the
parent attempt or expiry still ends the complete source chain.

The coordinator accepts a bounded current response or downstream transfer result;
it does not issue HEAD/GET type probes or implement a temporary downloader.
Supported response formats are parsed only for their fixed platform fields and
qualified source chain. Relative fields use the actual final response address;
each redirect/next hop repeats request-target checks.
Owned HTML/metadata body read or decoding errors become candidate source
failures after task-state rechecks. PDF transfer-consumer exceptions and
cancelled, stale or expired authority remain terminal.
Credentials remain scoped to their authorized endpoint and necessary Referer is
platform-specific. See
[discovery rules](pdf-source-discovery.md) and [Session URL evidence](browser-session.md).

arXiv uses a three-second interval; bioRxiv and medRxiv share their API host
pacing. Browser/Prepare continue to use their separate Chromium Session. Active
webpage Enrich and its Translator transport are retired; Provider HTTP remains
independent of Browser authentication.
See [Provider contracts and limits](providers.md).

`IndependentClientFactory.open` creates one worker-owned context with its own
clients, request cache, captured cancellation/authority and absolute deadline.
The runtime owns the corresponding thread-confined repository connections and
Repository/Paper/attempt checks. Each HTTP owner captures its own scope and resources. A delayed Provider client uses
the credentials and authorization captured for the task. Network guards check
the applicable in-memory validity and deadlines. Actual Paper reads and writes
retain their own resource and token checks. Related credential changes cancel
and drain the original Provider subwork while independent Providers can continue.
Existing adapter selection, request budgets,
Retry-After, redirects and cooldown authentication scopes remain unchanged.
Injected transports keep their existing isolated cooldown state unless a test
explicitly shares it. Factory close stops new contexts and waits for existing
contexts to close after runtime cancellation/drain. It does not treat a cancelled
Future or a returned business result as resource settlement. The production
planner supplies combined Document and purpose-driven API
branches; this HTTP factory owns independent resources, never registration or a
generic missing-field workflow.


## Local renderer business subscriptions

The renderer sends commands and reads snapshots over HTTP. One business
WebSocket per page reports changes from Python to the renderer. The native
ElectronBridge continues to carry Python and Electron operations and their
resource confirmations. Renderer interaction with Electron's Browser pane
continues through restricted IPC.

`GET /api/business/bootstrap` returns the process's UI token with `no-store`.
Production uses `http://127.0.0.1:18767`. Bootstrap requires the configured
loopback authority and rejects cross-origin browser requests. `/api/business/ws`
requires the same Host and the exact browser Origin for that HTTP authority.
Its first frame is a short text object with `type: "auth"` and `token`. The
server imposes a three-second authentication deadline and a 256-byte first-frame
limit. It rejects other client frames. Bootstrap and authentication work without
an initialized Workspace or a connected ElectronBridge. The UI token never
travels in a URL. The renderer receives no native bridge token.

The authenticated `ready` marks where the page can first request its snapshots.
`changed` contains a list of affected domains, optionally with a resource such
as a Journal key. `resync` signals overflow or configuration context advance. A
context frame may include hints produced after rebinding. Each has a process
`stream`, an ephemeral Repository `context` and a coalesced `sequence` watermark.
Numbers can skip. Reconnection starts with a fresh bootstrap and sync boundary.
Business snapshots and Paper command responses are stamped with
`X-Allfold-State-Context` at entry. A renderer can send its current stamp on
Workspace, Paper and Library requests to reject an obsolete context before work starts.
Paper commands recheck that context at admission. A read crossing a Repository
context change returns HTTP 409 with the new context and omits the superseded payload.
Save and Reload receipts can also report the current context.
These values are transport metadata, separate from stored Paper and History
identities. Commands continue to return their own outcomes.

The shared page cache serializes reads by domain and follows an overlapping
invalidation with another read. A failed transfer can be retried once for that
invalidation. Reopening a view can also recheck a failed snapshot. Login, Library, Library cover search, saved Settings, the Browser Service directory and History use their own snapshots. A closed History dialog may defer reads until reopening.
The Workspace view coordinates initial Repository reads, explicit Sync,
resource changes and reconnect or overflow recovery. Repository context
resynchronizes after a real path change. Topic selection is renderer state and
leaves the shared context intact.

## Library reads and edits

`GET /api/ui/library` returns accepted source and Access Service configuration,
Library revision fields, Journal Registry metadata and cover details. It can run
before a Workspace exists. Settings save and autosave use `values.library` and
the `library_revision_exists` and `library_revision_digest` fields. Autosave
sends edited collection members under `changes.library` and validates the
resulting revision-checked Library as a whole.

`GET /api/ui/library/sources` returns configured sources, sources derived from
shared Papers and the built-in platforms. Each row has a `key`, a reliable
source identity when available, `configured` and `paper_count`.
`actual_identifiers` contains observed serial identifiers. Source associations
match the Paper projection's `source_key`. Bibliography without reliable
identity stays tied to the reporting Paper. A missing Repository still permits
browsing the configured sources and built-in platforms.
`GET /api/ui/library/sources/search?q=…` searches the Source Registry and the
built-in arXiv, bioRxiv and medRxiv platforms. A Registry candidate reports its
native type and any verified Journal `add_options`.

`POST /api/ui/library/sources/configuration` accepts `csrf_token`, the directory's
`base_revision`, `source_key` and `action` (`add`, `remove`, or `categories`).
Journal configuration uses the explicit `journal_issn` and `journal_name` from a
verified selection. Category edits supply `categories` for a built-in preprint
platform. Remove clears the source configuration and its applicable Service
mapping. It keeps shared Papers and their actual source association. An obsolete
Library revision rejects the change.

`retired_access` in the Source directory lists historical ISSN and Service
mappings that would be retired by one-time Library conversion. After reviewing
those pairs, the renderer sends `POST /api/ui/library/sources/convert` with
`csrf_token` and the current `base_revision`. The write rechecks the
configuration context and affected mappings.

Journal search, resource lookup and Service choice use
`/api/ui/library/journals/…`. Cover image, detail, crop, upload and search
use `/api/ui/library/covers/…`. A Crop submission sends the detail's
`revision` as `cover_revision`, binding the edit to the captured cover
record and asset directory. Research Scope preview, confirm and export
use the Library namespace.

Library collection and Journal Registry changes publish `library`. Cover search
publishes `library-cover-search`. An updated cover publishes the affected key in
`library-cover-image`. Changing the accepted cover assets directory invalidates
`library-cover-image` without a key so the renderer refreshes all covers through
the Library snapshot. Access changes that can affect a Paper publish
`paper-availability`. Research Workspace changes publish `research-workspace`.

## Research endpoints

`GET /api/research/workspaces/views/read` exposes local Research Read. Send the
`scope` from the [Research tools guide](research.md), a Repository UUID where
appropriate, and the target Workspace, Search or record IDs when applicable.
Collections accept `limit` and `offset`. Repeat `fields` for requested Paper
detail groups. Set `fields=abstract` to include the saved abstract on
LiteratureSummary lists, including Library Papers filtered by `source_key`.
Each list returns the three [saved evidence facts](research.md#evidence-availability).

Send JSON to `POST /api/research/workspaces/actions/{cancel|reset-staging}`
with `target` containing `repository_id` and `workspace_id`. Cancel also
requires `search_id`. Include the renderer CSRF token and current
`X-Allfold-State-Context`. Read returns progress and committed rows. Workspace
and Search invalidations use the business WebSocket. Research MCP starts
Search and handles screening.

For Notes, use the same Read endpoint with `workspace_note` or `paper_notes`.
Repeat `paper_ids` for a batch or send one `paper_id`. Use
`POST /api/research/workspaces/actions/save-note` with the renderer token,
state context, `target` and `update`. The operation returns a save or merge
outcome and the current Note snapshot as described in [Research Notes](research.md#research-notes).
Successful changes invalidate the owning Workspace or Paper after commit.

`/mcp` serves the same Research Service under the [local MCP access contract](research.md).

## Workspace Paper reads

Workspace and Repository snapshots distinguish the shared Paper envelope
(Repository ID, revision, observation and Paper records) from the list of
Research Workspaces and their membership and exclusion projections. A Research
Workspace selection filters visible IDs. Absence from that list is only a
membership fact. The shared Paper cache keeps its own snapshot revision and
the connection's Repository context.

`GET /api/ui/workspace` reads the global Paper snapshot with the same saved
evidence fields used in the Workspace and Library Papers Index.
`GET /api/research/workspaces` reads the Research Workspace catalog.
`GET /api/research/workspaces/{workspace_id}` takes the Repository ID and
reads that Workspace's membership IDs and exclusions.

Bounded Paper reads require the Repository ID and unique Paper IDs. They can
confirm changes and report absent IDs at the read revision. A stale Repository
or physical database cannot supply a new context implicitly. Individual Paper
revisions order durable changes. The host observation orders task changes that
share a durable revision. Successful command receipts remain meaningful even
if a subsequent projection cannot be read.

Workspace mutations require the UI token and the `X-Allfold-State-Context`
obtained from the current Repository snapshot, including first creation.
`POST /api/research/workspaces` creates a Workspace and can initialize an absent
Repository. `POST /api/research/workspaces/{workspace_id}/{action}` targets an
existing Workspace for `rename`, `remove` or `restore`. Remove preserves its
data and stops its active Searches and direct queries. The Workspace's `removed_at` timestamp identifies
the Removed state. Restore retains its memberships subject to its saved
exclusions. The renderer owns the current selection.

### Confirmed deletion

`POST /api/papers/deletion/preview` takes `repository_id` and an optional
`workspace_id`. With a Workspace, the preview covers that Removed
Workspace and Papers for which it is the only formal reference. Without one,
the preview covers every unreferenced Paper. The response contains
`repository_id`, `workspace`, `confirmation_token`, `paper_count`,
`estimated_bytes` and `unavailable_directories`.

`POST /api/papers/deletion/confirm` takes `repository_id`, the single-use
`confirmation_token` and the chosen `disposition` (`trash` or `permanent`).
Both routes require `csrf_token` and the current `X-Allfold-State-Context`.
Confirmation closes write admission, verifies the original Repository and exact
Paper set, and refuses a busy or stale operation. Take a new preview before
retrying. The former Workspace `delete` action is retired.

The confirmation receipt reports `workspace_deleted`, `deleted_paper_ids`
and any `failures` with `paper_id` and `message`. The Removed Workspace command
commits the Workspace deletion before disposing of any Paper files. A failed
Paper can be retried from Settings Data.

## Local task cancellation and configuration writes

A cancellation uses the exact task ID and attempt. Login, Cover Search and shared
Paper operations retain their independent owners. Settings Save and Reload bind
changes to the current configuration and Library revision. True Repository Path
maintenance drains bound work before rebinding and producing a new read context.
Credential, authentication, Access Service and Browser changes keep distinct
targeted scopes.

`GET /api/ui/settings` reports `repository_rebuildable` for the accepted
Repository. `GET /api/ui/settings/repository-rebuild` previews the exact
recognized retired Repository, eligible originals and a confirmation token.
Send the token as `rebuild_token` with `csrf_token` in a JSON POST to that
route. The current configured path is retained, the previous Repository
context is revoked, and the response reports the new Repository UUID, original
cleanup count and any cleanup warnings. A changed configuration, database or
original list requires a new preview.

## Browser resource configuration and native maintenance

Settings projection/autosave uses `managed_page_global_limit` (default 16) and
`managed_page_service_limit` (default 4) for the shared physical page ledger.
Set `user_page_limit` (default 16) and advanced workflow budgets in the monitor
YAML. Desktop saves preserve those fields. Configuration acceptance publishes
the effective page capacities through authenticated `page_limits`. The Bridge sends the current accepted values on connection and
skips superseded updates. Invalid drafts and stale revisions
preserve the existing saved values and draft/conflict behavior.

Authenticated native `invalidate_access` takes a scope and affected Service UUIDs
after their uses drain. `release_workflow_pages` takes the exact workflow/task
identity. `POST /api/browser/session/reset` requires CSRF and explicit confirmation
for the fixed business Session. It cancels and drains work bound to the Session,
reserves Browser admission through cleanup and returns after the site-data APIs
finish. [Browser pages](browser-pages.md)

## Shared Paper operations

Paper actions use the captured Repository identity and the target Paper.
[Paper tasks](paper-tasks.md) describes operation ownership and settlement.

Paper projections carry `abstract_revision` while the abstract is missing and
editable. `POST /api/papers/{paper_uuid}/abstract/input` accepts the captured
`revision` and `abstract`. This write checks the current Repository identity,
the captured publication version and the editable Abstract revision. Read the latest completion state from
the Paper response's `completion` or the Research Read scope `completion`.

`GET /api/research/workspaces/views/read` with `scope=paper`, `paper_id` and
`repository_id` gives the current originals and processing states in
`paper.materials`. Omit `limit` to read all current items and acquisition tasks
from `offset`. A positive `limit` returns one page and a `next_offset` if either
list has more current records. MCP also accepts null for `limit`.

`POST /api/papers/{paper_uuid}/materials/acquire` takes `repository_id` and a
`material` request with `kind`, `operation` and optional `mode`. The renderer uses the native chooser
for Body and Supplement imports. Body repair requires `expected_material_id`
and `expected_original_task_id` from the observed material's `material_id` and
`original_task_id`. Initial Body Download and Import, Body repair and initial
Supplement Import are available through this adapter. Professional acquisition,
handoff, replacement and reprocessing are available through Research MCP.
An accepted acquisition returns HTTP 202 with `outcome: "accepted"`,
`repository_id`, `paper_id`, `material_id`, `task_id` and `attempt`. Reusing a
current original returns `outcome: "existing"` and its material ID without
starting a transfer. Import chooser cancellation returns `outcome: "cancelled"`.
Read the Paper or its materials to confirm current state.

`POST /api/papers/{paper_uuid}/tasks/cancel` uses `repository_id`, `task_id`
and `attempt` for acquisition. It returns `accepted` as a boolean. Processing
cancellation uses `task_id` and `material_id`. Completion cancellation uses
`task_id` and returns the relevant Completion state. Resource occupancy can
outlast cancellation while the original task settles.

`POST /api/papers/{paper_uuid}/materials/{material_id}/locate` accepts
`representation` (`original` by default, or `processed`). For a processed
result it returns the verified Markdown `path`, result `directory`, `pages_path`
and `result_id`. Pass the observed `result_id` to require that exact result.
All POST operations require the current state context and UI token. File reads use local
tools and the locations returned by the API.

### Body transport

Body Download uses the saved Paper identity to resolve candidates. Another
submission cannot start a second writer for the same body. `download.status`
reports the saved or known ended result. `download.active`, `cleaning_up`,
`task_id` and byte progress report only the matching live owner. Use its
`task_id` and `download.attempt` for cancellation. Progress changes advance
live observations without writing SQLite or exposing output proof. The attempt
binding and [Paper ordering](#workspace-paper-reads) fence late projections.

Reusable PDF requests begin in the selected Chromium Session through authenticated
`stream_paper_body`. Python HTTPX never probes that PDF first; bounded API/JSON/
HTML discovery remains valid. Scoped observed publisher continuations and optional
fixed API-secret contracts are defined in the [body lifecycle](body-downloads.md).
Qualified current R059 forms and R024 ScienceDirect reader actions use
`native_paper_body` to adopt the original navigation/POST response and DownloadItem.
Other unsupported native entries are skipped before dispatch. Dispatched actions
are never replayed or converted into replacement GETs. Native output retains the
[accepted Chromium cancellation risk](body-downloads.md#native-output-and-accepted-cancellation-risk).

`POST /api/papers/{paper_uuid}/body/open` and `body/locate` carry a UI token,
the captured `repository_id` and `body_generation` from the Paper's current
original. The trusted application and native owner verify the managed
association and file identity. Native waiting happens outside the settings
and SQLite write locks.
