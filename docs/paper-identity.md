# Paper identity

The production Paper store is `Workspace/papers.sqlite`. A repository-generated
UUID identifies a Paper across Runs, exclusion, metadata clearing and rebuilding.
The application, HTTP projections, Reader, search, counts and actions use that
returned UUID. Paper Markdown, YAML workflow status and `Inbox.base` are retired;
there is no dual write, mixed read, migration or Markdown fallback.

Reliable direct namespaced identifiers establish ownership. Existing normalizers
handle DOI, PubMed, OpenAlex, WoS and other supported reliable IDs. Related
Preprint identifiers remain separate and cannot become formal-article ownership.
Titles, authors, source-name similarity and temporary upstream UUIDs never merge
records. If multiple direct identities belong to different saved UUIDs, the
operation reports a conflict and rolls back the whole identity change.

A primary identity is selected explicitly and persisted. Its DOI, when present,
is the formal-article DOI used for links and direct lookup targets. Multiple
saved DOI values do not make dictionary order a primary-identity policy. DOI-free
Papers remain readable and locally editable when complete and unexcluded.
A first collection admission can promote a non-DOI primary to the formal DOI
explicitly confirmed by that Run. It retains every saved alias and any existing
primary DOI; the complete accepted identity closure determines applicability.
Necessary metadata keeps bibliography, dates and relationships from reliable DOI
aliases, while its bounded Crossref PDF facts use the selected primary DOI.
Necessary purposes use the full trusted direct-identity closure,
including saved aliases absent from this Run's single-value evidence projection.
Primary selection chooses the display/PDF target; it does not narrow that closure.
Direct Preprint PMID fetch and native-family coverage before First public use
the same complete saved closure.

| Existing match during Run | Result |
| --- | --- |
| None | Create only with valid title and reliable direct identity; repository supplies UUID |
| Full metadata, unexcluded | Reuse UUID and preserve saved fields; retain new verified direct aliases; first collection only when `not_started` |
| Excluded, including identity-only | Keep excluded and stop avoidable subsequent work |
| Cleared metadata, unexcluded | A verified Run hit may rebuild through `admit_collection` with the original token and rebuild eligibility, reusing UUID and body association |

Early filtering avoids unnecessary helper requests. Final short transactions
repeat the classification and identity-conflict checks. Ordinary repeat hits do
not become ordinary metadata completion. Run finishes direct identity work before
atomic base/queued admission, then Workspace executes the full plan independently.
Active attempts are reused; completed/empty and failed/cancelled facts do not
auto-retry. An initial Run snapshot that held full metadata cannot later rebuild
a user-cleared placeholder by capturing a new token. Extra confirmed IDs within
one namespace remain part of the same stable direct-identity closure.

`PaperMetadata` keeps stable `discovered_at`, title, journal/conference/type,
bibliographic publication date, authors, keywords, ISSNs, indexed terms, sources,
abstract and existing user notes. ISSN/eISSN matching determines saved Journal and
Service assignment. Clearing metadata deletes those fields; identity-only rows
are unassigned and display a reliable identifier instead of a fabricated title.

Ordinary dates are a normalized set of qualified target-article API and confirmed
Document month/day values: deduplicate, supersede a month with its known days, retain distinct days
and valid future values. A year remains bibliographic precision and manufactures
no month/day. `publication_date` retains its explicit bibliographic source.
Preprint dates and version-family proof are independent; a date with separate
formal-article evidence remains an ordinary date even when also present in
Preprint. `first_public_at` requires verified earliest linked first-version proof.
Unresolved relations, later versions and provider provenance remain available
without being promoted to first-version proof.

Automatic results use the Workspace UUID and Paper generations captured when
processing began. Reject, restore, clear and rebuild revoke older operation
eligibility. Manual abstract editing has an independent generation: old abstract
candidates become ineligible while valid date/source increments may still merge.
The UI orders a Paper's projections by its durable `revision` and live
`observation`. WriteToken continues to qualify writes. See the
[Paper HTTP contract](http.md#workspace-paper-reads) and [safety](safety.md).

The internal Document task uses the saved primary DOI or an explicit upstream
`confirmed_article_url` supplied by its owning task for DOI-free work. An arbitrary
source/related-Preprint URL cannot become that confirmation. Native payload
`workspace_identity` is the existing SHA256 of live Workspace path/device/inode;
it is distinct from the SQLite Workspace UUID, captured Paper UUID, attempt and
field generations. Public work omits Service fields. Prepared Service work uses
the original `TaskAuthority.native_access()` projection (scope, Service, key,
target and manual policy), forwarded by `WorkspaceTaskHost`; normal and recovery
guards still validate that exact captured access. Reading a current Paper does
not renew it or its abstract generation, and native deadlines consume the
remaining parent budget. Verified native document IDs are operation-local
evidence, never persistent identity or authority to reopen a closed page.

WF07 discovery facts are metadata of this same direct-identity closure. An exact
OpenAlex Work's own locations may include repository/Preprint PDFs; that does not
make a separately related Preprint Work the formal Paper. Crossref links retain
their PDF/landing/XML categories. Generic bibliography sources cannot prove a
complete PDF lookup. Clearing metadata removes the entire discovery payload while
keeping identities and any independent body association. See the
[adopted discovery rules](pdf-source-discovery.md).

Public Download captures the saved Paper's complete immutable direct-identity
closure into `PdfTarget.direct_identities` and rechecks its qualification before
execution. A DOI-free exact Work cache can supply P5 without an article page or
new lookup; related/unbound Work facts cannot. The explicit primary DOI still
controls new exact queries and DOI-qualified facts; an alias does not replace it.
