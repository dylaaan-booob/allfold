"""Recreate the frozen journal projection from verified OpenAlex Sources partitions."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent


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
    journals, seen = {}, set()
    for entry in m["files"]:
        key = entry["url"].removeprefix("s3://openalex/")
        source = cache / key
        if hashlib.sha256(source.read_bytes()).hexdigest() != expected_hash[key]:
            raise ValueError(f"Incorrect bytes: {key}")
        count = 0
        with gzip.open(source) as part:
            for line in part:
                count += 1
                record = json.loads(line)
                sid = openalex_id(record["id"])
                if not re.fullmatch(r"S\d+", sid) or sid in seen:
                    raise ValueError(f"Invalid or duplicate OpenAlex source id: {sid}")
                seen.add(sid)
                kind = record.get("type") or "(unknown)"
                if kind != "journal":
                    continue
                raw_issns = record.get("issn") or []
                issns = set(filter(None, map(canonical_issn, raw_issns)))
                issn_l = canonical_issn(record.get("issn_l"))
                if issn_l is not None:
                    issns.add(issn_l)
                topics = [t for t in record.get("topics") or [] if isinstance(t.get("count"), int) and t.get("domain")]
                top = min(topics, key=lambda t: (-t["count"], t["id"]), default={})
                domain = top.get("domain", {}).get("display_name")
                host = openalex_id(record.get("host_organization"))
                host_name = clean(record.get("host_organization_name"))
                aliases = sorted({a.strip() for a in record.get("alternate_titles") or [] if clean(a)})
                journals[sid] = dict(id=sid, title=clean(record.get("display_name")), issn_l=issn_l, issns=sorted(issns),
                                     aliases=aliases, abbreviation=clean(record.get("abbreviated_title")),
                                     host_id=host, host_name=host_name, domain=domain,
                                     first_year=record.get("first_publication_year"), last_year=record.get("last_publication_year"),
                                     updated=record.get("updated_date"))
        if count != entry["meta"]["record_count"]:
            raise ValueError("Wrong record count in " + key)
    if len(seen) != m["record_count"]:
        raise ValueError("Overall count mismatch")
    write_gzip(output / "journals.jsonl.gz", (journals[key] for key in sorted(journals)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cache", type=Path)
    ap.add_argument("output_directory", type=Path, help="Existing empty directory")
    ap.add_argument("--manifest", type=Path, default=ROOT / "sources-manifest.json")
    ap.add_argument("--checksums", type=Path, default=ROOT / "partition-sha256.json")
    args = ap.parse_args()
    project(args.cache, args.manifest, args.checksums, args.output_directory)
