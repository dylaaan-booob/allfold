# Provider clients and Paper evidence

## Provider clients

PubMed, OpenAlex and WoS retain native query capabilities. Crossref, Europe PMC
and native preprint services provide exact metadata, date and relationship
evidence where supported. A Provider identifies the response origin. It is
independent of a Paper's actual bibliographic Source and of the Access Service
that authorizes a request.

Search and API Completion share task-owned clients, pacing, cancellation and
incomplete-result handling. A new explicit Search contacts the selected
Provider. Completion uses the applicable already verified responses.
[Research Search](research.md) · [Provider HTTP policy](http.md#provider-http-and-native-preprint-apis)

## Journal Keyword Search

Omitting `issns` uses the reliable ISSNs and eISSNs of configured Journals.
An explicit list defines the range for that search. An empty list makes no
Provider request. The native query and result checks use the effective range.
OpenAlex Count and Group By use the same range, with disjoint queries when
the native request needs splitting. Search History retains the range used at
execution time. Preprint Category is available to the client as a platform
preference.

OpenAlex accepts at most 100 values in one native OR filter. Allfold applies
this per request, including the ISSN and exact-identifier request groups.
Each keyword or Topic filter remains one native predicate. Concept prefix
lookups use each vocabulary endpoint's own response behavior. MeSH and LCSH
receive the requested count. An omitted concept count defaults to 10.
[OpenAlex Filter](https://help.openalex.org/api/filtering/) ·
[MeSH RDF Lookup Service](https://id.nlm.nih.gov/mesh/lookup)

## API Completion

| Capability | Facts |
| --- | --- |
| OpenAlex Work | Bibliography, Abstract, Keywords and Topics, ordinary references, related Works, citation counts and PDF locations |
| PubMed DOI confirmation | Exact DOI search and direct DOI-to-PMID verification for a journal Paper still missing an Abstract and a confirmed PMID |
| PubMed Summary | Returned summary bibliography and identity facts |
| PubMed EFetch | Bibliography and identity, Abstract, author Keywords, MeSH, explicit dates and ordinary references. Can satisfy Summary coverage. |
| Europe PMC core and native relationship queries | Biomedical metadata and the preprint relations supplied by that query |
| Crossref Work and reverse relationship lookup | DOI bibliography, explicit dates, returned references, source clues and independently bound preprint relationships |
| arXiv and bioRxiv/medRxiv native lookup | Native bibliography, Abstract, Categories where supplied, dates, version and official access facts. Published-DOI reverse lookup qualifies relationships. |

Capability coverage comes from the request and validated response contract.
A complete match or confirmed exact no-match closes that capability for its
normalized target. Partial work can contribute evidence. It leaves the
capability eligible for explicit retry. Search evidence can satisfy Completion
without another Provider request. Specific fields can remain empty after a
successful request. Discovery follows applicable reliable Paper identities and
evidenced native platforms. A newly confirmed PMID can qualify EFetch. When
DOI confirmation already used full EFetch, that result also covers the article
lookup. A complete OpenAlex response covers its verified direct Work ID.

A Paper's own reliable direct identities qualify its bibliography. An affiliated
preprint or formal publication contributes relations and qualified date proof
under its own identity. First public requires consistent native first-version
evidence and the applicable relationship proof. Sufficient proof commits before
independent lookups continue. Ordinary responses can save relationships and
citation counts. Citation Search and Related Search remain explicit operations.

### Web Completion

Web Completion reads an identified article using the shared Access Service and
Browser Session when applicable. Abstract, existing normalized source dates and
PDF clues enter the common metadata merge. API date evidence carries its returned
date types. Web dates carry their original precision and source facts.
See [Document access](browser-documents.md).

## HTTP and Browser boundary

Necessary lookups and Download's exact OpenAlex lookup share the [Provider HTTP policy](http.md#provider-http-and-native-preprint-apis). Recoverable connection failures and temporary HTTP responses can show **Retrying**. An active dependency cooldown can show **Waiting**. Retry-After is enforced across clients for the same origin and authentication context. A request whose remaining budget is shorter ends while the cooldown stays active. A verification page fails its current request; a later independent identifier can still use the client. Classification uses the current mitigation header or contextual verification/login structure; an ordinary 202, CAPTCHA word or background resource is not Cloudflare evidence. Unexpected HTML and invalid envelopes report failures. Only an adapter-confirmed exact no-match is empty; raw service 404 is a failure. arXiv uses three-second pacing, and bioRxiv and medRxiv share their API host pacing.

Zotero attachment communication, the Translator sandbox and generated Runtime assembly are retired. Prepare, WoS, Login, Browser/Document identity and
Cloudflare remain in production. Native background pages retain a nonzero layout
viewport without selecting or focusing them. Body Download uses shared
Session/original-response transfer and managed file publication. See [body downloads](body-downloads.md).

An Imperva response with the Incapsula incident marker and a single CAPTCHA code (`edet=12`) waits for the user to complete verification in Browser. The existing task resumes when the article loads in the same tab. This Imperva challenge remains manual; only independently identified current Cloudflare controls enter the tab-owned Solver. Other recognized Imperva denials are reported as restricted access, including when they return HTTP 200.

## Storage and verification

The [Repository](paper-library.md) persists normalized objective metadata
and direct identities. It confirms direct identity before creating a formal
membership. Related works, later preprint versions and speculative source-name
matches confer no independent Paper identity.

Qualified OpenAlex and Crossref responses retain PDF-versus-landing categories,
order and completeness. A related Preprint response cannot become the formal
target's PDF cache. The exact Work's own repository locations remain eligible.
The lazy Download discovery service reuses adequate facts and queries missing
inputs when it reaches their applicable stage. See
[PDF discovery](pdf-source-discovery.md) and [HTTP policy](http.md).

Use isolated transport, SQLite and Electron tests for changed behavior. Real
Provider, WoS and CARSI compatibility depends on the actual service and
institution.

### Shared WoS source facts

The Plain Text parser exposes `record_evidence` before Paper canonicalization.
It preserves UT, valid DI and optional PM. For DOI-bearing WoS records, a
reported PMID needs independent direct confirmation before it can establish
identity or supply formal bibliography. DOI-free records retain supported
direct identifiers. GA and values mentioned only in titles, abstracts or
citations do not become direct identities.

AF takes priority over AU as one ordered list. SO remains the returned source title,
SN/EI remain source ISSNs, and saved scope attribution remains separate. PT,
multivalue DT, DE and ID, dates PD/PY/EA/EY, and returned volume/issue/pages/article
number remain structured facts. Each native field records its returned values and
`unselected`, `absent`, `valid` or `parse-invalid` state; the eight export choices
include their dependent tags and inherent bibliographic/identity fields.

Canonical creation prefers formal versions, then valid WoS ordinary fields, then
deterministic other-source fills. Source retrieval time never decides ordinary
field precedence. Repeated facts deduplicate independent of retrieval timestamps.
Necessary responses retain Received, Accepted, Published online and Published
evidence; those labels never independently drive a query. Native print, issued
and early-access labels remain provenance. Original native date
labels remain provenance. Future formal dates and available year/month precision
are preserved; First public retains its independent version and future-date checks.
