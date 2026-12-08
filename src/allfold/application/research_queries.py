"""Native query contracts and the Provider capabilities exposed by Research Search."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from allfold.config import configured_journal_issns
from allfold.identifiers import normalize_external_id, normalize_journal_issn, normalize_openalex_source_id

NativeExpression = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16_384)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1_024)]
GroupBy = Annotated[str, StringConstraints(pattern=r'^[a-z][a-z0-9_.]{0,99}(?::include_unknown)?$')]
OpenAlexSort = Annotated[str, StringConstraints(
    max_length=250, pattern=r'^[a-z][a-z0-9_.]*(?::(?:asc|desc))?(?:,[a-z][a-z0-9_.]*(?::(?:asc|desc))?){0,4}$')]
_PREPRINT_ONLY = {'arxiv', 'biorxiv', 'medrxiv'}

_KEYWORD_PROVIDERS = {
    'openalex': {
        'expression': 'OpenAlex Works search syntax. Wildcards use the native exact search variant.',
        'publication_date': 'OpenAlex publication_date',
        'corpus': 'core',
        'access': 'OpenAlex cursor availability, credentials and upstream request budget apply.',
        'reference': 'https://help.openalex.org/api/searching/',
    },
    'pubmed': {
        'expression': 'PubMed native terms, phrases, Boolean operators and field tags, including MeSH.',
        'publication_date': 'PubMed publication date [dp]',
        'access': 'ESearch result windows, EFetch and date partitioning apply.',
        'reference': 'https://pubmed.ncbi.nlm.nih.gov/help/',
    },
    'wos': {
        'expression': 'Web of Science Core Collection Advanced Search field tags and Boolean operators.',
        'publication_date': 'Web of Science DOP (supply both date endpoints)',
        'access': 'Choose a saved Web of Science Service. Allfold uses its saved access route. Some searches need sign-in or verification in Browser.',
        'reference': 'https://webofscience.zendesk.com/hc/en-us/articles/26916347018257-Web-of-Science-Core-Collection-Advanced-Search-Field-Tags',
    },
    'europe_pmc': {
        'expression': 'Europe PMC native Boolean and field syntax. Select preprint scope for SRC:PPR.',
        'publication_date': 'Europe PMC FIRST_PDATE',
        'reference': 'https://www.ebi.ac.uk/EuropePMC/webservices/restfulwebservice',
    },
    'arxiv': {
        'expression': 'arXiv native Boolean and field syntax or a native Category or submitted date bound.',
        'publication_date': 'arXiv submittedDate',
        'reference': 'https://info.arxiv.org/help/api/user-manual.html',
    },
    'biorxiv': {
        'expression': 'Specify a posted-date interval and optional native Category.',
        'publication_date': 'bioRxiv posting date', 'reference': 'https://api.biorxiv.org/',
    },
    'medrxiv': {
        'expression': 'Specify a posted-date interval and optional native Category.',
        'publication_date': 'medRxiv posting date', 'reference': 'https://api.biorxiv.org/',
    },
}

RELATION_NAMESPACES = {
    'citation': {'openalex': ('openalex', 'doi'), 'pubmed': ('pmid',),
                 'europe_pmc': ('europe_pmc', 'pmid'), 'opencitations': ('doi', 'pmid', 'omid')},
    'related': {'openalex': ('openalex', 'doi'), 'pubmed': ('pmid',)},
}

CONCEPT_VOCABULARIES = {'openalex': ('keyword', 'topic'), 'mesh': ('descriptor',), 'lcsh': ('subject',)}


class KeywordSearch(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    query_type: Literal['keyword']
    provider: Literal['openalex', 'pubmed', 'wos', 'europe_pmc', 'arxiv', 'biorxiv', 'medrxiv']
    expression: NativeExpression | None = None
    scope: Literal['journal', 'preprint', 'conference'] | None = None
    result: Literal['records', 'count', 'group_by'] = 'records'
    group_by: GroupBy | None = None
    aggregate_limit: int | None = Field(default=None, strict=True, ge=1, le=100)
    keyword_ids: tuple[Identifier, ...] = ()
    topic_ids: tuple[Identifier, ...] = ()
    primary_topic_ids: tuple[Identifier, ...] = ()
    sort: OpenAlexSort | None = None
    category: Identifier | None = None
    sort_by: Literal['relevance', 'lastUpdatedDate', 'submittedDate'] | None = None
    sort_order: Literal['ascending', 'descending'] | None = None
    issns: tuple[Identifier, ...] | None = None
    source_ids: tuple[Identifier, ...] = ()
    from_date: date | None = None
    to_date: date | None = None
    limit: int | None = Field(default=None, strict=True, gt=0)
    service_id: Identifier | None = None

    @property
    def effective_scope(self):
        return self.scope or ('preprint' if self.provider in _PREPRINT_ONLY else 'journal')

    @field_validator('keyword_ids', 'topic_ids', 'primary_topic_ids')
    @classmethod
    def normalize_term_ids(cls, values, info):
        from allfold.application.research_vocabulary import concept_identifier

        vocabulary = 'keyword' if info.field_name == 'keyword_ids' else 'topic'
        return tuple(dict.fromkeys(concept_identifier('openalex', vocabulary, value) for value in values))

    @field_validator('issns')
    @classmethod
    def normalize_issns(cls, values):
        if values is None:
            return None
        return tuple(sorted({normalize_journal_issn(value) for value in values}))

    @field_validator('source_ids')
    @classmethod
    def normalize_conference_sources(cls, values):
        ids = tuple(normalize_openalex_source_id(value.removeprefix('openalex:')) for value in values)
        if None in ids:
            raise ValueError('Supply OpenAlex Source IDs')
        return tuple(sorted(set(ids)))

    @model_validator(mode='after')
    def validate_range(self):
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValueError('from_date must be on or before to_date')
        if (self.provider == 'wos') != (self.service_id is not None):
            raise ValueError('Supply a saved Web of Science service_id for WoS keyword search')
        if self.effective_scope == 'preprint' and self.provider in {'pubmed', 'wos'}:
            raise ValueError('The selected Provider requires journal scope')
        if self.effective_scope == 'journal' and self.provider in _PREPRINT_ONLY:
            raise ValueError('The selected Provider requires preprint scope')
        if self.effective_scope != 'journal' and self.issns is not None:
            raise ValueError('ISSNs apply only to journal scope')
        if self.effective_scope == 'conference':
            if self.provider != 'openalex' or not self.source_ids:
                raise ValueError('Conference scope requires OpenAlex and explicit conference Source IDs')
        elif self.source_ids:
            raise ValueError('Source IDs apply only to conference scope')
        terms = self.keyword_ids or self.topic_ids or self.primary_topic_ids
        if self.provider != 'openalex' and (terms or self.sort or self.result != 'records'):
            raise ValueError('OpenAlex term filters, sort and aggregation require OpenAlex')
        if (self.result == 'group_by') != (self.group_by is not None):
            raise ValueError('group_by is required for a Group By query')
        if self.aggregate_limit is not None and self.result != 'group_by':
            raise ValueError('aggregate_limit applies only to Group By')
        if self.result != 'records' and (self.limit is not None or self.sort is not None):
            raise ValueError('Record limit and record sort apply only to records')
        if self.sort and 'relevance_score' in self.sort and not self.expression:
            raise ValueError('OpenAlex relevance sort requires an expression')
        if self.category is not None and self.provider not in _PREPRINT_ONLY:
            raise ValueError('category applies to arXiv, bioRxiv and medRxiv')
        if self.provider != 'arxiv' and (self.sort_by is not None or self.sort_order is not None):
            raise ValueError('sort_by and sort_order apply only to arXiv')
        if self.provider in {'biorxiv', 'medrxiv'}:
            if not self.from_date or not self.to_date or self.expression is not None:
                raise ValueError('bioRxiv and medRxiv require both date endpoints and accept no expression')
        elif not self.expression:
            openalex_scope = self.provider == 'openalex' and (self.effective_scope != 'journal' or self.issns is not None)
            if (self.provider in {'pubmed', 'wos'}
                    or not (terms or self.from_date or self.to_date or self.category or openalex_scope)):
                raise ValueError('Supply a native expression or supported term, date or Category filter')
        return self


class ExactSearch(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    query_type: Literal['exact']
    provider: Literal['openalex', 'pubmed', 'crossref', 'europe_pmc', 'arxiv', 'biorxiv', 'medrxiv', 'pmlr']
    namespace: Identifier
    identifiers: tuple[Identifier, ...] = Field(min_length=1)

    @model_validator(mode='after')
    def validate_identifiers(self):
        from allfold.application.provider_search import validate_exact_identifier

        for value in self.identifiers:
            validate_exact_identifier(self.provider, self.namespace, value)
        return self


class ConceptSearch(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    query_type: Literal['concept']
    provider: Literal['openalex', 'mesh', 'lcsh']
    vocabulary: Literal['keyword', 'topic', 'descriptor', 'subject']
    prefix: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    identifier: Identifier | None = None
    limit: int = Field(default=10, strict=True, ge=1)

    @model_validator(mode='after')
    def validate_lookup(self):
        from allfold.application.research_vocabulary import concept_identifier

        if self.vocabulary not in CONCEPT_VOCABULARIES[self.provider]:
            raise ValueError('The selected vocabulary does not belong to this Provider')
        if (self.prefix is None) == (self.identifier is None):
            raise ValueError('Supply exactly one concept prefix or identifier')
        if self.identifier is not None:
            concept_identifier(self.provider, self.vocabulary, self.identifier)
        if self.prefix is not None and not self.prefix.isprintable():
            raise ValueError('Invalid concept prefix')
        return self


class RelationSearch(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    query_type: Literal['citation', 'related']
    provider: Literal['openalex', 'pubmed', 'europe_pmc', 'opencitations']
    namespace: Identifier
    identifier: Identifier
    direction: Literal['references', 'citations', 'raw_references'] | None = None
    limit: int | None = Field(default=None, strict=True, gt=0)

    @property
    def seed(self):
        if self.namespace == 'omid':
            value = self.identifier.removeprefix('omid:')
            if not re.fullmatch(r'br/[0-9]+', value):
                raise ValueError('Supply an OpenCitations OMID bibliographic resource identifier')
            return value
        if self.provider == 'openalex' or (self.provider, self.namespace) == ('europe_pmc', 'europe_pmc'):
            from allfold.application.provider_search import validate_exact_identifier
            return validate_exact_identifier(self.provider, self.namespace, self.identifier)
        value = normalize_external_id(self.namespace, self.identifier)
        if not value or not value.isprintable():
            raise ValueError('Invalid relation seed identifier')
        return value

    @model_validator(mode='after')
    def validate_relation(self):
        if self.namespace not in RELATION_NAMESPACES[self.query_type].get(self.provider, ()):
            raise ValueError('The selected Provider does not support this relation seed namespace')
        if (self.direction is not None) != (self.query_type == 'citation'):
            raise ValueError('Supply direction for a Citation query')
        if self.direction == 'raw_references' and self.provider != 'openalex':
            raise ValueError('The selected Provider does not support raw references')
        self.seed
        return self


SearchQuery = Annotated[KeywordSearch | ExactSearch | ConceptSearch | RelationSearch, Field(discriminator='query_type')]


def is_short_search(query: SearchQuery) -> bool:
    return isinstance(query, ConceptSearch) or isinstance(query, KeywordSearch) and query.result != 'records'


@dataclass(frozen=True)
class SearchPlan:
    facts: dict
    scope: dict
    issns: tuple[str, ...] = ()
    wos_expression: str | None = None
    journal_issn_groups: tuple[tuple[str, ...], ...] = ()


def prepare_search(query: SearchQuery, saved) -> SearchPlan:
    facts = query.model_dump(mode='json', exclude_none=True, exclude_defaults=True)
    facts['provider'] = query.provider
    facts['query_type'] = query.query_type
    if isinstance(query, ExactSearch):
        from allfold.application.conference_evidence import OPENALEX_PUBLICATION_PROVIDERS
        from allfold.application.provider_search import validate_exact_identifier

        facts['identifiers'] = list(dict.fromkeys(
            validate_exact_identifier(query.provider, query.namespace, value) for value in query.identifiers))
        providers = (OPENALEX_PUBLICATION_PROVIDERS if (query.provider, query.namespace) == ('openalex', 'openalex')
                     else (query.provider,))
        return SearchPlan(facts, {'providers': providers})

    if isinstance(query, RelationSearch):
        facts['identifier'] = query.seed
        return SearchPlan(facts, {'providers': (query.provider,)})

    if isinstance(query, ConceptSearch):
        from allfold.application.research_vocabulary import concept_identifier
        if query.identifier is not None:
            facts['identifier'] = concept_identifier(query.provider, query.vocabulary, query.identifier)
        facts['limit'] = query.limit
        return SearchPlan(facts, {'providers': (query.provider,)})

    facts['scope'] = query.effective_scope
    facts['result'] = query.result
    facts['limit'] = query.limit
    if query.result == 'group_by':
        facts['aggregate_limit'] = query.aggregate_limit or 25
    facts['publication_date_basis'] = _KEYWORD_PROVIDERS[query.provider]['publication_date']
    if query.provider == 'openalex':
        facts['corpus'] = _KEYWORD_PROVIDERS['openalex']['corpus']
    if query.effective_scope == 'preprint':
        return SearchPlan(facts, {'providers': (query.provider,)})
    if query.effective_scope == 'conference':
        configured = {source.identity.source_id for source in saved.sources if source.source_type == 'conference'}
        if not configured.issuperset(query.source_ids):
            raise ValueError('Choose conference Sources configured in Library')
        return SearchPlan(facts, {'providers': (query.provider,)})

    issns = (tuple(sorted(configured_journal_issns(saved.journals)))
             if query.issns is None else query.issns)
    if query.issns is not None:
        facts['requested_issns'] = query.issns
    facts['issns'] = issns
    if query.provider == 'pubmed':
        from allfold.application.provider_search import validate_pubmed_expression
        expression = validate_pubmed_expression(query.expression)
        if expression != query.expression:
            facts['effective_expression'] = expression
    if query.provider != 'wos':
        groups = ()
        if query.provider == 'openalex' and query.result != 'records':
            selected = set(issns)
            known = [numbers for journal in saved.journals
                     if (numbers := tuple(sorted(selected.intersection(journal.identifiers))))]
            unconfigured = selected.difference(*known)
            groups = tuple(sorted((*known, *((issn,) for issn in unconfigured))))
        return SearchPlan(facts, {'providers': (query.provider,)}, issns, journal_issn_groups=groups)

    service = next((item for item in saved.services if item.id == query.service_id
                    and item.name == 'Web of Science'), None)
    if issns and service is None:
        raise ValueError('Choose a saved Web of Science Service')
    expression = None
    scope = {}
    if service is not None:
        scope = {'service_ids': (service.id,), 'browser': True, 'authentication': service.access_method == 'carsi'}
    if issns:
        from allfold.providers.wos import build_native_query
        expression = build_native_query(query.expression, issns, query.from_date, query.to_date)
        facts['effective_expression'] = expression
    return SearchPlan(facts, scope, issns, expression)


def provider_query_guide(saved) -> dict:
    from allfold.application.provider_search import EXACT_NAMESPACES

    return {
        'keyword': _KEYWORD_PROVIDERS,
        'exact': {provider: sorted(namespaces) for provider, namespaces in EXACT_NAMESPACES.items()},
        'concept': {'providers': CONCEPT_VOCABULARIES, 'lookup': 'Supply a vocabulary and one prefix or identifier.',
                    'limit': 'The requested prefix result count defaults to 10. Each vocabulary applies its native capabilities.'},
        'citation': {'seed_namespaces': RELATION_NAMESPACES['citation'],
                     'directions': {'openalex': ('references', 'citations', 'raw_references'),
                                    'pubmed': ('references', 'citations'), 'europe_pmc': ('references', 'citations'),
                                    'opencitations': ('references', 'citations')}},
        'related': {'seed_namespaces': RELATION_NAMESPACES['related']},
        'keyword_scope': ('Journal scope defaults to the configured Library ISSNs when issns is omitted. '
                          'Supply issns to use a temporary range, including identifiers outside Library. '
                          'An empty list makes no Provider request. OpenAlex and Europe PMC also have preprint '
                          'scope. arXiv, bioRxiv and medRxiv default to preprint scope and accept category. '
                          'For OpenAlex conference scope, supply source_ids from configured_sources.'),
        'openalex_keyword': {
            'filters': {'keyword_ids': 'keywords.id', 'topic_ids': 'topics.id', 'primary_topic_ids': 'primary_topic.id',
                        'source_ids': 'locations.source.id (conference scope)'},
            'filter_logic': 'IDs in one list are ORed. Different filters and any expression are ANDed.',
            'results': ('records', 'count', 'group_by'), 'corpus': 'core',
            'group_by': 'Supply one native field and an optional aggregate_limit from 1 to 100, default 25.',
            'sort': 'Use the native sort value for records. Split ISSN queries have no guaranteed global order.',
        },
        'keyword_acquisition': ('Omit limit to retrieve all accessible matches. A positive integer limits '
                                'records across requests. A fixed bioRxiv or medRxiv page can contain more raw '
                                'records than the caller requested. Split queries have no guaranteed global order.'),
        'exact_acquisition': 'Supply identifiers from one supported namespace. Journal scope and keyword limit are inapplicable.',
        'relation_acquisition': ('Supply one native identifier as the seed. Citation and Related queries return a search_id. '
                                 'Read relation_facts for unresolved identities and raw reference lines retained '
                                 'for that Search in this Repository session. '
                                 'OpenCitations Index responses contain relationship identifiers only.'),
        'wos_services': [{'id': service.id, 'name': service.name, 'access_method': service.access_method}
                         for service in saved.services if service.name == 'Web of Science'] if saved else [],
    }
