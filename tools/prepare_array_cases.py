"""Prepare Allfold's local case artwork from the pinned RhinE checkout."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess

from PIL import Image, ImageChops


REVISION = "e8a32cb680c3b2669e5c67c29714ac593e781956"
CASE_IDS = ("white", "blackout", "marble", "hazard", "glass", "frost",
            "red", "blue", "coral", "tide", "aurora")
ASSET_ROOT = Path(__file__).resolve().parents[1] / "frontend/ui/assets/cases"


def half_pixels(source, output):
    with Image.open(source) as image:
        # Pillow resamples RGBA in premultiplied space, preserving translucent edges.
        size = tuple((value + 1) // 2 for value in image.size)
        image.convert("RGBA").resize(size, Image.Resampling.LANCZOS).save(
            output, format="WEBP", lossless=True, exact=True, method=4
        )


def prepare_case(source, output):
    output.mkdir(parents=True, exist_ok=True)
    original = json.loads((source / "case.json").read_text(encoding="utf-8"))
    # Array geometry already uses 600 logical pixels, independent of its 2x PNGs.
    meta = {key: original[key] for key in ("skin", "array", "array_res", "array_ppu", "axes")}
    for finish in ("clear", "frost"):
        half_pixels(source / f"array-{finish}.png", output / f"array-{finish}.webp")
    half_pixels(source / "hero-clear.png", output / "hero.webp")

    # The source PNGs are already individually cropped and rasterized at varying
    # resolutions. Their geometry belongs to the logical canvas, not the PNG size.
    meta["inspect_res"] = [v // 2 for v in original["inspect_res"]]
    meta["inspect_ppu"] = original["inspect_ppu"] / 2
    meta["inspect"] = []
    for index, frame in enumerate(original["inspect"]):
        meta["inspect"].append({
            **{key: [[x / 2, y / 2] for x, y in frame[key]] for key in ("cover", "label")},
            **{key: [v / 2 for v in frame[key]] for key in ("origin", "center", "crop")},
        })
        half_pixels(source / f"inspect-{index:02d}.png", output / f"inspect-{index:02d}.webp")
    (output / "case.json").write_text(json.dumps(meta, separators=(",", ":")) + "\n", encoding="utf-8")


def prepare_masks(white, masks, output):
    destination = output / "custom-masks"
    destination.mkdir(parents=True, exist_ok=True)
    meta = json.loads((output / "white" / "case.json").read_text(encoding="utf-8"))
    sprites = ("array-clear", "hero-clear", *(f"inspect-{i:02d}" for i in range(len(meta["inspect"]))))
    for name in sprites:
        with Image.open(white / f"{name}.png") as original:
            size = original.size
        prepared = "hero" if name == "hero-clear" else name
        with Image.open(output / "white" / f"{prepared}.webp") as artwork:
            half_size = artwork.size
        if half_size != tuple((value + 1) // 2 for value in size):
            raise ValueError(f"{name}: prepared WHITE dimensions do not match the source")
        for layer in ("m1", "m2"):
            with Image.open(masks / f"{name}-{layer}.png") as mask:
                if mask.mode != "RGB" or mask.size != size:
                    raise ValueError(f"{name}-{layer}: expected an RGB mask matching WHITE")
                if name == "array-clear":
                    with Image.open(masks / f"array-frost-{layer}.png") as frost:
                        if (mask.mode != frost.mode or mask.size != frost.size
                                or ImageChops.difference(mask, frost).getbbox() is not None):
                            raise ValueError(f"ARRAY clear and frost {layer} differ")
                    with Image.open(output / "white" / "array-frost.webp") as artwork:
                        if artwork.size != half_size:
                            raise ValueError("ARRAY clear and frost dimensions differ")
                mask.resize(half_size, Image.Resampling.LANCZOS).save(
                    destination / f"{prepared}-{layer}.webp", format="WEBP",
                    lossless=True, exact=True, method=4
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rhine", type=Path, help="local RhinE checkout")
    parser.add_argument("--output", type=Path, default=ASSET_ROOT)
    parser.add_argument("--masks-only", action="store_true", help="use the already prepared WHITE artwork")
    args = parser.parse_args()
    relative = "theme/assets/render/case"
    mask_path = "theme/assets/render/case-custom"
    git = ["git", "-C", str(args.rhine)]
    head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    if head != REVISION or subprocess.run(
            [*git, "diff", "--quiet", "HEAD", "--", relative, mask_path, "LICENSE"]).returncode:
        parser.error(f"Use unmodified case artwork at RhinE {REVISION}")
    if not args.masks_only:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda key: prepare_case(args.rhine / relative / key, args.output / key), CASE_IDS))
    prepare_masks(args.rhine / relative / "white", args.rhine / mask_path, args.output)


if __name__ == "__main__":
    main()
