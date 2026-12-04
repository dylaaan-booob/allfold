"""Verify the shipped open directory and preserve the previous file on failure."""
import importlib.util
import gzip
import json
from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

spec = importlib.util.spec_from_file_location("registry_build", Path(__file__).resolve().parents[1] / "tools/build_journal_registry.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def test_snapshot_projection_keeps_non_journal_sources_without_identifiers(tmp_path):
    script = builder.SOURCES / 'project.py'
    spec = importlib.util.spec_from_file_location('project_openalex_sources', script)
    projector = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(projector)
    key = 'data/jsonl/sources/updated_date=2026-10-14/part_0000.gz'
    part = tmp_path / key
    part.parent.mkdir(parents=True)
    records = [
        {'id': 'https://openalex.org/S7', 'type': 'repository', 'display_name': 'Open Archive',
         'alternate_titles': ['Archive Online'], 'issn': None},
        {'id': 'https://openalex.org/S9', 'type': 'conference', 'display_name': 'Proceedings',
         'issn_l': '0006-341X', 'issn': ['0006-3410', '0006-341X']},
    ]
    part.write_bytes(gzip.compress(''.join(json.dumps(row) + '\n' for row in records).encode()))
    size = part.stat().st_size
    manifest = tmp_path / 'sources-manifest.json'
    manifest.write_text(json.dumps({'date': '2026-10-14', 'entity': 'sources', 'format': 'jsonl', 'record_count': 2,
        'content_length': size, 'files': [{'url': f's3://openalex/{key}', 'meta': {'content_length': size, 'record_count': 2}}]}))
    checksums = tmp_path / 'partition-sha256.json'
    checksums.write_text(json.dumps({key: builder.digest(part)}))
    output = tmp_path / 'projection'
    output.mkdir()

    projector.project(tmp_path, manifest, checksums, output)

    repo, conference = builder.records(output / 'sources.jsonl.gz')
    assert (repo['id'], repo['type'], repo['aliases'], repo['issns']) == ('S7', 'repository', ['Archive Online'], [])
    assert (conference['id'], conference['type'], conference['issns'], conference['issn_l']) == (
        'S9', 'conference', ['0006-341X'], '0006-341X')


def test_shipped_registry_matches_frozen_release():
    release = json.loads(builder.RELEASE.read_text())
    artifact = release['artifact']
    assert (builder.DEFAULT_OUTPUT.stat().st_size, builder.digest(builder.DEFAULT_OUTPUT)) == (artifact['bytes'], artifact['sha256'])
    for name, expected in release['inputs'].items():
        directory = builder.RELEASE.parent if name == 'LICENSE-OpenAlex.txt' else builder.SOURCES
        assert builder.digest(directory / name) == expected, name
    with closing(sqlite3.connect(builder.DEFAULT_OUTPUT.as_uri() + '?mode=ro', uri=True)) as db:
        builder.verify(db, release)
        metadata = dict(db.execute("SELECT key,value FROM metadata"))
        assert metadata['projection_sha256'] == release['inputs']['sources.jsonl.gz']
        assert metadata['snapshot_date'] == release['release']
        assert metadata['unicode_version'] == release['build']['unicode']


def test_failed_build_keeps_prior_database_and_cleans_candidate(tmp_path):
    destination = tmp_path / 'old.sqlite'
    destination.write_bytes(b'previous valid release')
    bad = tmp_path / 'sources'
    bad.mkdir()
    (bad / 'sources.jsonl.gz').write_bytes(b'truncated')
    with pytest.raises(ValueError, match='sources.jsonl.gz'):
        builder.build(bad, destination)
    assert destination.read_bytes() == b'previous valid release'
    assert set(tmp_path.iterdir()) == {destination, bad}


def test_malformed_verified_projection_cannot_replace_existing_file(tmp_path, monkeypatch):
    import shutil

    release = json.loads(builder.RELEASE.read_text())
    sources = tmp_path / 'sources'
    sources.mkdir()
    for name in ('sources-manifest.json', 'partition-sha256.json'):
        shutil.copyfile(builder.SOURCES / name, sources / name)
    shutil.copyfile(builder.RELEASE.parent / 'LICENSE-OpenAlex.txt', tmp_path / 'LICENSE-OpenAlex.txt')
    with gzip.open(builder.SOURCES / 'sources.jsonl.gz', 'rb') as fixed:
        record = fixed.readline()
    projection = sources / 'sources.jsonl.gz'
    projection.write_bytes(gzip.compress(record + record))
    release['inputs'][projection.name] = builder.digest(projection)
    manifest = tmp_path / 'release.json'
    manifest.write_text(json.dumps(release))
    monkeypatch.setattr(builder, 'RELEASE', manifest)
    destination = tmp_path / 'old.sqlite'
    with closing(sqlite3.connect(destination)) as previous:
        previous.execute('CREATE TABLE prior_edition(id INTEGER PRIMARY KEY)')
    old = destination.read_bytes()
    entries = set(tmp_path.iterdir())
    with pytest.raises(sqlite3.IntegrityError):
        builder.build(sources, destination)
    assert destination.read_bytes() == old
    assert set(tmp_path.iterdir()) == entries
