# Development

## Prerequisites and setup

The supported source-development platform is macOS, with Git, Node.js 24, Python 3.12 and uv. Run from the project root:

```sh
npm --prefix electron run setup
```

Setup checks tools, creates `config.example.yaml` only if absent, installs
locked Python, Electron and build dependencies, installs the Electron binary
and builds the UI. Use the current `pyproject.toml`, `uv.lock`, Electron and
tools package manifests and lockfiles as the dependency source of truth.
Keep manifests, locks and affected notices consistent when changing
dependencies; use the locked setup to verify the result.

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
Workspace removal, restoration and confirmed deletion, Staging and Search
History, and Workspace and Paper Notes via the desktop editor and authenticated
MCP. The Notes checks exercise local KaTeX fonts, links to current and deleted
Papers, the existing Browser route for explicit HTTP links, draft preservation,
merge review and Reader position. The fixture ends with normal quit after
its local Browser server closes. Profile, Session, logs and screenshots
belong to this disposable copy. It adds no product configuration
or port policy. If a personal instance occupies 18767, leave it running and
defer this smoke. The Web Completion, stream and original-item compositions run
separately in the standard suites. Record the tested revision and results;
real-service and OS evidence remains separate from source startup.

Fixture-only `--fail-after-ready` and `--timeout-after-ready` exercise assertion
and watchdog failure after Python has started. Both must return status 1 only
after normal Main shutdown; verify the reported Python PID has exited and 18767
is free. They never change production configuration or bypass Main drain.

### Research Provider acceptance

Preflight the same command against an isolated Repository with controlled
Provider and Session responses.

```sh
uv run --locked pytest tests/test_research_provider_acceptance.py
```

When changing the launcher or its startup paths, run the offline smoke from a
source checkout with setup complete and port 18767 free.

```sh
env -i PATH="$PATH" LANG=en_US.UTF-8 \
  electron/node_modules/.bin/electron tools/research-provider-startup-smoke.cjs
```

The smoke starts the Provider launcher, creates and reads a Research Workspace
through authenticated MCP in its disposable Repository, and reports
`RESEARCH PROVIDER STARTUP SMOKE PASS` after normal Main shutdown. Launch a fresh
instance for each real Provider case.

When a change needs real Provider evidence, record the revision and launch the
disposable app from a source checkout with setup complete and port 18767 free.

```sh
git rev-parse HEAD
env -i PATH="$PATH" LANG=en_US.UTF-8 \
  electron/node_modules/.bin/electron tools/research-provider-app.cjs
```

The launcher creates a configuration and profile under the checkout's ignored
`.work/` and a separate temporary Workspace. Set `acceptance_workspace` to the
printed Workspace path. Enable Research MCP in that app and use its loopback
URL. For Hirose, configure the AISTATS conference Source `S4306419146` and
supply any required OpenAlex credential to the disposable app. The command
prompts for the MCP token or reads it from stdin.

```sh
uv run --locked python tools/research_provider_acceptance.py \
  --case hirose --mcp-url http://127.0.0.1:18767/mcp --workspace "$acceptance_workspace"
```

The `emcee` case starts from a native arXiv-to-DOI relation. Both cases report
the formal identity, download and release, transport origin, located original
and PDF hash. Keep the recorded revision with the JSON result and quit the app
normally after the run. The automated preflight uses fixture responses.

## Build resources

Editable UI files are in [frontend/ui](../frontend/ui/). Build the complete delivery tree with:

```sh
node tools/build-ui.mjs
```

The build replaces the ignored `src/allfold/web/static/ui/` delivery tree, served at `/static/ui/`. It bundles the startup Intro and its vendor inputs into the lazy-loaded `startup-intro-app.js` and copies fonts and notices as static assets. Edit the sources under `frontend/ui/` and rerun the build to check the delivered files.

DocumentRuntime, the isolated Document preload, native frame ownership,
Prepare and Cloudflare are part of the native application. Setup and UI
builds use the tracked inputs; existing ignored vendor and Runtime directories
are outside the build. See [third-party sources](third-party.md) for
provenance and notices, and [release preparation](release.md) for packaging.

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

Classify the complete change by the contracts and actual consumers it affects,
including runtime, build, distribution and repository safeguards. Run focused
local checks and regressions at the relevant interfaces. Cross-Python/Electron
protocols, persistence and task lifecycles need coverage at their owning
boundaries and relevant combined fixtures.

GitHub CI supplies the complete offline application suite for application and
unclassified changes. Run the full suite locally when warranted by risk,
debugging, release requirements or the user's request. Otherwise use focused
local checks and verify the CI result for the current revision when CI runs.
For Allfold, this division of verification also applies when implementing
with mattpocock-skills.

For cross-runtime contracts, verify integrated behavior through the relevant
public interface or existing combined fixtures before proceeding with dependent
changes.

When tickets share a write path, record its owning ticket and the owner of the
combined regression on the connecting dependency in the parent issue. Run the
regression through the public interface on the first integration commit
containing both slices, before handing it to dependent tickets. For Paper
identity and formal Body changes, cover successful handoff and a case where
the evidence must preserve separate publications or an existing owner.
[Version and source regressions](../tests/test_research_conference_mcp.py) ·
[Formal Body handoff regressions](../tests/test_formal_body_handoff.py)

Select existing test files and names, for example:

```sh
uv run --locked pytest tests/test_pdf_rules.py -k rule_catalog
node --test --test-concurrency=1 electron/tests/setup.test.cjs electron/tests/ui-build.test.cjs
```

The complete offline suite is available from the repository root:

```sh
npm --prefix electron run check
uv run --locked pytest
npm --prefix electron test
```

The JavaScript check discovers owned JS/CJS/MJS in Electron sources/scripts,
UI and tools, excluding dependencies, third-party assets and generated output.
Build the UI with `node tools/build-ui.mjs` before rendered fixtures.
Run native Electron fixtures serially: [sendInputEvent()](https://www.electronjs.org/docs/latest/api/web-contents#contentssendinputeventinputevent)
requires focus, so parallel native processes can invalidate input acceptance.

Use isolated configuration, SQLite, files, controlled HTTP and temporary
profiles. Native executable fixtures share
[`fixture-process.cjs`](../electron/tests/fixture-process.cjs), which owns
a separate POSIX process group and terminates that group on test cancellation
or parent exit. Preserve the running personal application and its data.

In asynchronous tests, wait for observable operation completion and actual
resource settlement. Isolate the resource owner from unrelated background
work. Verify capacity, persistence and release at the layer that owns them;
use combined fixtures where behavior crosses ownership boundaries.
The [download descriptor regression](../tests/test_body_downloads.py),
[diagnostic store](../tests/test_diagnostics.py) and
[MCP body evidence](../tests/test_research_mcp.py) are existing examples.

Distinguish source/build checks, rendered fixtures, live-service acceptance,
OS file/PDF effects and CI. Select relevant live or desktop checks when
automated coverage cannot establish the affected behavior. Report applicable
checks that could not run and their impact. Use disposable test data, protect
existing credentials and sessions, and obtain user authorization for changes
to real user data or credentials.

### GitHub Actions scope

[Safety checks](../.github/workflows/ci.yml) runs on PRs, pushes to `main` and manual
`workflow_dispatch`. New versions of the same PR cancel its obsolete runs;
different PRs and main/manual runs have separate groups.
The `Safety checks / safety` job is defined for all configured events;
the workflow has no path filter.

For PR delivery, find the Safety checks run for the current head and wait in
one background watcher. Confirm the PR still has the checked head when it exits.

```sh
gh run watch "$run_id" --compact --exit-status --interval 30
```

Before setup, [ci_scope.py](../tools/ci_scope.py) uses the event's commit SHAs and
local Git history. PRs compare their merge base to head, covering the whole PR;
pushes compare `before` to `after`, covering the whole push. Rename detection is
disabled so both paths count, including deletions. Missing history, ambiguous or
empty diffs, unrecognized events and unclassified paths choose full validation.

| Changed inputs | CI coverage |
| --- | --- |
| Explanatory documents listed in `EXPLANATORY_DOCS` in the selector | Git diff check on those paths. Markdown hard breaks are allowed. Review changed links locally. |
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

For local documentation or portable Skill checks, run the relevant commands
from the repository root. Review the complete change, including new files and
local links.

```sh
git -c core.whitespace=-blank-at-eol diff --check "$(git merge-base origin/main HEAD)" -- AGENTS.md docs ai4research/requirements.md tests/fixtures/http/README.md
uv run --no-project --script tools/check_skills.py
```

The portable Skill check uses its declared script dependencies and verifies
metadata, entry points and local Markdown links and fragments. Review
scientific content or tool behavior through the relevant workflows.
[Agent Skills format](https://agentskills.io/specification)

For PR validation, verify the latest associated check and run link, including GitHub's
test-merge commit when used. A prior push success does not establish the
current PR result. Exercise event variants through the disposable Git-history
fixtures in `tests/test_ci_scope.py`.

### Component selection

Use actual package scripts and test selectors. The following entry points
help select verification for the affected components.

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
| Diagnostics | `test_diagnostics.py`, `ui-diagnostics.test.cjs`; scoped logs, retention and diagnostic export |
| Reader / layout | `workspace-layout-dom.test.cjs`, `browser-presentation-dom.test.cjs`; built UI and temporary profiles, with `document_metadata_pipeline.py` for real cross-language extraction/persistence composition |

Python names are under `tests/`; Electron names are under `electron/tests/` and
end in `.test.cjs`. Combined body fixtures exercise public HTTP → Main/Session →
managed files → SQLite → Workspace. Document/Reader fixtures exercise actual
native DTOs, independent connections, incremental updates and retained selection.
Their source code defines the assertions; module guides define supported behavior.
Use the [body matrix](body-downloads.md#scoped-manual-acceptance) and
[workspace layout](workspace-layout.md) to select relevant live and desktop checks.

### Workbench manual acceptance reference

Workbench rails, Sidebar allocation, isolated rendered DOM checks and standard desktop acceptance are documented in [workspace layout](workspace-layout.md). The full Electron test command includes its hidden-window fixture after UI build; it uses synthetic HTTP responses and a temporary profile.

For manual business-channel acceptance, switch between Settings Access and
Browser during an active task. Check progress and user waits across views,
an exact task terminal, actual release restoring admission, and recovery
after closing only the business connection. Repeat while editing a Settings
draft and saving a Journal cover. The draft should stay present and the affected
cover should update in place. Fixtures use disposable data and synthetic results.

Select checks from this matrix according to the changed behavior and gaps
in automated coverage. Use a disposable configuration and Workspace, and
preserve existing user data and credentials. These real-workflow checks
provide evidence beyond offline fixtures:

1. From each business workspace, open Browser and return. Verify Paper/Journal selection, reading scroll and unsaved Settings drafts; resize the window, vary Header/Footer content and change the main UI zoom. Confirm no overlap between native webpages, trusted controls and scroll regions, and that Browser keyboard navigation leaves the hidden business selection unchanged.
2. Create/select/close ordinary pages; use URL entry, back/forward/reload, many tabs and loading/error states. Hide/show Browser and verify the same Page IDs, history and Session. Check CARSI, scoped Services with identical names, and Other, including popups and reused Paper pages.
3. Open and dismiss the Browser Tabs Sidebar using pointer and keyboard. Collapse a Service group and verify scroll and focus on return. Search for local Papers, Journals, Services and tabs from the business pages; use `>` for commands.
4. During the task under test, check background page creation/navigation does not switch or focus the user's current page, while explicit **查看任务页面** reaches the existing task page. Check that a managed page rejects toolbar navigation and close, and allows reload when idle. Inspect popup and context-menu behavior in the main host.
5. Open Quick Open and Task History while Browser is visible. Verify the native view is hidden while needed and restores the same page. During a Login manual handoff, Browser remains usable and returning restores the Access controls.
6. In an isolated desktop window, open shared Papers in different Research Workspaces and Library Papers. Exercise Paper links and missing targets. Inspect a configured source without Papers in Library ARRAY, switch to GRID, and verify Source File and Settings Appearance.
7. With CARSI and Direct Services relevant to the change, check unified Prepare, independent
preparation pages, partial results and the exact manual verification page.
Synthetic fixtures cover recovery paths when real services do not reproduce them.

Python HTTPX callers share the [HTTP client and proxy layer](http.md). Its focused
tests cover isolated request routing, TLS, transport lifecycle and cache failures;
Chromium authentication remains a separate manual acceptance boundary.

## Troubleshooting

- Missing `.venv` or UI: complete setup and inspect the failing step.
- Dependency download failure: diagnose connectivity to the named registry or GitHub and retry the locked setup.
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
