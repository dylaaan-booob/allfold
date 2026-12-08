# Shared Paper Repository

The configurable Repository root contains `papers.sqlite` and managed
`Documents/`. A stable Repository UUID identifies the database independently of
the device/inode checks that bind it to the accepted location. Each Research
Workspace and Paper has its own durable UUID. Creating the first Workspace
explicitly initializes an absent or empty dedicated root. Reads of an
uninitialized root return an empty projection. Binding checks the current
schema by its SQLite structure and Allfold ownership.

Settings → Application offers **Review Repository rebuild** for a recognized
retired Allfold Repository. Confirmation clears its research records and
association-owned originals at the same configured path. The new Repository
has a fresh UUID. The operation drains Repository tasks first and preserves
unrelated files. Unknown, unsafe and corrupt storage are refused.

## Research Workspaces

Active and Removed Workspaces share one Repository. Remove retains memberships,
Exclusions, Staging, Workspace Notes and Search History and stops the Workspace's
active Searches and direct queries. Removed Workspaces reject new research writes. Restore reconciles
saved memberships with existing exclusions. Membership in either state
retains the shared Paper. The current selection is a renderer preference.

Formal admission confirms reliable direct identities and establishes membership
in one short transaction. A Paper can have one membership per Workspace and can
belong to many Workspaces. Removing a membership leaves the shared record and
files. Exclusions store reliable identities and can also store a title. They
can exist independently of any Paper. Excluding removes the target membership
when present and leaves other memberships and shared content intact. Removing
the exclusion leaves admission to a subsequent explicit operation. When a new
alias identifies an already excluded Paper, that Workspace's exclusion applies
in the identity transaction. For a Removed Workspace it applies on Restore.

Workspace Notes, Staging and Search History belong to each Workspace. Staging has a separate record ID and can refer to an existing
Paper temporarily. That association is outside formal membership and retention
accounting. A Work-only OpenAlex result remains eligible for Exact Lookup.
Select rechecks specific publication identities and exclusions before
admitting the Paper and clearing matching Staging records. Alias expansion can revoke excluded membership. Scoped
Reset clears temporary records, their temporary History links and cached
relation facts while keeping the execution's saved counts.
[Research Search](research.md) describes the actual Search counts and reads.

## Notes

A Workspace Note lives with its Workspace. A Paper Note lives with its Paper and
is shared across all of its memberships. Each has a Markdown body and its own
revision. Clearing Markdown keeps the revision boundary. Permanent deletion of
the owner removes its Note in the same database transaction. Paper retention
continues to follow formal memberships. [Research Notes](research.md#research-notes).

## Paper deletion

**Removed Workspaces → Delete** previews the Workspace and Papers that would
lose their final formal membership. **Settings → Data → Delete Unreferenced
Papers** previews all Papers without a Workspace membership. Staging,
Exclusions, Search History, source configuration and Library browsing supply
no retention authority.

Each preview estimates file size and defaults to **Move to Trash**. Choose
**Delete Permanently** to remove the managed files directly. Both choices
delete the corresponding database records on successful file disposal. Only
the files placed in the system Trash are recoverable there. The Trash can
still occupy disk space. Close the materials and stop external tasks before
confirming.

The Workspace command first removes that Workspace's data and memberships.
It also discards the Workspace's temporary relation facts.
Each unreferenced Paper is then processed independently. The entire
`Documents/<Paper UUID>/` is its file container, including unregistered
internal files. A successful disposal or a missing directory allows removal
of the Paper's material, metadata and identity records. File or database
failures leave the Paper for another **Delete Unreferenced Papers** preview.
Surviving Workspaces' Staging, Exclusions and Search History keep their independent
facts and original Search counts.

## Shared Paper fields and materials

A Paper owns objective bibliography, dates and evidence, indexed terms and
keywords, scholarly relationships and research materials. A formal record and
its reliably confirmed preprint versions share the Paper UUID. Promotion adopts
the formal bibliography and retains the actual Body source evidence.
See [Paper identity](paper-identity.md).

Each Paper owns one Body and independently numbered Supplements with stable
suffixes `body`, `supplement-1`, `supplement-2`, and so on. Each material records
its current original path, file identity, type, acquisition and source facts.
Confirming a missing Body advances its generation and changes its current
availability. The acquisition fact survives confirmed absence. Repository and
file identity checks and task tokens fence stale work.

The current [processing state and result](document-processing.md) belong to the
material and its associated original. Successful repair or replacement keeps
the material ID and changes that association. Missing originals leave their
applicable derived files available.

The Library has its own configuration scope. Its Source directory combines
configured and actual Paper sources with built-in platforms. Configured Journal
ISSNs supply the default Keyword Search range. OpenAlex conference Keyword
Search accepts explicitly selected configured conference Source IDs. arXiv, bioRxiv and medRxiv store
Categories under their platform identities. Source browsing uses the shared Paper
associations across Workspaces. Only formal Workspace membership retains a Paper.

## Read and write boundaries

Each handler or worker owns one thread-confined connection. Explicit mutations
use short transactions and publish affected Paper or Research Workspace IDs
after commit. Full and bounded HTTP snapshots use read-only connections.
The Repository uses a derived index of target identifiers from saved version
evidence for reverse lookups. Paper metadata supplies the relationships. This
version reads an existing Repository before adding the index on the first
version-affecting write. To return to a build that predates the index, restore
a Repository snapshot from before the upgrade.
Research list queries project the requested pages and optional abstracts in
SQLite. Shared Paper metadata supplies summary abstracts for matched records.
The list projection also reads the current Body association, the processing
result attached to that original and the Paper Note's saved content flag.
This snapshot is shared with the desktop Papers Index. Material details check
the original and current result independently at their managed locations.
True Repository path changes drain Repository work and advance the shared
read context. Research Workspace selection changes the list projection while
shared task authority and Paper IDs persist.

See [HTTP contracts](http.md), [body downloads](body-downloads.md) and
[data safety](safety.md).
