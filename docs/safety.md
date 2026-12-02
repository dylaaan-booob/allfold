# Data and execution safety

This guide owns cross-runtime data and authority boundaries. Module guides describe
current interfaces and known limitations; historical implementation checks are not
requirements to preserve when those modules change.

## Paper storage and Library data

Production Paper reads and writes use one [SQLite Paper database](paper-library.md),
with stable Workspace/Paper UUIDs and reliable direct-identity uniqueness. A Run
uses the repository-returned UUID. Repeat full matches preserve saved metadata;
excluded records stay excluded; only an actual Run hit can rebuild an unexcluded
identity placeholder. Conflicting identity owners remain explicit failures.

Each HTTP handler/worker owns a thread-confined connection and closes it in that
context. Short rollback-safe transactions contain no network/browser wait.
Unsafe paths, missing/corrupt/unsupported libraries and busy/commit failures do
not authorize replacement or clearing. Schema v5 supports the documented v4/v3
forward changes without retired-format or Markdown fallback. Ordinary current-format
open verifies file/Workspace identity, application ID, supported version and
Workspace UUID using a read transaction with foreign keys enabled. Creation,
supported migrations and explicit full diagnostics retain write transactions and
schema/integrity/reference validation. Business projections open SQLite read-only
and validate supported older libraries for reading without a migration.
Actual writes keep short rollback-safe transactions and reject replaced
files/Workspaces.

The Run startup read captures Paper qualification as of that read. It checks
the Workspace and database identity and the required library revision row. It
reads exclusion, metadata presence and write generations. When Run needs a
matched Paper for planning or an operation, the full read still decodes and
validates that Paper before the operation can write. Recovery also validates
the affected Papers before settling interrupted Collection or Download attempts.
Payload problems on unrelated Papers can surface later on a full Paper or
Workspace read. Explicit database diagnostics still check SQLite schema,
integrity and references independently of Paper payload decoding.

Task network guards check captured in-process authorization, cancellation and
deadlines. The application accepts configuration differences at settings writes,
explicit Reload and independent task initialization. Normal task execution uses
captured values. Read projections can inspect configuration without accepting
changes or revoking work. Ordinary Run inputs can change while the original Run
and its derived Collection still use their captured inputs.

Async writes retain the original Workspace/Paper/attempt and relevant field
eligibility. A late result cannot obtain fresh authority by rereading current
tokens. Manual abstract edits/clears protect that field independently of legal
date/source increments. The renderer fences responses by Workspace identity,
context and connection generation. [Paper ordering](http.md#workspace-paper-reads)
uses the same ID's `revision` and `observation`, with separate snapshot watermarks
for confirming absence. Write authority remains bound to the captured token.

Reject persists exclusion before exact-Paper cancellation outside write locks.
Deferred signals retain their captured task, so they cannot cancel a replacement
after Restore. Restore is local and does not renew old write authority or fetch
content. Clearing metadata waits for actual conflicting work and preserves UUID,
reliable identities, exclusion and body association. Exclusion has no expiry.

The canonical-configuration-scoped Library stores Journals, Groups, Labels and Services. Compare-and-write protects newer edits and corruption is surfaced. A fresh configuration starts empty. Research Scope import and export use explicit user operations. Unfollowing changes the accepted source mapping without writing Paper records or body files. CARSI selections validate the
exact product in the bundled directory before saving. The directory supplies the
resource URL for new selections. Existing Service identities and Journal
associations stay in UserState. GOKB queries gather evidence for the current
operation. Setup preserves configuration, credentials and existing vendor trees.

## Files and destructive operations

A body association classifies Downloaded but grants no physical file authority.
[Body downloads](body-downloads.md) owns managed path/object checks, no-clobber
publication, local open/locate and Trash deletion. Relative body paths reject
traversal and absolute paths. Only confirmed absence clears the captured current
association; permission, shell and unsafe-path errors preserve it. Filesystem and
SQLite changes are not one atomic transaction. Clearing metadata leaves bytes intact.

Original DownloadItem output retains the measured
[native cancellation limitation](body-downloads.md#native-output-and-accepted-cancellation-risk).
Chromium may delete an externally replaced private staging pathname after
`done(cancelled)`; item terminal is not proof of file-worker closure. Application
cleanup touches only proven owned output, and final publication stays no-clobber.
Actual transport/output type identification reads one five-byte `%PDF-` prefix,
independent of MIME. The stream reuses its original bytes/pipeline; native output
uses its verified no-follow descriptor after actual completion. Source-local
access, parsing and entry failures may advance only after that source's resources
settle. Cancellation, stale authority, unfinished writers and actual file/SQLite
failure retain their task boundaries. Shared cooldowns never dispatch early and
use the real parent's remaining deadline; waiting holds no SQLite write lock.

Workspace paths are relative to their saved YAML or absolute. Startup, Settings, Reload and independent task admission check the original path without following Workspace symlinks. The target must be absent, empty or contain a verified Paper library before normal binding or recovery. Configuration, source, Library, Registry, covers, credentials, native profiles and diagnostic trees are protected from overlap. Switching stops admission and drains owned work before rebinding. The prior directory is preserved. External locks cover the requested name and the opened directory's physical identity. Managed creation and detachment also hold a namespace guard through the transition. Directory and database identities fence binding and writes.

Workspace Reset is a Developer Mode tool for the saved, accepted directory. Its preview identifies the target and confirmation permanently deletes the entire tree after task and file settlement, including user-added files. Eligible project directories can be reset with broken Paper data. An external directory requires the physical identity-bound marker written only during explicit initialization of an empty or newly created directory. The marker is independent of database health and is rechecked under the external lock. An unmarked external Paper library can be used without being eligible for Reset. After successful Reset a subsequent Run can initialize it again. Logs Reset and Browser Session Reset have separate targets and admission rules.

The Browser Session stores site data in a stable Electron profile directory.
Its explicit Reset cancels and drains Browser work before clearing native site
data and caches. Electron keeps Workspace files, business databases, ordinary
configuration and saved school credentials outside its target.

## Native requests and access

IPC messages and native responses stay associated with the actual request, target,
frame and resource owner. Selecting a Browser tab never retargets a task. Remote
pages have no Node or host IPC capability. Trusted UI sender checks and the
sandboxed, isolated Document preload remain in use. CARSI credential authority
requires a current Service operation, the selected Xiamen University identity
and a recognized HTTPS school login page. When the current XMU authentication
attempt reaches the known HTTP CAS login URL in a main-frame GET, Browser
upgrades it once before sending the request and preserves the service query.
The credential form uses the verified HTTPS origin and POST. Credential writes
validate the draft and encrypted-store revision before revocation, then pause
school submissions and drain affected host and native owners outside settings
locks. Main verifies its revision again before mutation and decrypts credentials
only for native credential operations or authorized form use. Supported terms and
attribute release use the current native Document's own form data.

The renderer's business WebSocket verifies the configured HTTP origin and
matches the exact WebSocket scheme, Host and port. Browser connections need a
present, matching Origin. Same-origin HTTP serves a per-process UI token for a
bounded first-frame authentication exchange. Only authenticated sockets receive
invalidations. The token stays out of URLs and logs. The ElectronBridge token
and native action protocol stay within the separate Main-to-Python channel.
The business WebSocket has no execution or file capabilities. Messages contain
domain names, a safe resource key when needed and transient ordering/context
information. Credential availability invalidates only the relevant projection.

[Document access](browser-documents.md) owns page reading and Solver behavior.
Fixed page extraction captures rendered HTML, URL and the necessary runtime PDF
values locally, then parses an inert independent Document. Only validated fields
and PDF facts cross IPC. Request ID, sender/process/frame and original task
ownership remain enforced; page URL, node replacement and later destruction do not
invalidate a captured result. Binding/access probes retain their live Document
association for Login, CARSI, WoS and access handling. Raw pages and credentials
stay out of diagnostics and public projections. Translator Runtime remains retired.

Cloudflare messages are page-owned capabilities on the existing authenticated
Bridge, separate from business requests. Main supplies only a fresh challenge ID,
Page ID and verified live CDP target; Python never searches by URL. Current native
frame/Cloudflare-origin and actionable-control checks protect every interaction.
Navigation does not revoke the tab capability, while true close, renderer exit or
cancellation stops and drains its work. A stale/cross-target reply cannot update
another Page. The owned child pipe may acknowledge Solver cleanup after socket
loss; it cannot start work or carry arbitrary payloads. No system browser, Zotero
session, site-facing RPC or credential interface is added.

Saved Service and captured access dependencies determine access authority;
configuration revisions also serve compare-and-write and diagnostic purposes.
Institution differences include the entry parameters consumed by browser access.
Access cleanup reserves the affected configuration scope and Service UUIDs
through native settlement outside configuration write locks. Retained-page
destruction drops the page handle and preserves the last observed Prepare result.
Late Login results respect pages already closed. Covers final saves
protect the captured Journal and managed asset while allowing unrelated edits.
Download Service changes revoke and drain only the currently dependent access
operation. Its captured binding follows dependent continuations and is released
after actual native settlement; independent candidates inherit no Service scope
or explicit credentials. Workspace/Paper/attempt cancellation remains terminal.
Completed transfers receive no later Service qualification; see
[body admission](body-downloads.md#public-input-and-admission).
The narrow native callback before local Open/Locate still verifies the actual
Paper body association and generation. Browser recovery uses the operation's
native cancellation signal and Page/Document checks.

## Cancellation and task release

Run, Login, Covers and Paper cancellation address the captured task/attempt.
The Host latches stop for the captured foreground execution and invokes
cancellation and waits outside write locks. Business completion and cancellation
can precede actual resource release. Shutdown closes admission permanently,
joins captured resources, then closes shared clients. Maintenance reserves and
drains its original scope and releases the reservation. Shared Run requests
and independent branches keep serving
unaffected work. Page capacity follows actual resource ownership; see
[Browser pages](browser-pages.md) and [Session events](browser-session.md).

Business notifications record lightweight invalidations under existing locks.
Delivery uses independent bounded queues. A slow or disconnected subscriber
cannot extend resource ownership. Overflow and reconnect recover through current
snapshots. Closing business subscriptions leaves the native receive channel
available for existing settlement. Workspace Switch and confirmed Reset
invalidation reject prior-context reads, including a Reset that invalidated the
old directory before a subsequent cleanup failure. Paper notifications are bound
to the captured Workspace, physical database and Registry lifecycle. Committed
Paper IDs are published after COMMIT and failures in notification do not change
the command result. Read-only full and bounded ID snapshots do not acquire
task authority, repair failed attempts or create a Paper database. Paper and
live observation revisions only order presentation. Writes still require
their original task, generation, file identity or field digest.

[Workspace runtime](collection-runtime.md) owns atomic base/queued admission,
independent branch resources, retry and maintenance. Explicit Retry retains the
original Workspace/Paper, failed attempt and metadata/operation generations through
its final Paper gate and SQLite admission transaction. Notes/abstract/body edits
and projection revisions do not revoke admission; stale attempts, Reject/Restore,
metadata clear/rebuild, replacement Workspaces and unfinished resources still do.
Field-specific write generations continue protecting later manual edits. Foreground
Run ends separately from accepted Paper collection. Branch-specific access failure
must not revoke unrelated work. Successful increments survive a later failure; startup records
interrupted attempts without replaying queues, network or page actions.

Actual unfinished I/O still needs its original owner. Finished work is released
despite logging, terminal-record or auxiliary cleanup faults. A failed required
terminal transaction remains a storage error; only its exact ended token is kept
for settlement on the next explicit Paper operation, never for automatic replay
or whole-Workspace recovery. Successful transport/open/locate results are not
revoked by late cancellation, expiry or repeated qualification. Original-target
protection remains at actual file/SQLite writes. There is no local completion
phase, state or extra deadline.

[Logging](logging.md) owns diagnostic privacy and retention. Logging failure cannot
change business results. Use isolated SQLite, files, HTTP and Electron profiles;
source/fixture checks do not prove live-provider, institution, user-library or
system-PDF behavior. Select verification through [development](development.md#checks).
