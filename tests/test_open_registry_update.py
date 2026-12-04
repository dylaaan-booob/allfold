"""An offline Registry replacement changes lookup evidence across application starts."""
from contextlib import closing
from datetime import date
import sqlite3
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from allfold.application.browser_services import paper_access_scope
from allfold.application.provider_search import keyword_search
from allfold.application.journal_covers import cover_details, save_crop, upload_cover
from allfold.application.research_scope import confirm_research_scope, export_research_scope, preview_research_scope
from allfold.config import AccessService, JournalConfig
from allfold.keywords import parse_keyword_expression
from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.safe_write import ContentChangedError
from allfold.providers.integrated import DiscoveryClient
from allfold.providers.wos import combined_query, compile_wos_query
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from library_helpers import queue_test_collection
from settings_api_helpers import REGISTRY_FIXTURE, registry, seed_library
from test_cover_authority import image_data


def provider_queries(config):
    """Capture outbound PubMed and OpenAlex requests and the WoS advanced search expression."""
    dates = ("2026-01-01", "2026-01-31")
    expression = parse_keyword_expression("causal")
    issns = tuple(issn for journal in config.journals for issn in journal.identifiers)
    queries = {}
    for provider, path, field, reply in (
        ('pubmed', '/esearch.fcgi', 'term', {'esearchresult': {'count': '0', 'idlist': []}}),
        ('openalex', '/works', 'filter', {'meta': {'count': 0}, 'results': []}),
    ):
        outgoing = []
        def empty(request):
            assert request.url.path.endswith(path)
            outgoing.append(request.url.params[field])
            return httpx.Response(200, json=reply)
        with DiscoveryClient(provider, interval=0, transport=httpx.MockTransport(empty)) as discovery:
            result = keyword_search(discovery, expression='causal', issns=issns,
                                    start=date.fromisoformat(dates[0]), end=date.fromisoformat(dates[1]),
                                    limit=None, batch=lambda *_: pytest.fail('Unexpected batch'))
        assert result.reason == 'zero_matches' and result.matched_total == 0
        queries[provider], = outgoing
    queries['wos'] = combined_query(compile_wos_query(expression), config.journals, *dates)
    return queries


def reopened_state(path):
    app = create_app(path, electron_bridge=OfflineBridge(), diagnostics_root=path.parent / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        library = client.get('/api/ui/library').json()
        workspace = client.get('/api/ui/workspace').json()
        config = app.state.workspace_tasks.accepted.config
        journal = config.journals[0]
        image = client.get(f'/api/ui/library/covers/{journal.key}/image')
        image.raise_for_status()
        with PaperRepository.open(config.output_dir, read_only=True) as repo:
            stored_papers = repo.snapshot()
        browser = app.state.workspace_tasks.accepted.browser
        access_by_id = {str(paper.id): paper_access_scope(paper.metadata, browser)[0] for paper in stored_papers[1]}
        assignments = {row['journal_issns'][0]: (row['id'], row['source_key'], access_by_id[row['id']])
                       for row in workspace['papers']}
        return library['journal_metadata'], dict(
            library=library['library'], library_revision=library['library_revision_digest'],
            scope=export_research_scope(path), covers=library['covers'], cover_bytes=image.content,
            repository_id=workspace['repository_id'], revision=workspace['revision'], papers=assignments,
            records=stored_papers, queries=provider_queries(config), config_bytes=path.read_bytes(),
        )


def test_replacing_registry_while_closed_preserves_library_workspace_and_actual_provider_queries(tmp_path, monkeypatch):
    def forbid_live_lookup(*args, **kwargs):
        pytest.fail('A local Registry read started a live OpenAlex lookup')
    monkeypatch.setattr('allfold.providers.openalex.OpenAlexClient', forbid_live_lookup)

    print_id, old_online, new_online, other_id = '9900-0016', '9900-0024', '9900-0032', '9900-0040'
    active = registry(tmp_path, [
        ('First Journal', (print_id, old_online), 'First Publisher', ('Old alias',)),
        ('Other Journal', (other_id,), 'Other Publisher', ()),
        ('Pending Journal', ('9900-0067',), None, ()),
    ])
    path = tmp_path / 'monitor.yaml'
    path.write_text(f'name: Update fixture\njournal_registry: {REGISTRY_FIXTURE}\ncover_assets_dir: covers\n'
                    'keyword_expression: causal\noutput_dir: workspace\nfrom_month: 2026-01\nto_month: 2026-01\n'
                    'enabled_providers: [pubmed, openalex, wos]\n')
    service = AccessService.create('Fixture Library', 'https://library.example/', access_method='manual')
    saved = JournalConfig(name='First Journal', issn=print_id, eissn=old_online,
                          group='Custom', labels=('Second', 'First'), access_service_id=service.id)
    seed_library(path, saved, JournalConfig(name='Other Journal', eissn=other_id),
                 groups=('Empty', 'Custom'), custom_labels=('First', 'Second'), access_services=(service,))
    assets = tmp_path / 'covers'
    upload_cover(assets, saved.key, image_data(), config_path=path)
    crop = {'x': 1, 'y': 2, 'size': 7}
    save_crop(assets, saved.key, cover_details(assets, saved.key)['revision'], crop, config_path=path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repo:
        for identifier in (old_online, new_online):
            task = queue_test_collection(repo, lifecycle_id=uuid4(), branches=('document',),
                direct_ids=ExternalIds(doi='10.5555/' + identifier),
                metadata=PaperMetadata(title='Paper ' + identifier, journal='Reported title', journal_issns=(identifier,)))
            repo.commit_collection_branch(task.token, 'document', sequence=1, outcome='failed')
            repo.finish_collection(task.token)

    before, state = reopened_state(path)
    assert before[print_id]['publisher'] == 'First Publisher'
    assert state['covers'][print_id]['crop'] == crop
    assert state['papers'][old_online][1:] == ('issn:' + old_online, service.id)
    assert state['papers'][new_online][1:] == ('issn:' + new_online, None)
    assert '(9900-0016[ISSN] OR 9900-0024[ISSN] OR 9900-0040[ISSN])' in state['queries']['pubmed']
    assert 'primary_location.source.issn:9900-0016|9900-0024|9900-0040,' in state['queries']['openalex']
    assert 'IS=(9900-0016 OR 9900-0024 OR 9900-0040)' in state['queries']['wos']
    assert all(new_online not in query for query in state['queries'].values())
    pending = preview_research_scope(path, active, '- Pending Journal\n', filename='scope.md')
    assert pending.rows[0].status == 'add'

    staging = tmp_path / 'staging'
    staging.mkdir()
    replacement = registry(staging, [
        ('Renamed First Journal', (print_id, new_online), 'New Publisher', ('First Journal', 'New alias')),
        ('Other Journal', (other_id,), 'Other Publisher', ()),
        ('New Journal', ('9900-0083',), None, ()),
    ])
    with closing(sqlite3.connect(replacement)) as db, db:
        db.execute("UPDATE metadata SET value='2026-11-01' WHERE key='snapshot_date'")
    replacement.replace(active)
    with pytest.raises(ContentChangedError, match='Registry'):
        confirm_research_scope(pending)
    fresh = preview_research_scope(path, active, '- New Journal\n', filename='scope.md')
    assert fresh.rows[0].journal.key == '9900-0083'
    after, restarted = reopened_state(path)
    assert after[print_id]['identity_source'] is None
    assert after[other_id]['identity_source']['snapshot'] == '2026-11-01'
    assert restarted == state
