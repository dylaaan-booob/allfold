# Shared Paper tasks

The Research Service addresses Metadata Completion and Material Acquisition by
Repository and Paper UUID. A Research Workspace controls screening and retention.
Its selection, Exclusion and Remove leave shared tasks in place.

## Metadata Completion

A successful first Select of a shared Paper admits automatic API Completion.
The task reads saved identifiers and the results of applicable Provider
capabilities. It continues with Web Completion if Abstract is still missing.
Valid increments survive a source failure. An acquired body, cancellation or
revoked execution authority ends further work. Select commits membership before
dispatch, so completion cannot undo a successful Select.

Explicit API and Web Completion use the same exclusive Paper owner. Conflicting
requests are rejected. Retry uses current identifiers and saved capability facts.
If the terminal write fails after resources settle, an explicit operation can
settle the original task on the same physical Repository before continuing.
Read shows the observed terminal outcome and the storage error while that
settlement is pending.
Search, Select and both Completion operations merge through the same Repository
write path. The transaction checks the historical body acquisition rule.
[Provider coverage](providers.md) and [Document access](browser-documents.md)
describe the inputs. Read uses saved facts.

## Material tasks

Body acquisition captures the current original and stable Primary Identity.
Distinct Supplements have separate write targets. A material task can run while
Completion runs. Successful body association freezes ordinary metadata in the
same transaction and signals the current Completion task to stop. An explicit
Search or Exact Lookup can still associate a verified direct alias.

Task IDs and attempts qualify cancellation and writes. The existing Repository
host suspends admission and drains captured owners for a true storage path
change or shutdown. Access and credentials have their own dependency scope.
Expected storage and task identities qualify each terminal commit.
[Material Acquisition](body-downloads.md) describes file ownership and recovery.

## Queueing and execution deadlines

The task host accounts for actual execution and cleanup. Metadata Completion
and Material Acquisition share the scheduler. Their default execution budgets
start when a worker takes ownership. An explicit caller deadline also covers
the time waiting in the queue. Once a worker starts, its effective deadline
bounds child operations and recovery. A completed transfer moves to guarded
local publication. Unknown resource settlement retains the owner.

Set `workflow.scheduler_limit` (default 4) and `scheduler_group_limit`
(default 2, at most the global limit) in the monitor YAML and restart Allfold.
Each newly admitted task captures the accepted `metadata_execution_seconds`
or `body_execution_seconds` (both default 600). Direct Provider queries use
`short_query_seconds` (default 30). Browser and HTTP budgets are described
in [Browser pages](browser-pages.md#configuration-and-effect-timing) and
[HTTP](http.md#provider-http-and-native-preprint-apis).
