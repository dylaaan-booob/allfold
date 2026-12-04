"""Recreate the full frozen Source projection from verified OpenAlex partitions."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
PARTITION_URL = re.compile(r"s3://openalex/(data/jsonl/sources/updated_date=\d{4}-\d{2}-\d{2}/part_\d+\.gz)")


def canonical_issn(raw):
    if not isinstance(raw, str):
        return None
    value = raw.strip().upper().replace("-", "")
    if not re.fullmatch(r"[0-9]{7}[0-9X]", value):
        return None
    digits = [int(d) for d in value[:-1]] + [10 if value[-1] == "X" else int(value[-1])]
    if sum(d * w for d, w in zip(digits, range(8, 0, -1))) % 11:
        return None
    return value[:4] + "-" + value[4:]

def clean(text):
    return text.strip() if isinstance(text, str) and text.strip() else None

def openalex_id(raw):
    return raw.removeprefix("https://openalex.org/") if isinstance(raw, str) else None

def write_gzip(path, values):
    with path.open("xb") as target, gzip.GzipFile(filename="", mode="wb", fileobj=target, mtime=0) as out:
        for record in values:
            out.write((json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode())

def project(cache, manifest, checksum, output):
    m = json.loads(manifest.read_bytes())
    expected_hash = json.loads(checksum.read_bytes())
    if (m["entity"], m["format"]) != ("sources", "jsonl"):
        raise ValueError("Expected an OpenAlex JSONL Sources manifest")
    partitions = {}
    for entry in m["files"]:
        match = PARTITION_URL.fullmatch(entry["url"])
        if not match or match[1] in partitions:
            raise ValueError(f"Unexpected or duplicate Sources partition: {entry['url']}")
        partitions[match[1]] = entry["meta"]
    if (set(partitions) != set(expected_hash)
            or sum(meta["content_length"] for meta in partitions.values()) != m["content_length"]
            or sum(meta["record_count"] for meta in partitions.values()) != m["record_count"]):
        raise ValueError("Sources manifest and partition inventory disagree")
    sources = {}
    for key, meta in partitions.items():
        source = cache / key
        with source.open("rb") as raw:
            if (source.stat().st_size != meta["content_length"]
                    or hashlib.file_digest(raw, "sha256").hexdigest() != expected_hash[key]):
                raise ValueError(f"Incorrect bytes: {key}")
        count = 0
        with gzip.open(source) as part:
            for line in part:
                count += 1
                record = json.loads(line)
                sid = openalex_id(record["id"])
                if not sid or not re.fullmatch(r"S[1-9][0-9]*", sid) or sid in sources:
                    raise ValueError(f"Invalid or duplicate OpenAlex source id: {sid}")
                kind = record.get("type")
                title = clean(record.get("display_name"))
                if not clean(kind) or not title:
                    raise ValueError(f"Missing Source type or display name for {sid}")
                raw_issns = record.get("issn") or []
                raw_aliases = record.get("alternate_titles") or []
                if not isinstance(raw_issns, list) or not isinstance(raw_aliases, list):
                    raise ValueError(f"Invalid ISSN or alias list for {sid}")
                issns = set(filter(None, map(canonical_issn, raw_issns)))
                issn_l = canonical_issn(record.get("issn_l"))
                if issn_l is not None:
                    issns.add(issn_l)
                host = openalex_id(record.get("host_organization"))
                host_name = clean(record.get("host_organization_name"))
                aliases = sorted({alias for value in raw_aliases if (alias := clean(value))})
                sources[sid] = dict(id=sid, type=kind, title=title, issn_l=issn_l, issns=sorted(issns), aliases=aliases,
                                    abbreviation=clean(record.get("abbreviated_title")), host_id=host, host_name=host_name)
        if count != meta["record_count"]:
            raise ValueError("Wrong record count in " + key)
    if len(sources) != m["record_count"]:
        raise ValueError("Overall count mismatch")
    write_gzip(output / "sources.jsonl.gz", (sources[key] for key in sorted(sources)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cache", type=Path)
    ap.add_argument("output_directory", type=Path, help="Existing empty directory")
    ap.add_argument("--manifest", type=Path, default=ROOT / "sources-manifest.json")
    ap.add_argument("--checksums", type=Path, default=ROOT / "partition-sha256.json")
    args = ap.parse_args()
    project(args.cache, args.manifest, args.checksums, args.output_directory)
