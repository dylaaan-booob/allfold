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

## Journal Run and native preprint APIs

Run and independent necessary collection attempts use owned
clients over the shared HTTP policy and application-owned pacing. The application
injects the same pacing state into each creation path; another Run, client or
attempt does not reset the actual-origin spacing. Request and adapter caches stay
within their owning operation/attempt, rather than becoming global caches.
Network requests hold no Workspace write lock.
Run reuses verified DOI/Work evidence across Discovery and necessary identities.
It batches quoted PubMed article identifiers after saved-Paper exclusion,
checking each returned PMID against its direct DOI and reusing fetched records.

Exact identifier batches use capability-aware caches. PubMed EFetch can satisfy
ESummary goals, and ESummary supports date/relationship lookups. OpenAlex full
locations are required for full-detail reuse. Shared host locks reserve pacing
across parallel producers and locators. PubMed uses 0.35-second anonymous or
0.11-second keyed spacing. Keys travel in form POST without redirects. Anonymous
OpenAlex basic first-page access reports incomplete coverage if further cursor
paging needs a key.

Run discovery, necessary collection queries and Download's exact OpenAlex lookup
use one request policy.
Safe reads include PubMed's existing read-only form POST. Connect, read and
write timeouts, ordinary connect/read/write transport failures, and HTTP
429/500/502/503/504 are eligible for up to three regular attempts. TLS,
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

The 90-second logical request budget begins with the first attempt and covers
pacing, backoff, cooldown, redirects and any final necessary-request check. A shorter
caller deadline takes precedence. Provider clients keep synchronous request and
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

PDF discovery requests have their own task-scoped capability rather than new
Run Provider IDs. They reuse host pacing/cooldown and the captured guard,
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
Workspace/Paper/attempt checks; the HTTP factory never borrows a returned Run's
connection, cancellation event or `ExitStack`. A delayed Provider client uses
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
`stream`, an ephemeral Workspace `context` and a coalesced `sequence` watermark.
Numbers can skip. Reconnection starts with a fresh bootstrap and sync boundary.
Business snapshots and Paper command responses are stamped with
`X-Allfold-State-Context` at entry. A renderer can send its current stamp on
Workspace, Paper and Library requests to reject an obsolete context before work starts.
Paper commands recheck that context at admission. A read crossing a Workspace
context change returns HTTP 409 with the new context and omits the superseded payload.
Save, Reload and Workspace Reset receipts can also report the current context.
These values are transport metadata, separate from stored Paper and History
identities. Commands continue to return their own outcomes.

The shared page cache serializes reads by domain and follows an overlapping
invalidation with another read. A failed transfer can be retried once for that
invalidation. Reopening a view can also recheck a failed snapshot. Run is shared
by Workflows and Settings. Login, Library, Library cover search, saved Settings, the Browser Service directory and History use their own snapshots. A closed History dialog may defer reads until reopening.
One Workspace owner coordinates the first full read, explicit Sync, structural
changes, Workspace Switch or Reset, and reconnect or overflow recovery. The
first Run that creates a Paper database triggers a full read to establish its UUID.
Ordinary Run completion and healthy focus only confirm pending Paper work.

## Library reads and edits

`GET /api/ui/library` returns the accepted `library` collection of Journals, Groups, Labels and Access Services, Library revision fields, Journal Registry metadata and cover details. It can run before a Workspace exists. ARRAY, GRID and Journal File use the same editable draft. The shared Settings save and autosave responses use `values.library` and the `library_revision_exists` and `library_revision_digest` fields. Autosave sends only edited collection members under `changes.library`. The server applies those members to the revision-checked Library and validates the resulting Library as a whole.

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
the Library snapshot. A change to accepted source identities or names invalidates
`workspace-structure`. Paper changes publish Workspace resources independently.

## Workspace Paper reads

`GET /api/ui/workspace` returns the Workspace identity, initialization
state, Workspace `revision`, live `observation`, one flat `papers` array, summary counts and `sources` as accepted Journal `{key, name}` entries. The Paper array includes stored identity records whose `status` is `null`. Workspace source filtering treats a missing `journal_key` as Unassigned.

`GET /api/papers?workspace_id=<uuid>&paper_id=<uuid>&paper_id=<uuid>` takes
one to 64 distinct Paper UUIDs. It returns `workspace_id`, `revision`,
`observation`, `papers` for found IDs and `missing` for requested absent IDs.
An unrequested ID is unaffected. An unsuccessful request supplies no missing
confirmation. Invalid UUIDs, duplicate IDs and empty or oversized requests
are rejected before reading Paper data. The read uses accepted configuration,
the current physical database identity and one SQLite snapshot for the batch.
The batch is read-only against the accepted Workspace and configuration.

The full read indexes the accepted Journals by ISSN/eISSN for that request.
A Paper gets a `journal_key` when exactly one Journal matches. A pending document
Retry can use a Service when all matching Journals share that Service.

The same Paper projection appears in full, batch and command responses. The
successful full read serializes these public JSON values directly. Each Paper’s
`revision` orders its persistent changes. `admission` exposes Workspace admission and
native connection for the relevant controls. The store accepts a newer projection
for that ID when neither its Paper `revision` nor `observation` regresses.
If their order conflicts, it queues a fresh read for that ID. Workspace `revision`
and `observation` mark the scope of explicit missing confirmations and the
latest complete snapshot. An older snapshot cannot remove a Paper received from
a later read. Updates for different IDs are accepted independently.
The store also checks the Workspace UUID, and the requester fences responses by
the active connection generation and Workspace context. A command's HTTP
outcome can succeed even when its accompanying projection cannot be read or
is already obsolete. Field editing keeps its own compare-and-write digest.

`GET /api/papers/{paper_uuid}/fields` reads Abstract, Authors and Date through
the read-only Paper projection. It returns the Workspace UUID, the read's
`snapshot_revision` and the field digest as `revision`. Abstract Input
(`POST /api/papers/{paper_uuid}/abstract/input`) and selected fields Reset
(`POST /api/papers/{paper_uuid}/fields/reset`) use that digest with Workspace
identity and CSRF. Successful writes return `saved: true`, with the projected
fields and Paper when available or `refresh_error` when the follow-up read fails.

The `paper` domain carries the changed UUID as `resource`. The
`paper-availability` domain asks the renderer to recheck applicable Paper
operations in bounded batches without a full Workspace read. A Manual Service
readiness hint carries its Service ID and rechecks the Papers whose Retry depends
on that Service. Change hints are coalesced and an ID received during an active
read remains queued. A fresh hint can recover a failed read with capped backoff.

## Local task cancellation and configuration writes

The loopback `GET /api/ui/run` returns four independent views.

| Field | Source |
| --- | --- |
| `snapshot` and `progress` | The current process execution, with exact task ID, captured inputs, cancellation, resource release and progress. |
| `current_result` | This process's completed result, including startup and execution failures or a recent-result save warning. It is null while the Run is active. |
| `latest_result` | The accepted Workspace's saved result, with availability `available`, `not_found`, `invalid` or `unsupported`. |
| `next_run` | Saved input preview and current start availability. The next independent admission checks the actual inputs and authority again. |

Current and saved results use the same summary with real Discovery Provider facts.
`POST /api/ui/run-expression` compiles the supplied draft for PubMed,
OpenAlex and WoS and reports shared expression errors. `POST /api/ui/run`
starts the saved Discovery selection and requires CSRF. The optional
`enabled_providers` must match the accepted selection. `POST /api/ui/run/cancel` requires CSRF and a nonempty captured `task_id`.
Missing identity is a validation error; a stale/nonrunning identity returns 409
with `accepted: false`. The coordinator compares and sets cancellation under one
lock and forwards the captured same ID to WoS after releasing it. Shutdown has its
own internal drain. An accepted receipt can precede Run settlement. A candidate
already inside the checked Workspace commit boundary may finish its atomic
Paper admission and hand off its Collection. Each subsequent candidate checks
cancellation again before entering. Registered Collections continue under their
own authority after the parent Run ends.
Login and Covers continue to require their captured workflow/request identities.

Ordinary settings autosave preserves revision checks and retained drafts during
Run and background collection. A conflicting maintenance reservation can return
`TASK_ACTIVE`. Save, Autosave, Research Scope Import, Journal Service selection,
Reload and independent task admission share the accepted configuration boundary.
Settings reads leave that boundary unchanged. External differences are accepted
after validation. An admissible access change revokes affected authorizations and
drains their captured tasks outside configuration and SQLite locks. Late save
conflicts are reported against the actual persisted state. Affected saved access
changes close their native targets under scoped admission.
Authenticated `access_pages_closed` notifications retire exact Page handles.
`release_workflow_pages` confirms release of the captured WoS results loan
before Python releases its owner. A missing release confirmation uses the
existing disconnect drain.

## Browser resource configuration and native maintenance

Settings projection/autosave uses `managed_page_global_limit` (16, 4–64) and
`managed_page_service_limit` (4, 3–16), for the shared physical page ledger.
Configuration acceptance publishes its effective pair through authenticated
`page_limits`. The Bridge sends the current accepted values on connection and
skips superseded updates. Invalid drafts and stale revisions
preserve the existing saved values and draft/conflict behavior.

Authenticated native `invalidate_access` takes a scope and affected Service UUIDs
after their uses drain. `release_workflow_pages` takes the exact workflow/task
identity. `POST /api/browser/session/reset` requires CSRF and explicit confirmation
for the fixed business Session. For a current Run that selected WoS, it cancels
the captured task and waits for its native stage and parent to settle. It
reserves Browser admission through cleanup and returns after the site-data APIs
finish. Active API-only Runs can continue. [Browser pages](browser-pages.md)

## Workspace collection and explicit Paper operations

`WorkspaceRegistry.admit` commits the complete Paper/queued decision under the
Run's captured inputs and authorization; `register` uses that captured owner.
Production Run registers the complete Document/API plan and ends after foreground
cleanup, without waiting for Paper Futures. Each branch declares its Service and
Provider capabilities. The necessary branch registers Provider subwork when used,
under the inherited authorization. Each thread opens independent connection,
client and cache scopes. The application shares pacing with Run; the branches
own their resources and cancellation signals.

`POST /api/papers/{paper_uuid}/collection/retry` retains CSRF and exact
Workspace/Paper/attempt association. Its request carries `workspace_id`, `attempt`
and a token containing only `metadata_generation` and `operation_generation`,
alongside CSRF. An accepted command returns `outcome: "accepted"` and the current
Paper envelope when available. A follow-up read failure returns the accepted
outcome with `refresh_error`. Qualification and pending-only retry are owned by
[Workspace runtime](collection-runtime.md#explicit-retry).
There is no public collection-start or batch-retry route.

The standalone Info Preprint state/start/cancel routes are removed. Old paths
receive the ordinary unmatched-API response. Necessary background evidence and
existing read-only history remain; see [Providers](providers.md#preprint-evidence).

Workspace, Paper operations and field writes use one application Paper response.
The primary DOI appears at `external_ids.doi` when present.
`collection.status` holds the saved state or an exact ended-attempt storage
failure. `collection.active` and `collection.cleaning_up` describe the matching
live attempt. The command uses `collection.attempt` and `collection.retry.token`
from the same Paper response. `occupancy` contains the real Paper's
`collection` and `download` reservations and `local` (`read`, `delete`,
`cleaning_up` or null). It includes older owners still releasing resources.
The Retry button uses saved eligibility and conflicting occupancy. The command
checks current access and the pending branch plan.

The application matches live observations to the accepted Workspace, physical
library and original attempt. Reports use the accepted physical library, and a
database that appears later at an uninitialized path remains outside that
binding. Exclusion persists
before precise cancellation; Restore cannot revive old work.
Workspace switching and confirmed Workspace Reset stop and drain the old
lifecycle before save/deletion, then bind only the actually saved path. Invalid
drafts, unapproved deletion previews and stale Reset confirmations do not drain
work. Logs Reset refuses active registry work, including API-only and queued
attempts; native Reset waits hold no configuration/reset lock. Actual unfinished
resources drain before their owner is released. Finished work releases Paper
occupancy even if logging, terminal-record or auxiliary cleanup fails; a failed
required terminal write remains an explicit storage error. See
[resource cleanup and fault settlement](collection-runtime.md#complete-plans-and-independent-branches).
During normal exit, authenticated `invalidate_access` and
`release_workflow_pages` may still settle captured resources after execution
admission closes. They grant no new navigation or credential authority.


## Single-Paper body service

`POST /api/papers/{paper_uuid}/body/download` accepts CSRF, Workspace identity and
finite `qualification` containing captured metadata/operation/body generations
and observed download attempt. It accepts no URL, path, header, cookie or script.
An existing body takes the local-file path with its captured qualification.
Duplicate requests for the same active attempt can reuse that task and deadline.
A new attempt checks the original qualification without abstract generation.
`body/cancel` requires the exact task ID and attempt.

In the Paper response, `download.attempt` and the generation fields in
`download.qualification` supply the command qualification. An unavailable
Download without a local body has a null qualification. `download.status`
reports the saved or known ended result. `download.active`, `cleaning_up`
and byte progress report only the matching live owner.
Progress changes advance live observations without writing SQLite or exposing
output proof. The attempt binding and [Paper ordering](#workspace-paper-reads)
prevent late projections from restoring a spinner or body association.

Reusable PDF requests begin in the selected Chromium Session through authenticated
`stream_paper_body`. Python HTTPX never probes that PDF first; bounded API/JSON/
HTML discovery remains valid. Scoped observed publisher continuations and optional
fixed API-secret contracts are defined in the [body lifecycle](body-downloads.md).
Qualified current R059 forms and R024 ScienceDirect reader actions use
`native_paper_body` to adopt the original navigation/POST response and DownloadItem.
Other unsupported native entries are skipped before dispatch. Dispatched actions
are never replayed or converted into replacement GETs. Native output retains the
[accepted Chromium cancellation risk](body-downloads.md#native-output-and-accepted-cancellation-risk).

`POST /api/papers/{paper_uuid}/body/open`, `body/locate` and `body/delete`
carry CSRF, Workspace identity and captured `body_generation`. Delete requires
Trash and real Paper cleanup; open/locate may read an identity-only or Trash
body while collection runs. Trusted services resolve the current association;
there is no renderer path or shell-command capability. Local reading needs no
Prepare or download eligibility. Native waiting occurs outside settings/reset/
SQLite locks, and maintenance sees its actual host-owned lifetime.
