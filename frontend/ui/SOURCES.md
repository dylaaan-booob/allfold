# UI sources and notices

These are the editable UI sources and local assets. The build copies delivery resources into Python's static tree. Sources and license files stay with their assets.

## Adapted code and artwork

| Source | Fixed revision | Use and notice |
| --- | --- | --- |
| [Markdown-it](https://github.com/markdown-it/markdown-it), [Markdown It Plugins](https://github.com/mdit-plugins/mdit-plugins) and [KaTeX](https://github.com/KaTeX/KaTeX) | `tools/package-lock.json` | Research Note rendering. Setup bundles the installed npm inputs and their licenses into `research-notes-app.js`, its stylesheet and `licenses/Research-Notes-NPM.txt`. The unmodified KaTeX fonts carry [SIL OFL 1.1](licenses/KaTeX-Fonts-OFL.txt). |
| RhinE | `aa92ac9aa8fd8c611f5121583ae7c2a406b52607`, `7ebb9dbbcc0dacf89fb9a8f49a6b523aefe063ce` | Shelf rails, layout and control adaptations. MIT, Copyright (c) 2026 the Audio Archive authors. [Notice](licenses/RhinE-MIT.txt) |
| [RhinE 2.4.1](https://github.com/ericzhang12111-cell/RhinE/tree/e8a32cb680c3b2669e5c67c29714ac593e781956) | `e8a32cb680c3b2669e5c67c29714ac593e781956` | Eleven case sets from `theme/assets/render/case` and WHITE masks from `theme/assets/render/case-custom`. Shelf allocation, composition, fading, hover, Inspection and Journal File organization from `theme/js/archive.js`. GRID adapts the viewport density search, grouped covers, selection marks, visibility and row navigation from [theme/js/grid.js](https://github.com/ericzhang12111-cell/RhinE/blob/e8a32cb680c3b2669e5c67c29714ac593e781956/theme/js/grid.js) to native DOM and CSS Grid. Rail tinting is informed by `theme/js/lib/draw.js`. The CUSTOM case uses the palette, patterns and layer order from `theme/js/customcase.js`. Style cards and combinations follow `theme/js/style.js`. Eight Light/Dark palettes and custom colours come from `theme/tokens/tokens.json` and `theme/js/lib/custom.js`. Allfold calls the upstream ARCHIVE palette CLASSIC. [MIT notice](licenses/RhinE-MIT.txt) |
| Blog Theme | `6f1e5b0c9a7e9b253db8b8a9b93a397c07d7ba93` | Surface transitions in Settings. MIT, Copyright (c) 2026 LBEILC. [Notice](licenses/Blog-Theme-MIT.txt) |
| RhineLabUI | `12cc5e4013acb9408f753ff71de6b8492299b7c8` | Settings form and controls, and the startup Intro’s 2D opening. MIT, Copyright (c) 2026 LBEILC. [Notice](licenses/RhineLabUI-MIT.txt) |
| [Justice](https://github.com/kitlangton/justice) | `@kitlangton/justice` 0.3.1, `0930a34b1fb0421e859cb66db4ce2ae9b6778f90` | Local `justice.js` engine. MIT, Copyright (c) 2026 Kit Langton. [Notice](licenses/Justice-MIT.txt) |
| [Cropper.js](https://github.com/fengyuanchen/cropperjs/tree/v1.7.0) | 1.7.0 | Unmodified JS/CSS in `assets/vendor/cropperjs-1.7.0/`. MIT, Chen Fengyuan. [Notice](licenses/Cropperjs-MIT.txt) |
| [cmdk command-score](https://github.com/dip/cmdk/blob/fb4ea04e9ec211777fbb39c6104e3c5f2ee107d2/cmdk/src/command-score.ts) | v1.1.1, `fb4ea04e9ec211777fbb39c6104e3c5f2ee107d2` | Quick Open bundles the unmodified standalone name scorer from `assets/vendor/cmdk-1.1.1/`. [cmdk MIT notice](licenses/cmdk-MIT.txt) and [Superhuman command-score MIT notice](licenses/command-score-MIT.txt) from [its pinned source](https://github.com/superhuman/command-score/tree/a192b81315c6c4836918e6af87b2d80bf0afa9c1). |

Justice is a retained local asset, rebuilt from the fixed npm package's `dist/engine.js` with esbuild as an IIFE named `Justice`; normal UI setup does not redownload it. Version 0.3.1 supplies the MIT notice for the unchanged 0.3.0 engine. Cropper.js is loaded locally without a CDN.

## Startup Intro

The Intro follows the RhineLabUI 2D opening from app time 1.76 to 21.92 seconds. The unmodified inputs under `startup-intro/vendor/` supply the motion, tracks, brand geometry and phrase artwork. Allfold’s DOM/SVG renderer applies its Appearance colours and reveals ALLFOLD in the identity line and wordmarks. The scene loads on demand from `startup-intro-app.js`. [Pinned RhineLabUI source](https://github.com/LBEILC/RhineLabUI/tree/12cc5e4013acb9408f753ff71de6b8492299b7c8/src) · [Code license](licenses/RhineLabUI-MIT.txt)

The ALLFOLD heading and ordinary welcome text use Source Sans 3 Bold. The fixed English phrases use pre-authored Novecento outlines from `boot-lettering-art.json`. The original lettering notice records the typeface rights separately. [Lettering notice](licenses/RhineLabUI-boot-lettering-notice.txt)

## ARRAY case artwork

The editable distribution assets live under `assets/cases/<id>/`. Regenerate from a local checkout at the RhinE 2.4.1 revision above with the project's locked Pillow dependency:

```sh
uv run --locked python tools/prepare_array_cases.py /path/to/RhinE
```

Each case includes one clear Hero for Style cards and the selected preview, two shelf sprites, 60 cropped Inspection frames and its own geometry and ink metadata. The preparation halves each source raster with alpha-aware Lanczos resampling and encodes the result as lossless WebP. Shelf geometry already uses 600 × 600 logical pixels. Inspection coordinates, crop rectangles and pixels per unit are halved together for the 900 × 900 logical canvas. The renderer stretches each cropped raster into its recorded rectangle, independently of its encoded pixel dimensions. The normal UI build copies these prepared assets offline.

Use `--masks-only` to regenerate the 124 RGB WebP masks in `assets/cases/custom-masks/` against the prepared WHITE rasters. There are two masks each for the clear Hero, the shared ARRAY finish and every cropped Inspection frame. The script verifies the upstream clear/frost mask pairs match and resamples the RGB channels to each matching WHITE raster's pixel dimensions. The worker applies these channels in order for body, accent, pattern and preserved material, using WHITE's alpha and Allfold geometry. Style and Library share the generated artwork by recipe. Only the recipe is persisted.

The masks are checked into the pinned theme's `theme/assets/render/case-custom` tree as part of its Blender-rendered artwork. The upstream root notice covers the theme and there is no separate notice in the mask or WHITE directories. [Upstream mask source](https://github.com/ericzhang12111-cell/RhinE/tree/e8a32cb680c3b2669e5c67c29714ac593e781956/theme/assets/render/case-custom) · [MIT notice](licenses/RhinE-MIT.txt)

## Fonts

| Font | Local asset and source | Notice |
| --- | --- | --- |
| Geist Mono | Bundled Regular, Medium, SemiBold and Bold font files | [SIL OFL](licenses/Geist-OFL.txt) |
| MiSans | Bundled font files | Original notice and license PDF in [licenses](licenses/) |
| Source Sans 3 | Unmodified variable upright WOFF2, `assets/fonts/SourceSans3VF-Upright.ttf.woff2`. Provides the reading font option and the display face at weight 700. [Adobe 3.052R](https://github.com/adobe-fonts/source-sans/tree/ed1808970eb3c7301c9a523bee26473ba0bb62fa) | SIL OFL 1.1, Copyright 2010-2022 Adobe, Reserved Font Name 'Source'. [Complete notice](licenses/Source-Sans-3-OFL.txt) |

## Public institution catalog and design references

`carsi-institutions.json` is a 2026-10-27 snapshot of 1,028 public institution records from [CARSI's catalog](https://ds.carsi.edu.cn/login/js/idpselect.js?t=20220407), linked by the [official login page](https://ds.carsi.edu.cn/login/index.html). Only public Chinese/English names and entity IDs are extracted; upstream JavaScript is not executed or bundled. Refresh it with source changes, not at startup.

The Institution picker uses project-owned DOM/CSS, informed by [Primer Autocomplete](https://primer.style/product/components/autocomplete/guidelines/) and [Spectrum Combo box](https://spectrum.adobe.com/fragments/components/combo-box/usage-guidelines). These component libraries are not bundled.

Journal covers are local user assets served by the saved-cover endpoint. Code licenses do not extend rights to third-party covers or marks. The application uses no remote font service at runtime.
