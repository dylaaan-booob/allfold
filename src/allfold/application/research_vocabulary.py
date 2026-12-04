"""Bounded public vocabulary reads with authority-specific identity binding."""

import math
import re
from urllib.parse import quote

from allfold.providers.provider_http import DiscoveryError, ProviderHTTPError


_MADS = 'http://www.loc.gov/mads/rdf/v1#'
_SKOS = 'http://www.w3.org/2004/02/skos/core#'
_LCSH_SCHEME = 'http://id.loc.gov/authorities/subjects'
_URI_PREFIXES = {
    ('openalex', 'keyword'): r'(?:(?:https?://openalex\.org/)?keywords/)?',
    ('openalex', 'topic'): r'(?:https?://openalex\.org/)?',
    ('mesh', 'descriptor'): r'(?:https?://id\.nlm\.nih\.gov/mesh/)?',
    ('lcsh', 'subject'): r'(?:https?://id\.loc\.gov/authorities/subjects/)?',
}
_ID_PATTERNS = {'keyword': r'[a-z0-9][a-z0-9-]{0,199}', 'topic': r'T[0-9]+',
                'descriptor': r'D(?:[0-9]{6}|[0-9]{9})', 'subject': r's[hj][0-9]{8,10}'}


def concept_identifier(provider, vocabulary, value):
    pattern = _URI_PREFIXES.get((provider, vocabulary))
    match = re.fullmatch(pattern + f'({_ID_PATTERNS[vocabulary]})', value, re.I) if pattern and isinstance(value, str) else None
    if not match:
        raise ValueError('Invalid identifier for the selected vocabulary')
    identifier = match[1]
    return identifier.upper() if vocabulary in {'topic', 'descriptor'} else identifier.lower()


def _text(value):
    return (value.strip()[:2048] or None) if isinstance(value, str) else None


def _items(value):
    return value if isinstance(value, list) else [value] if value is not None else []


def _values(values, field):
    return [value for item in _items(values) if isinstance(item, dict) and (value := _text(item.get(field)))]


def _strings(value):
    return [entry for item in _items(value) if (entry := _text(item))][:25]


def _term(provider, vocabulary, uri, label, **details):
    term_id = concept_identifier(provider, vocabulary, uri)
    if not _text(label):
        raise DiscoveryError('Vocabulary result lacks a label')
    return {'database': {'openalex': 'OpenAlex', 'mesh': 'MeSH', 'lcsh': 'LCSH'}[provider],
            'vocabulary': vocabulary, 'term_id': term_id, 'label': _text(label), 'uri': uri, **details}


def _openalex_term(client, query, term_id):
    entity = query.vocabulary + 's'
    if term_id is None:
        data = client.request(f'/autocomplete/{entity}', {'q': query.prefix})
        rows = data.get('results')
        if not isinstance(rows, list):
            raise DiscoveryError('OpenAlex: invalid autocomplete response')
        return rows
    item = _detail(client, f'/{entity}/{quote(term_id, safe="")}')
    return [item] if item is not None else []


def _openalex_results(client, query, term_id):
    rows = _openalex_term(client, query, term_id)
    return [_term('openalex', query.vocabulary, item.get('id'), item.get('display_name'),
                  description=_text(item.get('description') or item.get('hint')),
                  aliases=_strings(item.get('display_name_alternatives') or item.get('legacy_keywords')),
                  keywords=_openalex_aboutness(item.get('keywords'), 'keyword'),
                  related_topics=_openalex_aboutness(item.get('topics'), 'topic'),
                  hierarchy={key: {'id': _text(row.get('id')), 'label': _text(row.get('display_name'))}
                             for key in ('domain', 'field', 'subfield') if isinstance(row := item.get(key), dict)})
            for item in rows[:query.limit] if isinstance(item, dict)]


def _openalex_aboutness(items, vocabulary):
    rows = []
    for item in _items(items)[:25]:
        if not isinstance(item, dict) or not _text(item.get('display_name')):
            continue
        try:
            concept_identifier('openalex', vocabulary, item.get('id'))
        except ValueError:
            continue
        row = {'id': item['id'], 'label': _text(item['display_name'])}
        score = item.get('score')
        if type(score) in {int, float} and 0 <= score <= 1 and math.isfinite(score):
            row['score'] = score
        rows.append(row)
    return rows


def _mesh_results(client, query, term_id):
    if term_id is None:
        rows = client.request('/lookup/descriptor', {'label': query.prefix, 'match': 'startswith', 'limit': query.limit},
                              response_format='json_array')
        return [_term('mesh', 'descriptor', item.get('resource'), item.get('label'))
                for item in rows[:query.limit] if isinstance(item, dict)]
    item = _detail(client, f'/{term_id}.json')
    if item is None:
        return []
    labels = _values(item.get('label'), '@value')
    if not labels or concept_identifier('mesh', 'descriptor', item.get('@id')) != term_id:
        raise DiscoveryError('MeSH: invalid Descriptor response')
    details = client.request('/lookup/details', {'descriptor': term_id})
    if concept_identifier('mesh', 'descriptor', details.get('descriptor')) != term_id:
        raise DiscoveryError('MeSH: details do not match the requested Descriptor')
    terms = _mesh_links(details.get('terms'))
    return [_term('mesh', 'descriptor', item.get('@id'), labels[0],
                  tree_numbers=_strings(item.get('treeNumber')), scope_note=_mesh_scope_note(client, item),
                  broader=_strings(item.get('broaderDescriptor')), narrower=_strings(item.get('narrowerDescriptor')),
                  aliases=[entry['label'] for entry in terms if not entry.get('preferred')], terms=terms,
                  qualifiers=_mesh_links(details.get('qualifiers')), related=_mesh_links(details.get('seealso')))]


def _mesh_links(items):
    rows = []
    for item in _items(items)[:50]:
        if (not isinstance(item, dict) or not _text(item.get('label')) or not isinstance(item.get('resource'), str)
                or not re.fullmatch(r'https?://id\.nlm\.nih\.gov/mesh/[A-Z][0-9]{6,9}', item['resource'])):
            continue
        row = {'id': item['resource'], 'label': _text(item['label'])}
        if type(item.get('preferred')) is bool:
            row['preferred'] = item['preferred']
        rows.append(row)
    return rows


def _mesh_scope_note(client, descriptor):
    uri = descriptor.get('preferredConcept')
    match = re.fullmatch(r'https?://id\.nlm\.nih\.gov/mesh/(M(?:[0-9]{7}|[0-9]{9}))', uri) if isinstance(uri, str) else None
    if match is None:
        return None
    item = _detail(client, f'/{match[1]}.json')
    if item is None:
        return None
    expected = {f'{protocol}://id.nlm.nih.gov/mesh/{match[1]}' for protocol in ('http', 'https')}
    if item.get('@id') not in expected:
        raise DiscoveryError('MeSH: preferred Concept does not match the Descriptor')
    notes = _values(item.get('scopeNote'), '@value')
    return notes[0] if notes else _text(item.get('scopeNote'))


def _detail(client, path, *, response_format='json'):
    try:
        return client.request(path, {}, response_format=response_format)
    except ProviderHTTPError as error:
        if error.status == 404:
            return None
        raise


def _lcsh_results(client, query, term_id):
    if term_id is None:
        data = client.request('/authorities/subjects/suggest2/', {
            'q': query.prefix, 'searchtype': 'leftanchored', 'count': query.limit,
            'memberOf': _LCSH_SCHEME + '/collection_LCSHAuthorizedHeadings',
        })
        rows = data.get('hits')
        if not isinstance(rows, list):
            raise DiscoveryError('LCSH: invalid subject suggestion response')
        return [_term('lcsh', 'subject', item.get('uri'), item.get('aLabel'),
                      aliases=_strings(item.get('vLabel')))
                for item in rows[:query.limit] if isinstance(item, dict) and item.get('aLabel')]
    graph = _detail(client, f'/authorities/subjects/{term_id}.jsonld', response_format='json_array')
    if graph is None:
        return []
    nodes = {value: item for item in graph if isinstance(item, dict) and isinstance(value := item.get('@id'), str)}
    for prefix in ('http', 'https'):
        uri = f'{prefix}://id.loc.gov/authorities/subjects/{term_id}'
        item = nodes.get(uri)
        if item is not None:
            break
    else:
        raise DiscoveryError('LCSH: response does not contain the requested Subject')
    labels = _values(item.get(_MADS + 'authoritativeLabel'), '@value')
    if not labels:
        raise DiscoveryError('LCSH: response lacks an authorized Subject label')
    variant_ids = _values(item.get(_MADS + 'hasVariant'), '@id')
    aliases = [label for variant_id in variant_ids
               for label in _values(nodes.get(variant_id, {}).get(_MADS + 'variantLabel'), '@value')]
    related = (*_values(item.get(_MADS + 'hasRelatedAuthority'), '@id'),
               *_values(item.get(_MADS + 'hasReciprocalAuthority'), '@id'))
    return [_term('lcsh', 'subject', uri, labels[0], aliases=aliases[:25],
                  broader=_values(item.get(_MADS + 'hasBroaderAuthority'), '@id')[:25],
                  narrower=_values(item.get(_MADS + 'hasNarrowerAuthority'), '@id')[:25],
                  related=list(dict.fromkeys(related))[:25],
                  definitions=_values(item.get(_SKOS + 'definition'), '@value')[:5],
                  scope_notes=_values(item.get(_SKOS + 'scopeNote'), '@value')[:5])]


_LOOKUP = {'openalex': _openalex_results, 'mesh': _mesh_results, 'lcsh': _lcsh_results}


def concept_lookup(client, query):
    term_id = (concept_identifier(query.provider, query.vocabulary, query.identifier)
               if query.identifier is not None else None)
    items = _LOOKUP[query.provider](client, query, term_id)
    if term_id is not None and any(item['term_id'] != term_id for item in items):
        raise DiscoveryError('Vocabulary response does not match the requested identifier')
    return {'reason': 'exhausted' if items else 'zero_matches', 'items': items}
