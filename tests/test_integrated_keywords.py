"""Native Keyword Search keeps the application's constraints independent."""

from datetime import date

import httpx
import pytest

from allfold.application.provider_search import keyword_search, validate_pubmed_expression
from allfold.providers.integrated import DiscoveryClient
from allfold.providers.provider_http import DiscoveryError


def test_pubmed_native_boolean_and_fields_are_intersected_with_followed_issns():
    terms = []

    def respond(request):
        terms.append(request.url.params["term"])
        return httpx.Response(200, json={"esearchresult": {"count": "0", "idlist": []}})

    with DiscoveryClient("pubmed", transport=httpx.MockTransport(respond), interval=0) as client:
        result = keyword_search(client, expression='(cohorts[MeSH Terms] OR "causal inference"[tiab]) NOT mice[tiab]',
                                issns=("0006-341X", "0090-5364"), start=date(2026, 1, 1),
                                end=date(2026, 1, 31), limit=1, batch=lambda *_: pytest.fail("unexpected hit"))

    assert terms == [
        '((cohorts[MeSH Terms] OR "causal inference"[tiab]) NOT mice[tiab])'
        ' AND (0006-341X[ISSN] OR 0090-5364[ISSN]) AND (2026/01/01:2026/01/31[dp])'
    ]
    assert (result.reason, result.matched_total) == ("zero_matches", 0)


@pytest.mark.parametrize("expression", [
    "title) OR (unscoped", "title） OR （unscoped", '(title OR "unknown', "title[tiab",
    'title[field)" OR (all]', 'title OR #42', r'title\" OR unrelated',
])
def test_pubmed_rejects_native_text_that_could_change_scope_before_dispatch(expression):
    with pytest.raises(DiscoveryError):
        validate_pubmed_expression(expression)


@pytest.mark.parametrize("provider", ["openalex", "pubmed"])
def test_empty_followed_scope_has_zero_matches_without_network(provider):
    def forbidden(_request):
        pytest.fail("empty scope dispatched a Provider request")

    with DiscoveryClient(provider, transport=httpx.MockTransport(forbidden), interval=0) as client:
        result = keyword_search(client, expression="causal", issns=(), start=None, end=None, limit=None,
                                batch=lambda *_: pytest.fail("unexpected batch"))

    assert (result.reason, result.matched_total) == ("zero_matches", 0)
