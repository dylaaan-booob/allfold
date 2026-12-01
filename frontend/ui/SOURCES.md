# UI sources and notices

These are the editable UI sources and local assets. The build copies delivery resources into Python's static tree. Sources and license files stay with their assets.

## Adapted code and artwork

| Source | Fixed revision | Use and notice |
| --- | --- | --- |
| RhinE | `aa92ac9aa8fd8c611f5121583ae7c2a406b52607`, `7ebb9dbbcc0dacf89fb9a8f49a6b523aefe063ce` | Shelf rails, layout and control adaptations. MIT, Copyright (c) 2026 the Audio Archive authors. [Notice](licenses/RhinE-MIT.txt) |
| [RhinE 2.4.1](https://github.com/ericzhang12111-cell/RhinE/tree/e8a32cb680c3b2669e5c67c29714ac593e781956) | `e8a32cb680c3b2669e5c67c29714ac593e781956` | Eleven case sets from `theme/assets/render/case` and WHITE masks from `theme/assets/render/case-custom`. Shelf allocation, composition, fading, hover, Inspection and Journal File organization from `theme/js/archive.js`. GRID adapts the viewport density search, grouped covers, selection marks, visibility and row navigation from [theme/js/grid.js](https://github.com/ericzhang12111-cell/RhinE/blob/e8a32cb680c3b2669e5c67c29714ac593e781956/theme/js/grid.js) to native DOM and CSS Grid. Rail tinting is informed by `theme/js/lib/draw.js`. The CUSTOM case uses the palette, patterns and layer order from `theme/js/customcase.js`. Style cards and combinations follow `theme/js/style.js`. Eight Light/Dark palettes and custom colours come from `theme/tokens/tokens.json` and `theme/js/lib/custom.js`. Allfold calls the upstream ARCHIVE palette CLASSIC. [MIT notice](licenses/RhinE-MIT.txt) |
| [RhinE ROOM](https://github.com/ericzhang12111-cell/RhinE/tree/e8a32cb680c3b2669e5c67c29714ac593e781956/theme/assets/render/room) | `e8a32cb680c3b2669e5c67c29714ac593e781956` | Four ROOM materials with eight lighting sets in Light and Dark. Camera, shelf motion, fill and face placement follow `theme/js/room.js`. The square-on Press/Fade Inspection follows `theme/js/archive.js`. [MIT notice](licenses/RhinE-MIT.txt) |
| Blog Theme | `6f1e5b0c9a7e9b253db8b8a9b93a397c07d7ba93` | Transitions, Discover video and retained Kept scene inputs. MIT, Copyright (c) 2026 LBEILC. [Notice](licenses/Blog-Theme-MIT.txt) |
| RhineLabUI | `12cc5e4013acb9408f753ff71de6b8492299b7c8` | Settings form and controls. MIT, Copyright (c) 2026 LBEILC. [Notice](licenses/RhineLabUI-MIT.txt) |
| [Justice](https://github.com/kitlangton/justice) | `@kitlangton/justice` 0.3.1, `0930a34b1fb0421e859cb66db4ce2ae9b6778f90` | Local `justice.js` engine. MIT, Copyright (c) 2026 Kit Langton. [Notice](licenses/Justice-MIT.txt) |
| [Cropper.js](https://github.com/fengyuanchen/cropperjs/tree/v1.7.0) | 1.7.0 | Unmodified JS/CSS in `assets/vendor/cropperjs-1.7.0/`. MIT, Chen Fengyuan. [Notice](licenses/Cropperjs-MIT.txt) |
| [cmdk command-score](https://github.com/dip/cmdk/blob/fb4ea04e9ec211777fbb39c6104e3c5f2ee107d2/cmdk/src/command-score.ts) | v1.1.1, `fb4ea04e9ec211777fbb39c6104e3c5f2ee107d2` | Quick Open bundles the unmodified standalone name scorer from `assets/vendor/cmdk-1.1.1/`. [cmdk MIT notice](licenses/cmdk-MIT.txt) and [Superhuman command-score MIT notice](licenses/command-score-MIT.txt) from [its pinned source](https://github.com/superhuman/command-score/tree/a192b81315c6c4836918e6af87b2d80bf0afa9c1). |

Justice is a retained local asset, rebuilt from the fixed npm package's `dist/engine.js` with esbuild as an IIFE named `Justice`; normal UI setup does not redownload it. Version 0.3.1 supplies the MIT notice for the unchanged 0.3.0 engine. Cropper.js is loaded locally without a CDN.

## Startup Intro

The startup Intro uses the opening from [Blog Theme at the fixed revision](https://github.com/JesseLee-CN/rhinelab-blog-theme/tree/6f1e5b0c9a7e9b253db8b8a9b93a397c07d7ba93). The stage follows its `main.ts` markup, `boot.ts` drawing, opening layout and CSS. The motion, orbit and logo tracks and brand geometry under `kept/vendor/` match the corresponding original sources. The Intro imports those inputs and supplies its own DOM renderer, Allfold lettering and Appearance colours. The startup bundle includes the fixed phrase graphics it uses from the unmodified upstream `src/boot-lettering-art.json`. Adapted names use ordinary text with existing fonts. The [original lettering notice](licenses/Blog-Theme-boot-lettering-notice.txt) describes the distinct rights for the outlined Novecento artwork. [Code license](licenses/Blog-Theme-MIT.txt)

## ARRAY case artwork

The editable distribution assets live under `assets/cases/<id>/`. Regenerate from a local checkout at the RhinE 2.4.1 revision above with the project's locked Pillow dependency:

```sh
uv run --locked python tools/prepare_array_cases.py /path/to/RhinE
```

Each case includes one clear Hero for Style cards and the selected preview, two shelf sprites, 60 cropped Inspection frames and its own geometry and ink metadata. The preparation halves each source raster with alpha-aware Lanczos resampling and encodes the result as lossless WebP. Shelf geometry already uses 600 × 600 logical pixels. Inspection coordinates, crop rectangles and pixels per unit are halved together for the 900 × 900 logical canvas. The renderer stretches each cropped raster into its recorded rectangle, independently of its encoded pixel dimensions. The normal UI build copies these prepared assets offline.

Use `--masks-only` to regenerate the 124 RGB WebP masks in `assets/cases/custom-masks/` against the prepared WHITE rasters. There are two masks each for the clear Hero, the shared ARRAY finish and every cropped Inspection frame. The script verifies the upstream clear/frost mask pairs match and resamples the RGB channels to each matching WHITE raster's pixel dimensions. The worker applies these channels in order for body, accent, pattern and preserved material, using WHITE's alpha and Allfold geometry. Style and Library share the generated artwork by recipe. Only the recipe is persisted.

The masks are checked into the pinned theme's `theme/assets/render/case-custom` tree as part of its Blender-rendered artwork. The upstream root notice covers the theme and there is no separate notice in the mask or WHITE directories. [Upstream mask source](https://github.com/ericzhang12111-cell/RhinE/tree/e8a32cb680c3b2669e5c67c29714ac593e781956/theme/assets/render/case-custom) · [MIT notice](licenses/RhinE-MIT.txt)

## ROOM case artwork

Regenerate `assets/room/<scene>/<mode>/` with locked Pillow and the same RhinE checkout.

```sh
uv run --locked python tools/prepare_room_cases.py /path/to/RhinE
```

The delivered set contains 4,251 files (94,447,976 bytes). FROST uses `cream`,
GLASS uses `glass`, WHITE uses `white-l2`, `white-l3` and `white-l5`, and
BLACKOUT uses `blackout-l1`, `blackout-l5` and `blackout-l6`.
The script copies the JPEG plates, previews and complete metadata verbatim.
PNG inputs become lossless WebP at their supplied raster size. Some haze
rasters already encode fewer pixels than their logical rectangle. Canvas
places every face, haze and front sprite using the metadata's original fit,
offset, size and crop values.

The script verifies each pinned scene's referenced files. Null faces and
absent haze layers have no corresponding raster. Three WHITE Light scenes
include a valley mask that draws over the room with the plate transform.
Style requests previews. The Library loads the active scene's plate and
selected case, visible distance sprites and lighting nodes, and the single
front image when Inspection opens. The normal UI build copies the prepared
assets and their MIT notice offline.

## Fonts

| Font | Local asset and source | Notice |
| --- | --- | --- |
| Geist Mono | Bundled regular, medium and SemiBold font files | [SIL OFL](licenses/Geist-OFL.txt) |
| MiSans | Bundled font files | Original notice and license PDF in [licenses](licenses/) |
| Source Sans 3 | Unmodified variable upright WOFF2, [Adobe 3.052R](https://github.com/adobe-fonts/source-sans/tree/3.052R), `assets/fonts/SourceSans3VF-Upright.ttf.woff2` | SIL OFL 1.1, Copyright 2010-2022 Adobe, Reserved Font Name 'Source'. [Complete notice](licenses/Source-Sans-3-OFL.txt) |
| Novecento Sans Wide Bold | Version 3.001, Jan Tonellato / Synthview; unchanged `assets/fonts/fonnts.com-Novecento_sans_wide_Bold.otf` | Original embedded notice retained |

Novecento was acquired on 2026-10-19 from the [Fonnts distribution](https://fonnts.com/font_weights/novecento_sans_wide_bold-otf/). The original 77,356-byte OpenType file is retained unchanged. [Family reference](https://typography.synthview.com/novecento-sans-font-family.php).

## Public institution catalog and design references

`carsi-institutions.json` is a 2026-10-27 snapshot of 1,028 public institution records from [CARSI's catalog](https://ds.carsi.edu.cn/login/js/idpselect.js?t=20220407), linked by the [official login page](https://ds.carsi.edu.cn/login/index.html). Only public Chinese/English names and entity IDs are extracted; upstream JavaScript is not executed or bundled. Refresh it with source changes, not at startup.

The Institution picker uses project-owned DOM/CSS, informed by [Primer Autocomplete](https://primer.style/product/components/autocomplete/guidelines/) and [Spectrum Combo box](https://spectrum.adobe.com/fragments/components/combo-box/usage-guidelines). These component libraries are not bundled.

Journal covers are local user assets served by the saved-cover endpoint. Code licenses do not extend rights to third-party covers or marks. The application uses no remote font service at runtime.
