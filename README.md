# Allfold

A local-first desktop application for monitoring journals, reviewing reliably identified papers in a local SQLite library.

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

1. In **Journals**, manage followed Journals, Groups, Labels and Access Services. Each configuration has its own saved scope. Import a Markdown research scope through Preview / Confirm, or export **User Data** to share it.
2. In **Workflows → Login**, select the CARSI Services you need and choose **Prepare**. The first selected Service completes its own entry and any school login before the remaining entries start. Finish verification in the corresponding Browser group while the task waits. Manual Services have their own **Visit** action.
3. In **Workflows → Discover**, set keywords and publication months, select PubMed, Web of Science and/or OpenAlex, and start **Run**. WoS uses the selected Service in the shared Browser Session while selected API sources run concurrently. Every source combination uses the same identity confirmation, basic Paper creation and collection registration. Workspace continues collection after Run finishes. See [Provider roles and query limits](docs/providers.md).
4. Review **Candidate**, **Downloaded** and **Trash** in **Workspace / LIST**. Reject persists exclusion and moves the Paper to Trash. Restore keeps its UUID and existing content. In Trash, clearing metadata removes bibliography, dates, abstract, sources and notes while retaining reliable identities, exclusion and any body association. An identity-only entry can be unexcluded locally; only a later actual Run hit rebuilds its metadata.
5. Read Papers while their dates, abstract, Preprint proof and collection state update. Retry an eligible failed/cancelled Paper after its resources finish cleaning up. Reader displays the ordinary date set and independent verified Preprint date. Developer Mode retains local field clearing and empty-abstract input.
6. Select **Download** for one eligible Candidate; its independent task discovers sources and uses a reusable Session stream or the qualified original browser response while the reader stays usable. Cancel addresses that exact attempt. Only file publication and SQLite completion move it to Downloaded. Open or locate an existing body locally, including identity-only and Trash entries. Trash can independently delete the PDF after this Paper's work finishes; metadata and exclusion remain. Confirmed absence clears only its current association; permission/system failures preserve it.

`Workspace/papers.sqlite` is the sole production Paper store. Run, Reader,
search, local edits, background evidence collection and Trash share the same
repository. An unopened,
uninitialized Workspace reads as empty without silently creating a library; the
first Run initializes it explicitly. Corrupt or unsupported libraries report an
error. Paper storage uses schema v5 with transactional forward changes from exactly valid v4 and the supported v3 entry path; retired and unknown formats remain refused. Existing body provenance remains unknown rather than invented.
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

**Browser**, **Search** and **History** are available from the header in Workspace, Workflows, Journals, Style and Settings. Search opens local Papers, Journals, saved Services and existing Browser tabs. Enter `>` to find a command. Browser fills the main content area and groups existing pages under CARSI, a saved Service or Other. The Tabs rail opens the grouped directory. Task controls offer **查看任务页面** to open the associated page for inspection or manual verification. Returning keeps the business view, navigation history, shared Session and active task.

Settings' **禁用全屏运行界面** keeps Discover progress inline. Login prepares each
selected Service through its catalog entry or the CARSI Portal. Temporary
authentication pages close after the task settles. The Browser can retain a
bounded set of Service targets. Prepare establishes a usable product page.
Subscription decisions are reported by the resource when used. See
[Browser page ownership](docs/browser-pages.md).
Choose bundled CARSI products in Journals. **Discover GOKB** looks up a Journal
on demand and preselects a unique reliable match for the ordinary Service save.
See [Research Scope and Services](docs/research-scope.md).

LIST and Journals keep icon rails on both sides. Hover, focus or click Index/Directory to browse without shifting the content; choose a right-hand tool to open or collapse Info/Details. Journal selection opens Details; Directory filtering closes it. Resize the Sidebar from its left edge; narrow windows use an overlay and restore the preferred width when space returns. LIST's Reject/Restore and Trash metadata actions stay beside the Reader. Journals GRID columns adapt to the available content width.

Open **Style** from the top navigation or Quick Open (`>Style`). Choose an ARRAY case, a colour scheme and Light, Dark or System mode. CUSTOM keeps separate background, foreground and accent colours for Light and Dark. Display controls set fonts, text sizes, ARRAY and Inspection scale, and motion. Changes take effect immediately and save locally.

**Presets** saves named combinations of palette, mode and case. Built-in combinations keep the current mode. **Restore default combination** applies CLASSIC, Light and WHITE. Fonts, sizes, motion and other independent settings keep their current values. **Settings → Application** controls ARRAY availability and Fullscreen Run. Shelf artwork loads when you enter ARRAY and animation frames load when you open Inspection.

Enable **Developer Mode** in Settings to open **Inspector** from the header. It shows live layout measurements and can replay a settled ARRAY Journal Inspection while retaining the open Reader. Turning Developer Mode off restores the normal appearance and Sidebar preference. Paper Developer Tools stay in the status bar. See [Inspector controls and saving](docs/workspace-layout.md#developer-inspector).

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
| `list.md` | Legacy migration seed and importable example | Yes |
| `.allfold/user-data.sqlite` | Journals, Groups, Labels and Services, isolated by configuration | No |
| `src/allfold/application/carsi-catalog.sqlite` | Read-only CARSI products and default entries | Yes |
| `journal-lists/journal-registry.sqlite` | Read-only Journal Registry | Yes |
| `workspace/papers.sqlite` | Paper identity, metadata, dates, exclusions and body associations | No |
| `workspace/Documents/`, Run snapshots | Managed body files/staging and Last Run results | No |
| `journal-assets/` | Journal covers | No |
| Electron application logs directory | Bounded configuration-scoped run history and structured diagnostics | No |
| `*.openalex-secrets.json`, `*.pubmed-secrets.json` | Optional API keys beside the configuration | No |

Submit API key replacement or clearing explicitly from the corresponding Run Provider Sidebar. PubMed and OpenAlex keys are optional. Anonymous OpenAlex queries retain first-page evidence and explicitly report incomplete coverage when cursor paging needs a key. Run settings select Discovery sources; necessary identity and relationship capabilities have their own eligibility. Optional Xiamen University credentials use Electron safeStorage separately from YAML, through the Login Access toolbar.

Ordinary settings autosave during Run. Use **收起** to return from fullscreen to the inline Run controls and edit the next Run's inputs. The current Run and its background collection keep their captured inputs. Pending maintenance, failure and revision conflicts retain the draft. Accepted Service access, Provider key or institution authentication changes revoke and drain the affected work. Reload or the next independently started task can accept changes made outside the app. Sensitive credential changes and destructive operations keep separate explicit submission and confirmation. Discovery and page workflows contact the selected external providers and sites.

Configuration, legacy journal seed and Workspace paths must stay inside the project directory. On first use, each configuration validates and copies its legacy managed Markdown data into SQLite without changing the source file; later changes use SQLite. Include `.allfold/` in local backups. Use **Export User Data** to transfer a research scope to another configuration or application location, since canonical configuration paths identify saved scopes. Export excludes provider credentials and Workspace papers. Legacy Markdown is a first-migration or explicit exchange source, not the live store.

The shared Browser Session stores cookies, site data and HTTP cache in Electron's
profile across restarts. **Browser Session Reset** in Settings ends Browser work,
closes its pages and clears that data. API-only Runs can continue. Papers, completed downloads, settings and
saved credentials are managed separately. [Shared Browser Session](docs/browser-session.md)

Settings Reset selects one scope without requiring a typed word. **Workspace**
permanently deletes the confirmed Workspace, including its latest Run snapshots;
independent history and diagnostics survive and earlier history is marked as
pre-reset, including when the confirmed Workspace has moved out of its original
path but deletion then fails. A partial deletion remains a reported failure.
**Logs** clears only the current configuration's managed history and
diagnostics. Both preserve configuration, Journals/Services, covers,
browser authentication and already downloaded diagnostic packages. Workspace
Reset includes the SQLite library, all permanent exclusions, Documents and Run
snapshots; it is a whole-Workspace destructive operation with preview/confirmation,
path-replacement checks and task draining. It is separate from Trash actions.
Logs Reset never deletes the library, configuration or Session. Neither Reset nor
Setup overwrites existing YAML. Research Scope Markdown exchange remains
available and separate from retired per-Paper Markdown. Preserve independent
backups before upgrading a pre-release version. See [library](docs/paper-library.md)
and [research scope exchange](docs/research-scope.md).

## Development and source

- [Development](docs/development.md): prepare, build, test and troubleshoot.
- [Architecture](docs/architecture.md): module ownership and runtime data flow.
- [Safety](docs/safety.md): data and execution invariants.
- [Third-party sources](docs/third-party.md): fixed inputs, notices and corresponding source.
- [Release preparation](docs/release.md): source checks and distribution requirements.
- [AGENTS](AGENTS.md): instructions for repository work.

Python project code is MIT licensed under [LICENSE](LICENSE). Electron host adapters have separate AGPL-3.0-or-later licensing; see [Electron notices](electron/NOTICE.md) and [COPYING](electron/COPYING). Frontend assets retain their [individual sources and notices](frontend/ui/SOURCES.md).
