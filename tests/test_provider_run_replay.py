"""Frozen public Provider projections replayed through Run and reopened SQLite."""
import json
from pathlib import Path

import httpx
import pytest

from allfold.config import JournalConfig
from allfold.providers.integrated import DiscoveryClient
from integrated_run_helpers import EmptyLookup, run_integrated
from library_helpers import read_papers
from settings_api_helpers import seed_library


def samples():
    return json.loads((Path(__file__).parent / 'fixtures/providers/bibliography.json').read_text())


def replay(tmp_path, provider, issn, keyword, month, respond):
    config = tmp_path / 'test.yaml'
    config.write_text(f'keyword_expression: {json.dumps(keyword)}\noutput_dir: workspace\n'
                      f'from_month: {month}\nto_month: {month}\nenabled_providers: [{provider}]\n')
    seed_library(config, JournalConfig(name='Replay journal', issn=issn))

    def client(name, **kwargs):
        if name == provider:
            return DiscoveryClient(name, interval=0, transport=httpx.MockTransport(respond), **kwargs)
        return EmptyLookup(name)

    result = run_integrated(config, client_factory=client)
    return result, read_papers(tmp_path / 'workspace')


@pytest.mark.parametrize('singleton', ['complete', 'unavailable', 'wrong_work', 'still_truncated'])
def test_truncated_openalex_list_saves_verified_fields_after_reopen(tmp_path, singleton):
    sample = samples()
    authors = sample['authors']
    single = dict(sample['openalex_work'], locations=[{}] * sample['openalex_work']['locations_count'],
                  authorships=[{'author': {'display_name': name}} for name in authors])
    listing = dict(single, **sample['list_fields'], authorships=single['authorships'][:sample['list_length']])
    paths = []

    def respond(request):
        paths.append(request.url.path)
        if request.url.path == '/works':
            return httpx.Response(200, json={'meta': {'count': 1}, 'results': [listing]})
        assert request.url.path == '/works/W2252795400'
        if singleton == 'unavailable':
            return httpx.Response(404)
        if singleton == 'wrong_work':
            return httpx.Response(200, json=dict(single, id='https://openalex.org/W1', title='Other paper'))
        if singleton == 'still_truncated':
            return httpx.Response(200, json=listing)
        return httpx.Response(200, json=single)

    result, (paper,) = replay(tmp_path, 'openalex', '0031-9007', 'gravitational', '2016-02', respond)
    complete = singleton == 'complete'
    assert result.facts.created_papers == 1
    assert result.facts.details['discovery_status'] == ('complete' if complete else 'partial')
    assert bool(result.facts.issues) == (not complete)
    assert paper.metadata.title == 'Observation of Gravitational Waves from a Binary Black Hole Merger'
    assert ('openalex', 'W2252795400') in {(i.namespace, i.value) for i in paper.identities}
    assert len(paper.metadata.authors) == (1011 if complete else 0)
    assert [author.name for author in paper.metadata.authors] == (authors if complete else [])
    assert paths == ['/works', '/works/W2252795400']


def test_pubmed_scientific_title_and_abstract_are_readable_after_reopen(tmp_path):
    sample = samples()['pubmed_37134164']
    # The title and three powers are the frozen EFetch projection. The second
    # section exercises subscript, inline nesting, whitespace and punctuation.
    xml = f"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>37134164</PMID><Article>
        <Journal><ISSN>{sample['issn']}</ISSN><Title>{sample['journal']}</Title></Journal>
        {sample['title_xml']}
        <Abstract><AbstractText>{' | '.join(sample['abstract_markup_tokens'])}</AbstractText>
        <AbstractText Label="CONTROL">In   <i>plain <b>text</b></i>, H<sub><i>2</i></sub>O;
        x<sup> +<b>2</b> </sup>, SO<sub>4</sub><sup>2−</sup>.</AbstractText></Abstract>
        </Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""

    def respond(request):
        if request.url.path.endswith('/esearch.fcgi'):
            return httpx.Response(200, json={'esearchresult': {
                'count': '1', 'idlist': ['37134164'], 'querykey': '1', 'webenv': 'frozen'}})
        assert request.url.path.endswith('/efetch.fcgi')
        return httpx.Response(200, text=xml)

    result, (paper,) = replay(tmp_path, 'pubmed', sample['issn'], 'clock', '2023-05', respond)
    assert result.facts.created_papers == 1
    assert paper.metadata.title == '^(176)Lu^(+) clock comparison at the 10^(-18) level via correlation spectroscopy.'
    assert paper.metadata.abstract == ('10^(18) | 10^(-18) | 10^(-19)\n'
                                       'CONTROL: In plain text, H_(2)O; x^(+2), SO_(4)^(2−).')


@pytest.mark.parametrize('query,month,keyword,status,retained', [
    ('phrase', '2010-04', '"publication echo"', 'failed', 0),
    ('and_mar', '2010-03', 'publication AND echo', 'empty', 0),
    ('and_apr', '2010-04', 'publication AND echo', 'complete', 1),
    ('partial', '2010-04', '"publication echo" OR echo', 'partial', 1),
])
def test_pubmed_phrase_warning_preserves_run_scope_and_verified_records(tmp_path, query, month, keyword, status, retained):
    from test_pubmed_discovery import article

    frozen = samples()['pubmed_queries']
    original = frozen['and_apr' if query == 'partial' else query]
    data = dict(original['esearchresult'], querykey='1', webenv='test')
    if query == 'partial':
        data['warninglist'] = frozen['phrase']['esearchresult']['warninglist']

    def respond(request):
        if request.url.path.endswith('/esearch.fcgi'):
            term = request.url.params['term']
            if query == 'partial':
                assert '("publication echo"[Title/Abstract] OR echo[Title/Abstract])' in term
            else:
                assert term == original['term']
            return httpx.Response(200, json={'esearchresult': data})
        return httpx.Response(200, text='<PubmedArticleSet>' + article('20153685', '1386-5056') + '</PubmedArticleSet>')

    result, papers = replay(tmp_path, 'pubmed', '1386-5056', keyword, month, respond)
    assert result.facts.details['discovery_status'] == status
    assert result.facts.created_papers == len(papers) == retained
    assert bool(result.facts.issues) == (status in ('partial', 'failed'))


@pytest.mark.parametrize('timed_out,has_hit,status', [
    (True, False, 'failed'), (True, True, 'partial'), (False, False, 'empty'), (False, True, 'complete'),
])
def test_openalex_timeout_reaches_run_and_keeps_verified_hits(tmp_path, timed_out, has_hit, status):
    from test_openalex_discovery_many import work

    def respond(request):
        return httpx.Response(200, json={'meta': {'count': int(has_hit), 'timed_out': timed_out},
                                        'results': [work(1)] if has_hit else []})

    result, papers = replay(tmp_path, 'openalex', '0006-341X', 'causal', '2026-10', respond)
    assert result.facts.details['discovery_status'] == status
    assert result.facts.created_papers == len(papers) == int(has_hit)
    assert bool(result.facts.issues) == timed_out
