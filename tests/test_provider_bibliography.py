"""Frozen public native Provider responses and normalized evidence."""
from calendar import monthrange
from datetime import date
import json
from pathlib import Path

import httpx
import pytest

from allfold.application.provider_search import keyword_search
from allfold.providers.integrated import DiscoveryClient


def samples():
    return json.loads((Path(__file__).parent / 'fixtures/providers/bibliography.json').read_text())


def replay(provider, issn, keyword, month, respond):
    year, number = (int(part) for part in month.split('-'))
    records = []
    with DiscoveryClient(provider, interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = keyword_search(client, expression=keyword, issns=(issn,), start=date(year, number, 1),
                                 end=date(year, number, monthrange(year, number)[1]), limit=None,
                                 batch=lambda rows, *_: records.extend(rows))
    return outcome, records


@pytest.mark.parametrize('singleton', ['complete', 'unavailable', 'wrong_work', 'still_truncated'])
def test_necessary_openalex_lookup_still_uses_verified_singleton_fields(singleton):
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

    with DiscoveryClient('openalex', interval=0, transport=httpx.MockTransport(respond)) as client:
        result = client.lookup_many('openalex', ('W2252795400',))
    complete = singleton == 'complete'
    paper, = result.records
    assert result.status == ('complete' if complete else 'partial')
    assert bool(result.limitations) == (not complete)
    assert paper.title == 'Observation of Gravitational Waves from a Binary Black Hole Merger'
    assert paper.external_ids.openalex == 'https://openalex.org/W2252795400'
    assert len(paper.authors) == (1011 if complete else 0)
    assert [author.name for author in paper.authors] == (authors if complete else [])
    assert paths == ['/works', '/works/W2252795400']


def test_pubmed_scientific_title_and_abstract_are_readable():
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

    result, records = replay('pubmed', sample['issn'], 'clock', '2023-05', respond)
    assert result.reason == 'exhausted'
    paper, = records
    assert paper.title == '^(176)Lu^(+) clock comparison at the 10^(-18) level via correlation spectroscopy.'
    assert paper.abstract == ('10^(18) | 10^(-18) | 10^(-19)\n'
                                       'CONTROL: In plain text, H_(2)O; x^(+2), SO_(4)^(2−).')


@pytest.mark.parametrize('query,month,keyword,status,retained', [
    ('phrase', '2010-04', '"publication echo"[tiab]', 'upstream_failure', 0),
    ('and_mar', '2010-03', 'publication[tiab] AND echo[tiab]', 'zero_matches', 0),
    ('and_apr', '2010-04', 'publication[tiab] AND echo[tiab]', 'exhausted', 1),
    ('partial', '2010-04', '"publication echo"[tiab] OR echo[tiab]', 'upstream_failure', 1),
])
def test_pubmed_phrase_warning_preserves_scope_and_verified_records(query, month, keyword, status, retained):
    from test_pubmed_discovery import article

    frozen = samples()['pubmed_queries']
    original = frozen['and_apr' if query == 'partial' else query]
    data = dict(original['esearchresult'], querykey='1', webenv='test')
    if query == 'partial':
        data['warninglist'] = frozen['phrase']['esearchresult']['warninglist']

    def respond(request):
        if request.url.path.endswith('/esearch.fcgi'):
            term = request.url.params['term']
            assert term.startswith(f'({keyword}) AND (1386-5056[ISSN])')
            assert term.endswith('[dp])')
            return httpx.Response(200, json={'esearchresult': data})
        return httpx.Response(200, text='<PubmedArticleSet>' + article('20153685', '1386-5056') + '</PubmedArticleSet>')

    result, rows = replay('pubmed', '1386-5056', keyword, month, respond)
    assert result.reason == status
    assert len(rows) == retained
    assert bool(result.detail) == (status == 'upstream_failure')


@pytest.mark.parametrize('timed_out,has_hit,status', [
    (True, False, 'provider_limit'), (True, True, 'provider_limit'),
    (False, False, 'zero_matches'), (False, True, 'exhausted'),
])
def test_openalex_timeout_preserves_verified_hits(timed_out, has_hit, status):
    from test_openalex_discovery_many import work

    def respond(request):
        return httpx.Response(200, json={'meta': {'count': int(has_hit), 'timed_out': timed_out},
                                        'results': [work(1)] if has_hit else []})

    result, rows = replay('openalex', '0006-341X', 'causal', '2026-10', respond)
    assert result.reason == status
    assert result.matched_total == (None if timed_out else int(has_hit))
    assert len(rows) == int(has_hit)
    assert bool(result.detail) == timed_out
