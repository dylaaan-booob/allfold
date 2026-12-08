"""Version evidence at the explicit Search, Exact Lookup, Select and Read boundaries."""

from pathlib import Path

import httpx
import pytest

from allfold.application.research import MaterialRequest, PaperTarget, ReadRequest
from allfold.application.research_queries import ExactSearch, KeywordSearch
from allfold.models import Author, EvidenceDate, ExternalIds, ProviderRecordRef
from allfold.persistence.paper_models import PreprintResult
from test_metadata_completion import admit, application, saved_paper, search_ended, select, settled, target


_ARXIV = '2509.14522'
_FORMAL = '10.1093/jrsssb/qkag134'
_ATOM = f'''<feed xmlns="http://www.w3.org/2005/Atom">
    <entry><id>https://arxiv.org/abs/{_ARXIV}v2</id><title>Isolated preprint</title>
        <published>2025-09-18T00:00:00Z</published><updated>2025-11-17T00:00:00Z</updated>
    </entry></feed>'''


def _details(research, workspace, paper_id):
    return research.read(ReadRequest(scope='paper', repository_id=workspace.repository_id, paper_id=paper_id,
        fields=('dates', 'relations')))['paper']


@pytest.mark.parametrize('formal_first', [True, False])
def test_saved_openalex_hosted_location_remains_discovery_evidence_in_either_save_order(tmp_path, formal_first):
    requests = []

    def respond(request):
        requests.append(request.url)
        assert request.url.host == 'export.arxiv.org' and request.url.params['id_list'] == _ARXIV
        return httpx.Response(200, text=_ATOM)

    with application(tmp_path, respond) as research:
        formal_workspace = target(research, 'Formal')
        preprint_workspace = target(research, 'Preprint', formal_workspace.repository_id)

        def save_formal():
            return admit(research, formal_workspace, ExternalIds(doi=_FORMAL, openalex='W4417081453'),
                publication_type='journal', publication_date='2026-04',
                associations=(ProviderRecordRef(provider='arxiv', record_id=_ARXIV, kind='hosted_location'),))

        def save_preprint():
            search = search_ended(research, preprint_workspace,
                ExactSearch(query_type='exact', provider='arxiv', namespace='arxiv', identifiers=(_ARXIV,)))
            staged, = research.read(ReadRequest(scope='new_records', **preprint_workspace.model_dump(),
                search_id=search['id']))['items']
            return select(research, preprint_workspace, staging_id=staged.staging_id).paper_id

        if formal_first:
            formal = save_formal()
            unresolved = _details(research, formal_workspace, formal.id)['metadata']
            assert unresolved['version_relations'] == []
            assert unresolved['first_public_at'] == '2026-04'
            preprint_id = save_preprint()
        else:
            preprint_id = save_preprint()
            assert _details(research, preprint_workspace, preprint_id)['metadata']['version_relations'] == []
            formal = save_formal()

        published = _details(research, formal_workspace, formal.id)
        preprint = _details(research, preprint_workspace, preprint_id)
        assert published['metadata']['version_relations'] == preprint['metadata']['version_relations'] == []
        assert published['metadata']['associations'][0]['kind'] == 'hosted_location'
        assert [item['metadata']['first_public_at'] for item in (published, preprint)] == ['2026-04', '2025-09-18']
        assert [item['metadata']['publication_date'] for item in (published, preprint)] == ['2026-04', '2025-09-18']
        assert formal.id != preprint_id
        assert {(item.namespace, item.value) for item in published['identities']} == {('doi', _FORMAL)}
        assert {(item.namespace, item.value) for item in preprint['identities']} == {('arxiv', _ARXIV)}
        assert published['workspaces'][0].id == formal_workspace.workspace_id
        assert preprint['workspaces'][0].id == preprint_workspace.workspace_id
        assert not published['materials']['items'] and not preprint['materials']['items']
    assert len(requests) == 1


def _import_body(research, paper, pdf):
    subject = PaperTarget(repository_id=paper.repository_id, paper_id=paper.id)
    handoff = research.material_handoff(subject)
    staged = Path(handoff.path)
    staged.write_bytes(pdf)
    staged.chmod(0o600)
    receipt = research.acquire_material(subject, MaterialRequest(kind='body', operation='import',
        handoff_id=handoff.handoff_id, filename='source.pdf'))
    assert receipt['material_id'] == f'{paper.id}-body'
    return settled(lambda: saved if (saved := saved_paper(research, paper)).body_acquired else None)


@pytest.mark.parametrize('kind,note', [('version_relation', None), (None, 'Provider matching note')])
def test_saved_first_version_requires_an_explicit_europe_pmc_peer(tmp_path, kind, note):
    with application(tmp_path, lambda _: pytest.fail('A saved date made a request')) as research:
        workspace = target(research, 'Saved version evidence')
        explicit = ProviderRecordRef(provider='europe_pmc', record_id='PPR:PPR471', relation='preprint',
            kind=kind, version_family='europe_pmc:PPR:PPR471', note=note)
        family_only = ProviderRecordRef(provider='europe_pmc', record_id='PPR:PPR470', relation='preprint',
            version_family='europe_pmc:PPR:PPR470')
        proof = EvidenceDate(kind='preprint', provider='europe_pmc', record_id='PPR:PPR469',
            year=2025, month=9, first_version=True, version='1', publication_type='preprint',
            source_label='firstPublishDate', version_family=explicit.version_family)
        unrelated = proof.model_copy(update={'record_id': family_only.record_id, 'year': 2021,
                                            'version_family': family_only.version_family})
        formal = admit(research, workspace, ExternalIds(doi=_FORMAL, europe_pmc='MED:123456'),
            publication_type='journal', publication_date='2026-04',
            preprint_relations=(explicit, family_only), date_evidence=(proof, unrelated),
            preprint_evidence=(proof, unrelated))
        assert saved_paper(research, formal).metadata.first_public_at is None
        detail = _details(research, workspace, formal.id)['metadata']
        assert detail['version_relations'] == [
            {'relation': 'preprint', 'namespace': 'europe_pmc', 'identifier': explicit.record_id, 'paper_id': None}]
        assert detail['first_public_at'] == '2025-09'


@pytest.mark.parametrize('run_exact', [False, True])
def test_search_updates_an_acquired_formal_record_and_keeps_its_original(tmp_path, run_exact):
    import pymupdf

    seen = []
    work_id = 'W4417081453'

    def respond(request):
        seen.append(request.url)
        assert request.url.host == 'api.openalex.org' and request.url.path == '/works'
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [{
            'id': f'https://openalex.org/{work_id}', 'doi': f'https://doi.org/{_FORMAL}', 'type': 'article',
            'title': 'Replacement title', 'publication_date': '2026-06-07',
            'abstract_inverted_index': {'Replacement': [0], 'abstract': [1]},
            'authorships': [{'author': {'display_name': 'Replacement author'}}],
            'cited_by_count': 559, 'referenced_works': ['https://openalex.org/W8091'],
            'related_works': ['https://openalex.org/W9051'],
            'primary_location': {'source': {'id': 'https://openalex.org/S52', 'display_name': 'New source',
                                            'type': 'journal', 'issn': ['1932-6203']}},
            'locations': [
                {'landing_page_url': f'https://arxiv.org/abs/{_ARXIV}v2', 'version': 'submittedVersion'},
                {'landing_page_url': 'https://repo.example.org/articles/hosted', 'version': 'publishedVersion'},
            ],
        }]})

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Frozen')
        formal = admit(research, workspace, ExternalIds(doi=_FORMAL),
            publication_type='journal', publication_date='2026-04', ordinary_dates=('2026-04',),
            abstract='Existing abstract', authors=(Author(name='Existing author'),), journal='Existing journal')
        with pymupdf.open() as original:
            original.new_page().insert_text((72, 72), 'Formal original')
            pdf = original.tobytes()
        frozen = _import_body(research, formal, pdf)
        query = (ExactSearch(query_type='exact', provider='openalex', namespace='doi', identifiers=(_FORMAL,))
                 if run_exact else KeywordSearch(query_type='keyword', provider='openalex',
                    expression='isolated fixture', issns=('1932-6203',)))
        history = search_ended(research, workspace, query)
        assert (history['identified_count'], history['new_count']) == (1, 0)
        detail = _details(research, workspace, formal.id)
        assert detail['metadata']['version_relations'] == []
        assert any(item['kind'] == 'hosted_location' for item in detail['metadata']['associations'])
        assert detail['metadata']['first_public_at'] == '2026-04'
        after = saved_paper(research, formal)
        assert after.metadata.title == frozen.metadata.title
        assert after.metadata.abstract == frozen.metadata.abstract
        assert after.metadata.authors == frozen.metadata.authors
        assert after.metadata.journal == frozen.metadata.journal
        assert after.metadata.ordinary_dates == ('2026-04', '2026-06-07')
        assert after.metadata.citation_counts[0].count == 559
        assert {(item.namespace, item.value) for item in after.identities} == {('doi', _FORMAL)}
        assert after.metadata.openalex_works == (work_id,)
        assert after.material.material_id == frozen.material.material_id
        assert after.material.original_task_id == frozen.material.original_task_id
        assert after.body == frozen.body
        original = research.locate_material(PaperTarget(repository_id=formal.repository_id, paper_id=formal.id),
            after.material.material_id)
        assert Path(original.path).read_bytes() == pdf
    assert len(seen) == 1


def test_relation_read_keeps_all_distinct_facts_and_searches_with_real_upstream_counts(tmp_path):
    from allfold.application.research_queries import RelationSearch

    def respond(request):
        seed = request.url.path.split('/')[2]
        if request.url.path.endswith('/references'):
            values = [f'Reference {number}' for number in range(145)] if seed == 'W12' else [seed]
            return httpx.Response(200, json={'references': [
                {'raw_reference_string': value} for value in (*values, values[0])]})
        return httpx.Response(200, json={'id': f'https://openalex.org/{seed}'})

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Retained relation facts')
        args = workspace.model_dump()
        searches = [search_ended(research, workspace,
            RelationSearch(query_type='citation', provider='openalex', namespace='openalex',
                           identifier=f'W{number}', direction='raw_references')) for number in range(12, 46)]
        first, *_, last = searches
        assert (first['relation_count'], last['relation_count']) == (146, 2)
        request = ReadRequest(scope='relation_facts', **args, search_id=first['id'], limit=100)
        page = research.read(request)
        assert page['available'] and not page['truncated'] and page['next_offset'] == 100
        tail = research.read(request.model_copy(update={'offset': page['next_offset']}))
        assert [item['raw_reference_string'] for item in (*page['items'], *tail['items'])] == [
            f'Reference {number}' for number in range(145)]
        assert tail['next_offset'] is None

        limited = search_ended(research, workspace, RelationSearch(query_type='citation', provider='openalex',
            namespace='openalex', identifier='W12', direction='raw_references', limit=2))
        page = research.read(request.model_copy(update={'search_id': limited['id']}))
        assert limited['reason'] == 'limit_reached' and limited['relation_count'] == 146
        assert page['available'] and page['truncated'] and len(page['items']) == 2


@pytest.mark.parametrize('provider', ['crossref', 'arxiv', 'biorxiv', 'medrxiv', 'europe_pmc'])
def test_exact_native_publication_link_resolves_the_saved_formal_paper(tmp_path, provider):
    doi = '10.1101/2024.01.01.123456' if provider in {'biorxiv', 'medrxiv'} else '10.5555/preprint'
    preprint_ids = {
        'crossref': ExternalIds(doi=doi), 'arxiv': ExternalIds(arxiv=_ARXIV),
        'biorxiv': ExternalIds(doi=doi), 'medrxiv': ExternalIds(doi=doi),
        'europe_pmc': ExternalIds(europe_pmc='PPR:PPR471'),
    }[provider]
    requested = {'arxiv': ('arxiv', _ARXIV), 'europe_pmc': ('europe_pmc', 'PPR:PPR471')}.get(provider, ('doi', doi))
    here = []

    def respond(request):
        here.append(request.url)
        if provider == 'crossref':
            return httpx.Response(200, json={'message': {'total-results': 1, 'items': [{
                'DOI': doi, 'type': 'posted-content', 'title': ['Independent preprint'],
                'relation': {'is-preprint-of': [{'id-type': 'doi', 'id': _FORMAL}]},
            }]}})
        if provider == 'arxiv':
            related = _ATOM.replace('</entry>', f'<arxiv:doi xmlns:arxiv="http://arxiv.org/schemas/atom">'
                                    f'{_FORMAL}</arxiv:doi></entry>')
            return httpx.Response(200, text=related)
        if provider == 'europe_pmc':
            return httpx.Response(200, json={'hitCount': 1, 'resultList': {'result': [{
                'source': 'PPR', 'id': 'PPR471', 'title': 'Independent preprint',
                'commentCorrectionList': {'commentCorrection': [
                    {'type': 'Preprint of', 'source': 'MED', 'id': '234567', 'doi': _FORMAL},
                    {'type': 'Cites', 'source': 'MED', 'id': '9988', 'doi': '10.5555/unrelated'},
                ]},
            }]}})
        return httpx.Response(200, json={'messages': [{'status': 'ok'}], 'collection': [{
            'doi': doi, 'server': provider, 'version': '1', 'published': _FORMAL,
            'date': '2024-01-01', 'title': 'Independent preprint',
        }]})

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Independent versions')
        formal = admit(research, workspace, ExternalIds(doi=_FORMAL), publication_type='journal', publication_date='2026-04')
        preprint = admit(research, workspace, preprint_ids, publication_type='preprint')
        assert not _details(research, workspace, preprint.id)['metadata']['version_relations']
        history = search_ended(research, workspace,
            ExactSearch(query_type='exact', provider=provider, namespace=requested[0], identifiers=(requested[1],)))
        assert (history['identified_count'], history['new_count']) == (1, 0)
        by_preprint, = _details(research, workspace, preprint.id)['metadata']['version_relations']
        by_formal, = _details(research, workspace, formal.id)['metadata']['version_relations']
        assert (by_preprint['relation'], by_preprint['paper_id']) == ('published', str(formal.id))
        assert (by_formal['relation'], by_formal['paper_id']) == ('preprint', str(preprint.id))
        assert preprint.id != formal.id
        assert {(item.namespace, item.value) for item in saved_paper(research, formal).identities} == {('doi', _FORMAL)}
    assert len(here) == 1


def test_preprint_with_an_original_keeps_later_revisions_and_qualified_first_public(tmp_path):
    import pymupdf

    doi = '10.1101/123456'
    rows = [{'doi': doi, 'server': 'biorxiv', 'version': '2', 'published': _FORMAL,
             'date': '2025-01-12', 'title': 'Native preprint'}]

    def respond(request):
        assert request.url.path == f'/details/biorxiv/{doi}/na/json'
        return httpx.Response(200, json={'messages': [{'status': 'ok'}], 'collection': rows})

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Frozen preprint')
        formal = admit(research, workspace, ExternalIds(doi=_FORMAL), publication_type='journal',
                       publication_date='2026-04')
        saved_revision = EvidenceDate(kind='preprint', provider='biorxiv', record_id=doi + ':3', version='3',
                                      year=2025, month=2, publication_type='preprint')
        saved_facts = (saved_revision, saved_revision.model_copy(update={'version_family': 'doi:' + doi}))
        saved_result = PreprintResult(provider='biorxiv', identifier=doi, date='2025-02', version='3')
        preprint = admit(research, workspace, ExternalIds(doi=doi), publication_type='preprint',
                         publication_date='2025-01-12', abstract='Original abstract',
                         preprint_evidence=saved_facts, preprints=(saved_result,))
        with pymupdf.open() as original:
            original.new_page().insert_text((72, 72), 'Preprint original')
            frozen = _import_body(research, preprint, original.tobytes())
        query = ExactSearch(query_type='exact', provider='biorxiv', namespace='doi', identifiers=(doi,))

        search_ended(research, workspace, query)
        detail = _details(research, workspace, preprint.id)['metadata']
        assert detail['first_public_at'] == '2026-04'
        after_v2 = saved_paper(research, preprint).metadata
        assert {item.version for item in after_v2.preprint_evidence} == {'2', '3'}
        assert saved_result in after_v2.preprints

        rows.append(rows[0] | {'version': '1', 'date': '2025-02', 'title': 'Conflicting first version'})
        search_ended(research, workspace, query)
        for paper in (preprint, formal):
            assert _details(research, workspace, paper.id)['metadata']['first_public_at'] == '2026-04'
        assert {item.version for item in saved_paper(research, preprint).metadata.preprint_evidence} == {'1', '2', '3'}

        rows[-1] = rows[-1] | {'date': '2024-09', 'title': 'Earlier version'}
        search_ended(research, workspace, query)
        for paper in (preprint, formal):
            assert _details(research, workspace, paper.id)['metadata']['first_public_at'] == '2024-09'
        after = saved_paper(research, preprint)
        assert after.metadata.first_public_at == '2024-09'
        assert {item.version for item in after.metadata.preprint_evidence} == {'1', '2', '3'}
        assert any(item.version == '3' and item.year == 2025 and item.month == 2
                   for item in after.metadata.preprint_evidence)
        assert {item.version for item in after.metadata.preprints} == {'1', '2', '3'}
        assert after.metadata.publication_date == '2025-01-12' and after.metadata.abstract == 'Original abstract'
        assert after.body == frozen.body


def test_native_chronology_retracts_a_saved_first_public_and_preserves_other_families(tmp_path, monkeypatch):
    doi = '10.1101/123456'
    v1 = {'doi': doi, 'server': 'biorxiv', 'version': '1', 'published': _FORMAL,
          'date': '2023-05', 'title': 'Native preprint'}
    rows = [v1, v1 | {'version': '2', 'date': '2023-05-03'}]

    def respond(request):
        assert request.url.path == f'/details/biorxiv/{doi}/na/json'
        return httpx.Response(200, json={'messages': [{'status': 'ok'}], 'collection': rows})

    with application(tmp_path, respond) as research:
        changes = []
        def publish(domain, ids):
            if domain == 'paper':
                changes.append(set(ids))
        monkeypatch.setattr(research.host, '_publish_paper_changes', publish)
        workspace = target(research, 'Chronology')
        formal = admit(research, workspace, ExternalIds(doi=_FORMAL, openalex='W12'), publication_type='journal',
            publication_date='2026-04', associations=(ProviderRecordRef(provider='arxiv', record_id=_ARXIV,
                                                                        relation='preprint', kind='version_relation'),))
        preprint = admit(research, workspace, ExternalIds(doi=doi), publication_type='preprint')
        admit(research, workspace, ExternalIds(arxiv=_ARXIV), publication_type='preprint', preprint_evidence=(
            EvidenceDate(kind='preprint', provider='arxiv', record_id=_ARXIV, year=2024, month=9, first_version=True,
                         version='v1', publication_type='preprint'),))
        query = ExactSearch(query_type='exact', provider='biorxiv', namespace='doi', identifiers=(doi,))
        search_ended(research, workspace, query)
        for paper in (formal, preprint):
            assert _details(research, workspace, paper.id)['metadata']['first_public_at'] == '2023-05'
        changes.clear()
        rows[:] = [v1 | {'version': '2', 'date': '2022-05'}]
        search_ended(research, workspace, query)
        assert _details(research, workspace, formal.id)['metadata']['first_public_at'] == '2024-09'
        assert _details(research, workspace, preprint.id)['metadata']['first_public_at'] == '2026-04'
        assert {str(formal.id), str(preprint.id)} in changes
        assert {(item.version, item.year, item.month) for item in saved_paper(research, preprint).metadata.preprint_evidence} == {
            ('1', 2023, 5), ('2', 2023, 5), ('2', 2022, 5)}


def test_delete_does_not_retain_a_related_preprint_and_leaves_the_observed_identifier(tmp_path):
    from allfold.application.paper_deletion import PaperDeletion
    from allfold.application.research_queries import RelationSearch
    from allfold.persistence.paper_repository import InvalidPaperState

    def respond(request):
        if request.url.path == '/works/W12/references':
            return httpx.Response(200, json={'references': [{'raw_reference_string': 'Saved raw reference'}]})
        assert request.url.path == '/works/W12'
        return httpx.Response(200, json={'id': 'https://openalex.org/W12'})

    with application(tmp_path, respond) as research:
        primary = target(research, 'Keep the formal version')
        removed = target(research, 'Discard the preprint', primary.repository_id)
        formal = admit(research, primary, ExternalIds(doi=_FORMAL, openalex='W4417081453'),
            publication_type='journal', publication_date='2026-04',
            associations=(ProviderRecordRef(provider='arxiv', record_id=_ARXIV, relation='preprint', kind='version_relation'),))
        preprint = admit(research, removed, ExternalIds(arxiv=_ARXIV), publication_type='preprint', preprint_evidence=(
            EvidenceDate(kind='preprint', provider='arxiv', record_id=_ARXIV, year=2025, month=9, day=18,
                         first_version=True, version='v1', publication_type='preprint'),))
        query = RelationSearch(query_type='citation', provider='openalex', namespace='openalex',
                               identifier='W12', direction='raw_references')
        read = ReadRequest(scope='relation_facts', **removed.model_dump(),
                           search_id=search_ended(research, removed, query)['id'])
        surviving = ReadRequest(scope='relation_facts', **primary.model_dump(),
                                search_id=search_ended(research, primary, query)['id'])
        assert research.read(read)['available'] and research.read(surviving)['available']
        assert _details(research, primary, formal.id)['metadata']['first_public_at'] == '2025-09-18'

        research.change_workspace(removed, 'remove', None)
        deletion = PaperDeletion(research.host, research.host.browser_lock, on_workspace_deleted=research.clear_relation_facts)
        preview = deletion.preview(primary.repository_id, removed.workspace_id, lambda: None)
        assert preview['paper_count'] == 1
        result = deletion.confirm(primary.repository_id, preview['confirmation_token'], 'permanent', lambda: None)
        assert result['deleted_paper_ids'] == [preprint.id] and not result['failures']

        with pytest.raises(InvalidPaperState, match='Search does not belong'):
            research.read(read)
        assert research.read(surviving)['available']
        detail = _details(research, primary, formal.id)['metadata']
        assert detail['first_public_at'] == '2026-04'
        assert detail['version_relations'] == [
            {'relation': 'preprint', 'namespace': 'arxiv', 'identifier': _ARXIV, 'paper_id': None}]
