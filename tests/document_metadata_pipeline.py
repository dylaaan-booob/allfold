"""Feed an isolated Electron Document result through Completion to the built Reader."""

from concurrent.futures import Future
from copy import deepcopy
import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import httpx

from allfold.models import ExternalIds
from allfold.persistence.paper_repository import PaperMetadata, PaperRepository
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from test_metadata_completion import application, finished, target
from test_web_app import write_valid_config


DOI = '10.5555/formal'
API_TEXT = ('Background\nA complete structured API result with α < β and P < 0.05.\n'
    'Methods\n' + '\n'.join(f'Paragraph {index}: independent measurements preserve their original order and scientific text.'
        for index in range(35))
    + '\nResults\nLonger content never replaces an earlier valid abstract.')


class NativeResult(OfflineBridge):
    """The Main boundary carries the real fixture DTO after its source page closed."""

    connected = True

    def __init__(self, envelope):
        self.envelope = envelope
        self.calls = []

    def execute(self, action, data, *args, **kwargs):
        assert action == 'extract_paper_metadata'
        self.calls.append(action)
        result = deepcopy(self.envelope)
        if not data['wantAbstract']:
            result['metadata']['abstract'] = None
        future = Future()
        future.set_result(result)
        return future


def provider_response(request):
    if request.url.host == 'api.openalex.org':
        return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
    filters = request.url.params.get('filter', '')
    assert filters.startswith('relation.type:') or filters == 'doi:' + DOI
    rows = [] if filters.startswith('relation.type:') else [{
        'DOI': DOI, 'type': 'journal-article', 'abstract': API_TEXT,
        'published-online': {'date-parts': [[2020, 5]]}, 'published-print': {'date-parts': [[2026, 1, 2]]}}]
    return httpx.Response(200, json={'message': {'total-results': len(rows), 'items': rows}})


def project_paper(path, native, operation):
    path = path.resolve()
    path.mkdir()
    config, workspace = write_valid_config(path)
    bridge = NativeResult(native)
    title = 'API structured abstract' if operation == 'api' else 'DOM structured abstract'
    expected = API_TEXT if operation == 'api' else native['metadata']['abstract']
    with application(path, provider_response, bridge, config=config) as research:
        topic = target(research, title)
        with research.host.research_repository(expected_repository_id=topic.repository_id) as repository:
            paper = repository.admit_paper(topic.workspace_id, direct_ids=ExternalIds(doi=DOI),
                metadata=PaperMetadata(title=title, journal='Biometrics', journal_issns=('0006-341X',),
                                       publication_type='journal')).paper
        task = research.completion.start(topic.repository_id, paper.id, operation)
        result = finished(research, paper)
        assert result.completion.task_id == task.task_id
        if operation == 'web':
            # Date and Abstract survive refusal to persist a loopback PDF landing clue.
            assert result.completion.status == 'partial' and result.completion.reason == 'document_incomplete'
            assert result.metadata.ordinary_dates == ('2020-05-02',)
        else:
            assert result.completion.status == 'completed', result.completion
        assert result.metadata.abstract == expected
        assert bridge.calls == ([] if operation == 'api' else ['extract_paper_metadata'])

    with PaperRepository.open(workspace) as reopened:
        assert reopened.get(paper.id).metadata.abstract == expected
    with TestClient(create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=path / 'logs'),
                    base_url='http://localhost') as client:
        response = client.get('/api/ui/workspace')
        assert response.status_code == 200
        projected, = response.json()['papers']
        assert projected['id'] == str(paper.id) and projected['abstract'] == expected
    return projected


def main():
    native_path, output_path = (Path(value).resolve() for value in sys.argv[1:])
    native = json.loads(native_path.read_text())
    papers = [project_paper(output_path.parent / operation, native, operation) for operation in ('web', 'api')]
    output_path.write_text(json.dumps({'papers': papers}, ensure_ascii=False))
    print('METADATA PIPELINE PASS: Web and API Completion through SQLite and the Reader HTTP projection')


if __name__ == '__main__':
    main()
