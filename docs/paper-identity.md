# Paper identity

A stable repository-generated UUID identifies a formal Paper. Any number of
Research Workspaces can refer to it through formal membership. The first
formal admission requires a title and a reliable direct identity. Matching and
membership are committed together. Identifiers confirmed to have different
saved owners cause the entire operation to fail.

Namespaced direct identities use the shared normalizers. DOI, PubMed,
OpenAlex, WoS and supported native preprint IDs qualify as direct evidence.
Preprint versions in one native family share a Paper. A relationship between a
preprint and a formal publication is saved separately. References, Citations,
Related Works and other scholarly relations remain Paper metadata and cannot
create or merge a formal Paper. Titles, author names and source similarity
also confer no identity authority.

The persisted primary identity controls display and direct PDF query targets.
Reliable aliases can be matched without redefining the primary or tying it to
a Workspace. Direct Work identity and target-bound PDF facts qualify repository
copies of a formal Paper. A standalone preprint can use official body links
for its own captured native identity. A hosted preprint related to a formal
publication belongs to the corresponding preprint Paper.
See [PDF discovery](pdf-source-discovery.md).

`PaperMetadata` records source bibliography and actual Source Identity, which
supports journal ISSNs, OpenAlex Source IDs and fixed native preprint platforms.
A Paper can retain its journal or conference name when its source cannot be
identified reliably. Metadata provenance identifies the Provider records that
supplied facts. Access Service identifies the saved route to obtain authorized
content. Library following uses an independent global ISSN scope.

Ordinary dates normalize months and days and retain distinct qualified dates.
A bibliographic year retains year precision. Independent preprint relations,
native versions and date evidence are separate from bibliographic publication
date. `first_public_at` requires verified earliest linked first-version proof.
Unresolved relationships and later versions confer no first-version proof.

The body association, material generation and historical acquisition live on
the shared Paper. Metadata updates use their original Repository/Paper write
token and, for abstract updates, the relevant field generation. Historical
body acquisition freezes Paper metadata even if the original later disappears.
