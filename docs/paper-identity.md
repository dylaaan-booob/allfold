# Paper identity

A stable Repository-generated UUID identifies a Paper. Research Workspaces
refer to it through formal membership. Select requires a title and a reliable
identity for a concrete publication record or native preprint family. DOI,
PubMed, WoS, native PMLR publication keys and supported preprint identifiers can qualify. OpenAlex
Work IDs locate candidates and target Exact Lookup. A Work-only candidate
can remain in Staging until a lookup supplies a qualifying identity. When
scoped searches find different publication Sources for the same Work, each
Staging candidate retains the Source that qualified it.

A Paper can represent a formal publication and its reliably confirmed
preprint versions. Search, Select and Metadata Completion use native version
evidence to qualify the association. An OpenAlex hosted location, a scholarly
reference, or a resemblance in title or authors can guide discovery. The
native relationship must identify the concrete versions. Select rechecks the
ownership of qualified counterparts already in Staging, including one saved
from another Workspace after discovery. Competing formal targets and
conflicting saved UUIDs retain separate ownership.

For a DOI-free PMLR publication, Allfold verifies the full volume and
article key through the publisher's citation. An arXiv preprint can share the
Paper after its native entry identifies the conference and year and the
official proceedings contain exactly one article matching its normalized
title and complete ordered byline. Conflicting publication claims leave
the records independent. A DataCite DOI belonging to the arXiv preprint
follows that version. The OpenAlex conference Source identifies the series,
and the publisher record identifies the specific publication and Body.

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

Publication Date reports the current version's bibliography date. A native
publication date supersedes a conflicting OpenAlex aggregate date for the
same version, while both dates remain available as source evidence.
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
