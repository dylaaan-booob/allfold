"""Exercise PDF processing through shared acquisition, Paper Read and task commands."""

from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import time
from uuid import UUID

import pymupdf
import pytest

from allfold.application import document_processing
from allfold.application.body_downloads import BodyDownloadService
from allfold.application.research import PaperTarget, ReadRequest, ResearchService
from allfold.application.workspace_tasks import WorkspaceTaskHost
from allfold.models import ExternalIds
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.paper_repository import PaperRepository, StaleWriteError
from test_body_downloads import application_host
from test_material_acquisition import handoff


def _service(host):
    host.initialize()
    return ResearchService(host, login=None, bridge=None, browser_lock=None, publish=None,
                           materials=BodyDownloadService(host))


def _close(host):
    host.shutdown()
    host.join()


def _attach(service, target, kind, content, **options):
    acquisition = service._materials
    paper = _record(service.host, target)
    job = acquisition.start_material(paper.id, paper.repository_id, kind=kind, operation='import',
        handoff_id=handoff(acquisition, paper, content), **options)
    assert job.future.result(timeout=10).status == 'completed'
    return job.download_token.material_id


def _record(host, target):
    with host.research_repository(read_only=True, expected_repository_id=target.repository_id) as repository:
        return repository.get(target.paper_id)


def _items(service, target, **context):
    detail = service.read(ReadRequest(scope='paper', **target.model_dump(), **context))
    return {item['material_id']: item for item in detail['paper']['materials']['items']}


def _settled(service, target, material, *statuses):
    until = time.monotonic() + 15
    while time.monotonic() < until:
        state = _items(service, target)[material]['processing']
        if state['status'] in statuses:
            return state
        time.sleep(0.025)
    pytest.fail(f'Expected {statuses}, last observed {state}')


def _pdf(text):
    with pymupdf.open() as pdf:
        pdf.new_page().insert_textbox(pymupdf.Rect(72, 180, 480, 440), text + ' '
            'The experiment ran across several independent study sites. Observations remained stable over the trial.',
            fontsize=13)
        return pdf.tobytes()


def test_first_processing_resumes_once_and_shares_files_independently_of_originals(tmp_path):
    host, workspace, paper, _, _ = application_host(tmp_path)
    target = PaperTarget(repository_id=paper.repository_id, paper_id=paper.id)
    body_bytes = _pdf('This is the digital native shared body.')
    supplement_bytes = _pdf('This is the supplementary research text.')
    with PaperRepository.open(workspace) as repository:
        first = repository.list_workspaces()[0]
        second = repository.create_workspace('Other researcher')
        assert repository.admit_paper(second.id, direct_ids=ExternalIds(doi='10.5555/body'),
                                     metadata=paper.metadata).paper.id == paper.id

    try:
        # Reproduce an exit after original association with no opportunity for
        # its post-commit notification. Acquisition itself stays real.
        host.current().on_original_associated = None
        service = _service(host)
        body = _attach(service, target, 'body', body_bytes, filename='body.pdf')
        assert body == f'{paper.id}-body'
        pending = _items(service, target)[body]['processing']
        assert pending['status'] == 'pending'
        assert service.locate_material(target, body, 'processed')['status'] == 'missing'
        assert Path(service.locate_material(target, body).path).read_bytes() == body_bytes
    finally:
        _close(host)

    restarted = WorkspaceTaskHost(host.config_path)
    try:
        service = _service(restarted)
        success = _settled(service, target, body, 'succeeded')
        assert success['task_id'] == pending['task_id']
        supplement = _attach(service, target, 'supplement', supplement_bytes)
        spreadsheet = _attach(service, target, 'supplement', b'spreadsheet data', filename='tables.xlsx')
        assert supplement == f'{paper.id}-supplement-1' and spreadsheet == f'{paper.id}-supplement-2'
        assert _settled(service, target, supplement, 'succeeded')['result_available']
        assert Path(service.locate_material(target, supplement).path).suffix == '.bin'
        assert _items(service, target)[spreadsheet]['processing'] is None
        for scope in (first, second):
            assert _items(service, target, workspace_id=scope.id)[body]['processing'] == success
        processed = service.locate_material(target, body, 'processed', UUID(success['result_id']))
        markdown = Path(processed['path'])
        assert 'digital native shared body' in markdown.read_text()
        assert (Path(processed['directory']) / 'assets').is_dir()
        assert json.loads(Path(processed['pages_path']).read_text())[0]['page'] == 1
        body_original = Path(service.locate_material(target, body).path)
        assert body_original.read_bytes() == body_bytes
        body_original.unlink()
        assert service.locate_material(target, body).status == 'missing'
        facts = _items(service, target)[body]
        assert not facts['available'] and facts['processing'] == success and markdown.is_file()
        assert _record(restarted, target).body_acquired

        prior = service.locate_material(target, supplement, 'processed')
        Path(service.locate_material(target, supplement).path).unlink()
        assert service.locate_material(target, supplement).status == 'missing'
        assert _attach(service, target, 'supplement', b'repaired as non-PDF', mode='repair',
                       expected_material_id=supplement, filename='data.txt') == supplement
        assert _items(service, target)[supplement]['processing'] is None
        assert not Path(prior['directory']).exists()
        assert markdown.is_file()
    finally:
        _close(restarted)


_CONTROLLED_CONVERTER = """
from pathlib import Path
import json
import os
import sys
import time

output_fd, control_fd, action = sys.argv[1:]
assert os.read(int(control_fd), 1) == b'1'
os.fchdir(int(output_fd))
if action == 'hold':
    time.sleep(120)
if action == 'fail':
    Path('receipt.json').write_text(json.dumps(dict(error='Observed converter failure.', warnings=['Engine warning'])))
    sys.exit(1)
Path('document.md').write_text('Actual child process output.\\n')
Path('pages.json').write_text('[{"page":1,"start_line":1,"end_line":1}]')
Path('assets').mkdir()
images = ['p001-formula-01.png'] if action == 'incomplete' else []
Path('receipt.json').write_text(json.dumps(dict(error=None, warnings=[], images=images)))
"""


@contextmanager
def _controlled_children(monkeypatch, *actions):
    children = []
    behaviors = iter(actions)
    original_popen = subprocess.Popen

    def spawn(command, **options):
        assert all(child.poll() is not None for child in children), 'a prior child is still running'
        assert command[3] == 'allfold.document_conversion'
        child = original_popen([command[0], '-I', '-c', _CONTROLLED_CONVERTER, command[-3], command[-1], next(behaviors)],
                               **options)
        children.append(child)
        return child

    with monkeypatch.context() as patch:
        patch.setattr(document_processing.subprocess, 'Popen', spawn)
        yield children


def test_atomic_reprocessing_cancel_and_replacement_reap_the_exact_child(tmp_path, monkeypatch):
    host, _, paper, _, _ = application_host(tmp_path)
    target = PaperTarget(repository_id=paper.repository_id, paper_id=paper.id)
    service = _service(host)
    with _controlled_children(monkeypatch, 'success', 'fail', 'hold', 'success', 'success', 'hold', 'success') as children:
        try:
            body = _attach(service, target, 'body', b'%PDF-test')
            first = _settled(service, target, body, 'succeeded')
            old = Path(service.locate_material(target, body, 'processed')['directory'])

            service.process_material(target, body, UUID(first['task_id']))
            failed = _settled(service, target, body, 'failed')
            assert failed['result_id'] == first['result_id'] and failed['result_available']
            assert failed['reason'] == 'Observed converter failure.' and failed['warnings'] == ['Engine warning']
            assert old.exists()
            with pytest.raises(StaleWriteError):
                service.process_material(target, body, UUID(first['task_id']))

            service.process_material(target, body, UUID(failed['task_id']))
            running = _settled(service, target, body, 'running')
            supplement = _attach(service, target, 'supplement', b'%PDF-supplement')
            assert _items(service, target)[supplement]['processing']['status'] == 'pending'
            change = host.begin_change(browser=True)
            host.drain_change(change)
            host.finish_change(change)
            assert len(children) == 3 and children[-1].poll() is None
            assert running['result_available'] and old.exists()
            assert not service.cancel_paper_task(target, UUID(first['task_id']), material_id=body)['accepted']
            assert service.cancel_paper_task(target, UUID(running['task_id']), material_id=body)['accepted']
            cancelled = _settled(service, target, body, 'cancelled')
            assert children[2].poll() is not None and cancelled['result_available']
            _settled(service, target, supplement, 'succeeded')

            service.process_material(target, body, UUID(cancelled['task_id']))
            second = _settled(service, target, body, 'succeeded')
            second_location = Path(service.locate_material(target, body, 'processed', UUID(second['result_id']))['directory'])
            assert second_location != old and not old.exists()

            service.process_material(target, body, UUID(second['task_id']))
            stale = _settled(service, target, body, 'running')
            assert _attach(service, target, 'body', b'%PDF-replacement', mode='replace', expected_material_id=body) == body
            replacement = _settled(service, target, body, 'succeeded')
            assert replacement['task_id'] != stale['task_id'] and replacement['result_id'] != stale['result_id']
            assert not second_location.exists() and all(child.poll() is not None for child in children)
            with pytest.raises(StaleWriteError):
                service.locate_material(target, body, 'processed', UUID(second['result_id']))
            assert Path(service.locate_material(target, body).path).read_bytes() == b'%PDF-replacement'
        finally:
            _close(host)


def test_repository_maintenance_interrupts_started_work_and_recovers_only_pending(tmp_path, monkeypatch):
    host, _, paper, _, _ = application_host(tmp_path)
    target = PaperTarget(repository_id=paper.repository_id, paper_id=paper.id)
    service = _service(host)
    with _controlled_children(monkeypatch, 'hold', 'success') as children:
        try:
            body = _attach(service, target, 'body', b'%PDF-test')
            _settled(service, target, body, 'running')
            supplement = _attach(service, target, 'supplement', b'%PDF-supplement')
            pending = _items(service, target)[supplement]['processing']
            assert pending['status'] == 'pending'
            change = host.begin_change(whole=True)
            host.drain_change(change)
            assert len(children) == 1 and children[0].poll() is not None
            host.finish_change(change)
            host.initialize()
            assert _settled(service, target, supplement, 'succeeded')['task_id'] == pending['task_id']
            assert _items(service, target)[body]['processing']['status'] == 'interrupted'
            assert len(children) == 2
        finally:
            _close(host)


def test_publish_requires_every_image_and_locate_rejects_replaced_result_files(tmp_path, monkeypatch):
    host, _, paper, _, _ = application_host(tmp_path)
    target = PaperTarget(repository_id=paper.repository_id, paper_id=paper.id)
    service = _service(host)
    with _controlled_children(monkeypatch, 'incomplete', 'success'):
        try:
            body = _attach(service, target, 'body', b'%PDF-test')
            failed = _settled(service, target, body, 'failed')
            assert failed['result_id'] is None
            assert service.locate_material(target, body).status == 'available'
            service.process_material(target, body, UUID(failed['task_id']))
            _settled(service, target, body, 'succeeded')
            original = Path(service.locate_material(target, body).path)
            markdown = Path(service.locate_material(target, body, 'processed')['path'])
            markdown.unlink()
            markdown.symlink_to(original)
            with pytest.raises(UnsafePaperDatabase, match='regular file'):
                service.locate_material(target, body, 'processed')
            assert _items(service, target)[body]['processing']['result_available'] is None
            assert service.locate_material(target, body).status == 'available'
        finally:
            _close(host)
