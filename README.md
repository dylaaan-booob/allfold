# Allfold

A local-first desktop application for following journals and working with reliably identified papers in a local SQLite Workspace.

Version **0.1.0** is a pre-release source version. The current development and verification platform is **macOS**. Website access, institutional authentication  depend on the actual environment; offline checks do not establish compatibility with every site.

## Download app

A packaged macOS app download will be provided with the first desktop release. Until then, use the source setup below.

## Run from source

Install Git, Python 3.12, Node.js 24 and [uv](https://docs.astral.sh/uv/). Clone or extract the source ZIP and run these commands from the project root:

```sh
npm --prefix electron run setup
npm --prefix electron start
```

Setup installs locked dependencies and builds the UI. It creates a missing local configuration from `config.template.yaml`; existing configuration and API keys are preserved. A fresh setup requires access to dependency registries. See the [development guide](docs/development.md) for configuration arguments, rebuilding and troubleshooting.

## Basic workflow

1. Open **03 Library** to browse followed Journals in ARRAY or GRID and manage their Groups, Labels, Access Services and covers. Select a Journal to see its full title, identifiers, cropped cover and registry profile in **Journal File**. Both layouts share the same File. Open a Journal Inspection from ARRAY to see its cover and identity. Follow Journals individually or import a Research Scope through Preview / Confirm.
2. In the **Login** section of **Workflows**, select the CARSI Services you need and choose **Prepare**. The first selected Service completes its own entry and any school login before the remaining entries start. Finish verification in the corresponding Browser group while the task waits. Manual Services have their own **Visit** action.
3. In the **Discover** section of **Workflows**, set keywords and publication months, select PubMed, Web of Science and/or OpenAlex, and start **Run**. WoS uses the selected Service in the shared Browser Session while selected API sources run concurrently. Every source combination uses the same identity confirmation, basic Paper creation and collection registration. Workspace continues collection after Run finishes. See [Provider roles and query limits](docs/providers.md).
4. Open any Paper from the **Candidate**, **Downloaded** or **Trash** Index in **01 Workspace**. Use the source selector at the top of the Index to filter all three by a followed Journal or **Unassigned**, or choose **All sources**. Quick Open also opens Papers directly in Workspace. Reject persists exclusion and moves the Paper to Trash. Restore keeps its UUID and existing content. In Trash, clearing metadata removes bibliography, dates, abstract, sources and notes while retaining reliable identities, exclusion and any body association. An identity-only entry can be unexcluded locally; only a later actual Run hit rebuilds its metadata.
5. Read the title, authors, Journal or Conference, ordinary dates, independent Preprint date and abstract in one column. Open **Info** for the bibliographic publication date, identifiers, sources and Preprint evidence. Its fixed **Paper Action Bar** contains navigation, Paper and PDF actions, progress and eligible Retry or Cancel controls. A missing abstract reads **Unknown**. Developer Mode retains local field clearing and empty-abstract input.
6. Select **Download** for one eligible Candidate; its independent task discovers sources and uses a reusable Session stream or the qualified original browser response while the reader stays usable. Cancel addresses that exact attempt. Only file publication and SQLite completion move it to Downloaded. Open or locate an existing body locally, including identity-only and Trash entries. Trash can independently delete the PDF after this Paper's work finishes; metadata and exclusion remain. Confirmed absence clears only its current association; permission/system failures preserve it.

`Workspace/papers.sqlite` is the sole production Paper store. Run, Reader,
search, local edits, background evidence collection and Trash share the same
repository. An unopened,
uninitialized Workspace reads as empty. The first Run initializes it explicitly.
Corrupt or unsupported databases report an error. Paper storage uses schema v5 with transactional forward changes from exactly valid v4 and the supported v3 entry path; retired and unknown formats remain refused. Existing body provenance remains unknown rather than invented.
Paper Markdown is no longer created, scanned or read back; old Workspace data is
not migrated or deleted automatically. Repeat Run hits preserve complete saved
records. A complete `not_started` Paper is registered on its next actual Run hit;
completed Papers are not recollected, and failed/cancelled Papers require explicit
single-Paper retry. Stable direct identities also support DOI-free Papers.

Keep, Import to Zotero, Last Import and active webpage Enrich are retired.
Workspace owns bounded collection across Runs.
Public single-Paper Download/Cancel and local body operations use the shared
[Session/file completion service](docs/body-downloads.md). Original-response saving
retains the documented [native cancellation limitation](docs/body-downloads.md#native-output-and-accepted-cancellation-risk):
if another program replaces its private temporary file or directory during a
download, Chromium's cancellation cleanup can delete the replacement. Final body
publication remains no-clobber. Foreground Run finish means
retrieval, base admission and its own cleanup have ended; each Paper's collection
and cleanup status remain independent. Cancelling Run leaves accepted Paper work
running. Restart fails interrupted attempts without replaying requests or pages.

**Browser**, **Quick Open** and **History** are available from the header in Workspace, Workflows, Library, Style and Settings. Press Cmd/Ctrl+K and type a name or abbreviation to open a local Paper, Journal, saved Service or existing Browser tab. Enter `>` to list all commands, then type to narrow the list. Browser fills the main content area and groups existing pages under CARSI, a saved Service or Other. The Tabs rail opens the grouped directory. Task controls offer **查看任务页面** to open the associated page for inspection or manual verification. Returning keeps the business view, navigation history, shared Session and active task.

The startup Intro plays for about 20 seconds in the current Appearance colors. Press **Esc** or **跳过** to enter the application at any time. Enable **跳过启动动画** in Settings → Application to skip it on future starts. Reduced motion also skips the Intro.

Settings' **禁用全屏运行界面** keeps Discover progress inline. Login prepares each
selected Service through its catalog entry or the CARSI Portal. Temporary
authentication pages close after the task settles. The Browser can retain a
bounded set of Service targets. Prepare establishes a usable product page.
Subscription decisions are reported by the resource when used. See
[Browser page ownership](docs/browser-pages.md).

Library reads its saved Journals and covers locally. Journal File shows publisher and identity source when the local OpenAlex Registry has a reliable match. Explicit Journal Search and Research Scope can query OpenAlex online after a successful local lookup finds no candidates. When several numbers have unknown carrier roles, select the ISSN you want Run to use.

Choose bundled CARSI products in Library. **Discover GOKB** looks up a Journal
on demand and preselects a unique reliable match for the ordinary Service save.
See [Research Scope and Services](docs/research-scope.md).

Workspace, Library, Browser and Settings share Docked Sidebars. Use a rail button to toggle the current panel or switch panels, and drag the inside edge to adjust its width. Paper and Journal selection updates Info and Journal File while preserving their open state. Library layouts size to the central Content area.

**GRID** shows the current filter results by Group, with Ungrouped last. **GRID DENSITY** sets a local target of 12, 24, 48 or 80 covers per viewport. Focus a cover and use the arrow keys to browse. Drag it before or after another Journal to reorder it. Dropping into another Group also assigns that Group. Each drop autosaves the shared Library order, including when a filter hides other Journals. **Undo** reverses the last valid edit.

Open **Style** from the top navigation or Quick Open (`>Style`). Choose an ARRAY case, or apply a CUSTOM case with your choice of base colour, accent colour and pattern. CUSTOM colour schemes keep separate background, foreground and accent colours for Light and Dark. Display controls set fonts, text sizes, ARRAY and Inspection scale, Frost and motion. Ordinary choices save locally.

**Presets** saves named combinations of palette, mode and ARRAY case. It also saves CUSTOM source colours and case recipes. Built-in combinations keep the current mode. **Restore default combination** applies CLASSIC Light and the WHITE ARRAY case. Fonts, sizes, Frost, motion and layout remain independent. **Settings → Application** controls Fullscreen Run. ARRAY shelves the filtered Journals in Group order. Click a Journal case to select it and click the selected case to open Inspection. Inspection turns the selected case to show its cover.

Enable **Developer Mode** in Settings to open **Inspector** from the header. It shows live layout measurements, compares Docked with Overlay in any Workbench view, and can replay a settled Library Journal Inspection. Turning Developer Mode off restores Docked and the normal appearance and widths. Paper Developer Tools stay in the status bar. See [Inspector controls and saving](docs/workspace-layout.md#developer-inspector).

**HISTORY** shows recent task results across restarts and offers **导出本次诊断**.
Settings also offers **导出最近诊断** for startup or connection problems, limited to
the last seven UTC days across application starts. Task exports keep all retained
evidence for that workflow. Diagnostic packages are local downloads; sharing them
is your choice. See [local history and
diagnostics](docs/logging.md) for retention, privacy and evidence limits.

Every Allfold Browser tab can handle supported Cloudflare challenges, including
user pages, retained Services and popups. Normal pages do not start Solver; hCaptcha, Imperva CAPTCHA
and MFA require manual verification. Current fixed Document probes support combined
Date/Abstract/PDF-clue collection; [Document access](docs/browser-documents.md)
records current reading limits and planned changes. Necessary API/Preprint branches
use independent clients and captured authority. Ordinary missing fields do not
trigger generic Completion requests.

PDF discovery follows the [P1–P5 source rules](docs/pdf-source-discovery.md).
Candidates are not completed bodies; public Download uses the shared
[body service](docs/body-downloads.md) for transfer, publication and local files.
Info's standalone Preprint query is retired. Necessary background relationship
and native-version evidence collection remains; opening a Paper starts no query.
Saved Preprint proof and sources remain visible, and existing Preprint History
records remain readable and exportable. See [Providers](docs/providers.md#preprint-evidence).

## Local data and privacy

| Location | Content | Included in source |
| --- | --- | --- |
| `config.template.yaml` | Public starting configuration | Yes |
| `config.example.yaml` or a custom root YAML file | Local settings | No |
| `examples/research-scope.md` | Importable Research Scope example | Yes |
| `.allfold/user-data.sqlite` | Journals, Groups, Labels and Services, isolated by configuration | No |
| `src/allfold/application/carsi-catalog.sqlite` | Read-only CARSI products and default entries | Yes |
| `resources/journal-registry.sqlite` | Bundled read-only Journal Registry | Yes |
| `workspace/papers.sqlite` | Paper identity, metadata, dates, exclusions and body associations | No |
| `workspace/Documents/`, Run snapshots | Managed body files/staging and Last Run results | No |
| `journal-assets/` | Journal covers | No |
| Electron application logs directory | Bounded configuration-scoped run history and structured diagnostics | No |
| `*.openalex-secrets.json`, `*.pubmed-secrets.json` | Optional API keys beside the configuration | No |

Submit API key replacement or clearing explicitly from the selected Provider in Discover. PubMed and OpenAlex keys are optional. Anonymous OpenAlex queries retain first-page evidence and explicitly report incomplete coverage when cursor paging needs a key. Run settings select Discovery sources; necessary identity and relationship capabilities have their own eligibility. Optional Xiamen University credentials use Electron safeStorage separately from YAML, through Institution access in Login.

Ordinary settings autosave during Run. Use **收起** to return from fullscreen to the inline Run controls and edit the next Run's inputs. The current Run and its background collection keep their captured inputs. Pending maintenance, failure and revision conflicts retain the draft. Accepted Service access, Provider key or institution authentication changes revoke and drain the affected work. Reload or the next independently started task can accept changes made outside the app. Sensitive credential changes and destructive operations keep separate explicit submission and confirmation. Discovery and page workflows contact the selected external providers and sites.

The default Workspace remains `workspace` beside the configuration YAML. In Settings, enter a configuration-relative path or an absolute path outside the project, then choose **Review Workspace change**. Use a new or empty dedicated directory, or an existing directory with a supported Allfold Paper library. The first Run initializes a new Workspace. Switching preserves the original directory and its contents. Configuration YAML, Library, Journal Registry, covers, credentials, Browser Session and diagnostics keep their existing locations.

A fresh configuration starts with an empty Library. The optional `journal_registry` setting selects the Registry file, and `cover_assets_dir` selects the local cover directory. Include `.allfold/` in local backups. **Export User Data** transfers Research Scope between configurations and excludes credentials and Papers. Unfollowing a Journal preserves the Paper metadata and body. Its Papers appear under **Unassigned** until a followed Journal matches uniquely by ISSN/eISSN.

The shared Browser Session stores cookies, site data and HTTP cache in Electron's
profile across restarts. **Browser Session Reset** in Settings ends Browser work,
closes its pages and clears that data. API-only Runs can continue. Papers, completed downloads, settings and
saved credentials are managed separately. [Shared Browser Session](docs/browser-session.md)

Enable **Developer Mode** in Settings → Developer to preview and confirm **Workspace Reset** on the current Workspace. Reset permanently deletes the displayed directory and every file inside it, including files you added later. Project Workspaces and external Workspaces that Allfold marked during first initialization can be reset even if their Paper database is corrupt or incompatible. An existing unmarked external Paper library can be used normally. Manage such a directory directly after quitting Allfold if you need to remove it.

**Logs Reset** remains in Settings → Data and clears the current configuration's managed history and diagnostics. Workspace Reset preserves that history and marks prior records as preceding the reset. Configuration, Library, covers, credentials and Browser Session have independent lifecycles. Research Scope Markdown exchange remains
available and separate from retired per-Paper Markdown. Preserve independent
backups before upgrading a pre-release version. See [Paper storage](docs/paper-library.md)
and [research scope exchange](docs/research-scope.md).

## Development and source

- [Development](docs/development.md): prepare, build, test and troubleshoot.
- [Architecture](docs/architecture.md): module ownership and runtime data flow.
- [Safety](docs/safety.md): data and execution invariants.
- [Third-party sources](docs/third-party.md): fixed inputs, notices and corresponding source.
- [Release preparation](docs/release.md): source checks and distribution requirements.
- [AGENTS](AGENTS.md): instructions for repository work.

Python project code is MIT licensed under [LICENSE](LICENSE). Electron host adapters have separate AGPL-3.0-or-later licensing; see [Electron notices](electron/NOTICE.md) and [COPYING](electron/COPYING). Frontend assets retain their [individual sources and notices](frontend/ui/SOURCES.md).
