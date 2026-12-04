# Allfold

A local-first desktop application for following journals and working with reliably identified papers in a shared SQLite Repository.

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

1. Open **Workspace** to create or rename a research topic. Select a Workspace to browse its formal Papers, or choose **Repository** to browse all shared Papers. Deleted Workspaces can be restored with their research data and memberships. The application can have zero active Workspaces.
2. Read the title, authors, Journal or Conference, dates and abstract in the Reader. Open **Info** for bibliography, identifiers, provenance and PDF actions. The same Paper and its body appear in each Workspace that includes it. Select starts shared metadata completion. Open **Materials** to download or import a body, add individual Supplements or repair a missing original.
3. Open **Library → Sources** to see followed sources and sources of shared Papers. **Source File** opens those Papers and manages Follow, Unfollow and preprint platform Category. ARRAY and GRID organize followed Journals by Groups, Labels, covers and Access Services. Import a Research Scope through Preview / Confirm.
4. In **Workflows**, use **Login** to prepare saved CARSI Services. Finish verification in the corresponding Browser group while the task waits. Manual Services have their own **Visit** action.
5. Open **Settings → Application** to review the **Repository Path**. The default is `workspace` beside the configuration. For a recognized retired Allfold Repository, **Review Repository rebuild** clears its research records and managed originals after confirmation and creates the current structure at the same path.

The first Workspace creation initializes a new Repository. Its single SQLite
database stores research Workspace records, Paper membership and exclusions,
and shared bibliographic and material facts. A confirmed missing body clears
current availability while retaining past acquisition and the metadata freeze.
See [Paper storage](docs/paper-library.md) and the [body service](docs/body-downloads.md).

Use **Literature** to screen Staging, work with formal Papers or undo Exclusions.
**Context** stores research questions and concept vocabulary. **Search History**
shows queries and the results acquired for that Workspace. Opening a Paper
reads saved facts. Connect a local AI client through
[Research MCP](docs/research.md) to run native Search and use the same screening
and Context operations.

**Browser**, **Quick Open** and **History** are available from the header. Press
Cmd/Ctrl+K to open a Paper, Journal, saved Service or existing Browser tab.
Enter `>` to list commands. Browser fills the main content area and groups
existing pages under CARSI, a saved Service or Other. The Tabs rail opens
the grouped directory. Returning preserves the business view, shared Session
and active work.

The startup Intro plays for about 20 seconds in the current Appearance colors. Press **Esc** or **跳过** to enter the application at any time. Enable **跳过启动动画** in Settings → Application to skip it on future starts. Reduced motion also skips the Intro.

Login prepares each
selected Service through its catalog entry or the CARSI Portal. Temporary
authentication pages close after the task settles. The Browser can retain a
bounded set of Service targets. Prepare establishes a usable product page.
Subscription decisions are reported by the resource when used. See
[Browser page ownership](docs/browser-pages.md).

Library reads its saved Journals and covers locally. Source File shows publisher and identity source when the local OpenAlex Registry has a reliable match. Explicit Source lookup and Research Scope can query OpenAlex online after a successful local lookup finds no candidates. When several numbers have unknown carrier roles, select the ISSN to follow.

Choose bundled CARSI products in Library. **Discover GOKB** looks up a Journal
on demand and preselects a unique reliable match for the ordinary Service save.
See [Research Scope and Services](docs/research-scope.md).

Workspace, Library, Browser and Settings share Docked Sidebars. Use a rail button to toggle the current panel or switch panels, and drag the inside edge to adjust its width. Paper and Journal selection updates Info and Source File while preserving their open state. Library layouts size to the central Content area.

**GRID** shows the current filter results by Group, with Ungrouped last. **GRID DENSITY** sets a local target of 12, 24, 48 or 80 covers per viewport. Focus a cover and use the arrow keys to browse. Drag it before or after another Journal to reorder it. Dropping into another Group also assigns that Group. Each drop autosaves the shared Library order, including when a filter hides other Journals. **Undo** reverses the last valid edit.

Open **Style** from the top navigation or Quick Open (`>Style`). Choose an ARRAY case, or apply a CUSTOM case with your choice of base colour, accent colour and pattern. CUSTOM colour schemes keep separate background, foreground and accent colours for Light and Dark. Display controls set fonts, text sizes, ARRAY and Inspection scale, Frost and motion. Ordinary choices save locally.

**Presets** saves named combinations of palette, mode and ARRAY case. It also saves CUSTOM source colours and case recipes. Built-in combinations keep the current mode. **Restore default combination** applies CLASSIC Light and the WHITE ARRAY case. Fonts, sizes, Frost, motion and layout remain independent. ARRAY shelves the filtered Journals in Group order. Click a Journal case to select it and click the selected case to open Inspection. Inspection turns the selected case to show its cover.

Enable **Developer Mode** in Settings to open **Inspector** from the header. It shows live layout measurements, compares Docked with Overlay in any Workbench view, and can replay a settled Library Journal Inspection. Turning Developer Mode off restores Docked and the normal appearance and widths. Paper Developer Tools stay in the status bar. See [Inspector controls and saving](docs/workspace-layout.md#developer-inspector).

**HISTORY** shows recent task results across restarts and offers **导出本次诊断**.
Settings also offers **导出最近诊断** for startup or connection problems, limited to
the last seven UTC days across application starts. Task exports keep all retained
evidence for that workflow. Diagnostic packages are local downloads; sharing them
is your choice. See [local history and
diagnostics](docs/logging.md) for retention, privacy and evidence limits.

Every Allfold Browser tab can handle supported Cloudflare challenges, including
user pages, retained Services and popups. Normal pages do not start Solver; hCaptcha, Imperva CAPTCHA
and MFA require manual verification. Fixed Document probes support combined date, abstract and PDF evidence. [Document access](docs/browser-documents.md) describes the native boundaries.

PDF discovery follows the [P1–P5 source rules](docs/pdf-source-discovery.md).
Original-response saving shares the existing
[native cancellation limit](docs/body-downloads.md#native-output-and-accepted-cancellation-risk).
Saved preprint proof and provenance remain visible in Paper Info.

## Local data and privacy

| Location | Content | Included in source |
| --- | --- | --- |
| `config.template.yaml` | Public starting configuration | Yes |
| `config.example.yaml` or a custom root YAML file | Local settings | No |
| `examples/research-scope.md` | Importable Research Scope example | Yes |
| `.allfold/user-data.sqlite` | Journals, Groups, Labels and Services, isolated by configuration | No |
| `src/allfold/application/carsi-catalog.sqlite` | Read-only CARSI products and default entries | Yes |
| `resources/journal-registry.sqlite` | Bundled read-only OpenAlex Source Registry | Yes |
| `workspace/papers.sqlite` | Repository, Research Workspaces, Paper identity, bibliography, memberships, exclusions and material facts | No |
| `workspace/Documents/` | Managed originals, staging and import handoffs | No |
| `journal-assets/` | Journal covers | No |
| Electron application logs directory | Bounded configuration-scoped task history and structured diagnostics | No |
| `*.openalex-secrets.json`, `*.pubmed-secrets.json` | Optional API keys beside the configuration | No |

PubMed and OpenAlex API-key changes have explicit confirmation. Optional Xiamen
University credentials use Electron safeStorage separately from YAML, through
Institution access in Login. Pending maintenance, storage conflicts and errors
retain the Settings draft. Accepted Service access, Provider key or institution
authentication changes revoke and drain affected work.

A fresh configuration starts with an empty Library. The optional
`journal_registry` and `cover_assets_dir` settings select the Source Registry
file and cover directory. A custom Registry must use the complete Sources format.
**Export User Data** transfers Research Scope between
configurations. Unfollowing narrows the followed ISSN scope while preserving
Papers and their saved access mapping. Research Workspace changes leave the
Library configuration scope, Service definitions and Browser Session intact.

The shared Browser Session stores cookies, site data and HTTP cache in Electron's
profile across restarts. **Browser Session Reset** in Settings settles Browser
work before clearing its pages and site data. **Logs Reset** clears managed task
history and diagnostics for the current configuration. See
[Browser Session](docs/browser-session.md) and [data safety](docs/safety.md).

## Development and source

- [Development](docs/development.md): prepare, build, test and troubleshoot.
- [Architecture](docs/architecture.md): module ownership and runtime data flow.
- [Safety](docs/safety.md): data and execution invariants.
- [Third-party sources](docs/third-party.md): fixed inputs, notices and corresponding source.
- [Release preparation](docs/release.md): source checks and distribution requirements.
- [AGENTS](AGENTS.md): instructions for repository work.

Python project code is MIT licensed under [LICENSE](LICENSE). Electron host adapters have separate AGPL-3.0-or-later licensing; see [Electron notices](electron/NOTICE.md) and [COPYING](electron/COPYING). Frontend assets retain their [individual sources and notices](frontend/ui/SOURCES.md).
