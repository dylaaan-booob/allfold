# SQLite Paper database

`Workspace/papers.sqlite` is the only production Paper store. Run,
Workspace/Reader/search, local fields, background evidence and Trash share
`PaperRepository`.
Uninitialized read-only Workspace views remain empty without creating a database;
the first Run explicitly initializes one. Corruption, unsafe paths, unsupported
schemas and database failures are errors, never an empty or recreated library.
No Paper Markdown migration, dual write, mixed read or backend switch exists.

The accepted Workspace path can be relative to its saved YAML or absolute.
Internal and external Workspace directories use the same Paper layout.
Qualification checks the supported schema before binding and recovery. For a
WAL-mode file the preflight checks the checkpointed schema without creating
sidecars. If SQLite reports an active rollback journal, preflight checks the
Paper library identity without modifying the database or journal. Binding
validates the committed schema after SQLite recovery and before Paper writes.

## Files, connections and schema

`PaperRepository.create(workspace)` exclusively creates `workspace/papers.sqlite`
in an existing directory. It refuses an existing file or orphan SQLite sidecars.
`open(workspace, expected_workspace_id=...)` never creates a missing library.
Status projections use `open(..., read_only=True)` against the accepted Workspace
and check the physical database before attaching live observations.
Supported v3/v4 files can be read without migration. The repository is a context
manager with explicit, idempotent `close()`. Reopening
preserves the Workspace UUID and all Paper UUIDs, including excluded and cleared
records. Neither function reads or changes configuration, UserState, Journals,
Services, credentials, Markdown, Run snapshots or actual PDFs.

Each repository owns one thread-confined standard-library `sqlite3` connection.
Concurrent workers open separate repositories. Foreign keys are enabled on every
connection; writes use `BEGIN IMMEDIATE`, read projections use one consistent read
transaction, and exceptions roll back the entire transaction. New databases use
SQLite's default DELETE journal and FULL synchronization. Each busy wait defaults
to two seconds, configurable from zero to five. There are no retries or public
transaction callbacks: network, page and file work finishes before repository
calls. No lock spans those operations.

The application ID identifies an Allfold library, `PRAGMA user_version` records
schema version 5, and `library_info` stores the Workspace UUID. Ordinary current-format
open checks the file/Workspace identity, application ID, supported version and
Workspace UUID in a read transaction. It enables foreign keys without taking
`BEGIN IMMEDIATE`, traversing the schema or running integrity/reference scans.
`validate()` explicitly runs full schema, `quick_check` and `foreign_key_check`
diagnostics under a write transaction; creation and supported migrations retain
that full validation. Missing, corrupt, unsafe and unsupported-schema libraries
raise distinct errors; ordinary open does not certify every saved row or table.
Existing content is never overwritten or rebuilt implicitly. Exactly valid v4 and the supported v3 entry path have transactional forward changes to v5; unknown,
corrupt and retired v1/v2 formats remain refused. Acceptance uses isolated data. Failed initialization preserves its
exclusively created file for inspection rather than deleting it.

| Table | Responsibility |
| --- | --- |
| `library_info` | Stable Workspace identity |
| `paper_core` | Paper UUID, exclusion and metadata/operation/body generations |
| `library_state`, `paper_projection` | Persisted library and record revisions for current projections |
| `paper_identities` | Unique `(namespace, normalized_value)` ownership, referencing the core |
| `paper_metadata` | Deletable complete payload and manual-abstract generation |
| `paper_body` | One current relative PDF association, origin-only source URL, optional byte count and finite successful source/fallback facts; historical provenance may remain unknown |
| `paper_collection` | Current metadata lifetime's attempt, captured generations/lifecycle, state, cancellation and bounded reason |
| `paper_collection_branch` | At most 16 current branch facts and last committed result sequence |
| `paper_download` | Current body attempt, captured qualification, state, bounded reason and actual output ownership |

There is no kept/exported state, Zotero parent item, Markdown authority path,
replayable download queue, unbounded attempt history or executable download replay. Collection
facts contain no queue order, client, page handles or replay instructions. Clearing metadata
deletes its row and all contained bibliography, notes, dates, sources and Preprint
results, including the complete PDF discovery-facts payload. Core, direct identities, exclusion and an existing body association
remain. This is logical deletion, not a forensic file-erasure guarantee.

Collection facts are deleted when metadata is cleared, after the current owner
settles. A verified new Run hit may rebuild the same UUID into a new metadata
lifetime and admit collection; existing body associations remain intact.

## Public API and conditional writes

Import the public API and errors from `allfold.persistence.paper_repository`.
`paper_models.py` defines immutable values; `paper_database.py` owns schema
and connection safety. These helpers are not alternate application writers.

| Interface | Result and conditions |
| --- | --- |
| `create`, `open`, `close`, `validate` | Explicit lifecycle; optional expected Workspace UUID on open; `validate` requests full diagnostics |
| `get(paper_id)`, `list_papers()` | Immutable `PaperRecord` projections, including excluded and cleared records |
| `match(direct_ids, additional_identities=...)` | Match saved direct identities; different owners raise `IdentityConflict` |
| `snapshot()`, `snapshot_many(paper_ids)` | Read a coherent Workspace revision and the complete or requested set of saved records |
| `edit_metadata(token, changes)` | Apply only named local fields to the latest payload; no whole-record snapshot save |
| `exclude(token)` | Mark excluded and revoke prior operation authority |
| `restore(token)` | Restore a full record, advancing authority; old tokens stay invalid |
| `clear_metadata(token)` | Only in the recycle bin; delete the payload and advance metadata/operation generations |
| `unexclude(token)` | Release only a cleared identity placeholder; content remains absent |
| `begin_download`, `require_download`, `record_download_output`, `complete_download`, `finish_download`, `interrupt_downloads` | Captured current attempt, owned output, unique final body/terminal transaction and no-replay interruption; see [body lifecycle](body-downloads.md) |
| `clear_current_body(token, body, require_excluded=...)` | Clear the exact current association under the captured token, with Trash qualification for a destructive action; the application verifies the file operation separately |
| `admit_collection(workspace_id, lifecycle_id=..., branches=..., direct_ids=..., metadata=...)` | Atomically create/match and establish queued authority; rebuild additionally requires original `expected_token` and `allow_rebuild=True`; return `CollectionAdmission(paper, token, admitted, created)` |
| `require_collection(token)`, `mark_collection_running(token)` | Recheck captured attempt/lifecycle and uncancelled execution authority; optionally mark dispatch |
| `commit_collection_branch(token, branch, sequence=..., delta=..., outcome=..., reason=..., direct_ids=...)` | Atomically merge an increment and its branch fact; duplicate/older sequences never reapply content |
| `request_collection_cancel(token, reason=...)` | Revoke writes immediately; preserve active occupancy through actual cleanup |
| `finish_collection(token, reason=..., failed=False)` | Aggregate settled branches after actual cleanup; optional cleanup failure prevents completion |
| `retry_collection(token, expected_attempt=..., lifecycle_id=..., branches=...)` | Atomically qualify the original Workspace/Paper, metadata/operation generations and failed/cancelled attempt; preserve successful/skipped branch facts |
| `interrupt_collections(lifecycle_id)` | Explicit lifecycle initialization; fail other lifecycles' queued/running work as interrupted, without replay |

Returned records include `.token`. `WriteToken` binds Workspace UUID, Paper UUID,
metadata lifetime and operation generation. Exclusion, restoration, clearing and
rebuilding cannot resurrect old authority. Even a current-generation token cannot
authorize automatic metadata or a new body while excluded or without metadata.

`CollectionToken` wraps the original `WriteToken`, integer attempt and Workspace
lifecycle UUID. Persisting the original write token prevents repeated admission
from renewing old authority after Reject/Restore or a manual abstract edit.
`PaperRecord.collection` is optional; `.collection_status` supplies `not_started`
when absent. Task facts advance the same library/record revisions as metadata.
Existing full completed, failed and cancelled records are reused without automatic
collection; queued/running returns the same attempt. Explicit retry increments it.
`RetryToken` contains only Workspace/Paper UUIDs and metadata/operation generations.
Its captured attempt is checked in the same transaction that creates the next one.
Notes/abstract/body edits and projection revisions do not revoke Retry; excluded,
cleared/rebuilt or restored metadata, superseded attempts and Workspace replacement
do. New attempts capture current field generations without renewing old attempts'
automatic write authority.

Branches use bounded names and `queued/running/completed/skipped/failed/cancelled`
facts. Each attempt's positive monotonic sequence deduplicates callbacks without
an event ledger. Empty success is completed; skipped requires an applicability
reason. Only all settled successful/skipped branches can complete. Branch, write
or cleanup failure makes the group failed; requested cancellation makes it
cancelled. `finish_collection` is called only after the runtime has joined actual
resources. Repository transactions contain no cleanup wait.

Cancellation, exclusion and replaced attempts block content. Captured failure or
cancellation-only branch settlement and group finish remain possible for the same
attempt after Reject/Restore, without renewing execution authority. These cannot
write content or touch a later attempt/lifetime. Successful facts and committed
fields survive failure, cancellation and explicit retry. Metadata clearing and
body completion reject active collection in their own transaction. The application
also serializes body reservations and Collection admission under one Paper gate.

`open()` never interrupts tasks. The Workspace lifecycle owner explicitly calls
`interrupt_collections` before first admission; ordinary worker/reader connections
cannot mistake current-process work for a restart. Interruption preserves committed
fields and successful branch facts, starts no network/pages and never retries.

Manual abstract edits have a separate generation. Editing or clearing revokes
older automatic abstract candidates, while their date/source increments can still
merge. Unrelated title/notes edits do not revoke candidates. Repeated manual
abstract edits compare that field's generation. Other named local fields use the
latest payload; the last successful explicit edit wins. Body generation prevents
late completion after unlink/replacement without invalidating metadata increments.

`PaperDatabaseMissing`, `PaperDatabaseExists`, `PaperDatabaseCorrupt`,
`UnsupportedPaperSchema`, `UnsafePaperDatabase` and `PaperDatabaseBusy` distinguish
database failures. `PaperNotFoundError`, `IdentityConflict`, `StaleWriteError` and
`InvalidPaperState` distinguish Paper failures. All derive from `PaperStorageError`.
Invalid input raises `ValueError`, including Pydantic validation errors.

## Identity, metadata and dates

`ExternalIds`, `strong_identifiers` and existing reliable namespace normalizers
remain the identity source, including DOI-free IDs, DOI spellings and deterministic
arXiv DOI-to-ID mapping. Titles/authors and related Preprint IDs never establish
ownership. Direct IDs are an explicit input separate from `PreprintResult`; the
caller verifies their direct relationship to the article.

All direct identities remain indexed after exclusion and metadata deletion. The
new library retains multiple verified values within a namespace across increments.
The unique key prevents any normalized identity from belonging to two UUIDs.
Matching/creation, conflict adjudication and identity additions occur under the
same short write transaction. `admit_collection` preserves a matched full
record's metadata. Its qualified placeholder rebuild keeps the UUID and
establishes a new metadata lifetime. Automatic increments are committed by the
qualified Collection branch.

`PaperMetadata` contains title, bibliography, authors, keywords, sources, notes,
optional abstract, `ordinary_dates` and separate Preprint results. `MetadataDelta`
contains only automatic abstract/date/Preprint/source candidates, without notes
or title. Bibliographic `publication_date` keeps the existing `YYYY`, `YYYY-MM`
or `YYYY-MM-DD` precision and stays independent of the two collections.

Ordinary dates accept only valid `YYYY-MM`/`YYYY-MM-DD` values, deduplicate, remove
a month when any day in that month exists, retain different days and sort
deterministically. Year-only ordinary dates are refused; a year-only bibliographic
field never manufactures a month/day. Legal future dates remain; the repository
has no Run range filter. Preprint results never add or subtract ordinary nodes,
including an equal date independently supplied by the formal article. Neither
collection derives `publication_date` or Preprint results. Run keeps its existing query and first-version algorithms. Event facts remain
operation-local inputs; the library ordinary date set has no event/source columns.

Existing nonempty abstract text is retained exactly. Empty/markup-only candidates,
standalone wrapper/heading-only candidates, pure ellipses and explicit unavailable,
sign-in or Read more notices do not occupy the first-valid
opportunity. New automatic candidates use `abstract_text.normalize_abstract_text`,
separate from Run base `canonicalize.normalize_abstract`. It removes explicit
markup and standalone Abstract/Summary wrappers, retaining internal scientific
headings, ordered newline-separated paragraphs, Unicode and inequalities/angle
notation. `MetadataDelta` qualifies candidates without rewriting their input;
the short transaction normalizes an accepted new value once. `PaperMetadata`
preserves existing nonempty strings exactly, including their whitespace, when
reopening or merging unrelated dates/notes. The first eligible candidate fills
the latest empty value only if its captured abstract generation still agrees;
later or longer candidates do not replace it. No schema or bulk rewrite is needed.
The repository performs no extraction/API queries and does not judge source eligibility.

`BranchContext.read_paper()` is a guarded current projection, never a new token.
The internal `document_metadata_branch` and `necessary_metadata_branch` emit
explicit sequences through the original attempt; wrappers return no second delta.
The native adapter distinguishes empty success, whole failure and an explicitly
partial abstract result. Candidate/budget failures retain qualified dates and a
failed branch, with fixed diagnostics in the operation-local service report;
JSON-LD-only warnings can complete. Document/recovery/diagnostic annotations do
not enter persistent metadata. Repository commit checks captured task authority
without revisiting a closed Document. Current native reading limitations belong to [Document access](browser-documents.md).

The registry now executes applicable same-Paper branches concurrently using a
bounded leaf scheduler separate from its parent Paper pool. Each leaf opens its
own repository, client/cache scope and native owner; thread checking remains
enabled. Actual client/native/page lifetime determines resource ownership; current
terminal-write/fault handling and its planned correction belong to the runtime guide.
The [runtime contract](collection-runtime.md) documents Run admission, original
snapshot/rebuild qualification, exact scoped
maintenance and pending-only explicit retry.

The earlier Reader pipeline fixture remains component evidence for API-first,
DOM-first and simultaneous transactions, first-valid abstracts, empty candidates,
manual edits/clear, notes, duplicate sequences, identity rollback and Reject/Restore.
Registry/host tests now additionally exercise actual production schedulers and
independent thread-owned SQLite/client scopes. Production Run/UI adoption is
verified separately from these foundational runtime checks.

## Paths and actual files

Before connecting, the database path and every parent reject symlinks. Existing
main, `-journal`, `-wal` and `-shm` files must be ordinary, single-link files. An
open repository also checks original Workspace/database inode identities before
transactions. These checks follow applicable UserState safety principles without
sharing its database or configuration payload.

`BodyReference` accepts a canonical POSIX relative path below `Documents/`, optional
source URL, nonnegative byte count and bounded successful provenance. Absolute/drive paths, traversal, empty/dot
components, backslashes and control characters are refused. This lexical contract
does not assert file existence or grant permission to follow filesystem links.
The [file service](body-downloads.md) validates live managed directories and actual
objects for publication and explicit local opening/locating/Trash deletion.
Existing legal nested or non-UUID `Documents/` paths are not renamed. A body
association classifies an unexcluded record as Downloaded but confers no physical
authority by itself. Local operations capture current body generation and object
proof; historical `download.output` and completed status cannot authorize them.
Confirmed absence conditionally clears only the captured association; access and
system errors preserve it. Physical unlink followed by DB clearing is not atomic.

## Production lifecycle and projections

The library stores bounded `discovery_facts` inside the deletable `PaperMetadata` payload
and `MetadataDelta`; it does not reuse `BodyReference`. Each version-1 snapshot
names its exact target, source/capability, observation time and completeness, with
typed stable PDF/landing/XML facts or fixed refresh locators. No snapshot means
unknown; complete-empty, partial and failed responses remain distinct. These are
current collection capabilities, not old-payload compatibility states. Stored facts
use the current typed payload contract. Acceptance does not read or migrate old data.

There is one bounded current snapshot per source/capability, rather than an
attempt history. Merging preserves qualified facts and stage order under the
same captured token, branch sequence and metadata generations.
Merge capacity includes both item counts and the complete 64 KiB serialized
snapshot. If the union exceeds either, the preferred verified snapshot is kept
with a bounded overflow reason when it fits; this cannot discard independent
Date/Abstract in the same delta. Identity conflicts remain failures.
Signed/session URLs become refresh locators instead of permanent templates;
live current candidates retain their original parameters only within their task. Clearing
metadata removes every discovery fact. Identity, body and manual text/date/
Preprint contracts remain independent. The complete rules and evidence are in
the [adopted discovery specification](pdf-source-discovery.md).

HTTP handlers and Run/collection workers open, use and close repositories in their
own execution thread. Network/browser waits never occur in a database transaction.
Workspace/database identities and short commit eligibility prevent results from
writing after Reset, path replacement or output-directory switching. Shutdown
stops new work and waits for real worker/bridge settlement before final teardown.

Unexcluded full records are Candidate unless associated with a body, when they
are Downloaded. Excluded records are Trash regardless of metadata/body presence.
A cleared, unexcluded record with a body is an identity-only Downloaded entry;
without a body it is a hidden identity placeholder awaiting an actual Run hit.
Local restore never sends a request to recover metadata or notes.

Reject commits exclusion and invalidates tokens before invoking exact-Paper
cancellation outside database/Workspace write locks. Restore may happen during
cleanup; old tokens remain invalid. Clearing metadata waits for that Paper's real
cleanup to finish. Shared Run discovery remains available to other Papers.

`test_paper_repository.py`, `test_collection_repository.py` and `test_paper_repository_safety.py` use real temporary
SQLite databases for lightweight reopening under a reserved writer, explicit full
diagnostics, supported migration validation, identity/version refusal, dates,
generations, rollback, paths, concurrent admission, captured branch writes,
cancellation, retry and explicit interruption. Production Run now uses atomic
base/queued admission with original token/rebuild qualification and complete plans.
Workspace owns branch resources after foreground completion. Public single-Paper
retry uses the same eligibility service as its projection and preserves successful
branch facts; public Download uses one independent body reservation and the same
lazy discovery core. Local file services do not acquire download/Prepare authority. Application/API fixtures exercise
production adoption, fields, saved Preprint evidence and recycling. Electron
fixtures exercise per-Paper projection ordering, snapshot absence checks and
the existing layout under synthetic data.

A write transaction records each touched Paper once, including first creation.
After SQLite commits, the owning connection hands those IDs and its captured
Workspace and file identity to the application. Rollback or failed COMMIT
publishes nothing. Notification delivery is independent of the committed
result and does not read the changed Papers again.

A complete snapshot reads the revision and scans each applicable relation once
inside the checked read transaction. Core rows retain rowid order. Identities
and Collection branches retain their per-Paper ordering. Reads for specific IDs
use indexed lookups and share record decoding and validation with full reads.
Bounded snapshots read saved facts and revisions together in one transaction and
distinguish absent IDs from identity-only records. Runtime reservations publish live changes without
writing SQLite. Finished work releases occupancy even after terminal storage
failure. The exact original token can still require settlement on the next
explicit operation. Read projections never perform that write or renew
authority. See [Workspace runtime](collection-runtime.md).
