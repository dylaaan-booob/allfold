"""Shared original acquisition through the task service with a real Repository."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import os
from pathlib import Path
import socket
from threading import Event
import time
from uuid import uuid4

import pytest

from allfold.application.body_downloads import BodyDownloadService, submit_body_download
from allfold.application.local_body import LocalBodyService
from allfold.application.material_transfer import MaterialTransferError, PublicMaterialTransfer
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.paper_repository import InvalidPaperState, PaperMetadata, PaperRepository, StaleWriteError
from library_helpers import read_material_acquisition
from test_body_downloads import application_host


def handoff(service, paper, content):
    slot = service.handoff(paper.id, paper.repository_id)
    target = Path(slot.path)
    with target.open('xb') as stream:
        target.chmod(0o600)
        stream.write(content)
    return slot.handoff_id


def test_body_import_repair_preserves_the_saved_abstract_and_previous_association(tmp_path):
    host, workspace, paper, _, _ = application_host(tmp_path,
        metadata=PaperMetadata(title='Paper', abstract='Evidence before acquisition'))
    service = BodyDownloadService(host)
    try:
        imported = service.start_material(paper.id, paper.repository_id, kind='body', operation='import',
            handoff_id=handoff(service, paper, b'%PDF-first'), filename='research.pdf')
        assert imported.future.result(timeout=5).status == 'completed'
        first = read_material_acquisition(service, paper).materials[0]
        assert first.material_id == f'{paper.id}-body'
        assert Path(first.reference.relative_path).parts[:3] == ('Documents', str(paper.id), 'body')
        assert first.is_pdf and first.processing is not None
        located = service.locate(paper.id, paper.repository_id, first.material_id)
        assert located.status == 'available' and Path(located.path).read_bytes() == b'%PDF-first'
        Path(located.path).unlink()
        assert read_material_acquisition(service, paper).availability == (False,)
        with PaperRepository.open(workspace) as repository:
            assert repository.get(paper.id).material.available
        assert service.locate(paper.id, paper.repository_id, first.material_id).status == 'missing'
        with PaperRepository.open(workspace) as repository:
            current = repository.get(paper.id)
            with pytest.raises(StaleWriteError, match='no longer missing'):
                repository.fill_missing_abstract(current.token, 'Late abstract')
        bad = service.start_material(paper.id, paper.repository_id, kind='body', operation='import', mode='repair',
            expected_material_id=first.material_id, expected_original_task_id=first.original_task_id, handoff_id=handoff(service, paper, b'false PDF'))
        assert bad.future.result(timeout=5).status == 'failed'
        missing = read_material_acquisition(service, paper).materials[0]
        assert not missing.available and missing.material_id == first.material_id
        with pytest.raises(StaleWriteError):
            service.start_material(paper.id, paper.repository_id, kind='body', operation='import', mode='repair',
                expected_material_id=f'{uuid4()}-body', expected_original_task_id=first.original_task_id, handoff_id=handoff(service, paper, b'%PDF-not-selected'))
        repaired = service.start_material(paper.id, paper.repository_id, kind='body', operation='import', mode='repair',
            expected_material_id=first.material_id, expected_original_task_id=first.original_task_id, handoff_id=handoff(service, paper, b'%PDF-repaired'))
        assert repaired.future.result(timeout=5).status == 'completed'
        current = read_material_acquisition(service, paper).materials[0]
        assert current.material_id == first.material_id and current.available
        assert current.reference.relative_path != first.reference.relative_path
        assert current.processing['task_id'] != first.processing['task_id']
        assert Path(service.locate(paper.id, paper.repository_id, current.material_id).path).read_bytes() == b'%PDF-repaired'
    finally:
        host.shutdown()
        host.join()


@pytest.mark.parametrize('kind,extension', [('body', 'pdf'), ('supplement', 'txt')])
def test_material_reads_refuse_a_substituted_regular_file(tmp_path, kind, extension):
    host, workspace, paper, bridge, _ = application_host(tmp_path,
        metadata=PaperMetadata(title='Original Paper', abstract='Existing abstract'))
    service = BodyDownloadService(host)
    try:
        task = service.start_material(paper.id, paper.repository_id, kind=kind, operation='import',
            filename=f'original.{extension}', handoff_id=handoff(service, paper, b'%PDF-original'))
        assert task.future.result(timeout=5).status == 'completed'
        [material] = read_material_acquisition(service, paper).materials
        path = Path(service.locate(paper.id, paper.repository_id, material.material_id).path)
        displaced = path.with_suffix('.displaced')
        path.rename(displaced)
        path.write_bytes(b'Unrelated file at the managed location')

        refused = service.locate(paper.id, paper.repository_id, material.material_id)
        assert refused.status == 'uncheckable' and refused.path is None
        assert read_material_acquisition(service, paper).availability == (None,)
        if kind == 'body':
            with PaperRepository.open(workspace) as repository:
                saved = repository.get(paper.id)
            with pytest.raises(UnsafePaperDatabase, match='file changed'):
                LocalBodyService(host)(saved)
            with pytest.raises(UnsafePaperDatabase, match='file changed'):
                service.start_material(paper.id, paper.repository_id, kind=kind, operation='download')
        with PaperRepository.open(workspace) as repository:
            current = repository.material(paper.id, material.material_id)
            assert current.same_original(material) and current.available
            assert current.processing['task_id'] == material.processing['task_id']
        assert not bridge.calls
        assert displaced.read_bytes() == b'%PDF-original'
        assert path.read_bytes() == b'Unrelated file at the managed location'
    finally:
        host.shutdown()
        host.join()


def test_concurrent_supplements_have_independent_tasks_and_paths(tmp_path):
    host, _, paper, bridge, _ = application_host(tmp_path, metadata=PaperMetadata(title='No abstract needed'))
    transfers = []

    class Pending:
        def __init__(self):
            self.started, self.release, self.interrupted = Event(), Event(), Event()
            transfers.append(self)

        def receive(self, url, writer, *, guard, progress, deadline):
            writer.write(b'name,value\nsupplement,3\n')
            progress(dict(received_bytes=24, total_bytes=24))
            self.started.set()
            assert self.release.wait(5)
            guard()
            return url

        def interrupt(self):
            self.interrupted.set()

    service = BodyDownloadService(host, supplement_transport=Pending)
    try:
        no_abstract = handoff(service, paper, b'%PDF-no-abstract')
        with pytest.raises(InvalidPaperState, match='Abstract'):
            service.start_material(paper.id, paper.repository_id, kind='body', operation='import',
                                   handoff_id=no_abstract)
        first = service.start_material(paper.id, paper.repository_id, kind='supplement', operation='download',
            filename='dataset.csv', url='https://publisher.example/foo?token=private-one')
        second = service.start_material(paper.id, paper.repository_id, kind='supplement', operation='download',
            filename='dataset.csv', url='https://publisher.example/bar?token=private-two')
        assert all(transfer.started.wait(2) for transfer in transfers)
        tasks = read_material_acquisition(service, paper).tasks
        assert {task.task_id for task in tasks} == {first.task_id, second.task_id}
        assert all(task.status == 'running' and task.can_cancel for task in tasks)
        assert not service.cancel(paper.id, paper.repository_id, first.task_id, first.download_token.attempt + 1)
        assert service.cancel(paper.id, paper.repository_id, first.task_id, first.download_token.attempt)
        assert transfers[0].interrupted.wait(1) and not transfers[1].interrupted.is_set()
        assert not first.future.done() and not bridge.calls
        transfers[1].release.set()
        assert second.future.result(timeout=3).status == 'completed'
        assert not first.future.done()
        transfers[0].release.set()
        assert first.future.result(timeout=3).status == 'cancelled'
        job = service.start_material(paper.id, paper.repository_id, kind='supplement', operation='import',
            filename='dataset.csv', handoff_id=handoff(service, paper, b'other dataset'))
        assert job.future.result(timeout=3).status == 'completed'
        page = read_material_acquisition(service, paper)
        locations = [service.locate(paper.id, paper.repository_id, item.material_id).path for item in page.materials]
        assert len(set(locations)) == 2
        assert all(item.display_name == 'dataset.csv' for item in page.materials)
        assert all(Path(location).suffix == '.csv' for location in locations)
        assert {Path(location).read_bytes() for location in locations} == {b'other dataset', b'name,value\nsupplement,3\n'}
        assert {item.reference.source_url for item in page.materials} == {None, 'https://publisher.example/'}
    finally:
        for transfer in transfers:
            transfer.release.set()
        host.shutdown()
        host.join()


def test_supplement_type_comes_from_associated_bytes_and_repair_keeps_its_identity(tmp_path):
    host, _, paper, _, _ = application_host(tmp_path)
    service = BodyDownloadService(host)
    try:
        pdf = service.start_material(paper.id, paper.repository_id, kind='supplement', operation='import',
            handoff_id=handoff(service, paper, b'%PDF-contents'))
        data = service.start_material(paper.id, paper.repository_id, kind='supplement', operation='import',
            handoff_id=handoff(service, paper, b'ordinary data'), filename='misleading.pdf')
        assert pdf.future.result(3).status == data.future.result(3).status == 'completed'
        first, second = read_material_acquisition(service, paper).materials
        assert (first.material_id, second.material_id) == (f'{paper.id}-supplement-1', f'{paper.id}-supplement-2')
        assert first.reference.relative_path.endswith('.bin')
        assert first.is_pdf and first.processing is not None
        assert not second.is_pdf and second.processing is None

        old_path = Path(service.locate(paper.id, paper.repository_id, first.material_id).path)
        old_path.unlink()
        assert read_material_acquisition(service, paper).availability == (False, True)
        repair = service.start_material(paper.id, paper.repository_id, kind='supplement', operation='import',
            mode='repair', expected_material_id=first.material_id, expected_original_task_id=first.original_task_id,
            handoff_id=handoff(service, paper, b'now non-PDF'))
        assert repair.future.result(3).status == 'completed'
        repaired, untouched = read_material_acquisition(service, paper).materials
        assert repaired.material_id == first.material_id and repaired.available
        assert not repaired.is_pdf and repaired.processing is None
        assert repaired.reference.relative_path != first.reference.relative_path
        assert untouched == second
    finally:
        host.shutdown()
        host.join()


def test_body_replacement_waits_for_transfer_and_retires_owned_old_body(tmp_path):
    host, _, paper, bridge, candidate = application_host(tmp_path)
    service = BodyDownloadService(host)
    selected_source = tmp_path / 'selected.pdf'
    selected_source.write_bytes(b'%PDF-original')
    source_info = selected_source.stat()
    try:
        first = service.start_material(paper.id, paper.repository_id, kind='body', operation='import',
            selected_path=selected_source, selected_identity=(source_info.st_dev, source_info.st_ino), source_version='Author copy')
        saved = first.future.result(timeout=3).paper
        old = Path(service.locate(paper.id, paper.repository_id, saved.material.material_id).path)
        assert saved.material.source_version == 'Author copy'
        replacement = submit_body_download(host, saved, candidates=(candidate,), mode='replace',
            expected_material_id=saved.material.material_id)
        assert bridge.started.wait(2)
        current, = read_material_acquisition(service, paper).materials
        assert current.same_original(saved.material) and current.available
        assert current.processing['task_id'] == saved.material.processing['task_id']
        assert old.read_bytes() == b'%PDF-original'
        bridge.finish()
        material = replacement.future.result(timeout=3).paper.material
        assert material.material_id == saved.material.material_id
        assert Path(service.locate(paper.id, paper.repository_id, material.material_id).path).read_bytes() == b'body'
        assert selected_source.read_bytes() == b'%PDF-original' and not old.exists()
        with PaperRepository.open(host.current().workspace) as repository:
            with pytest.raises(StaleWriteError):
                repository.mark_material_missing(paper.id, saved.material)
    finally:
        if hasattr(bridge, 'result') and not bridge.result.done():
            bridge.result.set_result(dict(kind='cancelled', outcome='cancelled'))
        host.shutdown()
        host.join()


@pytest.mark.parametrize('kind', ['symlink', 'hardlink', 'world-readable'])
def test_handoff_refuses_unqualified_local_input(tmp_path, kind):
    host, workspace, paper, _, _ = application_host(tmp_path)
    service = BodyDownloadService(host)
    original = tmp_path / 'untouched.pdf'
    original.write_bytes(b'%PDF-private')
    original.chmod(0o600)
    try:
        slot = service.handoff(paper.id, paper.repository_id)
        target = Path(slot.path)
        if kind == 'symlink':
            target.symlink_to(original)
        elif kind == 'hardlink':
            os.link(original, target)
        else:
            target.write_bytes(b'%PDF-public')
            target.chmod(0o644)
        with pytest.raises(InvalidPaperState, match='unsafe'):
            service.start_material(paper.id, paper.repository_id, kind='body', operation='import',
                handoff_id=slot.handoff_id)
        assert read_material_acquisition(service, paper).materials == ()
        assert original.read_bytes() == b'%PDF-private'
        assert not host.active and not list((workspace / 'Documents').rglob('*.pdf'))
    finally:
        host.shutdown()
        host.join()


def test_repository_maintenance_waits_for_supplement_transport_to_close(tmp_path):
    host, _, paper, _, _ = application_host(tmp_path)
    started, release, interrupted = Event(), Event(), Event()

    class Transport:
        def receive(self, url, writer, *, guard, progress, deadline):
            started.set()
            assert release.wait(5)
            guard()
            return url

        def interrupt(self):
            interrupted.set()

    service = BodyDownloadService(host, supplement_transport=Transport)
    try:
        task = service.start_material(paper.id, paper.repository_id, kind='supplement', operation='download',
            url='https://publisher.example/supplement')
        assert started.wait(2)
        with ThreadPoolExecutor(max_workers=1) as threads:
            change = host.begin_change(whole=True)
            pending = threads.submit(host.drain_change, change)
            try:
                assert interrupted.wait(2) and not task.future.done() and not pending.done()
            finally:
                release.set()
            pending.result(timeout=3)
        assert task.future.result(timeout=3).status == 'cancelled'
        host.finish_change(change)
    finally:
        release.set()
        host.shutdown()
        host.join()


def test_public_transfer_dials_qualified_dns_answer_and_refuses_redirect_to_private_dns(monkeypatch):
    sends, connections = [], []

    class Peer:
        def settimeout(self, timeout):
            pass

        def connect(self, endpoint):
            connections.append(endpoint)

        def sendall(self, data):
            sends.append(data)

        def makefile(self, mode):
            return BytesIO(b'HTTP/1.1 302 Found\r\nLocation: http://untrusted.example/internal\r\n'
                           b'Set-Cookie: private=opaque\r\nContent-Length: 0\r\n\r\n')

        def close(self):
            pass

    def resolve(host, port, **_):
        address = '8.8.4.4' if host == 'safe.example' else '127.0.0.1'
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (address, port))]

    monkeypatch.setattr(socket, 'socket', lambda *_: Peer())
    transfer = PublicMaterialTransfer(resolver=resolve)
    sink = BytesIO()
    with pytest.raises(MaterialTransferError, match='unsafe-target'):
        transfer.receive('http://safe.example/supplement?key=selected', sink,
            guard=lambda: None, progress=lambda _: None, deadline=time.monotonic() + 2)
    assert connections == [('8.8.4.4', 80)]
    assert sends[0].startswith(b'GET /supplement?key=selected HTTP/1.1\r\nHost: safe.example')
    assert b'Cookie:' not in sends[0] and b'Referer:' not in sends[0]
    assert sink.getvalue() == b''
