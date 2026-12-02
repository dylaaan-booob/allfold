"""Production Run identity classification and SQLite writes, without Paper Markdown."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from allfold.models import ExternalIds
from allfold.persistence.paper_repository import (
    DirectIdentity, IdentityConflict, PaperDatabaseCorrupt, PaperMetadata, PaperRepository,
)
from allfold.persistence.safe_write import workspace_operation_lock
from integrated_run_helpers import EmptyLookup, run_integrated
from library_helpers import seed_paper, seed_uncollected_paper
from test_integrated_run import config, evidence, client_for


def configured(tmp_path):
    path, _ = config(tmp_path)
    path.write_text(path.read_text() + 'enabled_providers: [pubmed]\n')
    return path


def test_run_uses_repository_uuid_and_keeps_complete_records_unchanged(tmp_path):
    path = configured(tmp_path)
    rows = (evidence(),)
    first = run_integrated(path, client_factory=client_for(rows))
    workspace = tmp_path / 'workspace'
    with PaperRepository.open(workspace) as repository:
        saved, = repository.list_papers()
    assert saved.id != __import__('uuid').UUID(int=0)
    assert first.facts.details['paper_ids'] == [str(saved.id)]
    assert not (workspace / 'Papers').exists() and not (workspace / 'Inbox.base').exists()
    helper_calls = []
    class Completion(EmptyLookup):
        def lookup_many(self, namespace, ids, **kwargs):
            helper_calls.extend(ids)
            return super().lookup_many(namespace, ids, **kwargs)
    second = run_integrated(path, client_factory=client_for((evidence(title='Replacement'),)), lookup_factory=Completion)
    assert second.facts.created_papers == 0 and second.facts.existing_papers == 1
    assert helper_calls == []
    with PaperRepository.open(workspace) as repository:
        assert repository.get(saved.id) == saved


def test_excluded_and_released_placeholder_have_distinct_early_run_classification(tmp_path):
    path = configured(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        saved = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/formal'),
            metadata=PaperMetadata(title='Old title', notes='Deleted notes'))
        excluded = repository.exclude(saved.token)
    result = run_integrated(path, client_factory=client_for((evidence(),)))
    assert result.facts.created_papers == result.facts.existing_papers == 0
    assert result.facts.statistics['identity_targets'] == 0
    with PaperRepository.open(workspace) as repository:
        released = repository.unexclude(repository.clear_metadata(excluded.token).token)
    result = run_integrated(path, client_factory=client_for((evidence(),)))
    assert result.facts.statistics['identity_targets'] == 1
    assert result.facts.statistics['rebuilt_papers'] == 1
    with PaperRepository.open(workspace) as repository:
        rebuilt = repository.get(saved.id)
        assert rebuilt.id == released.id and rebuilt.metadata.title == 'Native hit'
        assert rebuilt.metadata.notes == ''


def test_reject_restore_during_identity_lookup_cannot_renew_placeholder_authority(tmp_path):
    path = configured(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        saved = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/formal'),
            metadata=PaperMetadata(title='Old title'))
        placeholder = repository.unexclude(repository.clear_metadata(repository.exclude(saved.token).token).token)
    changed = []
    class Completion(EmptyLookup):
        def lookup_many(self, namespace, ids, **kwargs):
            if not changed:
                with PaperRepository.open(workspace) as repository:
                    current = repository.get(placeholder.id)
                    changed.append(repository.unexclude(repository.exclude(current.token).token))
            return super().lookup_many(namespace, ids, **kwargs)
    run_integrated(path, client_factory=client_for((evidence(),)), lookup_factory=Completion)
    assert changed
    with PaperRepository.open(workspace) as repository:
        assert repository.get(placeholder.id).metadata is None


def test_run_preserves_formal_fields_future_dates_and_full_preprint_family_proof(tmp_path):
    from allfold.models import Author, EvidenceDate, EvidenceDateKind, MetadataSource, ProviderRecordRef, ProviderTopic, ProviderWorkEvidence
    from allfold.canonicalize import completion_metadata
    from allfold.persistence.run_paper_records import metadata_from_run

    formal = evidence().model_copy(update={
        'abstract': 'Formal abstract', 'authors': (Author(name='Formal Author'),),
        'author_keywords': ('causality',), 'journal_issns': ('0006-341X',),
        'publication_date': '2027', 'indexed_terms': (ProviderTopic(value='Statistics', source='openalex'),),
        'related_ids': (ProviderRecordRef(provider='europe_pmc', record_id='PPR:123', relation='preprint'),
            ProviderRecordRef(provider='doi', record_id='10.5555/unresolved-preprint', relation='preprint')),
        'dates': (EvidenceDate(kind=EvidenceDateKind.PUBLISHED, year=2027, month=2),
            EvidenceDate(kind=EvidenceDateKind.PUBLISHED_ONLINE, year=2027, month=2, day=3),
            EvidenceDate(kind=EvidenceDateKind.ACCEPTED, year=2027, month=2, day=4)),
    })
    native = ProviderWorkEvidence(provenance=MetadataSource(provider='europe_pmc', record_id='PPR:123',
        retrieved_at=datetime(2026, 1, 1, tzinfo=timezone.utc)), publication_type='preprint',
        external_ids=ExternalIds(europe_pmc='PPR:123'), related_dois=('10.5555/formal',),
        dates=(EvidenceDate(kind=EvidenceDateKind.PREPRINT, year=2025, month=1, day=2,
            first_version=True, publication_type='preprint'),))
    rows = (formal, native)
    metadata = metadata_from_run(completion_metadata(rows), records=rows)
    assert metadata.abstract == 'Formal abstract' and metadata.authors[0].name == 'Formal Author'
    assert metadata.author_keywords == ('causality',) and metadata.indexed_terms[0].value == 'Statistics'
    assert metadata.publication_date == '2027'
    assert metadata.ordinary_dates == ('2027-02-03', '2027-02-04')
    assert metadata.first_public_at is None  # another known preprint family remains unresolved
    assert metadata.preprint_evidence[0].first_version
    assert metadata.preprint_evidence[0].version_family == 'europe_pmc:PPR:123'
    assert any(ref.record_id == '10.5555/unresolved-preprint' for ref in metadata.preprint_relations)
    assert not any(ref.record_id == '10.5555/formal' for ref in metadata.preprint_relations)
    workspace = tmp_path / 'proof'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        saved = seed_paper(repository, direct_ids=formal.external_ids, metadata=metadata)
    with PaperRepository.open(workspace) as repository:
        assert repository.get(saved.id) == saved
        assert repository.match(ExternalIds(europe_pmc='PPR:123')) is None


def test_library_open_failure_releases_run_admission_and_valid_retry_works(tmp_path, monkeypatch):
    import threading
    from allfold.application.coordinators.run_coordinator import RunCoordinator, StartOutcome
    from integrated_run_helpers import run_integrated as production_run

    path = configured(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    database = workspace / 'papers.sqlite'
    corrupt_contents = b'corrupt isolated database'
    database.write_bytes(corrupt_contents)
    slot = threading.Lock()
    coordinator = RunCoordinator(path, run_slot=slot)
    assert coordinator.start().outcome is StartOutcome.START_FAILED
    assert not slot.locked()
    error = coordinator.snapshot().unexpected_error
    assert error.category == 'ConfigurationError' and 'valid SQLite database' in error.message
    assert database.read_bytes() == corrupt_contents
    assert not (workspace / '.allfold-operation.lock').exists()
    database.rename(workspace / 'corrupt.fixture')
    with PaperRepository.create(workspace):
        pass
    def isolated_run(config_path, **kwargs):
        return production_run(config_path, client_factory=client_for(()), lookup_factory=EmptyLookup, **kwargs)
    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated', isolated_run)
    assert coordinator.start().outcome is StartOutcome.STARTED
    coordinator.join()
    assert not slot.locked() and coordinator.snapshot().unexpected_error is None


@pytest.mark.parametrize('repeat', [False, True])
def test_run_does_not_materialize_unrelated_saved_papers(tmp_path, monkeypatch, repeat):
    path = configured(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        for n in range(8):
            seed_paper(repository, direct_ids=ExternalIds(doi=f'10.5555/unrelated-{n}'),
                metadata=PaperMetadata(title='Untouched library article'))
        hit = seed_paper(repository, direct_ids=evidence().external_ids,
            metadata=PaperMetadata(title='Saved article'))
    decoded = set()
    decode = PaperRepository._decode

    def track(repository, paper_id, *args, **kwargs):
        decoded.add(paper_id)
        return decode(repository, paper_id, *args, **kwargs)

    monkeypatch.setattr(PaperRepository, '_decode', track)
    rows = (evidence(), evidence()) if repeat else ()
    result = run_integrated(path, client_factory=client_for(rows))
    assert result.facts.created_papers == 0 and result.facts.existing_papers == int(repeat)
    assert not result.errors
    assert decoded == ({hit.id} if repeat else set())


def test_run_surfaces_corrupt_metadata_when_it_needs_the_saved_paper(tmp_path):
    path = configured(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        hit = seed_paper(repository, direct_ids=evidence().external_ids,
            metadata=PaperMetadata(title='Saved article'))
        revision = repository.revision
    with closing(sqlite3.connect(workspace / 'papers.sqlite')) as connection, connection:
        # Valid JSON and structure, with the required bibliography title absent.
        connection.execute("UPDATE paper_metadata SET payload = '{}' WHERE paper_id = ?", (str(hit.id),))

    empty = run_integrated(path, client_factory=client_for(()))
    assert not empty.errors
    result = run_integrated(path, client_factory=client_for((evidence(),)))
    assert result.facts.existing_papers == result.facts.created_papers == 0
    error, = result.errors
    assert error.message == 'Invalid saved Paper'
    with PaperRepository.open(workspace) as repository:
        repository.validate()
        assert repository.revision == revision
        with pytest.raises(PaperDatabaseCorrupt, match='Invalid saved Paper'):
            repository.get(hit.id)


@pytest.mark.parametrize('has_candidates', [False, True])
def test_run_rejects_missing_library_state(tmp_path, has_candidates):
    path = configured(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    PaperRepository.create(workspace).close()
    with closing(sqlite3.connect(workspace / 'papers.sqlite')) as connection, connection:
        connection.execute('DELETE FROM library_state')

    rows = (evidence(),) if has_candidates else ()
    with pytest.raises(PaperDatabaseCorrupt, match='Library revision is missing'):
        run_integrated(path, client_factory=client_for(rows))
    with closing(sqlite3.connect(workspace / 'papers.sqlite')) as connection:
        assert connection.execute('SELECT count(*) FROM paper_core').fetchone() == (0,)


@pytest.mark.parametrize('attempt_kind', ['collection', 'download'])
def test_run_does_not_settle_stale_attempt_on_corrupt_paper(tmp_path, attempt_kind):
    path = configured(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    direct_ids = evidence().external_ids
    metadata = PaperMetadata(title='Saved article')
    with PaperRepository.create(workspace) as repository:
        if attempt_kind == 'collection':
            paper = repository.admit_collection(repository.workspace_id, lifecycle_id=uuid4(),
                branches=('fixture',), direct_ids=direct_ids, metadata=metadata).paper
        else:
            paper = seed_paper(repository, direct_ids=direct_ids, metadata=metadata)
            repository.begin_download(paper.token, lifecycle_id=uuid4())
        revision = repository.revision
    with closing(sqlite3.connect(workspace / 'papers.sqlite')) as connection, connection:
        connection.execute("UPDATE paper_metadata SET payload = '{}' WHERE paper_id = ?", (str(paper.id),))

    with pytest.raises(PaperDatabaseCorrupt, match='Invalid saved Paper'):
        run_integrated(path, client_factory=client_for(()))

    with closing(sqlite3.connect(workspace / 'papers.sqlite')) as connection:
        statuses = connection.execute(f'SELECT status FROM paper_{attempt_kind}').fetchall()
        assert statuses == [('queued',)]
    with PaperRepository.open(workspace) as repository:
        assert repository.revision == revision


def test_batched_identity_lookup_keeps_all_aliases_and_owners_across_chunks(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/aaa', pmid='417'),
            metadata=PaperMetadata(title='First saved paper'),
            additional_identities=(DirectIdentity('doi', '10.5555/historical-name'),))
        second = seed_paper(repository, direct_ids=ExternalIds(pmid='418'),
            metadata=PaperMetadata(title='Second saved paper'))
        other = seed_paper(repository, direct_ids=ExternalIds(pmid='419'),
            metadata=PaperMetadata(title='Unrelated paper'))
        keys = [('doi', f'10.5555/filler-{n}') for n in range(500)]
        keys += [('doi', 'https://doi.org/10.5555/AAA'), ('doi', '10.5555/aaa'),
            ('pmid', '417'), ('pmid', '418')]
        index = repository.run_identity_index(keys)
        assert index.owners({('doi', '10.5555/aaa'), ('pmid', '417')}) == {first.id}
        assert index.owners({('doi', '10.5555/historical-name'), ('pmid', '418')}) == {first.id, second.id}
        assert index.identities_by_owner[first.id] == {
            (item.namespace, item.value) for item in first.identities}
        assert index.by_identifier['doi', '10.5555/aaa'].token == first.token
        assert other.id not in index.identities_by_owner


def test_identity_lookup_checks_multiple_owners_implied_by_one_arxiv_doi(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        doi = '10.48550/arxiv.2501.01234'
        seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/first'),
            additional_identities=(DirectIdentity('doi', doi),),
            metadata=PaperMetadata(title='Saved DOI alias'))
        seed_paper(repository, direct_ids=ExternalIds(arxiv='2501.01234'),
            metadata=PaperMetadata(title='Saved arXiv identity'))
        with pytest.raises(IdentityConflict, match='different Papers'):
            repository.run_identity_index({('doi', doi)})


@pytest.mark.parametrize('namespace, identifier', [('pmid', '417'), ('pmcid', 'PMC417')])
@pytest.mark.parametrize('owner_appears_during_lookup', [False, True])
def test_pubmed_reverse_lookup_checks_new_keys_at_original_observation(
        tmp_path, namespace, identifier, owner_appears_during_lookup):
    config_path = configured(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    incoming_doi, saved_doi = '10.5555/incoming', '10.5555/saved'
    metadata = PaperMetadata(title='Independent saved Paper')
    discovery = evidence().model_copy(update={'external_ids': ExternalIds(doi=incoming_doi)})
    returned = discovery.model_copy(update={
        'external_ids': ExternalIds(doi=incoming_doi, **({'pmid': '417'} | {namespace: identifier})),
    })
    saved_ids = ExternalIds(doi=saved_doi, **{namespace: identifier})
    saved = []
    with PaperRepository.create(workspace) as repository:
        if not owner_appears_during_lookup:
            saved.append(seed_paper(repository, direct_ids=saved_ids, metadata=metadata))
    calls = []

    class Client(client_for((discovery,))):
        def resolve_pubmed_dois(self, ids):
            calls.append(ids)
            if owner_appears_during_lookup:
                with workspace_operation_lock(workspace), PaperRepository.open(workspace, timeout=.1) as repository:
                    saved.append(seed_paper(repository, direct_ids=saved_ids, metadata=metadata))
                    saved.append(seed_paper(repository, direct_ids=ExternalIds(doi=incoming_doi), metadata=metadata))
            return {incoming_doi: (returned,)}

    result = run_integrated(config_path, client_factory=Client)
    assert calls == [(incoming_doi,)]
    with PaperRepository.open(workspace) as repository:
        assert all(repository.get(original.id) == original for original in saved)
        if owner_appears_during_lookup:
            assert result.facts.statistics['pmid_resolution_matched'] == 1
            assert result.facts.created_papers == result.facts.existing_papers == 0
            assert any('different Papers' in item.message for item in result.errors)
        else:
            assert result.facts.statistics['pmid_resolution_conflicts'] == 1
            assert result.facts.created_papers == 1
            paper = repository.match(ExternalIds(doi=incoming_doi))
            assert paper.identities == (DirectIdentity('doi', incoming_doi),)


def test_saved_not_started_paper_is_admitted_only_when_actually_hit(tmp_path):
    path=configured(tmp_path)
    workspace=tmp_path/'workspace';workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        hit = seed_uncollected_paper(repository, workspace, direct_ids=ExternalIds(doi='10.5555/formal', pmid='42'),
            metadata=PaperMetadata(title='Saved title'))
        untouched = seed_uncollected_paper(repository, workspace, direct_ids=ExternalIds(doi='10.5555/unhit'),
            metadata=PaperMetadata(title='Unhit'))
    result=run_integrated(path,client_factory=client_for((evidence(),)))
    assert result.facts.created_papers == 0 and result.facts.existing_papers == 1
    assert result.facts.statistics['identity_targets'] == 0
    assert result.facts.statistics['collection_admitted'] == 1
    with PaperRepository.open(workspace) as repository:
        captured=repository.get(hit.id)
        assert captured.metadata.title == 'Saved title' and captured.collection.attempt == 1
        assert repository.get(untouched.id) == untouched
    repeat=run_integrated(path,client_factory=client_for((evidence(),)))
    assert repeat.facts.statistics['collection_admitted'] == 0
    with PaperRepository.open(workspace) as repository:
        assert repository.get(hit.id) == captured


def test_old_run_cannot_rebuild_a_paper_cleared_after_its_initial_snapshot(tmp_path):
    path=configured(tmp_path)
    workspace=tmp_path/'workspace';workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        initial = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/formal', pmid='42'),
            metadata=PaperMetadata(title='Original', notes='Private note'))
    changed=[]
    def clear_during_discovery():
        with PaperRepository.open(workspace) as repository:
            placeholder=repository.unexclude(repository.clear_metadata(repository.exclude(initial.token).token).token)
            changed.append(placeholder)
        return (evidence(),)
    result=run_integrated(path,client_factory=client_for(clear_during_discovery))
    assert result.facts.created_papers == result.facts.existing_papers == 0
    with PaperRepository.open(workspace) as repository:
        assert repository.get(initial.id) == changed[0]
        assert repository.get(initial.id).metadata is None


def test_run_preserves_all_reliable_direct_aliases_in_one_namespace(tmp_path):
    path=configured(tmp_path)
    rows=tuple(evidence('pubmed').model_copy(update={'external_ids':ExternalIds(
        doi='10.5555/formal',pmid='42',wos=value)}) for value in ('WOS:0001','WOS:0002'))
    result=run_integrated(path,client_factory=client_for(rows))
    assert result.facts.created_papers == 1
    with PaperRepository.open(tmp_path/'workspace') as repository:
        saved,=repository.list_papers()
        assert {(item.namespace,item.value) for item in saved.identities} == {
            ('doi','10.5555/formal'),('pmid','42'),('wos','WOS:0001'),('wos','WOS:0002')}
        assert next(branch for branch in saved.collection.branches if branch.name=='necessary-api').state == 'completed'
