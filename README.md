# Allfold

A local-first desktop application for organizing research Workspaces, configuring sources and reading Papers in a shared SQLite Repository.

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

1. Open **Workspace** to create or select a research topic. **Literature** shows its Papers, Staging and Exclusions. **Workspace Note** holds the topic’s shared Markdown. **Search History** shows executed queries and their recorded results.
2. Open **Library → Papers** to browse all shared Papers. Workspace and Library use the same Reader and **Info**, with bibliography, identifiers, provenance and materials. Download or import a missing body, open or locate an available body, or import a local Supplement.
3. Open **Library → Sources** to browse configured sources, sources of shared Papers and built-in preprint platforms in ARRAY or GRID. **Source File** configures the source, its eligible Service, cover and platform Categories. **View Papers** opens the source's Papers in Library. Import a Research Scope through Preview / Confirm.
4. In **Settings → Access**, select saved Services and use **Prepare** when you want to open their access routes in advance. Allfold can also open the applicable route during research. Complete any requested sign-in or verification in the corresponding Browser group.
5. **Remove** keeps a Workspace and its memberships available to restore. **Delete** in Removed Workspaces permanently removes that topic and cleans up Papers that lose their final membership. **Settings → Data → Delete Unreferenced Papers** previews other unreferenced Papers. Both deletion dialogs default to **Move to Trash** for managed files and also offer **Delete Permanently**.

The first Workspace creation initializes a new Repository. Its single SQLite
database stores research Workspace records, Paper membership and exclusions,
and shared bibliographic and material facts. When Allfold confirms a formal
publication for a selected preprint, the same Paper keeps its shared notes and
considers the new version for an automatic Body download. A confirmed missing
original clears its availability and retains the recorded acquisition and
applicable processed result.
See [Paper storage](docs/paper-library.md) and the [body service](docs/body-downloads.md).

Connect a local AI client through [Research MCP](docs/research.md) for Search,
screening, Workspace and Paper Notes, and material operations. Open **Paper Note** in the shared Reader to review or edit its Markdown. Opening a Paper
or a saved search result reads saved facts. Reset Staging and cancel a running
Search from Workspace.

**Browser** and **Quick Open** are available from the header. Press Cmd/Ctrl+K
to open a Paper, Source, saved Service or existing Browser tab.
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

Library reads configured and actual sources and covers locally. Source File shows the publisher and identity evidence when available. Explicit Source lookup and Research Scope can query OpenAlex online after a successful local lookup finds no candidates. When several numbers have unknown carrier roles, select the ISSN to configure.

Choose bundled CARSI products in Library. **Discover GOKB** looks up a Journal
on demand and preselects a unique reliable match for the ordinary Service save.
See [Research Scope and Services](docs/research-scope.md).

Workspace, Library, Browser and Settings share Docked Sidebars. Use a rail button to toggle the current panel or switch panels, and drag the inside edge to adjust its width. Paper and Journal selection updates Info and Source File while preserving their open state. Library layouts size to the central Content area.

**GRID** and **ARRAY** organize the same source collection using saved Services and **No Service**. **GRID DENSITY** sets a local target of 12, 24, 48 or 80 covers per viewport. Focus a cover and use the arrow keys to browse.

Open **Settings → Appearance** or use `>Appearance` in Quick Open. Choose an ARRAY case, or apply a CUSTOM case with your choice of base colour, accent colour and pattern. CUSTOM colour schemes keep separate background, foreground and accent colours for Light and Dark. Display controls set fonts, text sizes, ARRAY and Inspection scale, Frost and motion. Ordinary choices save locally.

**Presets** saves named combinations of palette, mode and ARRAY case. It also saves CUSTOM source colours and case recipes. Built-in combinations keep the current mode. **Restore default combination** applies CLASSIC Light and the WHITE ARRAY case. Fonts, sizes, Frost, motion and layout remain independent. Click a source case to select it and click the selected case to open Inspection. Inspection turns the case to show its cover.

Enable **Developer Mode** in Settings to open **Inspector** from the header. It shows live layout measurements, compares Docked with Overlay in any Workbench view, and can replay a settled Library Inspection. Turning Developer Mode off restores Docked and the normal appearance and widths. See [Inspector controls and saving](docs/workspace-layout.md#developer-inspector).

**Task History** in Settings Diagnostics shows recent task results across restarts and offers **导出本次诊断**.
Diagnostics also offers **导出最近诊断** for startup or connection problems. It collects
the current configuration's retained evidence across application starts. Task exports
keep the retained evidence for that workflow. Diagnostic packages are local downloads. See [local history and
diagnostics](docs/logging.md) for retention, privacy and evidence limits.

Every Allfold Browser tab can handle supported Cloudflare challenges, including
user pages, retained Services and popups. Normal pages do not start Solver; hCaptcha, Imperva CAPTCHA
and MFA require manual verification. Fixed Document probes support combined date, abstract and PDF evidence. [Document access](docs/browser-documents.md) describes the native boundaries.

PDF discovery follows the [P1–P5 source rules](docs/pdf-source-discovery.md).
Original-response saving shares the existing
[native cancellation limit](docs/body-downloads.md#native-output-and-accepted-cancellation-risk).
Saved preprint proof and provenance remain visible in Paper Info.

## AI4Research

Use [Research Methodology](ai4research/research-methodology/SKILL.md) for literature research, paper analysis and research design. Use [Theoretical Reasoning](ai4research/theoretical-reasoning/SKILL.md) independently for proofs, identification and counterexamples. Each directory is a portable Skill package for a host that supports Agent Skills. The [specification](ai4research/requirements.md) describes their scope and maintenance.

## Local data and privacy

| Location | Content | Included in source |
| --- | --- | --- |
| `config.template.yaml` | Public starting configuration | Yes |
| `config.example.yaml` or a custom root YAML file | Local settings | No |
| `examples/research-scope.md` | Importable Research Scope example | Yes |
| `.allfold/user-data.sqlite` | Configured sources, access mappings, Services and preprint Categories, scoped by configuration | No |
| `src/allfold/application/carsi-catalog.sqlite` | Read-only CARSI products and default entries | Yes |
| `resources/journal-registry.sqlite` | Bundled read-only OpenAlex Source Registry | Yes |
| `workspace/papers.sqlite` | Repository, Research Workspaces, Paper identity, bibliography, memberships, exclusions and material facts | No |
| `workspace/Documents/` | Managed originals, staging and import handoffs | No |
| `journal-assets/` | Journal covers | No |
| Electron application logs directory | Bounded configuration-scoped task history and structured diagnostics | No |
| `*.openalex-secrets.json`, `*.pubmed-secrets.json` | Optional API keys beside the configuration | No |
| `*.mcp-secrets.json` | Private Research MCP authorization across restarts | No |

PubMed and OpenAlex API-key changes have explicit confirmation. Optional Xiamen
University credentials use Electron safeStorage separately from YAML, through
Institution access in Settings. Pending maintenance, storage conflicts and errors
retain the Settings draft. Accepted Service access, Provider key or institution
authentication changes revoke and drain affected work.

A fresh configuration starts with built-in preprint platforms and an empty set of configured sources. The optional
`journal_registry` and `cover_assets_dir` settings select the Source Registry
file and cover directory. A custom Registry must use the complete Sources format.
**Export User Data** transfers Research Scope between
configurations. Removing a source configuration clears its access mapping and
removes its ISSNs from the default journal search range. A source with saved Papers
remains visible in Library. Older Library data converts separately from the
Repository. If the conversion would discard historical detached access mappings,
**Review Library conversion** in Sources lists the affected ISSNs and Services
and asks for confirmation before saving the current format.

**Settings → Application** shows the **Repository Path**, which defaults to
`workspace` beside the configuration. For a recognized retired Repository,
**Review Repository rebuild** clears its research records and managed originals
after confirmation and creates the current structure at the same path.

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

Allfold copyright © 2026 Adrian Gao. Allfold-owned code is licensed under
AGPL-3.0-only. Retained adaptations, dependencies and assets carry their own
terms and notices. [License](LICENSE) · [Third-party sources](docs/third-party.md).
