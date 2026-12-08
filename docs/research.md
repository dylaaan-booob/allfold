# Research Search and local MCP

External AI uses Research MCP for Search, screening, Research Notes and
materials. **Workspace** shows Papers, Staging, Exclusions, Workspace Note and
Search History. Readers can reset Staging, cancel an active Search from its
History, and open or locate available originals. History also shows when WoS
needs login or verification in Browser.

## Connect a local client

1. Start the Allfold desktop app. Open **Settings → Application → Research MCP** and choose **Enable**.
2. Use the displayed Streamable HTTP URL, normally `http://127.0.0.1:18767/mcp`.
3. Choose **Copy token**. Pass it as `Authorization: Bearer <token>` on each request using your client's secret settings.
4. Initialize the connection and discover the Allfold research tools. Settings shows the most recent authenticated request it observed.

MCP starts disabled on first use. Enable saves the same local authorization
across normal restarts. Copy token retrieves it through the trusted desktop
Settings. Rotate token revokes the previous token and saves a replacement.
Disable revokes access across restarts. The next Enable creates a fresh token.
Unsafe or unreadable authorization storage disables MCP access and Settings
reports the issue. An admitted Search with a Search ID
belongs to Allfold. A client can reconnect to read it or request cancellation.
Concept Lookup, Count and Group By return directly to the caller without a
Search ID or History row. Remove stops both kinds of query in that Workspace.

For Codex, the following configuration references an environment variable
available to the process launching Codex. Enter the copied token in that
environment using secret input, such as `read -rs ALLFOLD_MCP_TOKEN` followed by
`export ALLFOLD_MCP_TOKEN` in an interactive shell.

```toml
[mcp_servers.allfold]
url = "http://127.0.0.1:18767/mcp"
bearer_token_env_var = "ALLFOLD_MCP_TOKEN"
```

For a single CLI session, pass the same values as command-line configuration
overrides. This leaves the client configuration file as it is.

```sh
codex -c 'mcp_servers.allfold.url="http://127.0.0.1:18767/mcp"' \
  -c 'mcp_servers.allfold.bearer_token_env_var="ALLFOLD_MCP_TOKEN"'
```

See [Codex MCP configuration](https://developers.openai.com/codex/mcp).

## Tools and normal use

| Tool | Use |
| --- | --- |
| `research_read` | Read the global `query_guide` and Access state, find Workspaces and read saved Papers, Notes, History and materials. |
| `research_prepare_access` | Prepare explicitly selected saved Services through the shared Browser Session. Read Access for progress and results. |
| `research_create_workspace` | Create a named Workspace. Supply the current Repository ID or null for an uninitialized Repository. |
| `research_save_note` | Save Workspace or Paper Markdown at its observed revision. A verified stale Base yields a merge candidate for review. |
| `research_search` | Run one native Provider query. Keep the `search_id` for a Workspace-owned execution. Concept Lookup, Count and Group By return bounded results in the call. |
| `research_cancel` | Request cancellation by the same target and Search ID. Read History for the outcome. |
| `research_screen` | Select and Exclude by Staging or Paper ID, undo Exclusion and reset Staging. |
| `research_complete_metadata`, `research_retry_completion` | Start API or Web Completion, recheck API targets, or retry a settled task. |
| `research_acquire_material`, `research_material_handoff` | Acquire, repair or replace a Body or Supplement by Download or local handoff. |
| `research_locate_material` | Locate an original or current processed result for use with local file tools. |
| `research_process_material` | Retry or reprocess the current PDF using its observed processing task ID. |
| `research_cancel_paper_task` | Cancel a shared Paper task. Supply an attempt for acquisition or a material ID for processing. |

Use `configured_sources` to read configured source identities,
`default_journal_issns` and `platform_categories` without a Workspace or
Provider request. Use a Source `key` as `source_key` on a `library_papers` Read
to page the Papers associated with it in the identified Repository.

An external agent can start with `{"request":{"scope":"workspaces"}}` and
`{"request":{"scope":"query_guide"}}`. The latter returns the live support
matrix and configured WoS Service IDs.

A native keyword Search payload has this shape.

```json
{
  "target": {
    "repository_id": "<Repository UUID>",
    "workspace_id": "<Workspace UUID>"
  },
  "query": {
    "query_type": "keyword",
    "provider": "pubmed",
    "expression": "causal inference[tiab] AND interference[tiab]"
  }
}
```

Follow at `research_read` with `scope: "search"`, the same IDs and the returned
`search_id`. Read `current_results` to see identifiable hits and `new_records`
to see the ones added to this Workspace's Staging. Local lists return all
current rows from `offset` when `limit` is omitted or null. A positive integer
`limit` returns one page. Pass `next_offset` to continue when more current
rows are readable. Offsets start at zero. Limits and offsets accept signed
SQLite integer bounds. The desktop supplies its display page size explicitly.
Add `fields: ["abstract"]` to Current Results, New Records, Staging, Papers or
Library Papers to include each row's current saved abstract. A missing abstract
returns null. Library Papers accepts the same fields when filtered by Source.
When a Staging record matches a shared Paper, the shared Paper supplies the
abstract. A `paper` Read accepts one `paper_id` or `staging_id`. Request the
`abstract`, `terms`, `dates`, `relations` or `sources` field groups only as
needed. The `relations` group includes `version_relations` for a saved Paper.
Each entry gives the peer's role (`preprint` or `published`), identifier
namespace and value, and its `paper_id` if saved. A confirmed preprint
represented by the same Paper reports its shared UUID. An unresolved peer
has a null `paper_id`. The `dates` group reports `first_public_at` from
qualified public release evidence. The bibliography's publication date
describes the current version. Both groups read local evidence. A `paper`
Read that resolves to a saved Paper includes `paper.materials` with paged
originals, processing states and acquisition tasks.
`completion` reads the Paper's most recent Metadata Completion status and
`lookup_targets`, the current plan derived from saved Paper evidence. Each
target contains `provider`, `namespace`, `identifier` and `capability`.
For an API recheck, pass a nonempty subset as `refresh_targets`, or pass
`refresh: true` to recheck the entire plan. The selected purposes bypass
their saved matches and empty results. New purposes derived during a
selective recheck use ordinary capability coverage.

Select the relevant records with
`{"action":"select","records":[{"staging_id":"<Staging UUID>"}]}` in
`research_screen`'s `request`. The same command accepts a `paper_id` from
`library_papers`, which adds the existing shared Paper. A Staging result with
only an OpenAlex Work ID requires a qualifying publication or native preprint
identifier. Use OpenAlex Exact Lookup by the observed Work ID to seek more
evidence. Excluding a Paper acts
on the target Workspace. Select, Exclude and Undo Exclusion accept explicit
batches. Reset ends active Searches with History and discards
temporary screening records and their History links. It preserves the query,
execution times, counts, recorded ending and formal Paper provenance.

## Evidence availability

Workspace Papers, Library Papers, Staging and Search Results show three saved
facts for each matched Paper. The desktop shows them with the Paper title
as PDF, MD and Note. A strikethrough indicates an absent item. `PDF!` marks a
confirmed missing original.

| Research Read field | Saved fact |
| --- | --- |
| `body_status` | `not_acquired` before a Body is associated, `available` for an association without recorded absence, or `missing` once absence is confirmed. |
| `processed_available` | A saved result applies to the current Body original. It remains applicable after a failed or cancelled retry or when only the original is missing. A successful new association clears the old result. |
| `note_available` | The Paper Note has nonblank Markdown. Clearing its text saves a new revision and makes this field false. |

An unmatched candidate has null values for all three fields. Lists read these
facts from SQLite without opening managed files or reading whole Notes. Open
Paper details for the original, processed representation and individual
Supplement records. Locate checks the exact file before providing a path.

## Access Services

Call `research_read` with `{"request":{"scope":"access"}}` to list saved Services
and see Prepare state. Service preparation can run independently while a
Repository is missing or unavailable. To inspect a saved Paper,
add its `repository_id` and `paper_id` to the request. The Paper reports its
current assignment (`assigned`, `ambiguous` or `unassigned`), and the
Service list shows the matching saved entries.

Pass the selected Service IDs as `service_ids` to `research_prepare_access`.
Use the returned `workflow_id` with the current Access Read state. It reports
per-Service task IDs, any manual wait and its live Page ID, the result or reason,
when execution ended and whether resources settled. Finish manual steps in
Browser and cancel a preparation from Settings Access when needed. A Workspace
switch or removal leaves the application-owned preparation running. An
`Opened` result records an observed target at preparation time. The current
Browser Document and applicable Service determine access to each resource.

WoS, EBSCO, Web Completion and scoped body acquisition can open their saved
entry when the task needs it. Public downloads can proceed independently
through the shared Session.

## Research Notes

Each Workspace has its own Markdown. A Paper Note follows its Paper UUID and
appears wherever readers open that Paper. The reader and source editor share
the same save rules with Research MCP. Choose **Edit**, revise the Markdown and
choose **Save**. Subscription refreshes update the saved view while preserving
the source and its Base during an edit. Desktop edits preserve the existing line
endings outside the edited text. If another editor has saved, review the merge
candidate, resolve any conflict markers and explicitly save it.

Use `$...$` for inline math and a block delimited by `$$` for display math.
Allfold packages KaTeX and its fonts locally, disables raw HTML and renders
image descriptions as text. A reference such as `[Method](paper:<Paper UUID>)`
opens the corresponding Paper in the current Repository. An unavailable
reference reports its status in the Note. HTTP and HTTPS links open in
Allfold’s Browser using its current Session.

Call `research_read` with one of these explicit Note requests.

```json
{"request":{"scope":"workspace_note","repository_id":"<Repository UUID>","workspace_id":"<Workspace UUID>"}}
```

```json
{"request":{"scope":"paper_notes","repository_id":"<Repository UUID>","paper_ids":["<Paper UUID>","<Paper UUID>"]}}
```

Supply `paper_id` in place of `paper_ids` for a single Paper. Workspace reads
return `workspace_id` and `note`. Paper reads return `items` in request order,
each with `paper_id` and `note`. Every response carries `repository_id`.
A Note snapshot contains its exact `markdown`, integer `revision` and
`base_token`. Revision zero with empty Markdown denotes a Note that has never
been saved. A saved Note that was cleared keeps its positive revision and empty
Markdown. A missing Paper returns `note: null`. A missing Workspace returns
an ordinary not-found error. Ordinary list and Paper-detail reads omit Note
Markdown.

Call `research_save_note` with `target` containing `repository_id` and one of
`workspace_id` or `paper_id`. Supply `update` with the observed `revision`,
the proposed `markdown` and preferably the exact original `note` snapshot as
`base`. Preserve its original newlines and spacing. On success, `outcome` is
`saved` and `note` is the saved snapshot. Identical text at the current
revision returns the same snapshot.

A stale write with a verified Base returns `merge_required`, the captured
current `note`, and `merge` with `markdown` and `conflicted`. Inspect the
whole candidate and resolve any conflicting lines before submitting it with
the returned current revision. Keep that current snapshot as the Base for the
next save. Another intervening writer can advance the revision again. A stale
write with a missing or unverifiable Base returns `reload_required` with the
current `note`. Use the current text to reconcile your proposed edit before
saving it.

Use a newly initialized Repository for this Note schema. Removing a Workspace
keeps its Note readable and locks edits until Restore. Permanent deletion
removes the owning Note. A Paper's membership supplies its retention authority.

## Research in the app

Choose the active topic in Workspace. Literature opens with its formal Papers
and also shows Staging and Exclusions. Staging exposes saved bibliography and
abstracts, and Reset Staging clears temporary records for that Workspace.
Use **Workspace Note** for a topic's questions and synthesis. Open **Paper
Note** in the shared Reader to review the Paper’s own Markdown. Use Research
MCP to Select or Exclude records or undo an exclusion.

Search History displays saved execution details and counts. Open an execution
to browse Current Results or New Records, or cancel a Search that is still
running. Reading saved results uses local facts.

Remove preserves committed results and History. It also stops active direct
queries, which release their Provider resources as they finish. Other
Workspaces and shared Paper tasks keep their existing execution authority.

Library Papers, Source File → View Papers and Quick Open share Workspace's
Paper list and details. Library Papers can display all shared Papers or the
Papers associated with a specific source. The active Workspace stays selected
while you browse Library or Browser. Paper Info shows formal memberships,
including memberships retained by Removed Workspaces.

## Shared Paper files

Use Download or Import to acquire a body or recover a missing original.
An available body offers Open and Locate. Materials lets you import a local
Supplement or copy the path to an existing original or current Markdown
result. Metadata Completion and automatic processing may show progress or an
issue in Paper Info. A reader can supply a missing Abstract. Same-version
enrichment preserves an existing Abstract, and Promotion adopts the formal
bibliography.

Use `repository_id` and `paper_id` as the target for a shared operation. Select
can start automatic completion. Explicit API and Web Completion and material
acquisition act on the shared Paper across Workspaces.

Download a body with `kind: "body", operation: "download"`. For a Supplement,
send `kind: "supplement", operation: "download"` and its selected public `url`.
Use `<Paper UUID>-body` or `<Paper UUID>-supplement-N` from the Paper Read as
the `expected_material_id` when using `mode: "repair"` for a confirmed missing
original or `mode: "replace"` for an available original. Also supply the
observed `original_task_id` as `expected_original_task_id` to target the original
you inspected. For Supplement replacement, use the public URL or a local handoff.
A successful replacement keeps the material ID. Use it to locate the new original
and any new PDF processing result. A failed or cancelled replacement preserves
the previous association.

The Paper Read lists current acquisition records in `paper.materials.tasks`,
matched by `task_id` and `attempt`. For Body Download, `source_observations`
contains reviewed phases, rules, reasons, candidate indexes and applicable saved
Service IDs. `recovery` records the observed actions and outcomes. An empty
array means the matching task has no observations of that type. `null` means
those observations are unavailable, have been cleared, or do not apply to this
operation. The task exposes `terminal_status` and `terminal_reason` separately
from `release_state` (`pending`, `released`, `unconfirmed` or `unknown`). A
failed terminal write reports `storage-error`. When Body candidate search is
exhausted, the current attempt reports `no-pdf-candidates` as its terminal
reason. Source observations retain individual failure reasons, and `reason`
keeps the saved failure detail used by the desktop. If the attempt is no longer
in memory, a failed Body Download has its saved status and detail, with a null
terminal reason. A canceled transfer can still be pending resource release.
Task evidence contains no URLs or page contents.

For Import, call `research_material_handoff` on the intended Paper. Copy the
source file into the returned `path` with the client's local file tools. The copy
must be an owner-only regular file with its own inode. Call
`research_acquire_material` with `operation: "import"`, the applicable kind and
the returned `handoff_id`. An optional `filename` is a display name.

Call `research_locate_material` with the Paper target, `material_id` and
`representation: "processed"` for the current Markdown, its directory and
`pages_path`. Pass the `processing.result_id` from the Paper Read to require
that exact result, including while a retry is running. Read Markdown with your
local file tools and open linked PNGs relative to its location. Use `pages.json`
to map Markdown lines to the original PDF. The `original` representation (the
default) locates the PDF for verification or the original non-PDF Supplement.
Each representation independently checks its managed file objects. Details
report true for a readable file or result, false for a missing one and null if
the file cannot be checked safely. Locate uses `status: "available"`,
`"missing"` or `"uncheckable"` and supplies a path on `available`. An explicit
original Locate can record confirmed absence for the associated original.

Material details report `source_version` for the original and
`processing.result_source_version` for an associated result. Locate reports
`original_task_id` and the located representation's `source_version`.
An associated result also has `result_id`. Unknown versions and absent results
have a null version field. The Paper's bibliography can describe a different
version from the one actually acquired or processed.

Processing starts automatically after acquisition. Use `research_process_material`
with the Paper target, material ID and `processing.task_id` to retry or
reprocess. Use the exact task and material IDs to cancel through
`research_cancel_paper_task`. See [Document Processing](document-processing.md).

## Native queries

Read `query_guide` for the live capabilities, namespaces, input limits and
configured WoS Services. Every Search uses one specified Provider. A repeat
query contacts that Provider again. Ordinary Read scopes use saved local
facts. Search takes a Repository and active Workspace target. Short queries
return directly. Paper and relationship queries return a Search ID.

| Query | Provider and input |
| --- | --- |
| Concept Lookup | OpenAlex `keyword` or `topic`, NLM MeSH `descriptor`, or LCSH `subject`. Supply one `prefix` or native `identifier` and an optional bounded limit. Record selected terms in the Workspace Note. |
| Keyword Search | OpenAlex, PubMed, WoS or Europe PMC in `journal` scope. OpenAlex also supports `conference` scope. OpenAlex, Europe PMC, arXiv, bioRxiv and medRxiv support `preprint` scope. |
| Exact Lookup | Use one supported `namespace` and a list of `identifiers`. PMLR accepts a DOI-free publication key or its article URL in the `pmlr` namespace. Europe PMC accepts native identities such as `MED:33817056` and `PPR:PPR123`, and explicit DOIs. |
| Citation Search | OpenAlex, PubMed, Europe PMC and OpenCitations Index accept a single seed and `direction`. OpenAlex also accepts `raw_references`. |
| Related Search | OpenAlex Related Works and PubMed Similar Articles accept a single seed. |

Journal Keyword Search uses the configured Journal ISSNs when `issns` is
omitted. A nonempty `issns` list supplies the explicit range for that request,
including Journals outside the configured range. An empty list records an empty
scope without contacting a Provider. Explicit ranges leave Library
configuration unchanged. Preprint, exact lookup and relation queries use their
native scopes. A preprint Search caller chooses its Category for that operation
and can read saved Categories through `configured_sources`.

For a conference query, use `provider: "openalex"`, `scope: "conference"`
and explicit `source_ids` from configured Library conferences. For example,
`source_ids: ["S4306419146"]` selects the AISTATS series once configured.
Search matches OpenAlex Locations associated with those Sources. A secondary
conference Location needs its own publication identity. The conference Scope
can be combined with OpenAlex text, term and date filters.

For a Work-only PMLR result, use Exact Lookup with `provider: "openalex"`,
`namespace: "openalex"` and the observed Work ID. This checks the publisher's
record and any identified arXiv counterpart when the Work resolves to PMLR.
If the Work resolves to a separate publication, search the conference record
directly using `provider: "pmlr"`, `namespace: "pmlr"` and its key, such as
`pmlr-v300-hirose26a`. After Select, Body acquisition can use the PDF declared
by the verified publisher page.

OpenAlex works with native text and Boolean expressions, `keyword_ids`,
`topic_ids` and `primary_topic_ids`. A native filter can be used without text.
For the same effective filter set, select `result: count` or
`result: group_by` with `group_by: keywords.id` or `topics.id`.
`aggregate_limit` bounds returned groups. Complete disjoint shard totals can be
added. Truncated group lists remain per-shard observations when they cannot
establish a global ranking. Works requests use the Core Corpus where the
native route supports it. Direct identity requests use the Provider's Works
identity route. [OpenAlex Works API](https://help.openalex.org/data/works/)

Europe PMC accepts its native Boolean fields. Journal queries apply the
`ISSN` index and verify returned serial identifiers. Preprint queries add
`SRC:PPR` and can use a native platform expression such as `PUBLISHER:"bioRxiv"`.
Date bounds use `FIRST_PDATE`. arXiv accepts fields including `ti:`, `abs:` and
`cat:`. Its date bounds refer to UTC `submittedDate`, with native sort options.
bioRxiv and medRxiv need both posted-date endpoints and accept a native
`category`. [Europe PMC REST API](https://europepmc.org/RestfulWebService)
· [arXiv API](https://info.arxiv.org/help/api/user-manual.html)
· [bioRxiv and medRxiv API](https://api.biorxiv.org/)

Citation and Related Search use a reliable native seed identifier from an
existing Paper, Staging Read or the caller. Read `relation_facts` to page
through temporarily retained raw or unresolved entries. This read reports
availability and truncation. All distinct usable entries remain available for
the current Repository session, subject to the caller's query limit and the
Provider response. Reset Staging discards the target Workspace's temporary
entries and subsequent reads report `available: false`. Remove retains the
entries in the current session. Delete discards them. Stored History retains
the native relation count and execution facts after the entries are discarded. OpenCitations
Index gives the observed relationship identifiers. To acquire Papers for them,
issue a separate Exact Lookup with a Provider of your choice. PubMed Similar
Articles keep ELink rank for the returned articles and omit the seed.
[NCBI ELink descriptions](https://www.ncbi.nlm.nih.gov/corehtml/query/static/entrezlinks.html)
· [OpenCitations Index API](https://api.opencitations.net/index/v2/)

## Acquisition and endings

Omit `limit` to request all accessible matching paper records. A positive
integer bounds the caller's acquisition across Provider requests. A fixed
native page can contain more raw records than the remaining quota. History
reports those returned records while Staging processes up to the requested
limit. Provider windows, credentials and request budgets are reported in the
ending. A limited result from split ranges can have local order only.

History tracks retrieved, identifiable and new paper records separately from
native relation entries. Known zero matches, no usable records and no new
records are distinct. Restart preserves committed batches and records
interruption of unfinished work. Paper Reads expose native term identifiers,
reference and Related Works facts, independent Provider citation observations,
and known preprint dates, versions and official source links.

## Isolated verification

Run `uv run --locked pytest tests/test_research_mcp.py`. It starts the normal
FastAPI composition on an ephemeral loopback port and talks to it through the
official MCP protocol client. Config, Repository, credentials and Provider
responses are supplied by the fixture. It shares the same business service
with HTTP and uses the same Research Search calls as an external client.
