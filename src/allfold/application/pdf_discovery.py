"""Download discovery reads under the captured Paper and access operation."""
from concurrent.futures import Future
from contextlib import ExitStack
from dataclasses import replace
import re
import time
from urllib.parse import unquote, urlsplit

from allfold.application.browser_services import browser_workspace_identity
from allfold.application.dynamic_dispatch import SettledFuture
from allfold.identifiers import native_preprint_location, native_rxiv_doi, normalize_external_id, valid_doi
from allfold.integrations.openalex_credentials import OpenAlexCredentialError
from allfold.pdf_discovery import PdfSourceReadError
from allfold.pdf_facts import discovery_target_matches, hosted_preprint_url, openalex_preprint_links
from allfold.pdf_rules import ARTICLE_TYPES, PdfTarget
from allfold.persistence.paper_repository import InvalidPaperState
from allfold.providers.provider_http import Cancelled
from allfold.source_identity import PreprintPlatform


def saved_pdf_target(paper):
    """Capture direct identity and only source evidence bound to that Paper."""
    direct = tuple((item.namespace, item.value) for item in paper.target_identities)
    primary = paper.primary_identity
    doi = primary.value if primary is not None and primary.namespace == 'doi' else None
    content_type = {'journal': 'journal-article', 'conference': 'conference-paper',
                    'preprint': 'preprint'}.get(paper.metadata.effective_publication_type, 'unknown')
    formal = content_type in ARTICLE_TYPES
    facts = tuple(fact for fact in paper.metadata.discovery_facts if discovery_target_matches(fact, direct)
        and not (formal and (fact.content_type == 'preprint' or hosted_preprint_url(fact.landing_url)))
        and not (doi and fact.target_doi and fact.target_doi != doi))
    source = paper.metadata.source_identity
    platform = source.platform if content_type == 'preprint' and isinstance(source, PreprintPlatform) else None
    publisher_url = next((link.url for fact in facts if doi and fact.source == 'crossref' and fact.target_doi == doi
                          for link in fact.links if link.kind == 'landing' and link.field == 'resource.primary.URL'
                          and not hosted_preprint_url(link.url)), None)
    target = PdfTarget(str(paper.id), doi=doi, platform=platform, content_type=content_type,
                       direct_identities=direct, publisher_url=publisher_url)
    if content_type == 'preprint':
        if platform is None and target.preprint_identity is None:
            dois = {identifier for value in target.direct_dois if (identifier := native_rxiv_doi(value))}
            platforms = {location.platform for fact in facts for link in openalex_preprint_links(fact)
                if (location := native_preprint_location(link)) and location.identifier in dois}
            if len(platforms) == 1:
                target = replace(target, platform=platforms.pop())
        return replace(target, preprint_links=_saved_preprint_links(paper, target)), facts

    article = next((fact.landing_url for fact in facts if fact.source == 'document' and fact.landing_url), None)
    if article is None:
        article = next((link.url for fact in facts if fact.source == 'crossref' for link in fact.links
                        if link.kind == 'landing' and not (formal and hosted_preprint_url(link.url))), None)
    if article is None:
        article = next((fact.landing_url for fact in facts if fact.landing_url), None)
    if article and doi:
        spelling = re.search(r'10\.[0-9]{4,9}/.+', unquote(urlsplit(article).path))
        if spelling and valid_doi(spelling[0]) == doi:
            doi = spelling[0]
    return replace(target, doi=doi, article_url=article), facts


def _saved_preprint_links(paper, target):
    identity = target.preprint_identity
    if identity is None:
        return ()
    platform, identifier = identity
    links = {}
    for source in paper.metadata.sources:
        record = source.record_id if platform == 'arxiv' else source.record_id.split(':', 1)[0]
        if source.provider != platform or normalize_external_id(platform, record) != identifier:
            continue
        for url in (source.pdf_url, source.landing_url):
            if (location := native_preprint_location(url)) and location.identity == identity:
                links[url] = location.version or ''
    return tuple(sorted(links, key=lambda url: (len(links[url]), links[url]), reverse=True))


class PdfDiscoveryContext:
    """Read the original Paper under one captured access operation."""

    def __init__(self, reservation, repository):
        self.reservation, self.repository = reservation, repository
        self.registry = reservation.registry
        self.deadline = reservation.deadline
        self.workflow_id, self.task_id = reservation.workflow_id, reservation.task_id
        self.native = []
        self._oce_access = None

    def guard(self):
        self.registry._guard(self.reservation)

    def read_paper(self):
        self.guard()
        with self.registry.paper_gate():
            self.registry._require_live(self.reservation)
            current = self.registry._require_reservation(self.reservation, self.repository)
            return self.reservation.body_request.captured_paper or current

    def native_payload(self):
        self.guard()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('PDF discovery parent deadline expired')
        return self.reservation.authority.native_access().payload() | dict(
        workspace_identity=browser_workspace_identity(self.registry._identity[0]),
            paper_id=str(self.reservation.paper_id), deadline_ms=int((time.time() + remaining) * 1000))

    def execute_native(self, action, data, *, progress=None):
        if action != 'extract_paper_pdf_clues':
            raise ValueError('Read-only discovery only permits the fixed PDF clues action')
        self.guard()
        if self.registry.bridge is None:
            raise RuntimeError('No native bridge is available')
        self.registry._ensure_browser_owner(self.reservation)
        with self.registry.paper_gate():
            self.registry._require_live(self.reservation)
            future = self.registry.bridge.execute(action,
                dict(data) | {'workflow_id': self.workflow_id, 'task_id': self.task_id,
                    'parent_task_id': getattr(self.reservation, 'parent_task_id', None)}, progress)
            if not isinstance(future, Future):
                raise TypeError('Native discovery requires a real Future')
            self.native.append(future)
        protected = SettledFuture()
        def terminal(actual):
            try:
                protected.set_result(actual.result())
            except BaseException as error:
                protected.set_exception(error)
        future.add_done_callback(terminal)
        return protected

    def read_oce_access(self):
        """Only this captured retained target can grant the operation-local bit."""
        self.guard()
        binding = self.reservation.authority.native_access()
        if binding.service_id is None:
            return False
        if self._oce_access is None:
            value = self.execute_native('extract_paper_pdf_clues',
                self.native_payload() | {'reader_access_only': True}).result()
            self.guard()
            access = value.get('reader_access') if isinstance(value, dict) else None
            if (not isinstance(value, dict) or value.get('outcome') != 'retrieved' or value.get('diagnostic') or value.get('error')
                    or not isinstance(access, dict) or set(access) != {'oce'} or type(access['oce']) is not bool):
                raise PdfSourceReadError('Prepared reader capability was not verified')
            self._oce_access = access['oce']
        return self._oce_access

    def close_native(self):
        from allfold.application.workspace_registry import _CleanupUnconfirmed
        unconfirmed = False
        for future in self.native:
            try:
                value = future.result()  # A cancellation request never proves physical exit.
                self.registry.record_body_native_recovery(self.reservation, value)
                unconfirmed = unconfirmed or isinstance(value, dict) and value.get('resource_closed') is False
            except BaseException:
                unconfirmed = unconfirmed or future.cancelled()
        if unconfirmed:
            raise _CleanupUnconfirmed('Native resource settlement is unconfirmed')
        # Main's request terminal already follows its actual item/page cleanup.
        # Paper probes never borrow a retained page across native requests; the
        # extra WoS loan-release round trip has no resource to release here.


def query_captured_openalex(reservation, doi, http_options):
    """Settle only OpenAlex I/O if its original authority is revoked."""
    from allfold.application.workspace_registry import PaperAccessRevoked

    registry = reservation.registry
    try:
        authority = registry._authority(None, ('openalex',), inputs=reservation.inputs)
        with registry.access_operation(reservation, authority, browser=False) as operation:
            resources = ExitStack()
            options = dict(http_options or {})
            options['recovery_observer'] = lambda event, details: registry.record_body_provider_recovery(
                operation, event, details)
            try:
                _, openalex = resources.enter_context(registry.factory.open_pdf_discovery(
                    cancel_event=operation.cancel_event, request_guard=operation.guard,
                    deadline=operation.deadline, http_options=options,
                    openalex_key=authority.credential('openalex'),
                    limits=reservation.inputs.config.workflow.provider_http if reservation.inputs else None))
                return openalex.get_work_by_doi(doi)
            finally:
                try:
                    resources.close()
                except BaseException as error:
                    registry.fail_reservation(reservation, phase='discovery-client-cleanup', error=error)
    except (PaperAccessRevoked, Cancelled, InvalidPaperState, OpenAlexCredentialError):
        registry._guard(reservation)
        raise PdfSourceReadError('Optional PDF Provider is unavailable', diagnostic='provider-unavailable') from None
