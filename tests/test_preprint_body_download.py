from concurrent.futures import Future
from datetime import datetime, timezone

import pytest

from allfold.application.body_downloads import BodyDownloadService
from allfold.application.workspace_tasks import WorkspaceTaskHost
from allfold.models import ExternalIds, MetadataSource
from allfold.persistence.paper_repository import PaperMetadata, PaperRepository
from safety_config_helpers import monitor


class NativeStream:
    connected = True

    def __init__(self, workspace, response):
        self.workspace, self.response = workspace, response
        self.urls = []

    def execute(self, operation, payload, progress=None):
        assert operation == 'stream_paper_body'
        assert not {'service_id', 'service_entry', 'pdf_credential'} & payload.keys()
        self.urls.append(payload['url'])
        kind, resource = self.response(payload['url'])
        future = Future()
        if kind == 'redirect':
            value = dict(kind='redirect', response=dict(url=payload['url'], location=resource, status=302))
        elif kind == 'html':
            value = dict(kind='response', response=dict(url=payload['url'], body=resource, status=200,
                                                       content_type='text/html'))
        else:
            output = payload['output']
            body = b'%PDF-preprint'
            (self.workspace / output['temporary']).write_bytes(body)
            value = dict(kind='pdf', outcome='stream_complete', pdf_type=True, transfer_complete=True,
                size_bytes=len(body), output_file=output['file'], final_url=resource)
        future.set_result(value)
        return future


def download(tmp_path, direct_ids, metadata, response):
    config = monitor(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        topic = repository.create_workspace('Disposable topic')
        paper = repository.admit_paper(topic.id, direct_ids=direct_ids, metadata=metadata).paper
        assert repository.remove_membership(topic.id, paper.id)
    stream = NativeStream(workspace, response)
    host = WorkspaceTaskHost(config, bridge=stream)
    try:
        task = BodyDownloadService(host).start_material(paper.id, paper.repository_id, kind='body', operation='download')
        assert task.future.result(3).status == 'completed'
        with PaperRepository.open(workspace, read_only=True) as repository:
            saved = repository.get(paper.id)
        assert (workspace / saved.body.relative_path).read_bytes() == b'%PDF-preprint'
        return saved.material, stream.urls
    finally:
        host.shutdown()
        host.join()


@pytest.mark.parametrize(('use_saved_link', 'final_host', 'final_path', 'version'), [
    (True, 'arxiv.org', '/pdf/2401.12345v2.pdf', 'v2'),
    (True, 'arxiv.org', '/pdf/2401.12345v4', 'v4'),
    (True, 'export.arxiv.org', '/pdf/2401.12345v4', 'v4'),
    (True, 'arxiv.org', '/pdf/2401.12345', None),
    (False, 'arxiv.org', '/pdf/2401.12345', None),
])
def test_standalone_arxiv_body_records_only_the_settled_version(tmp_path, use_saved_link, final_host, final_path, version):
    advertised = 'https://arxiv.org/pdf/2401.12345v2.pdf'
    start = advertised if use_saved_link else 'https://arxiv.org/pdf/2401.12345'
    final = 'https://' + final_host + final_path
    redirect_reported = final_host != 'arxiv.org'
    sources = (MetadataSource(provider='arxiv', record_id='2401.12345v2',
        retrieved_at=datetime.now(timezone.utc), pdf_url=advertised, version='v2'),) if use_saved_link else ()

    def respond(url):
        assert url in {start, final}
        # Session follows same-origin redirects and reports the settled URL.
        return ('redirect', final) if redirect_reported and url == start else ('pdf', final)

    body, seen = download(tmp_path, ExternalIds(arxiv='2401.12345'),
        PaperMetadata(title='Native preprint', publication_type='preprint', abstract='Abstract', sources=sources),
        respond)
    assert seen == ([start, final] if redirect_reported else [start])
    assert body.source_version == version


def test_preprint_platform_identifies_a_paper_without_a_publication_type(tmp_path):
    from allfold.source_identity import PreprintPlatform

    def respond(url):
        assert url == 'https://arxiv.org/pdf/2401.12345'
        return 'pdf', url

    body, _ = download(tmp_path, ExternalIds(arxiv='2401.12345'),
        PaperMetadata(title='Native preprint', abstract='Abstract', source_identity=PreprintPlatform(platform='arxiv')),
        respond)
    assert body.source_version is None


@pytest.mark.parametrize('platform', ['biorxiv', 'medrxiv'])
def test_native_rxiv_landing_falls_back_to_the_current_pdf_without_service(tmp_path, platform):
    from allfold.providers.discovery_evidence import normalize_europe_pmc

    doi = '10.1101/2024.03.02.123456'
    index = normalize_europe_pmc({'source': 'PPR', 'id': 'PPR123', 'doi': doi, 'versionNumber': 2,
        'title': 'Native preprint', 'bookOrReportDetails': {'publisher': platform}}, None)
    landing = f'https://www.{platform}.org/content/{doi}'
    advertised, final = landing + '.full.pdf', landing + 'v4.full.pdf'

    def respond(url):
        if url == advertised:
            return 'redirect', landing
        if url == landing:
            return 'html', f'<html><head><meta name="citation_pdf_url" content="{final}"></head></html>'
        assert url == final
        return 'pdf', final

    body, seen = download(tmp_path, index.external_ids,
        PaperMetadata(title=index.title, publication_type=index.publication_type, source_identity=index.source_identity,
                      sources=(index.provenance,), abstract='Abstract'),
        respond)
    assert seen == [advertised, landing, final]
    assert body.source_version == 'v4'


def test_exact_openalex_work_uses_only_an_official_pdf_for_the_captured_preprint(tmp_path):
    from allfold.providers.discovery_evidence import normalize_openalex

    doi = '10.48550/arxiv.2401.12345'
    exact = 'https://arxiv.org/pdf/2401.12345v7'
    index = normalize_openalex({'id': 'https://openalex.org/W123', 'title': 'Native preprint',
        'type': 'preprint', 'doi': 'https://doi.org/' + doi,
        'primary_location': {'landing_page_url': 'https://arxiv.org/abs/2401.12345v7'},
        'best_oa_location': {'pdf_url': 'https://arxiv.org/pdf/2401.67890v4'},
        'locations': [{'pdf_url': 'https://publisher.example.org/associated.pdf'},
                      {'pdf_url': exact, 'version': 'submittedVersion'}]}, None)

    def respond(url):
        assert url == exact
        return 'pdf', url

    body, seen = download(tmp_path, index.external_ids,
        PaperMetadata(title=index.title, publication_type=index.publication_type, source_identity=index.source_identity,
                      discovery_facts=index.discovery_facts, abstract='Abstract'), respond)
    assert seen == [exact]
    assert body.source_version == 'v7'


@pytest.mark.parametrize('unbound_pdf', [
    'https://arxiv.org/pdf/2401.67890v2',
    'https://arxiv.org/abs/2401.12345v2',
    'https://publisher.example.org/formal.pdf',
])
def test_native_body_discards_a_transfer_that_did_not_reach_its_pdf_endpoint(tmp_path, unbound_pdf):
    original = 'https://arxiv.org/pdf/2401.12345v2'
    fallback = 'https://arxiv.org/pdf/2401.12345'
    source = MetadataSource(provider='arxiv', record_id='2401.12345v2', pdf_url=original,
                            retrieved_at=datetime.now(timezone.utc))

    def respond(url):
        assert url in {original, fallback}
        return 'pdf', unbound_pdf if url == original else fallback

    material, seen = download(tmp_path, ExternalIds(arxiv='2401.12345'),
        PaperMetadata(title='Native preprint', publication_type='preprint', sources=(source,), abstract='Abstract'),
        respond)
    assert seen == [original, fallback]
    assert material.reference.fallback_used and material.source_version is None


def test_formal_body_discards_a_transfer_that_reached_a_preprint(tmp_path):
    from allfold.models import ProviderRecordRef
    from allfold.pdf_facts import PdfCandidateFact, PdfDiscoveryFacts

    doi = '10.5555/canonical'
    original = 'https://publisher.example.org/article/canonical.pdf'
    fallback = 'https://repository.example.org/accepted.pdf'
    preprint = 'https://arxiv.org/pdf/2401.12345v2'
    facts = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
        observed_at=datetime.now(timezone.utc), target_doi=doi, candidates=tuple(
            PdfCandidateFact(stage='P3', rule_id='GENERIC', url=url) for url in (original, fallback)))
    related = ProviderRecordRef(provider='arxiv', record_id='2401.12345', relation='preprint')

    def respond(url):
        assert url in {original, fallback}
        return 'pdf', preprint if url == original else fallback

    material, seen = download(tmp_path, ExternalIds(doi=doi),
        PaperMetadata(title='Formal paper', publication_type='journal', abstract='Abstract',
                      preprint_relations=(related,), discovery_facts=(facts,)), respond)
    assert seen == [original, fallback]
    assert material.reference.fallback_used and material.reference.source_url == 'https://repository.example.org/'


def test_native_download_can_reach_a_saved_link_after_the_old_limit(tmp_path):
    identifier = '2401.12345'
    links = [f'https://arxiv.org/pdf/{identifier}v{version}.pdf' for version in range(1, 67)]
    expected = links[0]
    now = datetime.now(timezone.utc)
    sources = tuple(MetadataSource(provider='arxiv', record_id=identifier, retrieved_at=now, pdf_url=url)
                    for url in [*links, links[-1], 'https://arxiv.org/pdf/2401.98765v999.pdf'])

    def respond(url):
        assert url in links
        return ('pdf', url) if url == expected else ('html', '<html>Missing</html>')

    body, attempted = download(tmp_path, ExternalIds(arxiv=identifier),
        PaperMetadata(title='Preprint', publication_type='preprint', abstract='Saved abstract', sources=sources),
        respond)
    assert attempted == list(reversed(links))
    assert body.source_version == 'v1'
