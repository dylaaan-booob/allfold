# Data and execution safety

This guide owns cross-runtime data and authority invariants. Module guides
describe current interfaces, implementation choices and known limitations.
Preserve the applicable safety contracts as implementations evolve.

## Paper storage and Library data

Production Paper reads and writes use one [SQLite Repository](paper-library.md),
with stable Repository, Paper and Research Workspace UUIDs and unique reliable
direct identities. Conflicting owners roll back admission and membership changes.
Membership and exclusion affect an explicit Workspace. Remove keeps its formal
memberships and blocks new research writes there. Library and Staging
associations do not count as formal membership.

Each HTTP handler or worker owns a thread-confined connection and closes it
in that context. Short rollback-safe transactions contain no network or native
wait. Database operations verify safe paths, physical identity, the application
ID and Repository UUID. Initialization, Settings qualification, binding and
explicit integrity diagnostics verify the actual schema. A bound snapshot
uses its qualified database identity. Unsafe files, corruption, unknown
structures and busy or commit failures grant no authority to clear storage.
Business snapshots read without recovery or initialization.

Async writes keep the original Repository, Paper or material, attempt and
relevant generation. A late result cannot obtain fresh authority by rereading
tokens. A durable successful body acquisition freezes ordinary metadata inside
each write transaction, including when the original is later missing. Authorized
Search, Exact Lookup and Select can still add independently qualified version
relations, version dates and an earlier First Public. They use the same
Repository, identity and cancellation checks. Manual abstract edits before acquisition
protect that field against stale results. Repository context, Paper revision and
live observation order the renderer's saved and task projections. Workspace
browsing and membership changes neither change that context nor revoke shared
Paper tasks.

Note saves use an independent revision for the exact Workspace or Paper.
The Repository keeps an internal key that authenticates Base Markdown by
Note kind, owner ID and revision. Both desktop and MCP save through a short
compare-and-write transaction. A stale write captures Current and can return
a candidate after verifying Base. The editor reviews the candidate and
submits it against the returned revision. Every save rechecks that revision.
Post-commit invalidations carry affected owner IDs. Note Markdown and Base
proofs are available through the explicit Note reads.

A Search uses the originally captured Repository and Workspace for every
batch. Reset Staging and Workspace Remove end old Search History in the same
transaction as the corresponding Workspace mutation. Reset clears only that
Workspace's temporary relation cache under the same admission lock. A changed
Repository context expires the previous cache. Delete discards that Workspace's
temporary entries. Remove also signals its direct queries, which stop at the Provider request guard and
release foreground ownership after their resources close. Repository switch
and shutdown revoke batch authority through the task host. Terminal settlement
can finish the original, physically qualified History row. A recognized retired
Repository can be rebuilt in place through explicit Settings confirmation.

Research MCP accepts Streamable HTTP on the existing loopback listener.
Host, optional Origin and the actual peer are checked. Each request needs the
configuration-scoped bearer token enabled through the trusted renderer. The
token or the explicit disabled state is stored in one owner-only
`<config filename>.mcp-secrets.json` file beside the configuration. On macOS,
Allfold checks the opened file and the staged write for extended ACLs before
reading or writing the token. The file is excluded from Settings exports and
diagnostic packages. MCP checks current authority again at tool execution and
write admission. Missing, malformed or
unsafe credentials refuse access. Rotation and revocation survive normal
restarts. The research tool surface uses Repository and Workspace identities and
qualified Paper records. It exposes material facts through bounded local reads
and locates an exact current original after checking its association, managed
path and saved file identity.
MCP imports require a private same-user handoff. The renderer uses the native
file chooser. The selected source is copied through the managed publication boundary. See [Research MCP](research.md).

The configuration-scoped Library stores configured sources, their eligible
access mappings, Access Services and platform Categories. Compare-and-write
protects newer edits and surfaces corruption. Remove Source clears its access
mapping and leaves bibliography, membership and body files intact. Before
converting Library storage, pending historical access mappings are displayed
and the exact revision is confirmed. CARSI entry choices use the bundled catalog.
Research Scope Markdown exchange uses explicit user operations.

## Managed files and storage path changes

[Body downloads](body-downloads.md) owns managed path/object checks, no-clobber
publication and local open/locate. Relative material paths reject traversal and
absolute paths. Confirmed absence marks only the captured material's current
availability and advances its generation. Permission, shell and unsafe-path
errors preserve the association. Filesystem and SQLite commits have independent
failure boundaries.

Original DownloadItem output retains the measured
[native cancellation limitation](body-downloads.md#native-output-and-accepted-cancellation-risk).
Chromium can delete a privately staged pathname that another process replaces
during cancellation. Application cleanup touches only proven owned output, and
final publication stays no-clobber. Actual response type uses the five-byte
`%PDF-` prefix independently of MIME. Candidate-local failures can advance only
after their resources settle. Stale or cancelled authority, unfinished writers
and actual file/SQLite failure retain their task boundaries.

Repository paths are relative to their configured YAML or absolute.
Startup, Settings, Reload and independent task admission qualify the original
path without following symlinks. The target must be absent, empty or contain a
verified Repository. Configuration, source, Library, Registry, covers,
credentials, profiles and diagnostic trees are protected from overlap.
Path changes stop admission and settle owned work before rebinding, preserving
the prior directory. External locks cover the requested name and physical
directory. Initialization holds the namespace guard through the transition and
checks the root and database identities for substitution. Explicit in-place
rebuild checks a retired structure fingerprint, Allfold ownership, SQLite
integrity, the confirmed path and file identities. After draining the
Repository, one SQLite transaction creates the current structure with a
fresh UUID. Cleanup then retires only verified original files recorded by
the retired database. Unproven files remain, and incomplete cleanup is
reported. Each write transaction checks its captured Repository UUID before
mutating the database, including after an in-place rebuild. Workspace Remove and
Restore change Workspace records and membership eligibility.

Permanent Workspace Delete and Settings Data deletion require a single-use
preview and an idle maintenance reservation. Active tasks or unsettled
resources refuse admission. The reservation blocks new Repository writes and
holds Browser admission while native disposal settles. The executor rechecks
the Repository UUID and physical database, Workspace removal state and exact
Paper set. Every formal membership retains its Paper, including in Removed
Workspaces.

Managed deletion checks the Repository and `Documents` directories and the
individual Paper directory for substitutions. It moves that directory into a
private slot under `Documents/.paper-deletion` for disposal. Direct deletion
uses directory-relative traversal and unlinks symlinks without following them.
The authenticated native action derives its Trash target from the Paper UUID
and rechecks the private slot's physical identity. A failed disposal restores
the directory's normal location when possible or leaves the matching private
slot available on retry. If a repair has recreated the normal directory, the
next preview checks both directories and disposes of the staged one first.
SQLite transactions commit independently of file operations. Failed Papers
stay eligible for another preview. See
[Paper deletion](paper-library.md#paper-deletion).

Browser Session Reset drains Browser work before clearing its managed data and
caches. Repository files, business databases, saved credentials and local
configuration remain outside that target.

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
stay out of diagnostics and public projections.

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
Late Login results respect pages already closed. Settings Access uses the desktop
CSRF token. Local MCP authorizes again at command admission and can prepare only
explicitly selected saved Services. Preparation holds configuration and Browser
authority independently of a Workspace. Browser Reset, applicable configuration
revocation and shutdown still settle the captured owner. Direct routes have the
normal manual verification flow without CARSI form authority. Covers final saves
protect the captured Journal and managed asset while allowing unrelated edits.
Download Service changes revoke and drain only the currently dependent access
operation. Its captured binding follows dependent continuations and is released
after actual native settlement; independent candidates inherit no Service scope
or explicit credentials. Repository/Paper/attempt cancellation remains terminal.
Completed transfers receive no later Service qualification; see
[body admission](body-downloads.md#public-input-and-admission).
The narrow native callback before local Open/Locate still verifies the actual
Paper body association and generation. Browser recovery uses the operation's
native cancellation signal and Page/Document checks.

## Cancellation and task release

Login, Covers and Paper cancellation address the captured task or attempt.
Business completion and cancellation can precede actual resource release.
Shutdown closes admission, waits for captured owners and then closes shared
clients. Maintenance reserves and drains its original scope and releases its
reservation. Page capacity follows actual native ownership. See
[Browser pages](browser-pages.md) and [Session events](browser-session.md).

Business notifications record lightweight invalidations after commit. A slow
or disconnected subscriber cannot extend resource ownership. Overflow and
reconnect recover through snapshots. Closing business subscriptions leaves
the native receive channel available for settlement. A genuine Repository
path change invalidates prior-context reads, but Research Workspace selection
updates local projection state only. Paper and Workspace events identify their
own resources. The bound Repository and physical database fence notification
publication. Notification failures do not change command results.

A legitimate shared task can finish with no remaining formal membership.
Exact end-state writes only settle their original attempt. No queue or native
action is replayed on startup. Successful transport and local Open/Locate
results remain valid after late cancellation or refresh failure. The original
physical and task qualification still protects actual file and SQLite writes.

[Logging](logging.md) describes diagnostic privacy and retention. Use isolated
SQLite, filesystem, HTTP and Electron profiles in tests. See
[development checks](development.md#checks).
