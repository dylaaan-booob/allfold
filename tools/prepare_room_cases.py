"""Prepare the interactive Allfold ROOM assets from a pinned RhinE checkout."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess

from PIL import Image

from prepare_array_cases import REVISION


ROOM_ROOT = Path("theme/assets/render/room")
ASSET_ROOT = Path(__file__).resolve().parents[1] / "frontend/ui/assets/room"
SCENES = ("cream", "glass", "white-l2", "white-l3", "white-l5",
          "blackout-l1", "blackout-l5", "blackout-l6")
MODES = ("light", "dark")


def scene_files(source):
    def metadata(name):
        return json.loads((source / name).read_text(encoding="utf-8-sig"))

    room, inspection = metadata("room.json"), metadata("inspect.json")
    if len(inspection["inspect"]) != 1:
        raise ValueError(f"{source}: expected one square-on Inspection frame")
    names = {"room.json", "inspect.json", "preview.jpg", "plate.jpg", "sel.png", "inspect-00.png"}
    if room.get("valley"):
        names.add("valley.png")
    sprites = [(f"rest-L{index}", level) for index, level in enumerate(room["levels"])]
    sprites.extend((f"node-{node['s']}_{node['p']}", node) for node in room.get("nodes", ()))
    for prefix, sprite in sprites:
        names.update(f"{prefix}-{face}.png" for face, layer in sprite["layers"].items() if layer)
        if sprite.get("haze"):
            names.add(f"{prefix}-haze.png")
    return names


def prepare_file(source, output):
    if source.suffix == ".png":
        # Preserve the shipped raster size. In particular, some haze images
        # already have fewer pixels than their placement rectangle describes.
        with Image.open(source) as image:
            image.convert("RGBA").save(output.with_suffix(".webp"), lossless=True, exact=True, method=4)
    else:
        shutil.copyfile(source, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rhine", type=Path, help="local RhinE checkout")
    parser.add_argument("--output", type=Path, default=ASSET_ROOT)
    args = parser.parse_args()
    checkout = args.rhine.resolve()

    def git(*command):
        return subprocess.check_output(["git", "-C", str(checkout), *command], text=True)

    if git("rev-parse", "HEAD").strip() != REVISION:
        parser.error(f"RhinE must be at {REVISION}")
    if git("status", "--porcelain", "--untracked-files=no", "--", str(ROOM_ROOT), "LICENSE"):
        parser.error("RhinE ROOM resources and LICENSE must match the pinned checkout")
    tracked = set(git("ls-tree", "-r", "--name-only", REVISION, "--", str(ROOM_ROOT)).splitlines())
    files = []
    for scene in SCENES:
        for mode in MODES:
            directory = ROOM_ROOT / scene / mode
            names = scene_files(checkout / directory)
            if {(directory / name).as_posix() for name in names} != {
                    name for name in tracked if name.startswith(directory.as_posix() + "/")}:
                raise ValueError(f"{directory}: tracked files differ from the scene manifest")
            output = args.output / scene / mode
            output.mkdir(parents=True, exist_ok=True)
            files.extend((checkout / directory / name, output / name) for name in sorted(names))
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda paths: prepare_file(*paths), files))
    size = sum((out.with_suffix(".webp") if src.suffix == ".png" else out).stat().st_size
               for src, out in files)
    print(f"Prepared {len(files)} ROOM files ({size:,} bytes) in {args.output}")


if __name__ == "__main__":
    main()
