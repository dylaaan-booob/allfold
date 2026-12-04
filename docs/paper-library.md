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

Active and Deleted Workspaces share one Repository. Create, Rename, Delete and
Restore act on an explicit Workspace. Deletion records time and retains
membership, exclusions and research data. Deleted Workspaces reject new
research writes. Both kinds of membership are references to shared Papers. Zero
active Workspaces is valid. The current view uses a renderer preference.

Formal admission confirms reliable direct identities and establishes membership
in one short transaction. A Paper can have one membership per Workspace and can
belong to many Workspaces. Removing a membership leaves the shared record and
files. Exclusions store reliable identities and can also store a title. They
can exist independently of any Paper. Excluding removes the target membership
when present and leaves other memberships and shared content intact. Removing
the exclusion leaves admission to a subsequent explicit operation. When a new
alias identifies an already excluded Paper, that Workspace's exclusion applies
in the identity transaction. For a Deleted Workspace it applies on Restore.

Research Topic, Concepts & Vocabulary, Staging and Search History are
Workspace-owned. Staging has a separate record ID and can refer to an existing
Paper temporarily. That association is outside formal membership and retention
accounting. Indexed direct aliases qualify Staging and shared Paper matches.
Select rechecks exclusions and identities before admitting a Paper and clearing
its staging record. Alias expansion can revoke excluded membership. Scoped
Reset clears temporary records and their temporary History relationships.
[Research Search](research.md) describes the actual Search counts and reads.

## Shared Paper fields and materials

A Paper owns objective bibliography, dates and evidence, indexed terms and
keywords, scholarly relationships and research materials. Direct IDs alone
establish reliable identity. See [Paper identity](paper-identity.md).

Shared material rows are keyed by original identity and owned by a Paper. The
current body has a managed relative path, known origin facts and an optional
version reported for its selected PDF link. Supplement originals have independent
identities. Confirmed missing bodies
advance the body generation and mark current unavailability. A missing original retains its identity and acquisition facts until a new original is associated. Metadata updates stop after the
first successful body association, including after an original is confirmed
missing. Physical root and database checks, material generations and attempt
tokens fence stale work. A newly associated body gets a fresh material UUID.
Future derived Markdown, assets, page maps and
processing facts belong to the current result for their specific original
material.

The Library has its own global configuration scope. Its Source directory combines
explicit follows with actual sources from shared Paper metadata. Following a
Journal sets an explicit normalized ISSN range. Category settings for arXiv,
bioRxiv and medRxiv are stored on their platform identities. Service mappings
resolve independently of membership and the followed set. Source browsing uses
shared Papers across Workspaces and supplies no Paper retention authority.

## Read and write boundaries

Each handler or worker owns one thread-confined connection. Explicit mutations
use short transactions and publish affected Paper or Research Workspace IDs
after commit. Full and bounded HTTP snapshots use read-only connections.
True Repository path changes drain Repository work and advance the shared
read context. Research Workspace selection changes the list projection while
shared task authority and Paper IDs persist.

See [HTTP contracts](http.md), [body downloads](body-downloads.md) and
[data safety](safety.md).
