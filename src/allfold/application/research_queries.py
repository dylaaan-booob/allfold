"""Native query contracts and the Provider capabilities exposed by Research Search."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from allfold.identifiers import normalize_journal_issn

NativeExpression = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16_384)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1_024)]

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
        'access': 'Choose a saved Web of Science Service. Open a Manual Service with Visit or prepare CARSI access. Some searches need login in Browser.',
        'reference': 'https://webofscience.zendesk.com/hc/en-us/articles/26916347018257-Web-of-Science-Core-Collection-Advanced-Search-Field-Tags',
    },
}


class KeywordSearch(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    query_type: Literal['keyword']
    provider: Literal['openalex', 'pubmed', 'wos']
    expression: NativeExpression
    issns: tuple[Identifier, ...] | None = None
    from_date: date | None = None
    to_date: date | None = None
    limit: int | None = Field(default=None, strict=True, gt=0)
    service_id: Identifier | None = None

    @field_validator('issns')
    @classmethod
    def normalize_issns(cls, values):
        if values is None:
            return None
        return tuple(sorted({normalize_journal_issn(value) for value in values}))

    @model_validator(mode='after')
    def validate_range(self):
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValueError('from_date must be on or before to_date')
        if (self.provider == 'wos') != (self.service_id is not None):
            raise ValueError('Supply a saved Web of Science service_id for WoS keyword search')
        return self


class ExactSearch(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    query_type: Literal['exact']
    provider: Literal['openalex', 'pubmed', 'crossref', 'europe_pmc', 'arxiv', 'biorxiv', 'medrxiv']
    namespace: Identifier
    identifiers: tuple[Identifier, ...] = Field(min_length=1)

    @model_validator(mode='after')
    def validate_identifiers(self):
        from allfold.application.provider_search import validate_exact_identifier

        for value in self.identifiers:
            validate_exact_identifier(self.provider, self.namespace, value)
        return self


SearchQuery = Annotated[KeywordSearch | ExactSearch, Field(discriminator='query_type')]


@dataclass(frozen=True)
class SearchPlan:
    facts: dict
    scope: dict
    issns: tuple[str, ...] = ()
    wos_expression: str | None = None


def prepare_search(query: KeywordSearch | ExactSearch, saved) -> SearchPlan:
    facts = query.model_dump(mode='json', exclude_none=True)
    if isinstance(query, ExactSearch):
        from allfold.application.provider_search import validate_exact_identifier

        facts['identifiers'] = list(dict.fromkeys(
            validate_exact_identifier(query.provider, query.namespace, value) for value in query.identifiers))
        return SearchPlan(facts, {'providers': (query.provider,)})

    followed = {issn for journal in saved.journals for issn in journal.identifiers}
    issns = tuple(sorted(followed if query.issns is None else followed.intersection(query.issns)))
    if query.issns is not None:
        facts['requested_issns'] = query.issns
    facts['issns'] = issns
    facts['limit'] = query.limit
    facts['publication_date_basis'] = _KEYWORD_PROVIDERS[query.provider]['publication_date']
    if query.provider == 'openalex':
        facts['corpus'] = _KEYWORD_PROVIDERS['openalex']['corpus']
    if query.provider == 'pubmed':
        from allfold.application.provider_search import validate_pubmed_expression
        expression = validate_pubmed_expression(query.expression)
        if expression != query.expression:
            facts['effective_expression'] = expression
    if query.provider != 'wos':
        return SearchPlan(facts, {'providers': (query.provider,)}, issns)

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
        'keyword_scope': ('Followed Library ISSNs are required. The optional issns list intersects them. '
                          'An empty intersection makes no Provider request. Dates narrow the native query.'),
        'keyword_acquisition': ('Omit limit to retrieve all accessible matches. A positive integer limits '
                                'actual Provider records across requests. Split queries need not have a global rank.'),
        'exact_acquisition': 'Supply identifiers from one supported namespace. Followed ISSNs and keyword limit are inapplicable.',
        'wos_services': [{'id': service.id, 'name': service.name, 'access_method': service.access_method}
                         for service in saved.services if service.name == 'Web of Science'] if saved else [],
    }
