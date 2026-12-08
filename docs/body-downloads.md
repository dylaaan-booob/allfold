# Material Acquisition and local files

A shared Paper can own one current body and multiple independent Supplements.
Material Acquisition covers Download and Import, safe file publication, the
SQLite association and actual resource settlement. Formal bodies use lazy P1–P5
discovery. Native preprints use applicable official or qualified saved PDF entries.
Body transfers share the existing Session stream and original form DownloadItem
paths.

A fixed current-form action retains its original method/body and Session, including
GET form submissions. It does not emulate POST or one-time responses with a GET.
Ordinary URLs, including signed R024 GETs, use the Session stream consumer. Browser
may establish access or obtain a URL before another ordinary GET; saving that GET
does not require its navigation's original response or a DownloadItem.
Original form output retains the measured
[native cancellation limitation](#native-output-and-accepted-cancellation-risk).

## Public input and admission

HTTP and MCP target the captured Repository and Paper IDs. First Body acquisition
requires a reliable direct Paper identity and Abstract. Native preprint Download
uses a verified native entry. Metadata
Completion may still be running. Repair and replacement carry the current material
ID and original task ID. The material ID stays stable after a successful association.
Cancel carries the exact task ID and attempt. Supplement Download accepts one
selected URL. Local Import uses a private handoff or the trusted native chooser.

Admission uses the current Repository host, Paper gate and scheduler:

| Current facts | Result |
| --- | --- |
| Current body is available | Ordinary acquisition returns the existing material. Open and Locate are separate actions. |
| Captured body is missing | Explicit repair can Download or Import a new original. |
| A Body or Supplement is available and replacement is authorized | Use the exact material and original task IDs. The existing association survives until the new original commits. |
| A write already owns the material target | The owner remains through actual settlement. Independent Supplements and Metadata Completion keep their own owners. |
| Failed, cancelled or interrupted attempt | An explicit repair or replacement retry settles the preceding attempt's owned output before admission. If cleanup cannot be confirmed, the previous proof stays available. An initial Body retry can proceed once the old writer has closed, using a new attempt path. |

Each reservation owns the applicable discovery, transfer and cleanup. Membership,
exclusion and Workspace selection leave shared task authority intact. Metadata
Completion continues during Body acquisition under its own evidence and task checks.

## Automatic formal Body

Promotion and a first Select that already confirms both versions consider the
formal publication for automatic Download. Committed Search or Completion
evidence can supply a missing Abstract or entry within its originating Repository
lifetime. The Repository records the automatic attempt for the concrete formal
identity in the same transaction as task admission. Reads, repeated discovery and
startup leave the attempt's result available. Use the explicit Body action after
failure or cancellation.

Admission checks the actual original. A Paper without an original starts an
initial Download. A confirmed missing original requires Repair. A readable
original with preprint evidence qualifies for Replace. A saved readable
publication is reused. A readable original with unknown version stays available
for inspection and explicit Replace.

The previous Body task loses association authority when the current publication
changes. The formal task waits for the old writer and its resources to release.
Supplement acquisition and Markdown Note revisions follow their own task and
material identities. A Body acquisition can proceed during same-version metadata
enrichment when its captured version and candidate identities still qualify.

An automatic formal Download can associate a PDF from a verified publication
entry or an exact-record PDF link with evidence for the published version.
Publisher-registered article pages can qualify their declared main PDF, including
the same publisher's canonical URL after a redirect. A verified PDF entry can
redirect directly to a mirror. A new link from an off-publisher intermediary
needs its own version evidence. An OpenAlex PDF qualifies as published when the
same Location identifies the target DOI and reports the published version.
Details retain the acquired original's version evidence. Only a successful
association changes the current original and retires its previous processed
result. The new PDF starts [Document Processing](document-processing.md).

## Supplement and Import

Supplement Download fetches one selected public URL through the guarded public
transport. Target and redirect checks requalify each destination. Temporary signed
URLs and credentials stay out of material facts. The saved source uses a public
origin. Supplements can be PDF or other files.

The file chooser identifies the user-selected source. A local MCP client can
request a private handoff slot, copy a file there with its own permissions and
submit the slot ID. Allfold copies the selected original into its own staging
output and uses the shared publication and association path. The external
original stays in place. Each Paper has one `<paper UUID>-body` and individual
`<paper UUID>-supplement-N` material IDs. Supplement numbers reserve distinct
materials in admission order. Display names and reported file versions are facts
about the current original. Pass a version only when known for that original.

Research MCP can replace a selected Supplement by public URL or local handoff.
A successful replacement retires the superseded original and its processed
result after the new association commits. A replacement PDF enters document
processing with the same material ID. Other material targets stay independent.

Download admission does not require a mapped or prepared Service. Ordinary URLs,
stable cached candidates and public Reader/native entries use the normal shared
Session and Chromium's Cookie lifecycle. A recognized authentication block on a
qualified, Service-bound GET can recover that saved Service within the original
attempt, then resume the blocked GET.

Download captures the Paper's unambiguous Service and access inputs when it
starts. Operations that use institutional access qualify the live context
under that captured authorization. The OCE Reader check can open a saved Direct
entry on demand and confirms its actual OCE target. Missing, ambiguous,
revoked or unavailable access leaves the other eligible sources available.
Observed descendants of a bound Reader, form or request retain its captured binding, including HTTPS/CDN
continuations. Independent sources start without it.

Each access operation has its own native task identity under the original
Download workflow. It releases its Browser owner, Service scope and native pins/
loan after actual item/page settlement. Service changes cancel and drain only
the currently dependent operation; the parent can continue independent sources
after cleanup. A previous Service cannot cancel a later OA operation. Repository,
Paper/attempt loss, user cancellation and parent expiry still end the Download.
Completed transfers go directly to the existing publication/association path,
without a Service post-check. Other Paper tasks retain their own admission rules.

A Body reservation binds the Repository root and UUID, task, concrete primary
identity and original generation through association. Later qualifying aliases
retain that authority. A candidate remains subject to the identity evidence
captured for its transfer.
Optional OpenAlex credentials and authorization are captured at task
initialization. The query registers its dependency when reached. Revoked access
fails that source and leaves independent candidates available in the original
attempt.

## One lazy source coordinator

The public service builds `PdfTarget` from saved direct identity and validated
target-bound discovery facts. Arbitrary `MetadataSource` URLs, another Work and
related Preprint identity cannot become the target. Preserve qualified URL/DOI
spelling, multiple DOI path segments, signatures and necessary Referer.
Ordinary discovery entries without an explicit Referer inherit the current
qualified article URL, including a resolved Document route, without another
page request. Explicit Referer, native actions and trusted initial candidate
context remain unchanged. Session transport keeps its existing origin and
HTTPS downgrade projection. Reader/response continuations retain their supplied
context, including an intentional absent Referer.

For a verified DOI-free PMLR publication, the publisher's own article page
supplies the target key and Body URL. P2 accepts the corresponding article PDF
on PMLR or its official volume repository. The saved source records the
published version after successful transfer.

`PdfDiscovery` owns source order, de-duplication, reader/redirect chains and the
remaining parent budget. After the EBSCO opportunity below, P1
templates lead the existing source order. Among already qualified P2,
saved P3 Meta and stable saved P4 entries, direct PDF candidates precede Reader
or form work and optional missing-input API queries. Equal kinds keep their
source order; this preference applies to every platform. Existing P4 URLs need no article reload for
a partial snapshot, missing Meta field or unrelated refresh locator. After
failure/missing or a dynamic entry requirement, PDF-only refresh supplies current
P3/P4 with the same direct-before-Reader preference; exact-target OpenAlex P5 remains last. P1 success makes later
queries/pages zero. Known Atypon journal Hosts without a dedicated P1 template
share the R039 direct DOI entry; a failed direct entry retains ordinary later
sources. Current Document entries and newly qualified templates use the same
direct-before-Reader preference, including candidates qualified by an API result.
Optional Reader work after an HTML response waits for the batch's other direct
entries; it resumes with its original response/context if needed. A valid response
chain, including the existing ScienceDirect article-backlink recovery, stays in
its source. Query variants of the same rule/endpoint remain that source's
fallbacks rather than interrupting its Reader. R024's generated ScienceDirect
entry starts with `/pdfft?download=true` and keeps plain `/pdfft` as a fallback.
Refresh never repeats tried P1/P2 URLs, restarts the
missing-input API sequence or turns an action/refresh locator into a stable GET.
It retains the current Document's observed content URL and identifiers. After
its current P3/P4 clues, these may qualify previously unavailable templates before
P5, still bound to the original Paper.

A visible label or explicit supplementary-material section in the current article
can disqualify that exact resource across Meta, site links, subsequent responses,
Reader handoffs and the final transfer URL. Matching ignores fragments and normalizes
the scheme, host and default port while preserving path and query spelling. Hidden
label text does not qualify a link. A conflicting DOI or an explicit non-body
record type in the page head also disqualifies a verified continuation. New Document snapshots filter the candidates while
the page still supplies their roles. Old snapshots retain whatever evidence
their saved URLs carry. Explicit publisher PDF routes compare the resource's
own DOI with all direct DOI identities of the Paper. Opaque repository and signed
URLs, accepted manuscripts and names containing “supplement” remain eligible
without independent negative evidence. A disqualified completed transfer is
cleaned before the next candidate can publish.

For a journal article with a DOI and one assigned EBSCO Service, ordinary
Download starts with the EBSCO DOI search. A saved Journal ISSN
assignment remains usable when the publication type is missing. A source-local failure
or missing eligible body returns to the existing order within the same attempt.
The native search requires a verified EBSCO target and can open it through the
assigned CARSI or Direct Service. An unclassified Direct entry can be tried at
the existing institutional fallback. The Browser verifies the EBSCO landing
and current Document before searching. A deferred publisher challenge can
give EBSCO a turn before opening another publisher page. Independent sources
keep their own authority.

A verified profile can be reused by the same Service in its current Session.
When the retained entry is still needed, follow its actual Community link or
submit its visible native form once. An authentication block on the Viewer GET
can resume at the same Viewer with the verified record as its Referer. DOI search
resolves records within the current profile. Repeated links for one record count once. The main record DOI
or a previously confirmed record establishes identity. Titles help distinguish
results when stronger evidence is absent. A real identity conflict or different
plausible records remain explicit failures. The existing authorized details
lookup can supply PDF links from the search page when it confirms the selected
record's DOI. The optional lookup uses the existing page-load budget within
the Download deadline. Otherwise follow the current result link and read the
record page. Discard links from a details response with a conflicting DOI.

Try the verified record's PDF links in order. A returned JSON URL or an
observed HTTP redirect can continue through the same Session stream. A link
discovered from results uses that page as its referrer and retains the selected
record for fallback. If direct entries fail, use the observed Viewer or open
the verified record through the current profile's results. Its identity
evidence applies within the verified profile. The Viewer can supply
a PDF response observed on its owned GET. The stream preserves the actual
Referer policy and checks the final transfer. Record and link details stay
operation-local. The task releases its temporary pages at settlement.

The [source catalogue](pdf-source-discovery.md) owns rule applicability. Conditional interfaces are skipped when their actual prerequisites
are absent; no publisher-key settings product or generic header capability is
added.

Python may read API/JSON/HTML discovery responses within the parent operation's
deadline. The selected Chromium Session receives the first actual reusable PDF request. It does not
follow an HTTPX PDF GET/HEAD probe. PDF-only refresh uses [Document access](browser-documents.md) and never recollects
completed Date/Abstract. Known Reader entry/HTML parsers retain their platform
qualification. Actual ordinary GET HTTP redirects use the common Session chain;
their target need not match a filename, PII or publisher CDN list.
An R024 Reader can settle after a verification POST at its exact ScienceDirect
PDF asset. With a current HTTP 200 Document and no PDF clue, it can hand off
the previously observed main-frame GET for the same origin, path and query
with that GET's Referer. The ordinary Session transfer still validates the
body and owns any required access recovery.
Unknown pages are not a crawler. Login/access refusals, missing entries and Reader failures are recorded for that source and allow other qualified candidates after actual cleanup. Only the fixed qualified native entries execute actions; inapplicable
entries are finite condition skips, not pending or successful transfers, and do
not manufacture `fallback_used`.

Only a normal transfer whose small content prefix identifies PDF permits completion. Ordinary candidate failures
may advance sources within the same remaining budget; cancellation, task revocation,
expiry and local file/database failure stop the operation. A completed body is
protected even if a later guard, notification or cleanup reports failure.
`pdf_source` and `fallback_used` are committed with the successful association:
conditional skips, reader/redirect continuation and same-candidate retries do
not count as fallback. Historical bodies retain unknown provenance rather than
deriving it from their origin-only source URL.

`submit_body_download(..., candidates=...)` remains a trusted internal fixture/
caller seam. Its finite confirmed candidate mode is not the public discovery
algorithm, and no public endpoint accepts that input.

## Session stream and resource settlement

Authenticated Main dispatch alone accepts `stream_paper_body`. Private bridge
data contains the captured root, output proof and limited candidate context;
PDF bytes never cross the bridge. Main waits for the existing business Session,
pins only an explicitly bound access context and uses the unique `SharedSessionEvents.fetch`
with Chromium credentials. Cover omission and a default Session are not reused.

Stream targets require public URLs and public DNS preflight. Main stops an origin
or explicit API-credential-scope escape before the next request and returns the
observed HTTP redirect to Python. The same candidate chain issues the next GET
after target/DNS checks, retaining source and actual Service authority.
Destination cookies come from the business Session; explicit source API keys do
not follow outside their fixed HTTPS Host/path. Ordinary redirects do not count
as source fallback. Invalid protocols, internal targets and actual loops remain
refused; no CDN URLs are guessed. Referer uses
`strict-origin-when-cross-origin`, including HTTPS-to-HTTP suppression. Private
request markers leave no outbound header. Renderer cannot configure API secrets.

Already received HTML/JSON is parsed for qualified next hops first.
A necessary fixed Reader uses the Browser and its Solver. Its operation-local
`reader_result` carries the actual owned main-frame GET URL, observed Referer
(including absence), Cookie-context change and an opaque equality key separately
from persistable facts. Main keys Cookie states with a Session-local secret;
neither Cookie values nor these keys enter durable facts or diagnostics. Final body/CDN navigation
does not have to retain the starting Reader template. New navigation, changed
access context or a completed access barrier can permit Session continuation,
including the same URL without a new DOM link. Repeated unchanged responses/edges
stop, including a cycle back to a previously seen Cookie state; actual new Cookie
progress remains distinguishable without a fixed hop count.
Entry-request and Reader context keys remain separate observations, since an HTTP
redirect can lead to a Reader with a different Cookie path. One cannot overwrite
the other's progress.
An observed redirect without a context key retains the last known request state;
absence of new context evidence does not erase actual progress.
Reader, stream and subsequent redirects retain the captured access binding;
independent sources start without it. No Cookie values cross the bridge.

Main uses backpressured `pipeline`, flush and actual writer close. Its
`stream_complete` reports successful transport before the guarded association transaction. Progress is throttled and
projected as finite received/total bytes with task/attempt/sequence; zero or
absent total means unknown. File proofs, roots, signed URLs and exceptions stay
private. The same response supplies exactly one five-byte `%PDF-` type observation,
independent of HTTP MIME. The prefix is replayed into the original backpressured
pipeline without losing bytes or issuing GET/HEAD again. HTML carrying PDF MIME
cannot become a body. An ordinary Session GET rejects a single HTTP 206 whose valid
`Content-Range` proves a strict subrange of a known representation. A range
covering the whole representation remains eligible. This check uses the response
headers and applies only to the unassembled Session stream. No Content-Length equality, minimum size, EOF/structure/text/
identity/hash/version validation is added. Non-PDF responses are read up to
the bridge's message capacity. If a read ends early, complete usable fields
remain available and the observation is marked partial.
Their access classification uses the exact response's Cloudflare mitigation header,
real authorization/status errors and contextual verification/login/denial structure.
An optional password field, hidden hCaptcha, background Turnstile/jsd script or
ordinary `access denied` text is insufficient. Current CPE/Incapsula denial evidence
remains distinct from auxiliary resources. When discovery reaches a Cloudflare
challenge on an ordinary stream GET outside the fixed Reader routes, the body
owner can request a temporary verification Page for the exact observed URL.
An eligible ready entry can still finish before deferred recovery. The owned
Browser Page can load public navigation and verification requests across
origins, including POSTs dispatched by the site. Main checks public destinations
and the original task and Service. The Page uses the common observer and parent
deadline. Only an observed qualified GET can become a Session body request.
Main stops a recognized body response at headers. HTML without body headers
reaches the usual access probe so a further challenge can be observed. A fresh
signed URL and observed Referer belong to the confirmed main-frame GET. Within
the same native operation, Main captures that
Page's selected partition context before it drains. If a warm response arrives
before the Page commits a Document, the original native request's still-current
Cookie selection can supply missing names once on that exact GET. Main checks
those values against the same Session at dispatch and keeps current same-name
credentials. The values stay inside Main. The stream receives the actual
PDF bytes and settles its writer before the host can publish and associate them.
An identical request, response and access context stops further recovery. The
real same-Session access state can permit a new attempt. API-key requests, generic
authorization errors and form actions keep their own paths. Solver state cannot revoke a
completed transfer. Access classification remains
local to the current response. Independent sources continue under the original
parent deadline; cancellation, invalid task authority, unfinished resources and
actual file/database failure still stop the task. Missing credentials/native
capabilities are explicit skips rather than invented cancellation or file errors.
Shared origin/Session cooldowns retain Retry-After delta/date instructions and use
the actual supplied parent deadline, without an additional 30-second wait cap.
Python Provider recovery similarly uses its supplied parent deadline; the existing
90-second standalone-operation budget applies only when no parent is supplied.


Once `pipeline` returns normally, the completed writer result is retained. Its
network deadline is retired; late cancellation, Prepare revocation or page
changes cannot revoke that transfer. Python discovery recognizes the complete
result before its generic post-request check and stops the original network timer
before publication/association. Incomplete candidates still check cancellation
and deadlines before following another source or request.

## Native output and accepted cancellation risk

The R059 form selector can identify a download in the article navigation toolbar;
related, reference, supplementary and foreign-identity controls stay excluded.
The current form uses its original fields. Its observed POST→303→PDF path is
supported through original request/frame handoff. Destination checks and scoped
headers preserve that response; no action is copied or replayed. This remains
separate from ordinary R024 Session GET and Reader continuation.

`native_paper_body` uses a separate fixed action capability in Main/BrowserRuntime
and the isolated Document preload. It opens the Paper entry through access waiting
and reads PDF-only snapshot clues. Prepare and dispatch locate the current R059 form
from that candidate; they cache no DOM node or page
identity. Equivalent duplicate controls, hydration and same-frame history changes
do not deny the action. Multiple forms must also have equivalent successful
controls, compared only in the live renderer. A missing current link/form makes
that candidate unavailable. Native
forms retain their current successful controls and Session; POST bodies never leave
the page for reconstruction. The dispatch acknowledgement prepares Main before the
actual action and binds the exact navigation request, frame, owner and item. A named existing form target
is resolved to its unique native frame before dispatch. A matching name in
another Page is refused before action. An absent named target reserves child
capacity and accepts only a new iframe or popup with that exact native name;
an unrelated `_blank` popup cannot consume it.
Every new iframe destination must have the original Document as its native
navigation initiator; creating a child alone grants no download registration. An action-created iframe or
popup registers before its first PDF response; child pages use the same physical
quotas. The scoped attachment override changes only the qualified navigation's
headers and retains its response body. Read-only probes stay read-only, and
unrelated frame activity has no file authority. Registration has no independent
frame-count veto: earlier unrelated child frames cannot exclude a later proven
action target. Once a DownloadItem is bound, its transfer follows the actual item/request result;
subsequent source-page navigation or control removal cannot revoke it. New requests
cannot acquire the item by reusing a URL or frame name.

The unique Session listener synchronously sets the managed save path, reports
bounded progress and waits for actual DownloadItem terminal. Interrupted updates
defer cancellation out of Chromium's observer callback and retain the interrupted
reason; no resume or automatic action replay is added. Sources remain owned until
item terminal and actual page destruction, including no-item/late-item cleanup.
A remote interruption is a source failure only after those resources settle and
the owned private output is cleaned. An observed local output error takes
precedence, including when the item also reports interrupted. User cancellation,
parent expiry, stale task authority and unconfirmed resource close retain their
task boundaries; none is reclassified as a remote failure.
The item's deadline timer and abort listener retire at `done`. Actual final
`completed` outranks an earlier interrupted observation and late page/access/
deadline signals; the actual owned output must still be obtained. Progress is
optional: a terminal DTO can supply the first actual inode observation.
At actual item completion, the verified no-follow output descriptor supplies the
same single five-byte type observation. MIME and filenames are only hints;
non-HTML qualified navigation responses may become managed items regardless of
MIME. Fixed form destinations also retain HTML-mislabeled PDF bytes through the original item. Ordinary Reader HTML executes through Document access rather than this form capability. A non-PDF item is an owned
candidate failure and its temporary output is cleaned before another source.
In the current item implementation, only a normal completed PDF item with verified
actual output enters the common publication/SQLite path. The private success DTO
requires `native_complete`, `pdf_type`, `transfer_complete`, actual `output_file`
identity and `final_url`; it does not require a DownloadItem or a prior progress
event. Ordinary GET uses the existing `stream_complete` contract and writer close.
A filename, viewer display,
`will-download` or stream EOF alone cannot complete the Paper.

Native output reserves an exclusive `0700` directory at
`Documents/.downloads/<paper UUID>.<attempt>.<task ID>.<candidate ID>.native/` and initially leaves
`body.part` absent. Chromium does not promise to reuse a precreated stream inode;
Main observes its actual regular-file inode and Python independently checks it
before publication. Before any inode is adopted, a progress observation may see
Chromium's empty destination reservation already unlinked (`nlink=0`); it remains
pending and supplies no output proof. Progress can also find that Chromium has
removed the partial file during interruption. With the owned directories intact,
that observation supplies no output proof. Every accepted observation after
adoption and final completion still require the same regular, singly linked inode. Each attempt has a
distinct path for each physical native candidate, so a cancelled item cannot later unlink a fallback candidate's output. Existing recorded temporary capabilities remain eligible only for exact owned cleanup. Directory/file replacement,
symlinks, unrelated links and unknown objects still cause application refusal;
final body publication remains no-clobber. Application cleanup never deliberately
unlinks an unproved replacement.

**Accepted limitation:** Electron 45 gives Chromium a pathname, not an output file
descriptor. If another process replaces this private temporary file or directory
during transfer, cancellation/interruption cleanup can delete the replacement,
even after Main detects the change and refuses it. Chromium's asynchronous
path-based deletion may run after `done(cancelled)`; that event confirms the item
terminal, not that every file-worker action is finished. Cancellation therefore
does not carry the stream writer's close guarantee. Unique attempt paths prevent
ordinary retries from reusing the old pathname, but cannot guarantee a manually
or externally installed replacement survives.

This measured race remains an accepted native-output limitation. It does not
grant arbitrary file access, weaken final publication or relax local
open/locate safeguards. No occurrence rate in ordinary use or general
website ability to delete arbitrary user files has been established. Keep other
programs from editing `.downloads` during an active transfer. Real `/dev/fd` sink
probes failed; fixed sleeps, extra downloads, permanently retained descriptors
and POST replay are not used as substitutes for a cleanup acknowledgement.

## Managed publication and final transaction

Managed originals use `Documents/<paper UUID>/<material suffix>/original-<task ID>.<ext>`.
The material directory also owns its current document-processing result. Each
attempt publishes to its own original pathname, keeping the current original
readable until replacement succeeds. Streams use
`Documents/.downloads/<paper UUID>.<attempt>.<task ID>.part` on the same filesystem.
`ManagedBodyFiles` pins no-follow directory descriptors and, for streams,
exclusively creates the regular inode. Workspace ancestor pins last for the attempt.
After a failed candidate's writer or item settles and its owned staging output
is cleaned, its directory pins close before the next physical request. The winning
candidate keeps its pins through publication. Cancellation while the Future is
pending keeps the worker, browser owner and staging output occupied. A cancelled
Future or an explicit `resource_closed: false` leaves the original reservation
and output proof held for unconfirmed cleanup and prevents another candidate
from using that path. Native output uses the observed inode
described above. Private output facts record Repository, Documents, Paper,
material, staging and disposal directory identities and the actual file inode.
Main verifies those directories and its opened descriptor without truncating or
following the output link.

Publication is atomic no-clobber link, never exists-then-replace or numbered
copies. The created permanent link is checked against this output and synced as
part of publication, with the original Workspace/Documents directory identity
and Paper/material directories confirmed at that boundary. Temporary-link removal
and empty native-directory cleanup
are auxiliary: failure records a bounded diagnostic and does not revoke the
publication or prevent association. A residual temporary hard link does not make
the associated body invalid for Open/Locate. Removal moves the addressed entry without clobbering to the private
disposal directory, verifies it and unlinks only the proven object; a substituted
object is restored without overwrite. Directory/target replacement in these
application operations preserves unknown objects and fails the operation.
Chromium's separate cancellation cleanup has the accepted exception above.

After transport/writer settlement, `complete_attempt` publishes the output and
uses one short `complete_download` transaction for the original, successful
provenance, completed status and revision. The association reads the proven
original's five-byte PDF signature independently of filename or MIME and
registers first processing for PDFs in that same transaction. Network and long file work occur outside SQLite
write transactions. At association, Python rechecks the original Repository,
Paper, attempt, write ownership and the published inode in its live material
directory. The final file check is independent of auxiliary directory cleanup.
The returned committed record establishes
success; no final reread, notification, diagnostic or owner-release write is
required. Duplicate terminal delivery is idempotent.

Filesystem and SQLite commits have separate failure boundaries. File/DB
publication failure stops discovery and cleans up only proven unassociated
output. A successful repair or replacement retires only the proven prior
original. Membership and exclusion leave original ownership intact.

## Local body operations

Open and Locate use the current association and verify the original Repository,
Paper, material identity, generation, and live no-follow directory/file proof.
Renderer paths and old output proofs do not grant native operations. The host
and Main retain ownership until the actual native work ends. They hold no
settings or SQLite lock while waiting for the shell.

Before shell dispatch, Main verifies the captured file and asks Python to
confirm its current body association and generation. Successful Open and Locate
return the shell outcome separately from any projection refresh error. Confirmed
absence marks the current material unavailable and advances its generation and
Paper revision. Permission, unsafe path and shell errors preserve the association.
The prior acquired fact and original source evidence remain durable. A missing
file does not restore eligibility for metadata writes.

## Projection, restart and evidence

Workspace Papers and Library Papers share the Reader, with Download or Import
for a missing body, Open and Locate for an available body, and Cancel during
active acquisition. The same Download and Import controls repair a previously
acquired but missing original using its observed material and original task
IDs. The Materials section offers local Supplement import and verified paths
to available originals and processing results. Research MCP exposes explicit
replacement, Supplement URL download and processing retry.

Admission releases the page request lock. Reader navigation and Workspace
management stay available. Body admission, changes in byte progress, source
observations, cancellation, cleanup and actual release invalidate the affected Paper. The renderer
coalesces these hints with persisted changes and fetches a bounded batch by ID.
The body/completed transaction updates the same Paper across all views. Paper revision orders saved content. The
Host's observation order covers runtime state, including release with no
current task and a reset byte sequence. Late callbacks stay bound to their
original reservation and token. Paper updates preserve selection, reading
position, filters and drafts when the paper remains valid.

The shared Paper response exposes the saved `download.status` and the matching
owner's `download.active` and `download.cleaning_up`. `occupancy.download`
accounts for retained resources from earlier attempts. Display reads copy finite
progress, source observations and cleanup warnings under the Paper gate.
Bridge connectivity and Host admission changes invalidate affected
availability even when no Paper is written. The acquisition receipt and live
projection provide the task ID and attempt for Cancel. Reusing an existing
original returns its material ID without a transfer. Open and Locate use the
top-level `body_generation` while the original is available.
A successful Open or Locate can carry a warning if descriptor closure is
unconfirmed. That operation remains in the Paper occupancy summary.

The Repository stores confirmed acquisition, current availability and the
original file identity under the Paper UUID and material suffix. An association
commit persists those facts with the exact acquisition attempt. Later loss
changes current availability and preserves the original acquisition facts.

Startup normalizes interrupted old attempts without queue/network/action replay;
completed bodies remain. In the current lifetime, a failed terminal write retains
only the exact ended attempt token, outside active owners. Projection reports
storage failure without changing revision; the next explicit operation retries
that token's necessary terminal write. Persistent storage failure remains a
storage error. Successful increments survive; no new attempt or replacement
Repository can be modified by the old token. There is no orphan scan, filename-based ownership recovery,
persistent replay queue or resume engine.

### Current evidence and follow-up

R024 ordinary GET uses the production Session pipeline, including real PDF with
HTML/XHTML MIME and no item. Controlled public Download fixtures verify one body
request for direct success, exact permanent bytes, reopened SQLite original
Paper/attempt association and actual resource release. Reader fixtures cover
signed final navigation outside its starting template, repeated actual Cookie
progress without a DOM link and no-progress fallback. Other ordinary URLs use the
same transport; this is not a claim of universal publisher compatibility.

The [16 November 2026 response-capture study](https://github.com/dylaaan-booob/allfold/blob/5ef93750b03d0e35e2c2a5b73d2693bfc1845d91/docs/pdf-response-capture.md)
records why Response-stage Fetch could not expose the original transfer terminal.

Source failures do not stop independent candidates. P1–P5 remains lazy and stops
at the first actual PDF completion. OpenAlex preserves best-first deterministic
order across all qualified distinct locations. At the first refresh locator it
can request fresh results, then merges/deduplicates them with the remaining stable
cached URLs. Provider unavailability, failure, not-found and empty refresh results
cannot erase those URLs or require a successful API request before consumption.
IEEE, Springer and Elsevier match actual records and fields in their responses.
Durable discovery retains normalized, deduplicated facts in one snapshot per
capability. The native Document payload and safe URL rules still apply.
Discovery tracks compact request and response fingerprints, including access
context. HTTPX keeps its own redirect limit and checks each actual destination.
Download and its recovery share the effective deadline fixed at worker claim.
The optional caller deadline also covers queueing. See
[queueing and execution deadlines](paper-tasks.md#queueing-and-execution-deadlines).

Reader/HTTP continuations use actual operation results, response observations and
Cookie progress to stop unchanged loops. This does not authorize a form/POST replay
or give unrelated frames/operations output authority. A signed URL is not
classified as a one-time action solely because it has signature parameters.

Completed transport/local actions survive late signals and auxiliary failures.
Actual unfinished I/O retains its original owner; a cancelled Future or returning
callback is not physical settlement. File publication and database association
remain necessary separate operations. There is no local completion phase,
additional business state, second deadline or automatic recovery queue.

Tests use isolated real host/SQLite/files, authenticated production bridge/Main,
temporary-profile Electron, controlled HTTP and shell adapters. Public stream,
public original-item composition and rendered reader evidence are distinct from
real-site and OS effects. Actual default-app/file-manager effects, real
publishers/institution sessions/proxies/CDNs and manual challenges need relevant
live evidence. Source observations record the
phase, rule, fixed result or dispatch fact, applicable saved Service ID and physical
candidate index. A later dispatch establishes that a subsequent candidate was
actually attempted, even if its result is pending. Reader/redirect continuation
and same-candidate retries retain the same index. The current attempt's source and
recovery observations follow its exact token through completion and release, with
no eviction caused by unrelated Papers. Logs Reset, a newer attempt, Paper deletion
or Repository rebinding clears the applicable transient observations. SQLite keeps
the final reason and provenance. No signed URL, HTML, request body or Cookie
is exported. Report relevant verification and unverified effects. A PDF viewer
display does not establish successful publication and association of a managed
original.

## Scoped manual acceptance

Use a disposable configuration and Workspace containing only test Papers. Start
from the revision under test and an identified Paper with an Abstract; reuse an available access
session where needed rather than retesting institution Login or Prepare itself.
Choose from these effects when a change needs evidence beyond isolated fixtures:

| Affected area | Minimal human check and expected result |
| --- | --- |
| Ordinary GET and original form | From a ScienceDirect test Paper, click **Download** once: direct PDF uses Session, while necessary Reader access may precede another GET. Add an accessible R059 Microbiology example for original-action behavior. The shared Paper reports the acquired body and its managed PDF opens. A viewer alone is not success. Record access denial separately from transfer failure. |
| Retained reusable publisher paths | Use one known IEEE reader example and one Oxford/Silverchair CDN example, because the unified source coordinator and shared Session hooks affect their routing. Both complete through public Download without a second body or new save step. Do not expand this to every publisher. |
| Service-scoped access and independent sources | With a disposable Paper whose Service is unprepared, download an ordinary accessible candidate. Open the saved entry on demand for an institution-bound Reader. If the Service is invalidated during unfinished access, only that operation stops. An independent source can succeed after cleanup and the skipped Service reason remains visible. |
| Cloudflare modal and ignored input | On an authorized sample with a visible blocking Cloudflare modal over readable content, confirm the common Page solver remains pending until the modal actually clears. A first ignored checkbox click may be tried again while the same unchecked control remains actionable; optional/hidden widgets do not start access handling. Offline fixtures establish mechanics, not live-site success rates. |
| Download interaction and cancellation | On one sufficiently slow test download, switch Papers and return, cancel that exact unfinished attempt, wait for actual settlement, then explicitly retry. Progress follows the right Paper and unrelated work continues. Cancellation before transfer completion leaves the association unchanged. A late cancellation after successful publication and commit preserves it. |
| Local Open and Locate | Use **打开 PDF** and **定位 PDF** on a synthetic test Paper. Check that the default viewer and Finder address the same managed original. |

Path/object replacement races, frame/IPC forgery, page quotas, schema forward
changes, SQLite failures and maintenance interleavings belong to isolated
automated tests. Do not manually replace active temporary files to reproduce the
accepted deletion race. No blanket Login/CARSI, WoS, Zotero, Settings, Journal,
Cover, installer or all-workspace navigation acceptance is implied by a body change.

For relevant Allfold/Zotero paired acceptance, use the same DOI,
platform and access/authentication state, fresh disposable libraries and the exact
reviewed software versions. Record each application's observed source order,
actual PDF receipt, file placement/association, elapsed time, manual intervention
and failure point. Select ordinary OA, institutional full text, misleading MIME,
HTML Reader, repeated navigation, challenge and failed-source/later-success cases
where available. Run each application's ordinary UI once, then its local open/
locate/Trash equivalents; record a visible viewer without saved association as
incomplete. Use explicit retry only after actual cancellation cleanup. Preserve
personal libraries, credentials and sessions during live checks. Record observed
paired results and pending checks separately; isolated servers and upstream
implementation statements are not paired live data.
