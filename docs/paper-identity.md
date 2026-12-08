# Paper identity

A stable Repository-generated UUID identifies a Paper. Research Workspaces
refer to it through formal membership. Select requires a title and a reliable
identity for a concrete publication record or native preprint family. DOI,
PubMed, WoS and supported native preprint identifiers can qualify. OpenAlex
Work IDs locate candidates and target Exact Lookup. A Work-only candidate
can remain in Staging until a lookup supplies a qualifying identity.

A Paper can represent a formal publication and its reliably confirmed
preprint versions. Search, Select and Metadata Completion use native version
evidence to qualify the association. An OpenAlex hosted location, a scholarly
reference, or a resemblance in title or authors can guide discovery. The
native relationship must identify the concrete versions. Competing formal
targets and conflicting saved UUIDs retain separate ownership.

Promotion rechecks both identities in one Repository transaction and adopts
the formal bibliography and its primary identity. The same UUID retains
Workspace memberships, subject to existing exclusions, along with materials
and other Paper-owned state. The identity index includes each confirmed
version. The main bibliography and resource acquisitions target the current
publication version. A material records its actual source.

`PaperMetadata` stores the actual Source Identity and Provider provenance.
A venue name can remain available when its Source Identity is unknown.
Access Service identifies a saved route for authorized content. Library
following uses an independent configured source scope.

Publication Date reports the current version's bibliography date.
First Public reports the earliest reliable public release of the Paper and
its qualified versions. Formal publication and native preprint v1 dates
are eligible at their saved precision. A native later revision dated
unambiguously before v1 disqualifies that v1 date. Received, Accepted
and later preprint revision dates retain their independent meanings.

Metadata updates keep the captured Repository and Paper authority alongside
abstract field validation. Same-version evidence can fill fields and add
provenance, identity aliases or independent dates after Body acquisition.
Existing abstract text is protected against stale enrichment. Promotion
adopts the abstract supplied by the formal version's evidence.
