"""Exercise PDF processing through shared acquisition, Paper Read and task commands."""

from contextlib import contextmanager
import json
import os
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
from allfold.persistence import document_files
from allfold.persistence.paper_database import PaperDatabaseBusy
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
    if options.get('mode') in {'replace', 'repair'} and 'expected_original_task_id' not in options:
        options['expected_original_task_id'] = _items(service, target)[options['expected_material_id']]['original_task_id']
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


def test_first_processing_resumes_once_and_shares_files_independently_of_originals(tmp_path, monkeypatch):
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
        pending_paper = _record(host, target)
        assert pending['status'] == 'pending'
        assert service.locate_material(target, body, 'processed')['status'] == 'missing'
        assert Path(service.locate_material(target, body).path).read_bytes() == body_bytes
    finally:
        _close(host)

    restarted = WorkspaceTaskHost(host.config_path)
    try:
        def busy(_repository):
            raise PaperDatabaseBusy('Repository temporarily busy at startup')

        with monkeypatch.context() as patch:
            patch.setattr(document_processing, 'recover_processing', busy)
            assert restarted.initialize() is None and restarted.peek() is None
        service = _service(restarted)
        success = _settled(service, target, body, 'succeeded')
        assert success['task_id'] == pending['task_id']
        with restarted.local_operation(pending_paper) as owner:
            assert owner.guard().material.same_original(pending_paper.material)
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
        assert not _items(service, target)[supplement]['available']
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

output_fd, control_fd, receipt_fd, action = sys.argv[1:]
assert os.read(int(control_fd), 1) == b'1'
os.fchdir(int(output_fd))
def identity(path):
    info = Path(path).stat()
    return [info.st_dev, info.st_ino]
def receipt(error, warnings, images, files, assets):
    with os.fdopen(int(receipt_fd), 'w') as stream:
        owned = {name: identity(name) for name in files}
        json.dump(dict(error=error, warnings=warnings, images=images,
                       ownership=dict(assets=assets, files=owned)), stream)
if action == 'hold':
    time.sleep(120)
if action == 'missing-receipt':
    Path('document.md').write_text('Unconfirmed staging data')
    Path('receipt.json').write_text(json.dumps(dict(error=None, warnings=[], images=[],
        ownership=dict(assets=None, files={'document.md':identity('document.md')}))))
    sys.exit(1)
if action == 'fail':
    receipt('Observed converter failure.', ['Engine warning'], [], (), None)
    sys.exit(1)
Path('document.md').write_text('Actual child process output.\\n')
Path('pages.json').write_text('[{"page":1,"start_line":1,"end_line":1}]')
Path('assets').mkdir()
images = ['p001-formula-01.png'] if action == 'incomplete' else []
receipt(None, [], images, ('document.md', 'pages.json'), identity('assets'))
"""


@contextmanager
def _controlled_children(monkeypatch, *actions):
    children = []
    behaviors = iter(actions)
    original_popen = subprocess.Popen

    def spawn(command, **options):
        assert all(child.poll() is not None for child in children), 'a prior child is still running'
        assert command[3] == 'allfold.document_conversion'
        child = original_popen([command[0], '-I', '-c', _CONTROLLED_CONVERTER,
                               command[command.index('--output-fd') + 1], command[command.index('--control-fd') + 1],
                               command[command.index('--receipt-fd') + 1], next(behaviors)],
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
            summary, = service.read(ReadRequest(scope='library_papers', repository_id=target.repository_id))['items']
            assert summary.processed_available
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
            prior_original = _items(service, target)[body]['original_task_id']
            assert _attach(service, target, 'body', b'%PDF-replacement', mode='replace', expected_material_id=body) == body
            replacement = _settled(service, target, body, 'succeeded')
            assert replacement['task_id'] != stale['task_id'] and replacement['result_id'] != stale['result_id']
            assert not second_location.exists() and all(child.poll() is not None for child in children)
            with pytest.raises(StaleWriteError):
                service.locate_material(target, body, 'processed', UUID(second['result_id']))
            with pytest.raises(StaleWriteError, match='observed original'):
                _attach(service, target, 'body', b'%PDF-stale-confirmation', mode='replace',
                        expected_material_id=body, expected_original_task_id=prior_original)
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
            refused = service.locate_material(target, body, 'processed')
            assert refused['status'] == 'uncheckable' and 'path' not in refused
            assert _items(service, target)[body]['processing']['result_available'] is None
            assert service.locate_material(target, body).status == 'available'
        finally:
            _close(host)


def test_ended_task_can_retry_after_terminal_storage_recovers(tmp_path, monkeypatch):
    host, _, paper, _, _ = application_host(tmp_path)
    target = PaperTarget(repository_id=paper.repository_id, paper_id=paper.id)
    service = _service(host)
    write = document_processing.save_processing

    def unavailable(repository, paper_id, material, state):
        if state['status'] in {'succeeded', 'failed'}:
            raise PaperDatabaseBusy('Injected terminal write failure')
        write(repository, paper_id, material, state)

    with _controlled_children(monkeypatch, 'success', 'success'):
        try:
            with monkeypatch.context() as patch:
                patch.setattr(document_processing, 'save_processing', unavailable)
                body = _attach(service, target, 'body', b'%PDF-test')
                ended = _settled(service, target, body, 'failed')
                assert not ended['can_cancel'] and ended['result_id'] is None
                assert 'ended before its status could be saved' in ended['reason']
            service.process_material(target, body, UUID(ended['task_id']))
            assert _settled(service, target, body, 'succeeded')['result_available']
        finally:
            _close(host)


def test_reprocessing_preserves_a_foreign_file_substituted_during_retirement(tmp_path, monkeypatch):
    host, _, paper, _, _ = application_host(tmp_path)
    target = PaperTarget(repository_id=paper.repository_id, paper_id=paper.id)
    service = _service(host)
    with _controlled_children(monkeypatch, 'success', 'success'):
        try:
            body = _attach(service, target, 'body', b'%PDF-test')
            first = _settled(service, target, body, 'succeeded')
            old = Path(service.locate_material(target, body, 'processed')['directory'])
            old_inode = old.stat().st_ino
            move = document_files._move_exclusive

            def swap_before_move(source, destination, source_fd, target_fd):
                if source == 'document.md' and destination == '.discard-document.md' and os.fstat(source_fd).st_ino == old_inode:
                    move(source, 'preserved.md', source_fd, source_fd)
                    with os.fdopen(os.open(source, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=source_fd), 'w') as foreign:
                        foreign.write('Unrelated file')
                move(source, destination, source_fd, target_fd)

            monkeypatch.setattr(document_files, '_move_exclusive', swap_before_move)
            service.process_material(target, body, UUID(first['task_id']))
            second = _settled(service, target, body, 'succeeded')
            assert second['result_id'] != first['result_id']
            new = Path(service.locate_material(target, body, 'processed')['directory'])
            assert new != old and (new / 'document.md').is_file()
        finally:
            _close(host)
        assert (old / 'document.md').read_text() == 'Unrelated file'
        assert (old / 'preserved.md').read_text() == 'Actual child process output.\n'


def test_staging_file_cannot_authorize_its_own_removal(tmp_path, monkeypatch):
    host, _, paper, _, _ = application_host(tmp_path)
    target = PaperTarget(repository_id=paper.repository_id, paper_id=paper.id)
    service = _service(host)
    with _controlled_children(monkeypatch, 'missing-receipt'):
        try:
            body = _attach(service, target, 'body', b'%PDF-test')
            failed = _settled(service, target, body, 'failed')
            assert failed['result_id'] is None
            directory = Path(service.locate_material(target, body).path).parent
        finally:
            _close(host)
    retained, = directory.glob('.processing-*/document.md')
    assert retained.read_text() == 'Unconfirmed staging data'
