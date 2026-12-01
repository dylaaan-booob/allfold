"""Explicit local Journal cover acquisition and verified on-disk image assets."""

from __future__ import annotations

import fcntl
import hashlib
import io
import json
import math
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

from allfold.config import JournalConfig
from allfold.persistence.user_state import read_user_state
from allfold.persistence.safe_write import _open_directory_nofollow

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_MANIFEST_BYTES = 1024 * 1024
_FILENAME = re.compile(r"covers/([0-9]{4}-[0-9]{3}[0-9X])-([0-9a-f]{16})\.(png|jpg)\Z")


class CoverError(ValueError):
    """A cover download, asset or manifest cannot be trusted."""


class CoverConflict(CoverError):
    """The selected cover changed or another cover operation owns the assets."""


@dataclass(frozen=True)
class CoverWriteAuthority:
    identifiers: tuple[str | None, str | None]
    parent_identity: tuple[int, int]
    root_identity: tuple[int, int] | None
    record: str | None
    image_identity: tuple[int, int] | None


def _identity(info):
    return info.st_dev, info.st_ino


def _parent_identity(assets_dir):
    directory = _open_directory_nofollow(assets_dir.absolute().parent)
    try:
        return _identity(os.fstat(directory))
    finally:
        os.close(directory)


def _record_identity(root, record):
    if record is None:
        return None, None
    captured = json.dumps(record, sort_keys=True)
    try:
        covers = os.open('covers', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
    except FileNotFoundError:
        return captured, None
    try:
        try:
            image = os.stat(record['filename'].split('/')[1], dir_fd=covers, follow_symlinks=False)
        except FileNotFoundError:
            return captured, None
        if _read_image(root, record) is None:
            raise CoverConflict('Saved cover is damaged or unsafe')
        return captured, _identity(image)
    finally:
        os.close(covers)


def capture_cover_authority(assets_dir, journal, *, config_path):
    current = _saved_journal(journal.key, config_path=config_path)
    identifiers = (journal.issn, journal.eissn)
    if (current.issn, current.eissn) != identifiers:
        raise CoverConflict('Saved Journal changed before Cover Search')
    parent = _parent_identity(assets_dir)
    try:
        with _assets(assets_dir) as root, _manifest_lock(root):
            record, image = _record_identity(root, _manifest(root).get(journal.key))
            return CoverWriteAuthority(identifiers, parent, _identity(os.fstat(root)), record, image)
    except FileNotFoundError:
        return CoverWriteAuthority(identifiers, parent, None, None, None)


def _validate_crop(crop: dict, width: int, height: int) -> None:
    if (not isinstance(crop, dict) or set(crop) != {"x", "y", "size"}
            or any(type(v) not in (int, float) or (type(v) is float and not math.isfinite(v))
                   for v in crop.values())):
        raise CoverError("Crop must contain finite x, y and size values")
    x, y, size = crop["x"], crop["y"], crop["size"]
    if x < 0 or y < 0 or size <= 0 or x + size > width or y + size > height:
        raise CoverError("Crop square must be inside the original image")


def _normalize_image(data: bytes) -> tuple[bytes, str, int, int]:
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise CoverError("Image is empty or exceeds the 5 MiB limit")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in ("JPEG", "PNG", "WEBP", "GIF"):
                raise CoverError("Only JPEG, PNG, WebP and GIF images are supported")
            width, height = image.size
            if width < 1 or height < 1 or width * height > MAX_IMAGE_PIXELS:
                raise CoverError("Image dimensions exceed the safety limit")
            # Opening a multi-frame image selects its first frame.
            image.load()
            image = ImageOps.exif_transpose(image)
            transparent = "A" in image.getbands() or "transparency" in image.info
            image_format = "PNG" if transparent else "JPEG"
            image = image.convert("RGBA" if transparent else "RGB")
            output = io.BytesIO()
            image.save(output, image_format, **({"quality": 85} if not transparent else {}))
            normalized = output.getvalue()
            width, height = image.size
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise CoverError(f"Invalid image data: {error}") from error
    if len(normalized) > MAX_IMAGE_BYTES:
        raise CoverError("Converted image exceeds the 5 MiB limit")
    return normalized, image_format, width, height


@contextmanager
def _assets(assets_dir: Path, *, create: bool = False):
    """Use directory descriptors so an attacker cannot substitute a symlinked asset tree."""
    parent = _open_directory_nofollow(assets_dir.absolute().parent)
    root = None
    try:
        if create:
            try:
                os.mkdir(assets_dir.name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
        root = os.open(assets_dir.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                       dir_fd=parent)
        yield root
    finally:
        if root is not None:
            os.close(root)
        os.close(parent)


def _regular_bytes(directory: int, filename: str, limit: int) -> bytes:
    fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit or info.st_nlink != 1:
            raise CoverError("Unsafe or oversized asset file")
        with os.fdopen(os.dup(fd), "rb") as reader:
            data = reader.read(limit + 1)
        if len(data) > limit:
            raise CoverError("Asset file exceeds size limit")
        return data
    finally:
        os.close(fd)


def _manifest(root: int) -> dict[str, dict]:
    try:
        raw = _regular_bytes(root, "manifest.json", MAX_MANIFEST_BYTES)
    except FileNotFoundError:
        return {}
    try:
        document = json.loads(raw)
        records = document["journals"]
        if not isinstance(records, dict):
            raise ValueError("invalid records")
        for issn, item in records.items():
            if not isinstance(item, dict) or item.get("journal_key") != issn:
                raise ValueError("invalid Journal entry")
            filename = item.get("filename")
            match = _FILENAME.fullmatch(filename) if isinstance(filename, str) else None
            if match is None or match[1] != issn:
                raise ValueError("invalid asset filename")
            if not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", ""))):
                raise ValueError("invalid image digest")
            if match[2] != item["sha256"][:16]:
                raise ValueError("asset filename digest disagrees with record")
            if item.get("format") not in ("JPEG", "PNG"):
                raise ValueError("invalid image format")
            if (item["format"] == "PNG") != (match[3] == "png"):
                raise ValueError("asset filename format disagrees with record")
            if item.get("source_type") not in ("downloaded", "uploaded"):
                raise ValueError("invalid source type")
            if not isinstance(item.get("source_url"), str):
                raise ValueError("invalid source URL")
            if (type(item.get("width")) is not int or type(item.get("height")) is not int
                    or item["width"] <= 0 or item["height"] <= 0):
                raise ValueError("invalid dimensions")
            if "crop" in item:
                _validate_crop(item["crop"], item["width"], item["height"])
        return records
    except (ValueError, KeyError, TypeError) as error:
        raise CoverError(f"Manifest is invalid: {error}") from error


def _read_image(root: int, record: dict) -> bytes | None:
    filename = record["filename"]
    match = _FILENAME.fullmatch(filename)
    if match is None or (record["format"] == "PNG") != (match[3] == "png"):
        return None
    covers = None
    try:
        covers = os.open("covers", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
        data = _regular_bytes(covers, filename.split("/")[1], MAX_IMAGE_BYTES)
        if hashlib.sha256(data).hexdigest() != record["sha256"]:
            return None
        return data
    except (OSError, CoverError):
        return None
    finally:
        if covers is not None:
            os.close(covers)


def _cover_revision(assets_dir: Path, root: int, record: dict) -> str:
    captured = (str(assets_dir.absolute()), _identity(os.fstat(root)), record)
    return hashlib.sha256(json.dumps(captured, sort_keys=True).encode("utf-8")).hexdigest()


def _saved_cover_detail(assets_dir: Path, root: int, record: dict) -> dict:
    state = "Uploaded" if record["source_type"] == "uploaded" else "Downloaded"
    return {"state": state, "message": "", "has_record": True,
            **{key: record[key] for key in ("sha256", "width", "height")},
            "crop": record.get("crop"), "revision": _cover_revision(assets_dir, root, record)}


def cover_details_for_journals(assets_dir: Path, journal_keys: list[str]) -> dict[str, dict]:
    details = {key: {"state": "Generated", "message": "", "has_record": False} for key in journal_keys}
    if not details:
        return details
    try:
        with _assets(assets_dir) as root:
            records = _manifest(root)
            for key in details:
                record = records.get(key)
                if record is None:
                    continue
                if _read_image(root, record) is None:
                    details[key] = {"state": "Generated", "message": "Saved image is missing or damaged.",
                                    "has_record": True}
                else:
                    details[key] = _saved_cover_detail(assets_dir, root, record)
    except FileNotFoundError:
        pass
    except (OSError, CoverError) as error:
        return {key: {"state": "Generated", "message": str(error), "has_record": True} for key in details}
    return details


def cover_details(assets_dir: Path, journal_key: str) -> dict:
    return cover_details_for_journals(assets_dir, [journal_key])[journal_key]


def cover_image(assets_dir: Path, journal_key: str) -> tuple[bytes, str] | None:
    try:
        with _assets(assets_dir) as root:
            record = _manifest(root).get(journal_key)
            data = _read_image(root, record) if record else None
            if data is not None:
                return data, "image/png" if record["format"] == "PNG" else "image/jpeg"
    except (OSError, CoverError):
        pass
    return None


def _write_exclusive(directory: int, name: str, data: bytes) -> None:
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                 dir_fd=directory)
    try:
        with os.fdopen(fd, "wb", closefd=False) as output:
            output.write(data)
            output.flush()
            os.fsync(fd)
    except BaseException:
        os.unlink(name, dir_fd=directory)
        raise
    finally:
        os.close(fd)


def _saved_journal(journal_key: str, *, config_path: Path) -> JournalConfig:
    journal = next((j for j in read_user_state(config_path).state.journals
                    if j.key == journal_key), None)
    if journal is None:
        raise CoverError("Journal does not exist in saved user state")
    return journal


def upload_cover(assets_dir: Path, journal_key: str, data: bytes, *, config_path: Path, on_change=None) -> str:
    _saved_journal(journal_key, config_path=config_path)
    return _save_cover(assets_dir, journal_key, data, source_type="uploaded", config_path=config_path,
                       on_change=on_change)


@contextmanager
def _manifest_lock(root: int):
    lock = os.open(".manifest.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600,
                   dir_fd=root)
    try:
        info = os.fstat(lock)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise CoverError("Unsafe manifest lock")
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
    finally:
        os.close(lock)


def _write_manifest(root: int, records: dict, journal_key: str, on_change) -> None:
    encoded = (json.dumps({"journals": records}, ensure_ascii=False, indent=2,
                          sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    if len(encoded) > MAX_MANIFEST_BYTES:
        raise CoverError("Manifest exceeds size limit")
    temporary = f".manifest-{uuid4().hex}.tmp"
    _write_exclusive(root, temporary, encoded)
    try:
        try:
            existing = os.stat("manifest.json", dir_fd=root, follow_symlinks=False)
            if not stat.S_ISREG(existing.st_mode) or existing.st_nlink != 1:
                raise CoverError("Unsafe manifest target")
        except FileNotFoundError:
            pass
        os.replace(temporary, "manifest.json", src_dir_fd=root, dst_dir_fd=root)
        try:
            os.fsync(root)
        finally:
            # Readers can see the completed replacement even if reporting its
            # directory durability fails. Preserve the error in the receipt.
            if on_change is not None:
                on_change(journal_key)
    finally:
        try:
            os.unlink(temporary, dir_fd=root)
        except FileNotFoundError:
            pass


def save_crop(assets_dir: Path, journal_key: str, revision: str, crop: dict, *, config_path: Path,
              on_change=None) -> dict:
    with _assets(assets_dir) as root, _manifest_lock(root):
        _saved_journal(journal_key, config_path=config_path)
        records = _manifest(root)
        record = records.get(journal_key)
        if record is None or _cover_revision(assets_dir, root, record) != revision:
            raise CoverConflict("Cover changed; reopen Crop for the current image")
        data = _read_image(root, record)
        if data is None:
            raise CoverError("Saved image is missing or damaged")
        try:
            with Image.open(io.BytesIO(data)) as image:
                if (image.size != (record["width"], record["height"])
                        or image.width * image.height > MAX_IMAGE_PIXELS):
                    raise CoverError("Saved image dimensions are invalid")
                image.load()
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise CoverError(f"Saved image is invalid: {error}") from error
        _validate_crop(crop, record["width"], record["height"])
        if record.get("crop") != crop:
            record["crop"] = dict(crop)
            _write_manifest(root, records, journal_key, on_change)
        return _saved_cover_detail(assets_dir, root, record)


def _save_cover(assets_dir: Path, journal_key: str, data: bytes, *, source_type: str,
                source_url: str = "", config_path: Path,
                authority: CoverWriteAuthority | None = None, on_change=None) -> str:
    normalized, image_format, width, height = _normalize_image(data)
    digest = hashlib.sha256(normalized).hexdigest()
    extension = "png" if image_format == "PNG" else "jpg"
    filename = f"covers/{journal_key}-{digest[:16]}.{extension}"
    if authority is not None and _parent_identity(assets_dir) != authority.parent_identity:
        raise CoverConflict('Journal asset directory changed')
    with _assets(assets_dir, create=True) as root, _manifest_lock(root):
        records = _manifest(root)
        journal = _saved_journal(journal_key, config_path=config_path)
        if authority is not None:
            record, image = _record_identity(root, records.get(journal_key))
            if ((journal.issn, journal.eissn) != authority.identifiers
                    or record != authority.record or image != authority.image_identity
                    or authority.root_identity is not None and _identity(os.fstat(root)) != authority.root_identity):
                raise CoverConflict('Saved Journal or cover assets changed')
        try:
            os.mkdir("covers", mode=0o700, dir_fd=root)
        except FileExistsError:
            pass
        covers = os.open("covers", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
        image_written = False
        try:
            basename = filename.split("/")[1]
            try:
                existing = _regular_bytes(covers, basename, MAX_IMAGE_BYTES)
            except FileNotFoundError:
                _write_exclusive(covers, basename, normalized)
                image_written = True
            else:
                if hashlib.sha256(existing).hexdigest() != digest:
                    raise CoverError("Existing content-addressed image is damaged; not overwritten")
        finally:
            os.close(covers)
        record = {"journal_key": journal_key, "filename": filename, "source_url": source_url,
                  "source_type": source_type,
                  "sha256": digest, "format": image_format, "width": width, "height": height}
        previous = records.get(journal_key, {})
        if previous.get("sha256") == digest and "crop" in previous:
            record["crop"] = previous["crop"]
        if previous == record:
            if image_written and on_change is not None:
                on_change(journal_key)
            return "Unchanged"
        records[journal_key] = record
        _write_manifest(root, records, journal_key, on_change)
        return "Uploaded" if source_type == "uploaded" else "Downloaded"
