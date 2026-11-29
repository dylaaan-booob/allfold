# Workspace collection runtime

`WorkspaceTaskHost.current()` binds one verified Workspace lifecycle. Its registry
owns collection attempts and discovery/body reservations independently of a
foreground Run. Source Run IDs are diagnostic labels and never cancellation owners.

## Foreground admission

After necessary direct-identity resolution, call `registry.admit` inside the
existing `commit_run_workspace(snapshot, cancel_event=...)` boundary:

```python
handle = registry.admit(
    direct_ids=direct_ids,
    additional_identities=additional_identities,
    metadata=metadata,
    branches=complete_plan,
    service_id=document_service_id,
    expected_token=initial_paper.token if initial_paper is not None else None,
    allow_rebuild=(initial_paper is not None and initial_paper.metadata is None
                   and not initial_paper.excluded),
    source_run_id=run_id,
    caller_deadline=absolute_deadline,  # omit unless the caller has a deadline
    inputs=captured_inputs,
)
```

`initial_paper` must come from the Run's captured initial identity index, before
retrieval. An old Run must never reread a current placeholder token to authorize
reconstruction. A placeholder rebuild requires both its original unchanged token
and explicit rebuild eligibility. A new identity can create a Paper without an
expected token; a new identity that now matches an existing placeholder cannot
silently rebuild it. Run retains the captured search scope and Service allocation
through admission. The write boundary checks cancellation and actual Workspace and
database identity.

Admission stores base metadata, all reliable direct identities (including extra
values in one namespace), the complete branch plan and queued attempt in one short
transaction. The registry publishes its original owner under the same Paper gate.
It returns a `TaskHandle` for newly admitted or already active work, otherwise the
existing `PaperRecord`. Completed/failed/cancelled collections are reused without
automatic retry. Exclusion and conflicting identity ownership remain explicit.

Call `registry.register(handle)` after releasing the Run commit boundary, only
for a `TaskHandle`. `submit` combines both calls for callers that do not need the
separate boundary. Registration returns promptly; `handle.future` represents the
whole collection through actual cleanup and final durable settlement. Foreground
Run code must not wait for that Future. Failure to submit a worker records an
explicit failed/cancelled collection while preserving the base Paper.

The admission transaction uses captured inputs and in-memory authorization. Each
branch later initializes its own resources outside write locks, using the original
Service and Provider versions. A branch-specific access failure is failed work and
preserves independent branches and legal prior increments.

## Complete plans and independent branches

`BranchSpec(name, run=None, skip_reason=None, providers=(), service_id=..., mailto='', dynamic_providers=False, browser=False)`
uses unique bounded names. An omitted `service_id` inherits the admission's legacy
Service argument; explicit `None` declares independent API/public work. Declare
only the Providers a fixed branch actually uses. With `dynamic_providers=True`,
the necessary branch's supported choices describe discovery capabilities, not a
fixed authority prerequisite.
A skipped branch has an explicit applicability reason and no runner. An empty
plan requires `no_applicable=True`.
The production necessary branch uses the captured `crossref_mailto` for its own
client scope. Run-derived plans inherit that input from Run. Retry captures it at
the independent Retry boundary.

A parent scheduler owns Paper lifetimes. A separate scheduler runs leaf
branches, so parents waiting for children cannot exhaust the children's
worker pool. Production admission groups each parent by its planned Document
Service; the necessary API leaf remains independently grouped under `None`.
Both retain Service fairness; only native operations consume the
shared Session's physical page quotas. Every branch constructs and closes its own
repository, `BranchContext`, clients and request cache in its execution thread.
SQLite's thread guard stays enabled. Application-owned pacing is shared; Run
snapshots, HTTP clients and mutable request caches are not inherited.

Branches use `context.read_paper()`, `context.emit(delta, sequence=...)`,
`context.provider(name)` and captured `native_payload`/`execute_native`. Necessary
metadata discovers requests from preceding responses and opens each credentialed
request group from the original captured inputs. Revocation targets that group's
actual client lifetime and leaves independent sources and saved evidence usable.
Delayed groups still check their original authorization. Public Provider clients
stay with the branch and keep its independent request cache. A successful final
Document response releases its Service dependency, so the captured Paper attempt
can save the detached result. These operations retain the original
collection token. Each branch has its own exact native workflow/task identity. All native Futures and client closes must actually
settle before the parent can release Paper occupancy. A Paper native request's
terminal already follows Main's actual DownloadItem/page cleanup. Paper work does
not issue an additional `release_workflow_pages` request: that operation releases
WoS's cross-request retained-page loan, which Paper probes and transfers never create.
Cancellation flags and a returning callback do not prove actual resource cleanup.
A client close that has returned with an error or a failed auxiliary native
notification records its fault without retaining finished Paper work. Cancelled
native Futures and explicitly unconfirmed resources remain owned. Independent
cleanup continues even when another auxiliary step fails.

Once actual workers/resources end, owner and scheduler slots are released even if
a terminal database write fails. The public Future reports that storage error.
The registry keeps only the exact ended attempt token for the next explicit
operation on that Paper: it finishes unresolved branches using their original
sequence/token and calls the existing terminal transaction. It never scans the
Workspace, retries on a timer, renews authority or replays successful increments.
Continued storage failure fails the explicit operation; replacement Workspaces
and newer attempts are protected. Read projections can show this known failure
and permit an otherwise eligible Retry/Download without pretending the durable
write succeeded or changing revision.

Release performs no SQLite transaction. Collection and local Paper operations
publish resource invalidations at admission, cancellation, fault and actual
release. Saved changes pass through the SQLite commit boundary separately,
including first admission and interrupted-work recovery. A wake carries only
affected Paper IDs and stays scoped to the original registry and physical
library. The bounded business subscription can coalesce repeated IDs.

The Host captures its process-local observation order while reading saved
facts and matching runtime observations. A newer observation at an unchanged
Paper revision can show cleanup, loss of occupation or a terminal-write fault.
The read leaves the exact ended token for explicit recovery. SQLite owns the
durable collection terminal.

## Queueing and execution deadlines

Collection, public Download and internal read-only PDF discovery default to
`caller_deadline=None`. An upstream absolute deadline stays fixed through queueing
and execution. If a caller has a whole-operation requirement of `T` seconds, it
passes the time of admission plus `T` on the process's monotonic clock. Ordinary
Run completion, HTTP responses and business WebSocket disconnects impose no
deadline on accepted Paper work. Public Retry starts with no caller deadline.

Each scheduler defaults to `limit=4` executing jobs and `group_limit=2` per
group, including work that is still cleaning up. The pending queues have no
count limit or default age limit. Pending work is cancellable and can accumulate
under sustained admission. Scheduler counts, physical page quotas and network
connection counts measure separate resources.

After the scheduler grants a worker, the Paper gate checks the captured attempt,
cancellation, any caller deadline and current authority. Successful execution
claim starts the 600-second budget. The effective deadline is the earlier of
claim time plus 600 seconds and the caller deadline, when supplied. Repeated
Collection or Download admission keeps the original task and deadlines. Eligible
explicit Retry creates a new attempt, which starts its own execution budget when
claimed.

Document and API branches, child queueing, cooldown, automatic retries and passive
recovery all consume the same effective deadline. Native requests carry the
remaining budget converted to the existing wall-clock deadline format. HTTP
phase timeouts, page-load limits and retry counts retain their existing policy
within the parent deadline. These values are compatibility defaults. The
[native page](browser-pages.md) and [Cover request](browser-session.md) guides
describe their own start points.

## Reservations and maintenance

Read-only PDF discovery uses `download` reservations; public Download uses `body`.
Both exclude competing collection admission on that Paper. A duplicate public
Download reuses its current owner. A standalone discovery submission refuses an
occupied reservation and leaves its deadlines intact. A Run match during body
work returns the saved Paper without registering a new collection intent.

Reject and whole-Workspace maintenance revoke the complete original Paper task
and its exact reservation before signalling outside write locks. Service and fixed
Provider dependencies cancel and drain only matching unfinished branches. Necessary
API work registers actual Provider subwork for targeted cancellation and settlement.
A changed Provider fails its request group. Independent sources and completed work
continue. A captured late
cancellation cannot target a later owner. Shutdown closes admission and drains parents, leaf branches and actual
reservations before shared factory closure. No standalone Preprint reservation,
deferred collection intent or scheduler readiness gate remains.

Logs Reset reserves idle admission and the Run slot through completion. The
Workspace binding and known ended-attempt diagnostics remain available afterward.

## Explicit retry

The application shows Retry for full unexcluded metadata with a settled
failed/cancelled collection, including a known terminal-write failure, when
occupancy and maintenance permit a try. A read creates no registry or plan,
normalizes no queued records and captures no authority. Explicit `registry.retry`
checks the original Workspace/Paper lifetime, attempt and deadline, then plans
and qualifies pending dependencies. Completed/skipped branch facts and saved
increments survive. Public requests keep CSRF and exact Workspace/Paper/attempt
association.
The public route is `POST /api/papers/{paper_id}/collection/retry`; its request
carries `workspace_id`, `attempt` and a token containing only `metadata_generation`
and `operation_generation`, alongside CSRF. Notes, abstract/body edits and Paper
projection revisions do not revoke admission. The existing Paper gate and short
SQLite admission transaction recheck the captured metadata/operation lifetime and
attempt before creating work; neither may replace caller authority with a current
token. Reject/Restore, metadata clear/rebuild, a superseded attempt, Workspace/database
replacement and actual unfinished resources still refuse Retry. Only pending
branches qualify access. Public failures distinguish stale/ineligible, access and
storage conditions without exposing raw exception text.

A pending Document branch assigned to a Manual Service requires a successful
Visit. The Paper projection reads that Session readiness from Login. A Visit
result, replacement or revocation invalidates Retry availability for the
affected Service. Closing its retained page drops the handle and preserves
the Session readiness. Independent branches keep their existing admission.

Each new attempt captures the current abstract/body field generations for its own
increments. Older attempts retain their old tokens and cannot write through a
Retry. A manual abstract edit or clear during the new attempt protects that field
while valid independent date/source increments can continue. Retry does not change
ordinary Download qualification.

The read interface copies finite observations under the Paper gate. The public
Paper projection exposes saved branch states, matching attempt activity and
cleanup, and a separate occupancy summary. Occupancy covers any still-owned
work on the same physical Paper, including an attempt with revoked write authority.
Ordinary local reads allow Retry. Downloads and destructive operations check the
occupancy they conflict with. An ended attempt's warning or terminal failure is
matched to its original attempt and lifecycle. A limited Paper query reads
one consistent SQLite batch and looks up observations for its IDs and exact
tokens. The maintenance boundary also invalidates shared Paper availability
when it opens and closes.

## Independent body and local-file work

`body` reservations own public Download on the same host, Paper gate
and execution scheduler. A queued attempt is persisted before dispatch and remains
visible through lazy discovery, stream/writer, publication, completion and actual
cleanup. Repeated clicks reuse the original task/attempt and any established
deadline. A queued Download exposes no execution deadline. Durable
collection intent and actual unsettled resources block a second writer. Read-only
`download` discovery retains its separate consumers, without nested admission. A Run match reuses the UUID/current facts without new
collection intent; no foreground Run slot or reader selection owns the body.

New-download qualification omits abstract generation but retains original
metadata/operation/body generations, observed attempt, reliable identity closure,
Workspace/lifecycle and actually used access dependencies. A conditional skip is
not a failed transfer or fallback. Qualified original-response entries use the
same body owner through Main and actual DownloadItem terminal, then common file/
SQLite completion. Inapplicable entries skip without inventing a transfer or
fallback; exhausted work ends finitely. The accepted native temporary-file
cancellation risk is documented in [body downloads](body-downloads.md).

Body admission has no global Service Prepare gate. Temporary access owners bind
only actually needed Service contexts and use their own native cancellation IDs,
while sharing the original Paper/attempt. Selective Service maintenance drains
that access owner's real resources and releases its scope before independent
sources continue; it does not cancel the body reservation. Normal Session reads,
public Reader/native entries and stable cached URLs need no Service binding.
Collection branches and foreground Run keep their existing stricter policies.

Local file operations capture their own current body proof and host-visible
lifetime. Open/locate can coexist with collection and require no Service/Prepare;
they remain visible to maintenance without blocking first Run admission or an
eligible explicit Retry. Destructive work or genuinely unconfirmed native local work blocks both,
including Retry's final admission check.
Destructive Trash PDF/metadata operations remain unavailable until actual Paper
work and cleanup end. Whole-Workspace maintenance stops admission, drains owned
work outside configuration/SQLite locks and preserves the bridge for actual
terminal responses. See [the complete contract](body-downloads.md).
