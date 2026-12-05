# Local history and diagnostics

Allfold keeps two bounded local projections. **Task History** in Settings Diagnostics
shows coordinator-confirmed business tasks and results. Structured **diagnostics**
explain the native and Python operations behind those tasks. Workspace Search History
records research queries and results in the Repository.

Login and Cover Search share explicit
workflow/task identities. Native requests have their own request IDs. Service and
page metadata come from the existing invocation snapshots and page associations;
logging does not grant browser or institution-credential authority. Native
completion can precede Python validation and guarded writes, so only the owning
coordinator finishes a business history record. Login includes each saved Service outcome. Retired Import/Enrich product kinds are no longer projected or accepted as new task results.

History invalidates the shared business subscription when a visible record
starts or ends, a Reset changes the retained view, or native or Python integrity
changes. Record and integrity changes can be visible in memory even after a file
write fails. Native reports carry only diagnostic sink status. Repeated reads of
the same native status produce no additional invalidations. The open History
view reads the latest snapshot when needed and retains filters, selections and
explicit refresh. Its former running-record timer is retired. Foreground task
terminal and release notifications are independent of History writes.

Recovery uses the same workflow, task and Native request IDs. Provider attempts
carry workflow and task IDs when available and retain their separate physical
request counts. Recovery events record the action, bounded attempt and wait
evidence, reviewed failure classification, and old and new Page IDs where
applicable. Numeric Chromium errors and HTTP statuses remain separate from
stable business codes. Retained page-load events remain readable.

History retains the recovery count and last outcome by action, with the first
and last reviewed evidence. The operation accumulates this summary in memory
and passes it through the final result. Log rotation or a failed event write
cannot remove the summary from a settled result. Manual Browser activity after
settlement cannot change that result.

## Metadata and body evidence

Paper dates, provenance and preprint evidence come from the shared Repository.
Paper text, raw Provider responses, credentials and sensitive URLs stay outside
diagnostics. Task History records activity and diagnostic export references.

PDF discovery is separate from successful transfer provenance. Local
diagnostics report bounded source/rule/failure categories, never current signed
URLs, Referer secrets, Cookie/Authorization, raw response bodies or DOM. Candidate
construction and a normal HTTP response do not create a successful `pdf_source`.
The PDF-only native action uses the same reviewed operation diagnostics and
actual settlement boundary; it adds no public Download history product. The
[discovery specification](pdf-source-discovery.md) defines stop/fallback semantics.

`pdf_source_result` records source phase, rule, reviewed reason, origin-only location,
physical candidate index, and observed fallback. Successfully dispatched native
commands carry `attempt-started`. Responses and transfer results are observed
separately. Reader/redirect continuation and retries on the same source keep
its index. Current observations and validated recovery facts follow the exact Body
Acquisition task through settlement, including when other Papers are active. The
recent export includes the current source observations without adding file I/O to
the Download worker. A subsequent attempt, Paper deletion, Repository rebind,
restart or Logs Reset clears the applicable transient evidence. The SQLite task and
material records retain their own final reason and provenance.

## Storage and limits

Electron initializes a diagnostics directory inside its standard application logs
directory and passes its absolute root and a new startup `runtime_id` to Python.
Each canonical configuration path has a SHA-256 scope. Its Python and Electron
writers own separate subdirectories under `scopes/<scope_id>/`. Standalone isolated
application fixtures use a supplied root or their own application-data directory.
Logs are independent of the Repository and the Journal/Service SQLite databases.

Set retention in the application YAML under `diagnostics`. Python and Electron use
the same startup `file_bytes` and `files` settings for their separate event logs.
An ordinary Settings save preserves these values. Restart after editing them.

| Field | Default | Applies to |
| --- | --- | --- |
| `history_bytes` | 1 MiB | Python Task History file, including per-Service results |
| `file_bytes` | 1 MiB | Each producer's JSONL event file |
| `files` | 4 | Event files retained for each producer |

Rotation discards oldest files. History discards oldest records when the byte
budget is reached. A decreased startup budget drops event files outside the new
limits and trims History to fit. Integrity metadata reports rotation, omitted or
invalid events, evicted history and recording failures. Separately exported ZIP
files are user-owned. Directories use mode `0700` and managed files `0600`.
Writers reject unexpected ownership, links and replaced targets, and do not retain
an open event-file handle across Reset.

Recording failure leaves stderr available and marks evidence incomplete. It cannot
change a decided business result or replay a business action. Normal writes are local;
there is no automatic upload. Abrupt process or power loss can lose events that
were not written. An unfinished task from an earlier runtime is presented as
interrupted, never inferred successful.

## Event schema and privacy

The data-only [schema](../src/allfold/diagnostic_schema.json) defines the
allowed field names, types, enums and identifier formats. Producers validate
before persistence; the exporter independently validates stored records again.
Arbitrary strings are excluded rather than merely truncated. Retired Zotero/
attachment-save events and their dedicated fields are no longer accepted by
either producer or export validation; existing files remain untouched and
invalid records are counted. Current `article` page roles, native request IDs,
parent task relations and local-body `attachment` stage remain valid.

| Field | Meaning |
| --- | --- |
| `time`, `level`, `event`, `source` | UTC time, detail level, reviewed event name and emitting runtime |
| `runtime_id` | One application startup |
| `scope_id` | Opaque canonical configuration scope; no configuration path |
| `workflow_id`, `task_id`, `parent_task_id` | Explicit business grouping and parent/child identity |
| `request_id` | One native invocation, separate from its business task |
| `service_id`, `paper_id` | Reviewed saved identities, without names, DOI or content |
| `repository_id`, `attempt` | Captured Repository UUID and bounded current attempt |
| `page_id`, `source_page_id`, `role`, `generation` | Descriptive page association and navigation generation |
| `stage`, `step`, `code`, `status`, `net_error` | Reviewed operation stage, stable failure code and bounded network evidence |
| `imperva_edet`, `imperva_incident_id` | Optional numeric code and support reference from a recognized Imperva response. The event's UTC time records when Allfold reported restricted access or began waiting for verification. |
| `outcome` | Explicit business, native or transport result; native/transport completion does not establish a durable body association |

Default diagnostics exclude credentials, Cookie/Authorization, request and response
bodies, full URLs, research content, DOM/HTML, screenshots, raw Console output,
raw exception objects and unreviewed stacks. Page destruction or reuse does not
remove already retained events. Associations are never reconstructed from time
proximity or a page's domain.

At cross-runtime handoffs that help locate a fault, use schema-approved stages
and reason codes, with bounded counts where useful. Keep the specific reviewed
cause available in diagnostics when the caller reports an overall failure.
Where the distinction matters, separate native export or transfer completion
from record conversion failures and Repository commit failures.

The saved Settings Log Level controls optional technical detail on application
startup; changes take effect after restarting. Settings also shows the active
level for the current startup. An explicit
`ALLFOLD_LOG_LEVEL` environment value overrides it for both runtimes. Necessary
task starts, final results, state transitions and failures remain recorded at all
levels; user history is independent of technical verbosity. Configuration changes
retain existing workflow-stop rules and do not migrate active Service mappings.

### Main UI exceptions

The main Allfold document installs its collector before the application scripts.
It listens for script errors and unhandled Promise rejections. A startup Intro
failure uses the same channel. Each report carries a fixed category and a known
error type or `Unknown`. When available, the renderer resolves a frame against
an exact list of packaged scripts and retains its static identifier and bounded
line and column. It reads the current view, applicable Workspace or Library
layout, Palette identifier, effective mode, reduced motion and viewport size at
the time of the fault. Missing location or presentation data is allowed.
The schema retains the retired ROOM layout and its three script identifiers
at their original enum positions so recent exports can still read older events.

Only bounded integers (including enum indexes) and the reduced-motion flag
cross the sandbox IPC channel. Main checks the sender and main document frame,
validates the payload independently and emits an Electron error with the fixed
code `ui_exception` under the current startup and configuration. Category, error
type and optional script/line/column identify a fault. The renderer suppresses
repeats. Main retains at most 24 distinct fingerprints per startup, including
across renderer reloads and Logs Reset. Filtering happens before any file write
or integrity notification. The recent export shows the code in `key_errors`
and the controlled fields in `events.jsonl`. These faults have no business
associations and create no History tasks. Resource errors, external Browser
documents, Workers and raw error messages, reasons and stacks are outside
this collection.

## Local export

Task History offers **导出本次诊断** for a retained task. Settings offers **导出最近诊断**
for problems without a selected task. Exports use recorded identities and retained
files, so the original page need not still exist. A task export collects its
explicit workflow across all retained dates and startups. Recent export collects
all retained current-configuration evidence, including older startups and current
Body Acquisition source observations.

The ZIP contains `manifest.json` (version, environment, scope, storage limits and
integrity), `summary.json` (recorded task relations, outcomes, errors and uncertainty),
`events.jsonl` (validated events ordered by UTC time), and `README.md` (field
meanings, privacy and evidence limits). `time_range` states the included event
range. The error summary includes every retained error in the collection. Missing
or rotated evidence is disclosed.
Native or transport completion remains separate from durable body completion in
the Paper library; filenames and response observations do not establish it.
Export creates a local download only. Users decide whether
to share it, and Reset never deletes previously downloaded packages.

## Reset boundaries

**Logs Reset** is in Settings → Data. Its preview and one-use confirmation bind
the exact configuration scope, managed log targets and current content. The
operation verifies CSRF and actual idle ownership and coordinates the native
writer. Other configuration scopes, Repository storage, settings, Library,
Browser Session and previously exported diagnostic downloads remain independent.

Offline fixtures cover scoped persistence, privacy, correlation, rotation and
reset. Real service and system effects require separate acceptance.

Fixed binding/access probes retain `page_probe_unconfirmed` and native lifecycle
errors. Snapshot parsing reports bounded local metadata/PDF diagnostics and keeps
successful channels. Service recovery diagnostics describe actual login barriers and the affected operation. The reading
contract is owned by [Document access](browser-documents.md).
Internal evidence values, HTML, scripts and URL query parameters are not diagnostic
fields. Imperva continues to emit only strictly validated `imperva_edet` and
`imperva_incident_id`; see [controlled Documents](browser-documents.md).


Configuration/User State revision fields are bounded correlation facts;
these whole-document revisions no longer by themselves revoke independent Browser
access. Workflow/task/request IDs remain captured operation identities. Exact
cancellation and access-context cleanup preserve unrelated owners and their
records. Native Page-close notifications transport the exact closed handle.

Native maintenance retains fixed `invalidate_access`/`release_workflow_pages` action names and
the `page_capacity` failure code. The retained `page_capacity_changed` diagnostic
value describes historical records; current limit updates preserve granted tickets.
`page_admission`/`child_page`
identify bounded capacity waits or refusals. Page-close reasons distinguish normal
task completion, retired attempts, context replacement/eviction/invalidation and
Session Reset. Diagnostics record fixed outcome codes and operation identities. Closed-page history does not imply that a
live task or prepared context still owns that Page.

Exact task identities scope cancellation. Runtime faults record finite phase and
error codes. Provider results and private request data stay out of diagnostics.

Logs Reset protects actual queued, API-only, writing and unsettled-resource work
even when no native Browser owner exists. Ended work with recorded faults is no
longer active merely to protect a final log write.


## Body state and local operations

`stream_paper_body`, `native_paper_body` and fixed `local_paper_body` use the common native/
Python operation ledger. `stream_complete` means PDF transport and closed writer;
only the later repository transaction means a completed body association. Local
open/locate/delete retain bounded outcomes and actual maintenance visibility,
without declaring a shell error to be missing or manufacturing file-manager
completion.

Successful `stream_paper_body` terminal events may include four relative,
monotonic integer marks: `stream_request_ms` immediately before the controlled
Session fetch call (after output/DNS/cookie preflight), `stream_response_ms` when
that fetch returns a response, `stream_first_byte_ms` when the prefix reader first
receives nonempty bytes, and `stream_closed_ms` after the pipeline and writer
close. They share the native stream invocation's start; they are observations of
these API boundaries, not wire-packet timestamps. Cooldown inside fetch remains
in the request-to-response interval. These optional marks carry no URL/headers,
do not enter public download state or the result protocol, and a failed observer
cannot affect saving. They do not replace the later file/database endpoint.

`stream_partition_cookie_count`, when present on the same native terminal event,
counts partitioned cookies selected by the qualified native page context. Zero
means a completed query selected none; absence means no usable query context.
It contains no Cookie names, values or headers. It may also accompany a non-PDF
response after resource closure and does not declare a saved body.

The ScienceDirect PDF Reader terminal can record the entry class
(`reader_entry`), landing relation (`reader_landing`) and
`reader_pdf_candidates` from the captured Document. When the Reader observed
a GET, booleans record request URL change and ordinary Cookie context change.
The terminal can also distinguish the last main-frame method
(`reader_last_method`), the most recent observed GET's relation to the
captured landing (`reader_last_get_relation`) and whether that landing matches
the requested ScienceDirect PDF asset (`reader_target_asset`).
The fields retain neither URL nor Cookie data and use the existing terminal
diagnostic after returning the native result.

Main logs successful stream/native/Open/Locate outcomes according to their actual
result, even when an abort arrives later. Main sends that terminal result before
the synchronous final diagnostic write, so Python settlement does not wait for it.
Auxiliary native cleanup uses the bounded
`task_cleanup_failed` event and does not rewrite a successful outcome. The Python
bridge does not duplicate Paper native terminal logs or native-sink status writes
on the result receive path. In addition to the initial handshake and the
diagnostic file read, native sink changes report current integrity through the
authenticated native bridge. Python records local missing/deletion/failure outcomes
after host lease release; successful Open/Locate already have Main's terminal.
Material and completion projections expose fixed
storage/file/cleanup explanations, never raw exception text or request contents.

Public download state exposes finite status, task/attempt, byte progress,
sequence, cleanup and successful source/fallback. Absolute roots, output proofs,
raw responses, secrets, signatures and exception stacks remain private. Durable
source URL remains origin-only; successful provenance is stored independently,
with unknown values for old bodies. Progress does not write every byte or create
a separate history product. Native transport completion reports the original
response and actual item terminal; only the common repository completion means
body acquisition. The documented native cancellation risk is not hidden by a successful
task result or a claim that `done(cancelled)` closes every file worker. Retired Translator/parent-item saving
enums and producer-less inference are removed; generic parent task ownership,
WoS and current body diagnostics remain. See [the complete contract](body-downloads.md).
