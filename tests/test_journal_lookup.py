"""The shipped directory preserves Source identities independently of display limits."""
from pathlib import Path

import pytest

from allfold.application.journal_lookup import search_journals
from allfold.config import ConfigurationError
from settings_api_helpers import registry


def test_real_openalex_catalog_preserves_source_identity_and_verified_alias():
    path = Path(__file__).resolve().parents[1] / 'resources/journal-registry.sqlite'
    old, = [c for c in search_journals(path, 'Ganhanqu Yanjiu') if c['name'] == 'Arid Zone Research']
    assert '1001-4675' in old['identifiers']
    assert old['follow_options'] == [{'name': 'Ganhanqu Yanjiu', 'identifier': '1001-4675'}]


def test_source_lookup_accepts_exact_source_id_in_existing_custom_registry(tmp_path):
    from allfold.application.journal_lookup import search_sources

    path = registry(tmp_path)
    before = path.read_bytes()
    row, = search_sources(path, 'https://openalex.org/s1', client=object())
    assert (row['source_id'], row['type'], row['name']) == ('S1', 'journal', 'Biometrics')
    assert row['follow_options'] == [{'name': 'Biometrics', 'identifier': '0006-341X'}]
    assert path.read_bytes() == before


def test_source_lookup_checks_native_name_and_id_after_a_local_miss(tmp_path):
    import httpx

    from allfold.application.journal_lookup import search_sources
    from allfold.providers.openalex import OpenAlexClient

    path = registry(tmp_path)
    source = {'id': 'https://openalex.org/S965', 'type': 'repository',
              'display_name': 'Public Repository', 'alternate_titles': ['Public Archive'], 'issn': None}
    requests = []

    def handle(request):
        requests.append(request.url.path)
        if request.url.path == '/sources':
            assert request.url.params['search'] == 'Public Archive'
            assert 'filter' not in request.url.params
            return httpx.Response(200, json={'results': [source]})
        assert request.url.path == '/sources/S965'
        return httpx.Response(200, json=source)

    with OpenAlexClient(interval=0, transport=httpx.MockTransport(handle)) as client:
        by_name, = search_sources(path, 'Public Archive', client=client)
        by_id, = search_sources(path, 'S965', client=client)
    assert requests == ['/sources', '/sources/S965']
    assert by_id == by_name
    assert by_name['type'] == 'repository' and by_name['identifiers'] == []
    assert by_name['aliases'] == [{'role': 'alias', 'name': 'Public Archive'}]
    assert by_name['origin'] == 'openalex_live'


@pytest.mark.parametrize('separator', ['\u2028', '\u2029'])
def test_catalog_line_separators_are_visible_but_require_a_single_line_saved_name(tmp_path, separator):
    from allfold.application.journal_lookup import verify_journal
    from allfold.application.research_scope import confirm_research_scope, export_research_scope, preview_research_scope
    from allfold.config import JournalConfig

    catalog_name = 'Annals' + separator + 'of Statistics'
    identifier = '0090-5364'
    path = registry(tmp_path, [(catalog_name, (identifier,), None, ('Single Line',))])
    by_id, = search_journals(path, identifier)
    assert by_id['name'] == catalog_name
    assert by_id['follow_options'] == []
    entered = 'Single' + separator + 'Line'
    exact, = search_journals(path, entered)
    assert exact['follow_options'] == []
    with pytest.raises(ConfigurationError, match='Markdown'):
        verify_journal(path, JournalConfig(name=entered, issn=identifier))
    source, target = tmp_path / 'source.yaml', tmp_path / 'target.yaml'
    with_id = f'| Journal | ISSN |\n| --- | --- |\n| | {identifier} |\n'
    plan = preview_research_scope(source, path, with_id, filename='scope.md')
    assert plan.rows[0].status == 'unresolved'
    assert plan.rows[0].candidates[0]['name'] == catalog_name
    fixed = preview_research_scope(source, path, with_id, filename='scope.md', choices={'0': {'journal': 'Single Line'}})
    saved = confirm_research_scope(fixed)
    reopened = preview_research_scope(target, path, export_research_scope(source), filename='scope.md')
    assert reopened.rows[0].status == 'add'
    assert reopened.rows[0].journal == saved.state.journals[0] == JournalConfig(name='Single Line', issn=identifier)


def test_registry_lookup_refuses_symlinked_resource(tmp_path):
    original = registry(tmp_path)
    provided = tmp_path / 'registry-link.sqlite'
    provided.symlink_to(original)
    with pytest.raises(ConfigurationError, match='without symlinks'):
        search_journals(provided, 'Biometrics')
    assert original.is_file()


def test_literal_substrings_match_aliases_and_unusable_candidates_remain_visible(tmp_path):
    path = registry(tmp_path, [
        ('A_10%年報', ('0006-341X',), 'Press', ('Title #１',)),
        ('A3100年報', (), None, ('Title #2',)),
        ('Unsafe | Main', ('0090-5364',), None, ('Old safe name',)),
    ])
    assert [row['source_id'] for row in search_journals(path, '_10%')] == ['S1']
    rows = search_journals(path, '年報')
    assert {row['source_id'] for row in rows} == {'S1', 'S2'}
    assert next(row for row in rows if row['source_id'] == 'S2')['follow_options'] == []
    assert search_journals(path, 'title  #1')[0]['follow_options'] == [
        {'name': 'title  #1', 'identifier': '0006-341X'}]
    bad, = search_journals(path, '0090-5364')
    assert bad['name'] == 'Unsafe | Main' and not bad['follow_options']
    assert search_journals(path, 'Old safe name')[0]['follow_options'] == [
        {'name': 'Old safe name', 'identifier': '0090-5364'}]


def test_hidden_same_number_and_name_prevents_irreproducible_follow(tmp_path):
    from allfold.application.journal_lookup import verify_journal
    from allfold.config import JournalConfig

    shared = '0006-341X'
    names = ['Duplicate', *(f'Journal {i}' for i in range(49)), 'Duplicate']
    path = registry(tmp_path, [(name, (shared,), None, ()) for name in names])
    results = search_journals(path, shared)
    assert len(results) == 50 and results[0]['source_id'] == 'S1'
    assert not results[0]['follow_options']
    with pytest.raises(ConfigurationError, match='ambiguous'):
        verify_journal(path, JournalConfig(name='Duplicate', issn=shared))
    assert verify_journal(path, JournalConfig(name='Journal 1', issn=shared)).key == shared


def test_custom_retired_and_corrupt_directories_fail_without_a_remote_query(tmp_path):
    import sqlite3

    class Offline:
        def search_sources(self, query):
            pytest.fail(f'unexpected OpenAlex request {query}')
    path = tmp_path / 'custom.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE journals(title,issn,eissn,publisher,source,status)')
    original = path.read_bytes()
    with pytest.raises(ConfigurationError, match='Unsupported Journal Registry format.*Remove the journal_registry'):
        search_journals(path, 'Biometrics', client=Offline())
    assert original == path.read_bytes()
    path.write_bytes(b'broken SQLite')
    with pytest.raises(ConfigurationError, match='unavailable'):
        search_journals(path, 'Biometrics', client=Offline())


def test_incomplete_registry_schema_is_an_error_even_for_an_absent_title(tmp_path):
    import sqlite3
    path = registry(tmp_path)
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE aliases')
    with pytest.raises(ConfigurationError, match='Unsupported Journal Registry format'):
        search_journals(path, 'No local match', client=object())
