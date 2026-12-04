# Provider clients and Paper evidence

## Provider clients

PubMed, OpenAlex and WoS retain native query capabilities. Crossref, Europe PMC
and native preprint services provide exact metadata, date and relationship
evidence where supported. A Provider identifies the response origin. It is
independent of a Paper's actual bibliographic Source and of the Access Service
that authorizes a request.

Native Search and necessary lookups share task-owned clients, pacing,
cancellation and explicit incomplete-result handling. Search handlers
save verified batches and raw counts. An explicit Search always starts
a fresh Provider request. Necessary metadata capability caches stay
scoped to their owning attempt. See [Research Search](research.md),
[HTTP policy](http.md#provider-http-and-native-preprint-apis) and
[WoS Plain Text export](wos-export.md).

## Necessary Provider services

`application.necessary_metadata` supplies `necessary_metadata_branch()` through
`BranchSpec`/`WorkspaceRegistry`. `ProductionCollectionService` installs it with
the `document` branch for an already admitted Paper. Necessary lookup types, batching, formal binding and clients live in
`application.provider_lookup`; the ordinary Completion driver is removed.

`necessary_requests()` plans unfinished relationship and native-proof work.
Missing abstract, authors or Received/Accepted/Published online/Published values
never create a request. Formal DOI forward and reverse Crossref capabilities,
direct formal PMID PubMed summary and Europe PMC `HAS_PREPRINT:Y` capabilities
remain independent. Explicit known relations lead to PPR ID/DOI, linked Preprint
PMID EFetch, arXiv or an evidenced bioRxiv/medRxiv platform. A DOI prefix does not
choose between the two native servers. Proven native families do not get queried
again to fill ordinary fields.

Exact OpenAlex Work/DOI location and native `/pubs → /details` reverse lookup
require explicit necessary purposes; there is no per-Paper Work or dual-server
probe for field gaps. The shared `confirm_formal_dois()` service retains quoted
`[aid]` ESearch, direct DOI ESummary verification and the necessary missing-direct-
DOI EFetch fallback for callers qualifying formal identity. Existing-Paper writes retain repository identity-owner
conflict checks. A Work's related PMID or a related Preprint DOI/PMID never gains
direct formal ownership. New-service WoS handoffs also treat every reported PM
as unverified unless that PMID already belongs to the saved Paper. Same-DOI or
same-WoS metadata and UT remain usable, including DOI-free handoffs, without
promoting PM or planning a formal PMID query. The parser and confirmation APIs remain independent.

`VerifiedResponse` carries an immutable tuple of parsed evidence with provider,
namespace, normalized target and explicit capability. Complete fetch can satisfy
summary; summary cannot satisfy fetch, and Crossref exact cannot satisfy reverse.
Incomplete handoffs retain positive facts but cannot suppress the missing work,
even when a partial native v1 proof would otherwise satisfy the family planner.
The unfinished capability stays required and must settle before a new final
`first_public_at` can be committed; a failed completion retains valid increments.
On explicit retry, saved positive native proof does not stand in for a completed
capability: known native targets are revalidated unless a complete capability
handoff in that invocation satisfies them. No capability cache is made durable.
Facts bind through the target's verified identity/relations independently of
arrival order. Caches and failures remain local to the captured invocation.
Batch sizes (arXiv 200; Crossref/Europe PMC 100) limit each request group, not the
total number of targets. Existing pagination checks retain verified earlier
pages when a later page fails. Only an adapter-confirmed exact empty result is
no-match; a raw service 404, malformed envelope, truncated DOI error or identity
conflict is not silently converted to empty success.

The necessary branch declares supported Provider capabilities for dynamic request
planning. Its task inputs already hold the applicable authorized credential
values. An unreadable credential makes that Provider unavailable to a new task
until a readable configuration is accepted. Other sources retain their scope.
Verified earlier responses can introduce later exact Work or native
Preprint requests. Each `context.provider()` opens the client with the original
capture. A revoked Provider's unfinished requests settle as lookup failures.
Its verified results and independent lookups remain available. Document Service Prepare
remains independent. Complete handoff facts need no new client or key.

The service reads the current Paper through guarded `BranchContext.read_paper()`
without renewing the captured token or abstract generation and emits positive
branch-local sequences.
Same-formal month/day dates and an eligible abstract may arrive incrementally;
related Preprint bibliography and dates stay outside the ordinary date set.
Year-only dates gain no invented precision, and database maintenance timestamps
gain no publication eligibility. Crossref JATS structure and arXiv summary
paragraphs remain intact in raw Provider candidates; Paper canonicalization handles comparison and normalization.

Preprint relations and version proof may also persist incrementally, but a new
`first_public_at` is emitted only after all applicable relationship discovery and
native requests settle successfully and every known family has consistent,
nonfuture native first-version proof. A known family can remain unresolved after
a valid no-match. Partial/error responses prevent a new first-public commit even
when an already-known family is proved; a later response may reveal an earlier
family. Existing `first_public_at` remains protected. Updated/posted/version text,
repository locations and PubMed publication dates do not substitute for native
v1. Partial or failed work retains verified increments and terminates the branch
as failed; cancellation and actual client cleanup remain task-owned.

The registry executes independent Document and API branches concurrently using
separate thread-owned repositories, client/cache scopes and native identities.
Only application pacing/cooldown and explicit captured ownership are shared.
Parent and leaf execution are separately bounded; Paper occupancy survives every
branch and actual cleanup. A failed document does not discard independent API
results, and normal empty work can complete.

## Preprint evidence

The standalone Info query is retired. Info has no query, cancellation or query
status controls; Reader selection, closure and Workspace refresh do not dispatch
or restore it. There is no replacement query or compatibility API.

Necessary background collection still follows verified relations and known native
version families. An explicit native `reverse` purpose can query
`/pubs/{server}/{published_doi}/na/json`, then the bound preprint's
`/details/{server}/{preprint_doi}/na/json`. They use the evidence-qualified native platform and its encoded DOI path.

Saved Preprint results, version evidence, relations, First public and source links
remain in SQLite and Reader. Existing history remains read-only and exportable;
old tasks do not resume. Background increments retain the existing proof, field
eligibility and First public rules described above.

## HTTP and Browser boundary

Necessary lookups and Download's exact OpenAlex lookup share the [Provider HTTP policy](http.md#provider-http-and-native-preprint-apis). Recoverable connection failures and temporary HTTP responses can show **Retrying**. An active dependency cooldown can show **Waiting**. Retry-After is enforced across clients for the same origin and authentication context. A request whose remaining budget is shorter ends while the cooldown stays active. A verification page fails its current request; a later independent identifier can still use the client. Classification uses the current mitigation header or contextual verification/login structure; an ordinary 202, CAPTCHA word or background resource is not Cloudflare evidence. Unexpected HTML and invalid envelopes report failures. Only an adapter-confirmed exact no-match is empty; raw service 404 is a failure. arXiv uses three-second pacing, and bioRxiv and medRxiv share their API host pacing.

Keep/Import and active Enrich have no UI, HTTP or native dispatch path. Their
Local API, attachment communication, Translator sandbox and generated Runtime
assembly are retired. Prepare, WoS, Login, Browser/Document identity and
Cloudflare remain in production. Native background pages retain a nonzero layout
viewport without selecting or focusing them. Production collection combines
Date/Abstract, PDF clues and necessary APIs. Public Download already uses shared
Session/original-response transfer and local-file services; see [body downloads](body-downloads.md).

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
