# Research Search and local MCP

Use **Workspace → Literature** to review Staging and formal Papers, screen
Papers, add from the shared Library and undo Exclusions. **Context** stores the
topic, research questions, and concept groups with chosen terms and database
identifiers. **Search History** opens an execution's current and new records
and shows its effective conditions, counts and end reason. It also offers
Cancel and shows when WoS needs login or verification in Browser.

## Connect a local client

1. Start the Allfold desktop app. Open **Settings → Application → Research MCP** and choose **Enable**.
2. Use the displayed Streamable HTTP URL, normally `http://127.0.0.1:18767/mcp`.
3. Choose **Copy token**. Pass it as `Authorization: Bearer <token>` on each request using your client's secret settings.
4. Initialize the connection and discover the Allfold research tools. Settings shows the most recent authenticated request it observed.

MCP starts disabled each application launch. Rotate token revokes the previous
token. Disable stops new MCP requests. An admitted Search still belongs to
Allfold and can be cancelled from its Workspace. A client can close its
connection and use a new connection to read the Search or cancel it.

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
| `research_read` | Read the global `query_guide`, find Workspaces and locally view Context, Papers, history or material facts. |
| `research_create_workspace` | Create a named Workspace. Supply the current Repository ID or null for an uninitialized Repository. |
| `research_update_context` | Replace Context using the revision from a `context` Read. Read again and reconcile concurrent edits if the revision has advanced. |
| `research_search` | Start one Provider query with a Repository and Workspace target. Keep the returned `search_id`. |
| `research_cancel` | Request cancellation by the same target and Search ID. Read History for the outcome. |

Use `followed_sources` to read followed Source identities, native preprint
categories and the exact saved `followed_journal_issns` without a Workspace or
Provider request. Use a Source `key` as `source_key` on a `library_papers` Read
to page the Papers associated with it in the identified Repository.
| `research_screen` | Select and Exclude by Staging or Paper ID, undo exclusion by Exclusion ID, and reset the selected Workspace's Staging. |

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
to see the ones added to this Workspace's Staging. Collection Reads return
`items` and `next_offset`. Pass that offset to continue reading present local
records. A `paper` Read accepts one `paper_id` or `staging_id`. Request the
`abstract`, `terms`, `dates`, `relations` or `sources` field groups only as
needed. A separate `material` Read returns the saved original's identity,
version when known, acquisition time, size and checked availability. It
returns no path or file contents.

Select the relevant records with
`{"action":"select","records":[{"staging_id":"<Staging UUID>"}]}` in
`research_screen`'s `request`. The same command accepts a `paper_id` from
`library_papers`, which adds the existing shared Paper. Excluding a Paper acts
on the target Workspace. Reset discards temporary screening records and their
temporary history links. Search statistics and formal Paper provenance can
outlive the records originally shown.

## Query scope and endings

Keyword Search uses OpenAlex Works search, PubMed's ESearch term syntax, or WoS
Core Collection Advanced Search. All three intersect the Library's followed
ISSNs with any narrower `issns` list. An empty scope is recorded without
contacting a Provider. Optional date bounds use each Provider's native
publication date semantics. WoS DOP needs both endpoints when a date range is
supplied. OpenAlex keyword requests use the Core Corpus. See the
[OpenAlex search reference](https://help.openalex.org/api/searching/),
[OpenAlex Corpus reference](https://help.openalex.org/data/works/corpus/),
[PubMed search help](https://pubmed.ncbi.nlm.nih.gov/help/) and
[WoS Core Collection field tags](https://webofscience.zendesk.com/hc/en-us/articles/26916347018257-Web-of-Science-Core-Collection-Advanced-Search-Field-Tags).

Exact Lookup takes an explicit `namespace` and `identifiers` for the chosen
Provider. The Query Guide lists supported types. Followed ISSNs are independent
of exact lookup. Allfold returns actual publication sources with the Paper.

Omit `limit` to request all accessible keyword matches. Set any positive
integer to bound the actual number of retrieved records across Provider
requests. Duplicates, excluded, invalid and existing records still count.
Provider windows, credentials, native export limits and timeouts constrain
access. Split ranges can overlap. A null match count represents an unconfirmed
total. A limited result from split ranges has no guaranteed global rank.

History reports the actual end reason alongside raw retrieved, identifiable
and new counts. Known zero matches, no usable records and no new records are
distinct. Search can end with useful records already committed when a later
batch fails, authority is revoked or the caller cancels. Restart preserves
those batches and records interruption of unfinished work.

## Isolated verification

Run `uv run --locked pytest tests/test_research_mcp.py`. It starts the normal
FastAPI composition on an ephemeral loopback port and talks to it through the
official MCP protocol client. Config, Repository, credentials and Provider
responses are supplied by the fixture. It shares the same business service
with HTTP and uses the same Research Search calls as an external client.
