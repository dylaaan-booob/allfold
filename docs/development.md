# Development

## Prerequisites and setup

The supported source-development platform is macOS, with Git, Node.js 24, Python 3.12 and uv. Electron is pinned to 45.0.0. Run from the project root:

```sh
npm --prefix electron run setup
```

Setup checks tools, creates `config.example.yaml` only if absent, installs locked Python/Electron/build dependencies, explicitly installs the Electron binary and builds the UI. Existing ignored vendor/Runtime directories are untouched. Translation-only assembly and Local API saving are retired; remaining Browser/Document/Prepare/Cloudflare helpers have no generated Runtime dependency.

Configure Providers in Settings and use Login for Institution and Service
preparation. The Paper Action Bar supports shared single-Paper Download/Cancel
and local body commands. Credential changes require explicit confirmation.
The public template is separate from local configuration.

Library is stored in `.allfold/user-data.sqlite`, scoped by canonical
configuration path. An empty scope is valid. Import
`examples/research-scope.md` to populate a disposable Library. Use temporary
configuration directories and controlled HTTP transports. Keep personal
configuration, covers, Repository files and Zotero outside test fixtures.

The [Repository](paper-library.md) uses standard-library SQLite. The first
Workspace creation initializes `workspace/papers.sqlite`. Read-only projections
keep an uninitialized root empty. The Repository opens with the current
schema, qualified by actual SQLite structure. Settings offers a confirmed
in-place rebuild for positively identified retired Allfold storage. Corrupt,
unknown and unsafe databases receive errors. Exercise rebuilds against
isolated test fixtures.
Run the loopback protocol and controlled Provider scenarios with
`uv run --locked pytest tests/test_research_mcp.py`. See
[Research Search and local MCP](research.md) for the connection procedure.

```sh
uv run --locked pytest tests/test_paper_repository.py tests/test_paper_repository_safety.py tests/test_repository_storage.py
```

## Start and stop

```sh
npm --prefix electron start
npm --prefix electron start -- --config "$PWD/my-config.yaml"
```

The local origin is `http://127.0.0.1:18767`. Use an absolute `--config` path.
The default Repository root is `workspace` relative to the saved YAML.
Repository Path accepts a dedicated external directory with the same identity
and resource protections. Logs and Browser Session Reset remain separate
maintenance operations.

Normal exit closes admission and settles Login, Cover and shared Paper
resources before closing their Bridge and Session. Restart records interrupted
attempts and preserves the stable profile. See
[Shared Browser Session](browser-session.md).

The monitor YAML accepts advanced resource settings under `workflow`.
[Paper tasks](paper-tasks.md#queueing-and-execution-deadlines) covers Scheduler
and task deadlines. [Browser pages](browser-pages.md#configuration-and-effect-timing)
describes live page capacity and startup timing. Each newly admitted task
captures its accepted Provider and transfer settings. Supplement GET uses
`supplement_request_seconds` (10) for socket I/O and `supplement_redirects` (8)
within the enclosing material deadline.

### Isolated source-startup smoke

In a disposable source copy with no environments, dependencies, generated UI,
Workspace or local configuration, run setup above. Its first configuration is
inside that copy. With port 18767 free, create a profile there and run:

```sh
mkdir -p "$PWD/.startup-smoke/profile"
electron/node_modules/.bin/electron electron/tests/source-startup.fixture.cjs \
  "$PWD/.startup-smoke/profile" --config "$PWD/config.example.yaml"
```

The opt-in fixture requires the normal Main entry without replacing its Python
bootstrap, HTTP origin, bridge or shutdown. It checks an uninitialized empty
Repository, built UI, authenticated bridge, shared Paper browsing across two synthetic Workspaces,
Workspace removal, restoration and confirmed deletion, Staging, Search History, Context edits
from an authenticated MCP client, native Browser navigation against its own
loopback server, and normal quit. Profile, Session, logs and screenshots
belong to this disposable copy. It adds no product configuration
or port policy. If a personal instance occupies 18767, leave it running and
defer this smoke. The Web Completion, stream and original-item compositions run
separately in the standard suites. Record actual versions and results in the PR;
real-service and OS evidence remains separate from source startup.

Fixture-only `--fail-after-ready` and `--timeout-after-ready` exercise assertion
and watchdog failure after Python has started. Both must return status 1 only
after normal Main shutdown; verify the reported Python PID has exited and 18767
is free. They never change production configuration or bypass Main drain.

## Build resources

Editable UI files are in [frontend/ui](../frontend/ui/). Build the complete delivery tree with:

```sh
node tools/build-ui.mjs
```

The build replaces the ignored `src/allfold/web/static/ui/` delivery tree, served at `/static/ui/`. It bundles the startup Intro and its vendor inputs into the lazy-loaded `startup-intro-app.js` and copies fonts and notices as static assets. Edit the sources under `frontend/ui/` and rerun the build to check the delivered files.

The full Translator Runtime has no current production caller and is not assembled.
Setup and CI no longer fetch vendor sources or assert that retired inventory.
DocumentRuntime, the isolated snapshot/Document preload, native frame ownership, Prepare and
Cloudflare are still used by the native application. Do not remove those helpers
because a similarly named translation fixture was retired. Existing vendor trees
and historical source pins remain untouched. Building UI does not package an
application; see [release preparation](release.md).

### CARSI catalog

`src/allfold/application/carsi-catalog.sqlite` is a tracked Python package
resource. The app loads the directory read-only on first use. Update the
developer-maintained directory from reviewed public records and entry evidence.
To begin from the current catalog, export its rows to an editable CSV:

```sh
sqlite3 -readonly -csv -header src/allfold/application/carsi-catalog.sqlite \
  'SELECT * FROM resources ORDER BY rowid' > /tmp/carsi-catalog.csv
uv run --locked python tools/build_carsi_catalog.py /tmp/carsi-catalog.csv
```

Provide the eight columns exported above and retain all products, including any
stopped ones. Separate source URLs with newlines within the CSV cell. Store
public evidence and applicable conditions in `entry_sources` and `entry_note`.
A blank `wayfless_url_template` uses Portal unless `unavailable_reason` is set.
Use the parameter placeholders supported by
[carsi_entry.py](../src/allfold/application/carsi_entry.py). Institution values
are supplied from the active configuration at entry time. Review the resulting
SQLite before committing it. `--output` directs a trial build to another file.

### Source Registry

The bundled Registry is built offline from the complete 2026-10-14 CC0
OpenAlex Sources JSONL snapshot. Its [release manifest](../resources/journal-registry-release.json)
pins the snapshot date, four input digests, logical row counts, counts by native
type, counts without a valid ISSN and the shipped file. The snapshot has 268,629
Sources across seven native types, including 91,319 without a valid ISSN. The
OpenAlex [global JSONL manifest](https://openalex.s3.amazonaws.com/data/jsonl/manifest.json)
and [entity manifest](../tools/openalex-sources/sources-manifest.json) agreed on
the 136-file inventory, record counts and 364,324,898 compressed bytes for Sources.
The 2026-10-14 release was built with CPython 3.12.14, SQLite 3.53.1 and
Unicode 15.0.0. Use this command in a clean checkout to reproduce it:

```sh
uv run --locked python tools/build_journal_registry.py --output /tmp/journal-registry.sqlite
```

The builder verifies the projection, partition checksums, upstream manifest and
license. It checks every identifier, foreign keys, integrity and table counts
in a separate database, then verifies the pinned artifact digest before replacing
the destination. A different SQLite or Unicode build can produce different bytes.

The [projector](../tools/openalex-sources/project.py) accepts a local mirror of
the manifest's original S3 keys and an empty output directory. It checks the
inventory, compressed sizes, partition SHA-256 digests, per-partition record
counts and unique Source IDs before writing `sources.jsonl.gz`. The projection
retains each Source's native type, title, aliases and validated ISSN facts,
including Sources without any ISSN. A Publisher-typed host can supply the
publisher name. The projection keeps the ISSN-L relationship independently
of its list of valid ISSNs. Exact name keys use Unicode NFKC, case folding and
whitespace folding. The checked-in projection supports offline rebuilding after
OpenAlex rotates the original partitions.

To rebuild the projection from the original files while the snapshot is
available, mirror only the [entity manifest](../tools/openalex-sources/sources-manifest.json)'s
objects. Each `s3://openalex/` suffix is a path relative to the cache directory.
Use the public [OpenAlex S3 bucket](https://openalex.s3.amazonaws.com/README.txt)
and a separate empty output directory, then compare the result with the pinned
file.

```sh
uv run --locked python tools/openalex-sources/project.py "$source_cache" "$projection_dir"
cmp "$projection_dir/sources.jsonl.gz" tools/openalex-sources/sources.jsonl.gz
```

For a new edition, compare the downloaded Sources manifest with the matching
entry in the global release manifest. Recheck both manifests after acquisition.
Record the compressed SHA-256 for each downloaded object in `partition-sha256.json`,
keyed by its cache-relative S3 path. Regenerate the projection, update its input
digests and expected counts, then use `--candidate NEW_PATH` to create a file for
comparison. Compare Source IDs, types, identifiers and names against the previous
edition, independently rebuild, then pin the reviewed artifact size and digest.
Replace the complete file with Allfold closed and retain the preceding file for
rollback.

The `journal_registry` YAML setting selects a complete Sources Registry.
Remove the setting to use the bundled directory, or select another verified
complete Registry file and reopen the configuration. Journal verification and
Research Scope use Journal candidates and the explicitly saved ISSN range.

## Checks

Classify the complete change by the contracts it affects. Trace inputs and
callers through runtime, builds, tests, release preparation and repository
safeguards before treating a path as independent. Run the checks and regression
tests that give feedback on those effects locally. Use existing file and test
name selectors. Cross-Python/Electron protocols, persistence and task lifecycles
need the corresponding combined fixtures and coverage on both sides of the
interface. Keep tests that still cover supported production behavior.

GitHub CI supplies the complete offline application suite for application and
unclassified changes. Use a complete local run when the risk, debugging,
release requirements or the user's request calls for it. Otherwise run the
focused checks locally and verify the latest PR's actual CI results.

From the repository root, for example:

```sh
# Python: file selection, then a narrower existing test name.
uv run --locked pytest tests/test_ci_scope.py tests/test_check_skills.py
uv run --locked pytest tests/test_pdf_rules.py -k rule_catalog

# Electron/Node: select files; keep native fixture processes serial.
node --test --test-concurrency=1 electron/tests/setup.test.cjs electron/tests/ui-build.test.cjs
node --test --test-concurrency=1 --test-name-pattern='repeated setup' electron/tests/setup.test.cjs
```

After UI source changes, build with `node tools/build-ui.mjs` before rendered
fixtures. Pick related files from the component guide below; these examples are
not a compulsory list for every edit. Unrun relevant checks must be identified
with their reason and impact. Live-site and large Zotero comparisons are outside
routine offline validation and require separately scoped work/authorization.

The complete offline suite remains explicitly available:

```sh
npm --prefix electron run check
uv run --locked pytest
npm --prefix electron test
```

`check` discovers owned JS/CJS/MJS in Electron sources/scripts, UI and tools. It
excludes dependencies, third-party assets and generated output. Tests parse
their own files.

The Electron entry stays serial: native input fixtures briefly show their own
windows, and Electron's
[`sendInputEvent()`](https://www.electronjs.org/docs/latest/api/web-contents#contentssendinputeventinputevent)
requires focus. Parallel native processes can steal that focus. Use isolated
files, SQLite, local HTTP and temporary profiles, never personal configuration,
Repository, covers, accounts or Zotero. Source/build, rendered fixtures, live-service
acceptance and GitHub CI are distinct evidence.

Native executable fixtures share `electron/tests/fixture-process.cjs`. Each owns
an isolated POSIX process group, keeps its existing deadline/output limit, and
ends that group on parent exit or test cancellation. This prevents a timed-out
Electron/Python descendant from retaining the runner's output pipes. Fixture
stdout streams once as case progress; bounded stderr remains available on failure.
This test-only cleanup never targets the running application or personal data.

`ui-diagnostics.test.cjs` exercises one uncaught page error in a sandboxed Electron window with the shipped collector, preload and Main IPC handler. It reads the resulting scoped log and checks the recent diagnostics ZIP produced by Python. The Node and Python contract tests cover the field limits, sender validation and per-startup budget.

Repository and Workspace tests use isolated connections, HTTP, controlled
terminal Futures and synthetic renderer fixtures. Verify identity and exclusion
isolation, body acquisition freeze, replacement paths, context conflicts and
incremental Paper updates. Use the same tests to verify that renderer selection
changes do not change task authority. Relevant subscription tests cover
bootstrap, origin checks, bounded delivery, reconnect and snapshots, plus
post-commit delivery and out-of-order updates.

In asynchronous tests, wait for an observable completion signal for the
operation under test. Isolate the resource owner under test from unrelated
background work. Verify capacity, persistence and resource settlement at the
layer that owns them. Keep a small test through a public interface or a
combined fixture where needed. The
[download descriptor regression](../tests/test_body_downloads.py) isolates
the Download owner from automatic conversion. The
[diagnostic store](../tests/test_diagnostics.py) regression covers retention
volume and the [MCP body evidence](../tests/test_research_mcp.py) regression
checks task settlement through loopback.

Download's captured target, Provider scope and cleanup are exercised through
Material Acquisition with controlled transports and native operations.
Workspace runtime and Download tests use controlled clocks for scheduler queue
and execution budgets. Electron BrowserRuntime, Session and WoS tests cover
page-grant rechecks, the Cover cooldown and response deadline, and confirmed
export followed by real resource settlement in the fixture.

### Task workflow

Use `mattpocock-skills` for ordinary software changes. Select engineering and
review steps for the actual risk, including changes to behavior, authority,
safety, executable resources or complex contracts.

For a reviewed independent change with clear scope and low risk, use
`writing-for-agents` first for Skill instructions and other agent-facing edits.
Handle ordinary explanatory docs and other eligible independent resources
directly. Check the complete diff against the request and repository rules, run
the applicable local checks, and follow the existing Git, PR and CI requirements.
Use Issues when the work needs persistent tracking. `implement`, TDD, ticket
splitting and separate `code-review` are optional for these lightweight tasks.

Choose this workflow by the impact of the content. An application-independent
Skill or agent instruction may still change permissions, tool behavior or
other consequential rules and need targeted engineering and review.

When splitting complex work, identify shared write paths and common interfaces.
Use actual contract dependencies to assign ownership, define prerequisites and
order integration. Keep independent slices in parallel.

For complex changes to significant cross-module contracts, object identity,
access authority, persistence or task lifecycles, prefer to verify the first
relevant usable slice through a public interface once it is integrated,
before continuing work that depends on the contract. Choose a key case by
risk and reuse an existing test entry point where practical.

### GitHub Actions scope

[Safety checks](../.github/workflows/ci.yml) runs on PRs, pushes to `main` and manual
`workflow_dispatch`. New versions of the same PR cancel its obsolete runs;
different PRs and main/manual runs have separate groups. The required
`Safety checks / safety` job always runs to a result. It has no workflow path filter.

Before setup, [ci_scope.py](../tools/ci_scope.py) uses the event's commit SHAs and
local Git history. PRs compare their merge base to head, covering the whole PR;
pushes compare `before` to `after`, covering the whole push. Rename detection is
disabled so both paths count, including deletions. Missing history, ambiguous or
empty diffs, unrecognized events and unclassified paths choose full validation.

| Changed inputs | Required CI coverage |
| --- | --- |
| Explicitly reviewed explanatory docs, including `AGENTS.md`, agent guides, the AI4Research specification and the loopback TLS fixture guide | Git diff check on those paths. Markdown hard breaks are allowed. Review changed links locally. |
| `SKILL.md` and `references/**/*.md` in the two registered AI4Research packages | Validate both portable packages, including frontmatter, entry points and relative Markdown file links. Checking both packages also covers links from unchanged files after deletes and renames. |
| The two portable Skill `LICENSE` copies | The same package check verifies each copy against the repository `LICENSE`. Their license notices travel with the portable Skills. |
| Application, tests and fixtures, CI, dependencies, runtime or build configuration, release inputs, and everything outside the reviewed lightweight paths | Locked application setup and UI build, JavaScript syntax, full Python tests and serial Electron tests. |

Review actual consumers before adding lightweight paths. Update the selector
when a new dependency turns a reviewed file into an application input. For
example, `README.md` is Python package metadata, the Research Scope example
is importable, the UI and Registry ship licensed resources, and a test reads
the PDF rules and anchors in `docs/pdf-source-discovery.md`. The loopback TLS
tests read the PEM fixtures. The resource generators create inputs used by the
application or its distribution.
Git ignore rules protect local configuration, secrets and generated files.
Keep these paths on full validation.

Mixed changes run the union of applicable checks. A full-scope input schedules
the complete application suite. Non-regular or executable files at reviewed
paths also require full validation. Manual dispatch or an unavailable change
set runs the full application suite and portable Skill checks. The CI log and
Job summary show the scope, reason and outcomes, including skipped steps.

For local lightweight checks, run from the repository root. Check the complete
diff including relevant new files. The first command illustrates checking
explanatory paths against the branch base. Inspect changed internal links as
part of the diff review.

```sh
git -c core.whitespace=-blank-at-eol diff --check "$(git merge-base origin/main HEAD)" -- AGENTS.md docs ai4research/requirements.md tests/fixtures/http/README.md
uv run --no-project --script tools/check_skills.py
```

The portable Skill command uses Python 3.12, Allfold's pinned PyYAML version
and the CommonMark parser `markdown-it-py` in a separate script environment.
The parser also belongs to the project's development dependencies for the
offline regression tests. The check requires a unique-key YAML mapping, a
name matching the directory, a nonempty description within the format limit,
and instructions after the metadata. It resolves local Markdown
file links and section fragments used in the bundles. Review changes to scientific
content or tool use through the affected workflows when warranted.
[Agent Skills format](https://agentskills.io/specification)

This keeps the required workflow present as described by GitHub's
[required-status guidance](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks)
and isolates cancellation using [concurrency groups](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency).
Verify the latest PR-associated check and run link, including GitHub's test-merge
commit when used; a prior push success is not evidence for the current PR version.
Do not change branch protection or create temporary PRs to exercise event variants.

### Workbench manual acceptance reference

Workbench rails, Sidebar allocation, isolated rendered DOM checks and standard desktop acceptance are documented in [workspace layout](workspace-layout.md). The full Electron test command includes its hidden-window fixture after UI build; it uses synthetic HTTP responses and a temporary profile.

For manual business-channel acceptance, switch between Settings Access and
Browser during an active task. Check progress and user waits across views,
an exact task terminal, actual release restoring admission, and recovery
after closing only the business connection. Repeat while editing a Settings
draft and saving a Journal cover. The draft should stay present and the affected
cover should update in place. Fixtures use disposable data and synthetic results.

Select checks from this matrix according to the changed behavior and gaps in automated coverage; the full matrix is not a prerequisite for every PR. In particular, result-contract cleanup does not require unrelated real WoS, CARSI, system PDF or complete Browser workflows.

Use a disposable configuration and Workspace. Browser control, external accounts and real data operations require task-specific authorization beyond isolated test fixtures. Offline tests do not establish the following real-workflow results:

1. From each business workspace, open Browser and return. Verify Paper/Journal selection, reading scroll and unsaved Settings drafts; resize the window, vary Header/Footer content and change the main UI zoom. Confirm no overlap between native webpages, trusted controls and scroll regions, and that Browser keyboard navigation leaves the hidden business selection unchanged.
2. Create/select/close ordinary pages; use URL entry, back/forward/reload, many tabs and loading/error states. Hide/show Browser and verify the same Page IDs, history and Session. Check CARSI, scoped Services with identical names, and Other, including popups and reused Paper pages.
3. Open and dismiss the Browser Tabs Sidebar using pointer and keyboard. Collapse a Service group and verify scroll and focus on return. Search for local Papers, Journals, Services and tabs from the business pages; use `>` for commands.
4. With an authorized task, check background page creation/navigation does not switch or focus the user's current page, while explicit **查看任务页面** reaches the existing task page. Check that a managed page rejects toolbar navigation and close, and allows reload when idle. Inspect popup and context-menu behavior in the main host.
5. Open Quick Open and Task History while Browser is visible. Verify the native view is hidden while needed and restores the same page. During a Login manual handoff, Browser remains usable and returning restores the Access controls.
6. In an isolated desktop window, open shared Papers in different Research Workspaces and Library Papers. Exercise Paper links and missing targets. Inspect a configured source without Papers in Library ARRAY, switch to GRID, and verify Source File and Settings Appearance.
7. With authorized CARSI and Direct Services, check unified Prepare, independent
preparation pages, partial results and the exact manual verification page.
Synthetic fixtures cover recovery paths when real services do not reproduce them.

Python HTTPX callers share the [HTTP client and proxy layer](http.md). Its focused
tests cover isolated request routing, TLS, transport lifecycle and cache failures;
Chromium authentication remains a separate manual acceptance boundary.

### CARSI Browser and Prepare acceptance

On 2026-11-27 and 2026-11-28, PR #142 was exercised through the Allfold source
Electron app with a rebuilt UI, a disposable configuration, a separate Browser
profile and a seeded test Workspace.

| Check | Observed result |
| --- | --- |
| Selected Prepare batch | First waited at the fixture verification page while Second and Third remained unstarted. After completing verification, all three opened. The Login header reported `0 / 3` and then `3 / 3`, scoped to the selected workflow. |
| Public WAYFless entry | Web of Science reached the Xiamen University sign-in page. EBSCO stayed unstarted while it waited. Cancel settled the batch. |
| WoS default WAYFless sign-in | With only Web of Science selected, Allfold used the default SQLite template and reused the existing Xiamen University sign-in. The native navigation reached Web of Science Basic Search and Prepare reported `Opened` (1 / 1). |
| Public Portal entry | Karger reached the Xiamen University sign-in page from CARSI Portal. Login reported the manual step and Cancel settled the task. |
| EBSCO Portal sign-in | A disposable Portal route override exercised the PR #141 entry. Allfold upgraded the HTTP XMU CAS entry to HTTPS, submitted the password form, and automatically confirmed the recognized privacy terms and attribute release. Prepare reported `Opened` at EBSCOhost. Both `-100` events came from image requests. |
| Manual Visit and restart | Explicit Visit opened the fixture page. After normal quit and restart, the old page was absent and the fixture still read its persistent Cookie and site storage. |
| Browser Session Reset | The Settings action canceled a Prepare waiting for verification and closed the old Browser pages. The fixture then read empty Cookie and site storage. The seeded Paper-to-PDF association, PDF bytes, configuration and application databases survived. |
| Multi-school compatibility | Deferred for this acceptance. |
| Live authorization | MFA, first-time binding and subscription entitlements remain manual checks. |

Before the navigation fix, the CAS page updated its address within the same
document before load finished. Allfold compared the completed load with the
original address and timed out. Load completion now follows the committed
document address. Network failures still use the matching request URL and ID.

The public entries used the system network configuration. The local fixture was
retested with direct networking after the system proxy returned HTTP 502 for its
reserved test hostname.

## Troubleshooting

- Missing `.venv` or UI: complete setup and inspect the failing step.
- Download failure: correct connectivity to the named registry or GitHub before rerunning setup. Dependency pins remain unchanged.
- For application diagnostics, use the Task History export or Settings' recent
  diagnostic export. Both runtimes persist bounded, validated JSONL alongside
  stderr, independently of the Repository and SQLite. Settings Log Level controls
  optional detail after restarting; it also shows the current active level.
  `ALLFOLD_LOG_LEVEL=debug npm --prefix electron start` explicitly
  overrides it for both runtimes. Supported levels are debug, info, warn and error;
  necessary task results and errors survive all levels. Raw Chromium stderr can
  contain addresses and is excluded from diagnostic exports. See [logging](logging.md)
  for the schema, paths, limits, privacy and Reset rules.

See [architecture](architecture.md) before changing ownership and [safety](safety.md) before changing data, authorization or settlement paths.

### Component selection

Use actual package scripts and test selectors; no separate scheduler or test
classification framework is needed. The following entry points help select
related verification without turning every row into a requirement for every PR.

| Changed area | Existing focused verification |
| --- | --- |
| CI scope and portable Skills | `tests/test_ci_scope.py` exercises complete disposable PR/push histories and documentation diff checks. `tests/test_check_skills.py` covers valid bundles and failures for broken metadata, local references and package files. |
| Paper and Workspace storage | `test_paper_repository.py`, `test_paper_repository_safety.py`, `test_repository_storage.py` exercise actual SQLite, independent ownership and safe path initialization |
| Task authority | `test_workspace_tasks.py`, `test_electron_shutdown.py`, `test_task_authority.py` exercise maintenance scope, settlement and late writes |
| Provider queries / HTTP | `test_api_completion.py`, `test_http_client.py`, `test_provider_resilience.py`, `test_wos.py` exercise independent clients and synthetic responses |

| Page limits / settings effects | `test_page_limits.py` and `browser-runtime.test.cjs`; unchanged limits, granted tickets across decreases, queue wakeup and actual cancellation |
| Document extraction / PDF sources | `test_document_metadata.py`, `test_pdf_rules.py`, `test_pdf_source_facts.py`, `test_pdf_discovery.py`, `test_pdf_http.py`; serial `document-probes`, `document-extraction`, `pdf-clues` Electron tests |
| Native IPC / resources / Solver | `test_electron_bridge_solver.py`, `test_browser_services.py`, `test_login.py`; serial `cloudflare-solver`, `session-downloads`, `page-resources`, `browser-workspaces-dom` Electron tests |
| Download / local files | `test_body_downloads.py`, `test_body_download_http.py`, `test_native_body_downloads.py`, `test_local_body.py`; serial `body-stream`, `body-native`, `local-body`, `native-output` Electron tests |
| R024 Session/Reader | Product `body-native` / `body-stream` fixtures cover public no-item save, Reader-to-Session and redirects. |
| Reader / layout | `workspace-layout-dom.test.cjs`, `browser-presentation-dom.test.cjs`; built UI and temporary profiles, with `document_metadata_pipeline.py` for real cross-language extraction/persistence composition |

Python names are under `tests/`; Electron names are under `electron/tests/` and
end in `.test.cjs`. Combined body fixtures exercise public HTTP → Main/Session →
managed files → SQLite → Workspace. Document/Reader fixtures exercise actual
native DTOs, independent connections, incremental updates and retained selection.
Their source code defines the assertions; module guides define supported behavior.
Completion regressions exercise actual completed transports after late signals,
temporary hard-link cleanup failure, successful shell receipts with failed
projection refresh, and ended attempts whose terminal storage write failed.
They also retain the contrary cases: unfinished writers/items/native Futures,
original-token/Workspace protection, no-clobber output and real association
failure. Owner release needs no extra revision; a shared task lifecycle test
guards against diagnostics retaining scheduler execution capacity. Reader fixtures
check storage-error controls and successful actions with refresh-only errors.
Real institutions, publishers, default PDF apps and file managers require separate
acceptance. The [body matrix](body-downloads.md#scoped-manual-acceptance) and
[workspace layout](workspace-layout.md) describe relevant human checks.
