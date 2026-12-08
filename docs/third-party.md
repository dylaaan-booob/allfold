# Third-party sources and distribution

Allfold-owned code is AGPL-3.0-only. Dependencies, retained adaptations and
assets keep their individual terms and notices. [Project license](../LICENSE) ·
[Electron notices](../electron/NOTICE.md) · [Retained Electron licenses](../electron/COPYING).

- Frontend assets and complete notices: [SOURCES](../frontend/ui/SOURCES.md) and
  [licenses](../frontend/ui/licenses/).
- The startup Intro adapts RhineLabUI’s 2D opening. Its fixed English phrase
  graphics have separate typeface rights. Both notices ship with the UI.
  [RhineLabUI MIT license](../frontend/ui/licenses/RhineLabUI-MIT.txt) ·
  [Original lettering notice](../frontend/ui/licenses/RhineLabUI-boot-lettering-notice.txt)
- Browser identity: `browser-identity.cjs` reads the tracked unmodified
  UserAgent-Switcher Agent/Network/override and embedded UAParser files. Their
  notices, full UAParser corresponding source and MPL license remain under
  [third-party](../electron/third-party/useragent-switcher/SOURCE.md); the host
  AGPL COPYING remains included.
- Source Registry metadata comes from the complete 2026-10-14 public OpenAlex
  Sources snapshot. The upstream snapshot README identifies the data as CC0. The
  pinned Source projection and its compact SQLite derivative retain the release
  manifest and upstream license. [Snapshot README](https://openalex.s3.amazonaws.com/README.txt)
  · [CC0 legal text](../resources/LICENSE-OpenAlex.txt)
  · [Input and artifact digests](../resources/journal-registry-release.json).
- Python/npm locks: `uv.lock`, `electron/package-lock.json`, `tools/package-lock.json`.
- The official MCP Python SDK is an MIT dependency pinned to 1.30.0. Its
  maintained 1.x line uses the existing HTTPX and AnyIO stack.
  [MCP Python SDK license](https://github.com/modelcontextprotocol/python-sdk/blob/v1.30.0/LICENSE)
  · [SDK release](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.30.0).
- Pydoll 3.0.0: the Python adapter uses public APIs; retain its MIT notice from
  Electron NOTICE. No additional Chromium is supplied by that integration.

## Research Notes dependencies

- The Python runtime uses pure Python `merge3` 1.0.0 for line-based three-way
  merge candidates. The locked wheel includes its authors and GPL-2.0-or-later
  license. Keep both notices and the matching source when redistributing it.
  [Published wheel and source archive](https://pypi.org/project/merge3/1.0.0/#files).
- The UI build bundles Markdown-it 15.0.3, `@mdit/plugin-katex` 1.2.1 and KaTeX
  0.19.1 from the npm lock. It delivers the licenses of bundled npm packages
  in `licenses/Research-Notes-NPM.txt`. The unmodified KaTeX fonts retain their
  embedded copyrights and ship with their SIL OFL 1.1 text.
  [UI sources](../frontend/ui/SOURCES.md) ·
  [KaTeX font notice](../frontend/ui/licenses/KaTeX-Fonts-OFL.txt).

## AI4Research

Each portable package includes the repository’s AGPL-3.0-only license for its own Skill instructions. Research Methodology also carries the source attributions and MIT notices inherited from the original methods. Keep them with the package when copying it. The standalone Theoretical Reasoning reference identifies its scientific sources and the independent derivations. [Method sources and notices](../ai4research/research-methodology/references/sources.md) · [Theory references](../ai4research/theoretical-reasoning/references/observable-restrictions.md)

## Document Processing dependencies

- Python 3.12 installs the official PyMuPDF 2.2 wheel from the lock. Its
  `pymupdf-layout` and `pymupdf4llm` requirements pin companion metadata packages.
  The main wheel contains their implementations, Layout model assets, and the
  MuPDF 1.28.6 native libraries. Allfold uses these Artifex components under
  AGPLv3. Preserve their notices and corresponding source when redistributing
  the wheel or its contents. [PyMuPDF build and source](https://github.com/pymupdf/PyMuPDF/tree/ac3ad01a923b647d7f963d288126259ca8a8fdbc)
  · [PyMuPDF COPYING](https://github.com/pymupdf/PyMuPDF/blob/ac3ad01a923b647d7f963d288126259ca8a8fdbc/COPYING)
  · [PyMuPDF4LLM source and license](https://github.com/pymupdf/pymupdf4llm/tree/5f481eb8c89919ed83c23de0989cca0661a8055d)
  · [Layout source and license](https://github.com/ArtifexSoftware/pymupdf_layout/tree/6f009fbf65901119893c25c45632d067d0eb9a89)
  · [MuPDF source archive](https://mupdf.com/downloads/archive/mupdf-1.28.6-source.tar.gz)
  · [MuPDF third-party sources](https://github.com/ArtifexSoftware/mupdf/tree/1.28.6/thirdparty).
- The locked ONNX Runtime CPU wheel has its MIT license and
  `ThirdPartyNotices.txt`. Preserve both, the NumPy wheel's license bundle,
  and the individual dependency notices. The added runtime dependencies also
  include NetworkX, psutil and protobuf (BSD-3-Clause), tabulate (MIT), and
  FlatBuffers (Apache-2.0). [ONNX Runtime](https://pypi.org/project/onnxruntime/1.32.0/)
  · [NumPy](https://pypi.org/project/numpy/2.5.5/)
  · [NetworkX](https://pypi.org/project/networkx/3.7/)
  · [psutil](https://pypi.org/project/psutil/7.2.2/)
  · [protobuf](https://pypi.org/project/protobuf/7.36.2/)
  · [tabulate](https://pypi.org/project/tabulate/0.10.0/)
  · [FlatBuffers license](https://github.com/google/flatbuffers/blob/v25.12.19/LICENSE).

## Retained sources

[upstream.lock](../electron/upstream.lock) preserves historical attribution for
pinned sources from which retained adaptations were derived; it is not an active
build/download dependency.

BrowserRuntime, isolated Document preload/page inspection, Prepare/WoS/Login/Covers,
Cloudflare and browser identity use retained adaptations. Preserve their provenance
and embedded notices. Prefer adapting in Allfold-owned code; when modifying
third-party sources, maintain accurate source, revision, modification and
license records.

Redistribution must retain all applicable licenses and supply corresponding
source where required, including retained host adaptations and necessary build
instructions. A lock/notice alone does not replace corresponding-source delivery
obligations. Python's package excludes Electron/vendor trees; see
[release preparation](release.md) before distributing combined artifacts.

The [PDF discovery catalogue](pdf-source-discovery.md#repositories) preserves
R/API/S records, fixed source versions and per-source license/evidence limits.
URL expressions and documented public fields are independently implemented; the
catalogue imports no Translator, Paperlib, pubpatterns or other download runtime.
An unconfirmed code license is not permission to copy source. Retained
Browser/Document/DOM-action adaptations keep their Electron AGPL notices,
regardless of the page-reading representation used by later implementations.
