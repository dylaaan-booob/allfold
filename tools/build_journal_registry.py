"""Build the compact Source Registry from a pinned, CC0 OpenAlex projection."""
import argparse
from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata

from allfold.identifiers import normalize_journal_issn
from allfold.persistence.journal_registry import normalized_title


ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "tools/openalex-sources"
DEFAULT_OUTPUT = ROOT / "resources/journal-registry.sqlite"
RELEASE = ROOT / "resources/journal-registry-release.json"
SCHEMA = ROOT / "src/allfold/persistence/source_registry_schema.sql"
TABLES = ("sources", "identifiers", "publishers", "aliases", "name_keys")


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def records(projection):
    with gzip.open(projection, "rt", encoding="utf-8") as file:
        for line in file:
            yield json.loads(line)


def publisher(record):
    if re.fullmatch(r"P[0-9]+", record["host_id"] or ""):
        return record["host_name"]
    return None


def load(db, projection, metadata):
    publishers = sorted({name for record in records(projection) if (name := publisher(record))})
    by_name = {name: index for index, name in enumerate(publishers, 1)}
    db.executemany("INSERT INTO publishers(name,id) VALUES(?,?)", by_name.items())
    db.executemany("INSERT INTO metadata VALUES(?,?)", sorted(metadata.items()))
    for row in records(projection):
        if not re.fullmatch(r"S[1-9][0-9]*", row["id"]):
            raise ValueError("Invalid OpenAlex Source ID")
        ident = int(row["id"][1:])
        numbers = row["issns"]
        if any(normalize_journal_issn(value) != value for value in numbers):
            raise ValueError("Invalid ISSN in projection")
        if row["issn_l"] is not None and row["issn_l"] not in numbers:
            raise ValueError("Missing ISSN-L relationship")
        db.execute("INSERT INTO sources VALUES(?,?,?,?,?)",
                   (ident, row["type"], row["title"], row["issn_l"], by_name.get(publisher(row))))
        db.executemany("INSERT INTO identifiers VALUES(?,?)", ((value, ident) for value in numbers))
        aliases = [("alias", name) for name in row["aliases"]]
        if row["abbreviation"]:
            aliases.append(("abbreviation", row["abbreviation"]))
        db.executemany("INSERT INTO aliases VALUES(?,?,?)", ((ident, role, name) for role, name in aliases))
        names = [row["title"], *(name for _, name in aliases)]
        keys = {normalized_title(name) for name in names if name}
        db.executemany("INSERT INTO name_keys VALUES(?,?)", ((key, ident) for key in sorted(keys)))


def verify(db, release):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Registry integrity check failed")
    if db.execute("PRAGMA application_id").fetchone() != (1095125586,) or db.execute("PRAGMA user_version").fetchone() != (2,):
        raise ValueError("Unexpected Registry schema")
    counts = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in TABLES}
    if counts != release["rows"]:
        raise ValueError(f"Unexpected Registry relationship counts: {counts}")
    source_types = dict(db.execute("SELECT type,count(*) FROM sources GROUP BY type"))
    if source_types != release["source_types"]:
        raise ValueError(f"Unexpected Registry Source type counts: {source_types}")
    without_issn = dict(db.execute(
        "SELECT type,sum(NOT EXISTS(SELECT 1 FROM identifiers i WHERE i.source_id=s.id)) FROM sources s GROUP BY type"))
    if without_issn != release["sources_without_issn"]:
        raise ValueError(f"Unexpected Registry Source counts without valid ISSNs: {without_issn}")


def build(sources, destination, *, candidate=False):
    release = json.loads(RELEASE.read_text())
    projection = sources / "sources.jsonl.gz"
    for name in (projection.name, "sources-manifest.json", "partition-sha256.json", "LICENSE-OpenAlex.txt"):
        path = RELEASE.parent / name if name == "LICENSE-OpenAlex.txt" else sources / name
        if digest(path) != release["inputs"][name]:
            raise ValueError(f"Wrong SHA-256 for {name}")
    manifest = json.loads((sources / "sources-manifest.json").read_text())
    snapshot = manifest["date"]
    if (snapshot != release["release"] or release["license"] != "CC0-1.0"
            or (manifest["entity"], manifest["format"]) != ("sources", "jsonl")
            or manifest["record_count"] != release["rows"]["sources"]
            or len(manifest["files"]) != release["snapshot"]["partitions"]
            or manifest["content_length"] != release["snapshot"]["compressed_bytes"]):
        raise ValueError("Unexpected snapshot edition or license")
    metadata = dict(upstream="OpenAlex", upstream_entity="sources",
                    normalization="NFKC+casefold+whitespace", unicode_version=unicodedata.unidata_version,
                    format="allfold-openalex-sources-v2", layout="compact", snapshot_date=snapshot,
                    license=release["license"], license_url=release["license_url"],
                    manifest_url=release["manifest_url"], manifest_sha256=release["inputs"]["sources-manifest.json"],
                    projection_sha256=release["inputs"][projection.name])
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / "candidate.sqlite"
        with closing(sqlite3.connect(stage)) as db:
            db.executescript(SCHEMA.read_text())
            load(db, projection, metadata)
            db.commit()
            db.execute("VACUUM")
            verify(db, release)
        if digest(projection) != metadata["projection_sha256"]:
            raise ValueError("Projection changed during build")
        if candidate:
            os.link(stage, destination)  # An unreviewed build may only create a new file.
            return
        artifact = release["artifact"]
        if stage.stat().st_size != artifact["bytes"] or digest(stage) != artifact["sha256"]:
            raise ValueError("Candidate differs from pinned release; check build versions and contents")
        os.replace(stage, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=SOURCES)
    outputs = parser.add_mutually_exclusive_group()
    outputs.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    outputs.add_argument("--candidate", type=Path, help="Create a new file for edition review")
    args = parser.parse_args()
    output = args.candidate or args.output
    build(args.sources, output, candidate=args.candidate is not None)
    print(output, output.stat().st_size, digest(output))
