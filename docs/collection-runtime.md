# Shared Paper task runtime

The Repository task host owns Paper attempts and native resources. Its
collection runtime remains available as an internal execution mechanism for
already admitted Papers. The application uses explicit Workspace membership to
admit shared Papers. Opening a Paper starts no collection.

## Plans, clients and settlement

A parent scheduler owns Paper lifetimes and leaf workers handle independent
branches. Each worker owns its repository connection, request cache and clients.
Shared pacing, Provider cooldowns, bounded branch plans, cancellation and
deadlines remain application-owned. An API branch can be independent of Browser
or Service access. Operations qualify the precise credentials and access that
they use. A detached, successful Document result can survive release of the
Service that retrieved it.

The original Repository UUID, Paper UUID, captured generations, attempt and
host lifecycle qualify incremental and terminal SQLite changes. A branch cannot
renew its authority by rereading the Paper. Manual abstract edits protect that
field independently. A historical successful body freezes all metadata updates.
Workspace selection, exclusion and soft deletion do not revoke shared authority.

Actual native response settlement, owned descriptors and client closure determine
occupancy. Cancellation alone does not release resources. Finished owners can
release even if the terminal storage write fails. That failure retains the exact
ended token for settlement on an explicit follow-up operation. Startup records
interrupted attempts without replaying their work.

## Queueing and maintenance

Optional caller deadlines remain absolute across queueing and execution. When
the scheduler grants the worker, admission is checked again and the effective
execution deadline includes the remaining caller budget. Document branches, API
backoff, native dispatch and cleanup retain their own cancellation and timeout
contracts within that budget.

Maintenance for a genuine Repository storage change closes admission, cancels
and drains its original owners before rebinding. Provider, authentication,
Access Service and Browser changes revoke the affected scope. An unrelated
Workspace operation neither closes the shared host nor changes a task's target.

Paper commits and live operations publish separate invalidations. Display
reads copy finite Paper facts and observations under the existing gate. See
[body downloads](body-downloads.md) for public Download and local Open/Locate.
