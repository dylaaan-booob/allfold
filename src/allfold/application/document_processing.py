"""Repository-scoped orchestration for one local converter subprocess at a time."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
import logging
import os
import subprocess
import sys
from threading import Event
from uuid import UUID, uuid4

from allfold.persistence.document_files import DocumentFiles
from allfold.persistence.document_state import ACTIVE_PROCESSING, recover_processing, save_processing
from allfold.persistence.local_body_files import CurrentBodyFile
from allfold.persistence.paper_models import MaterialRecord
from allfold.persistence.paper_repository import InvalidPaperState, PaperStorageError, StaleWriteError


_LOG = logging.getLogger(__name__)


class _Stopped(Exception):
    pass


class _ConversionFailed(Exception):
    def __init__(self, reason, warnings):
        super().__init__(reason)
        self.warnings = warnings


@dataclass(eq=False)
class _DocumentJob:
    inputs: object
    registry: object
    paper_id: UUID
    material: MaterialRecord
    task_id: str
    stop: Event = field(default_factory=Event)
    settled: Event = field(default_factory=Event)
    user_cancelled: bool = False

    @property
    def key(self):
        return self.registry, self.paper_id, self.material.material_id

    def verify(self):
        if self.stop.is_set():
            raise _Stopped()
        self.inputs.verify()


@contextmanager
def _converter(original_fd, output_fd, receipt_fd):
    reader, writer = os.pipe()
    try:
        try:
            process = subprocess.Popen([
                sys.executable, '-I', '-m', 'allfold.document_conversion', f'/dev/fd/{original_fd}', '.',
                '--output-fd', str(output_fd), '--control-fd', str(reader), '--receipt-fd', str(receipt_fd),
            ], pass_fds=(original_fd, output_fd, reader, receipt_fd), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        finally:
            os.close(reader)
        try:
            yield process, writer
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    finally:
        os.close(writer)


def _wait_for_child(process, stop):
    while not stop.is_set():
        try:
            return process.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            continue
    raise _Stopped()


def _original_stat(original):
    info = os.fstat(original.descriptor)
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _receipt(output, returncode):
    try:
        result = output.receipt()
        error, warnings = result['error'], result['warnings']
        if (error is not None and not isinstance(error, str) or not isinstance(warnings, list)
                or any(not isinstance(warning, str) for warning in warnings)):
            raise ValueError('Invalid conversion receipt')
    except (OSError, PaperStorageError, TypeError, KeyError, ValueError):
        raise _ConversionFailed(f'PDF converter exited without complete output (exit {returncode}).', []) from None
    warnings = [warning[:240] for warning in warnings[:8]]
    if returncode or error:
        raise _ConversionFailed(error[:240] if error else f'PDF converter exited with status {returncode}.', warnings)
    return result.get('images'), warnings


class DocumentProcessing:
    def __init__(self, host):
        self.host = host
        self._jobs = {}
        self._unsaved_terminals = {}
        self._serial = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Allfold documents')

    def bind(self, registry, inputs):
        with registry.paper_gate(), registry._repository() as repository:
            pending = recover_processing(repository)
            self._unsaved_terminals.clear()
            for paper_id, material in pending:
                self._queue(inputs, registry, paper_id, material)

    def original_associated(self, registry, paper_id, material_id, replaced):
        """A post-commit wake. The acquisition's Paper gate still owns association order."""
        inputs = self.host.capture_inputs(credentials=False)
        key = registry, paper_id, material_id
        self._unsaved_terminals.pop(key, None)
        if (previous := self._jobs.get(key)) is not None:
            previous.stop.set()
        with registry._repository() as repository:
            material = repository.material(paper_id, material_id)
            try:
                if material.processing is not None:
                    self._queue(inputs, registry, paper_id, material)
            finally:
                if replaced is not None:
                    self._retire(DocumentFiles(repository, paper_id, material_id), replaced.processing)

    def _owner(self, registry, paper_id, material):
        job = self._jobs.get((registry, paper_id, material.material_id))
        if job is not None and job.task_id == material.processing['task_id']:
            return job

    def ended_before_save(self, repository, paper_id, material):
        state = material.processing
        if state is None or state['status'] not in ACTIVE_PROCESSING:
            return False
        registry = self.host.peek()
        if registry is not None and registry._identity == repository.database_identity:
            with registry.paper_gate():
                key = registry, paper_id, material.material_id
                return (self._unsaved_terminals.get(key) == state['task_id']
                        or state['status'] != 'pending' and self._owner(registry, paper_id, material) is None)
        return False

    def start(self, target, material_id, expected_task_id):
        with self.host.settings_lock:
            inputs = self.host.capture_inputs(credentials=False)
            registry = self.host.current(inputs=inputs)
            with registry.paper_gate(), registry._repository(expected_repository_id=target.repository_id) as repository:
                material = repository.material(target.paper_id, material_id)
                state = material.processing
                if not material.available or state is None:
                    raise InvalidPaperState('A current PDF original is required for document processing')
                if (state['task_id'] != expected_task_id.hex or state['status'] in ACTIVE_PROCESSING
                        and self._owner(registry, target.paper_id, material) is not None):
                    raise StaleWriteError('The observed document task is no longer retryable')
                with CurrentBodyFile(repository.workspace, material, expected_workspace=repository.database_identity[0]) as original:
                    if not original.verify():
                        raise InvalidPaperState('The original PDF is missing')
                queued = dict(status='queued', task_id=uuid4().hex)
                if state.get('result') is not None:
                    queued['result'] = state['result']
                save_processing(repository, target.paper_id, material, queued)
                self._queue(inputs, registry, target.paper_id, repository.material(target.paper_id, material_id))
                return dict(repository_id=target.repository_id, paper_id=target.paper_id,
                            material_id=material_id, task_id=queued['task_id'], outcome='accepted')

    def cancel(self, target, material_id, task_id):
        with self.host.settings_lock:
            registry = self.host.peek()
            if registry is None or registry.repository_id != target.repository_id:
                return False
            with registry.paper_gate(), registry._repository() as repository:
                material = repository.material(target.paper_id, material_id)
                state = material.processing
                if state is None or state['task_id'] != task_id.hex or state['status'] not in ACTIVE_PROCESSING:
                    return False
                job = self._owner(registry, target.paper_id, material)
                if job is not None:
                    job.user_cancelled = True
                    job.stop.set()
                if state['status'] != 'running':
                    save_processing(repository, target.paper_id, material, state | {'status': 'cancelled'})
                    return True
                return job is not None

    def locate(self, target, material_id, result_id):
        with self.host.research_repository(read_only=True, expected_repository_id=target.repository_id) as repository:
            registry = self.host.peek()
            if registry is not None and registry._identity != repository.database_identity:
                registry = None
            with registry.paper_gate() if registry is not None else nullcontext():
                material = repository.material(target.paper_id, material_id)
                result = (material.processing or {}).get('result')
                if result_id is not None and (result is None or result['task_id'] != result_id.hex):
                    raise StaleWriteError('The observed document result is no longer current')
                evidence = dict(original_task_id=material.original_task_id,
                                source_version=material.source_version if result is not None else None)
                if result is None:
                    return dict(status='missing', **evidence)
                evidence['result_id'] = result['task_id']
                available, directory = DocumentFiles(repository, target.paper_id, material_id).checked_location(result)
                if directory is None:
                    return dict(status='missing' if available is False else 'uncheckable', **evidence)
                return dict(status='available', path=str(directory / 'document.md'), directory=str(directory),
                            pages_path=str(directory / 'pages.json'), **evidence)

    def _queue(self, inputs, registry, paper_id, material):
        job = _DocumentJob(inputs, registry, paper_id, material, material.processing['task_id'])
        owner = self.host.register_foreground(inputs, cancel=job.stop.set, wait=job.settled.wait,
                                              request_cancel=job.stop.set)
        self._unsaved_terminals.pop(job.key, None)
        self._jobs[job.key] = job
        try:
            self._serial.submit(self._run, job, owner)
        except BaseException:
            self._release(job, owner, unsaved=True)
            raise

    def _release(self, job, owner, *, unsaved=False):
        with job.registry.paper_gate():
            if self._jobs.get(job.key) is job:
                del self._jobs[job.key]
                if unsaved:
                    self._unsaved_terminals[job.key] = job.task_id
            owner.release()
            job.settled.set()
            if unsaved:
                job.registry.paper_changed(job.paper_id)

    @staticmethod
    def _current(repository, job):
        material = repository.material(job.paper_id, job.material.material_id)
        state = material.processing
        if (not material.same_original(job.material) or state is None or state['task_id'] != job.task_id
                or state['status'] not in ACTIVE_PROCESSING):
            raise StaleWriteError('The captured original or processing task has changed')
        return material, state

    def _run(self, job, owner):
        unsaved = False
        try:
            self._process(job)
        except _ConversionFailed as error:
            unsaved = not self._finish(job, 'failed', str(error), error.warnings)
        except (_Stopped, StaleWriteError, InvalidPaperState):
            unsaved = not self._finish(job, 'cancelled' if job.user_cancelled else 'interrupted', 'Document processing was stopped.')
        except Exception as error:
            _LOG.warning('Could not process document (%s)', type(error).__name__)
            unsaved = not self._finish(job, 'failed', 'The original or necessary document outputs could not be opened or saved.')
        finally:
            self._release(job, owner, unsaved=unsaved)

    def _finish(self, job, status, reason, warnings=()):
        try:
            with job.registry.paper_gate(), job.registry._repository() as repository:
                material, state = self._current(repository, job)
                if job.stop.is_set():
                    status = 'cancelled' if job.user_cancelled else 'interrupted'
                if status == 'interrupted' and state['status'] == 'pending':
                    return True
                save_processing(repository, job.paper_id, material,
                                state | dict(status=status, reason=reason, warnings=list(warnings)))
        except StaleWriteError:
            pass
        except (OSError, PaperStorageError):
            _LOG.warning('Could not settle the document processing state')
            return False
        return True

    def _process(self, job):
        registry, paper_id = job.registry, job.paper_id
        with registry._repository() as repository:
            job.verify()
            material, _ = self._current(repository, job)
            files = DocumentFiles(repository, paper_id, material.material_id)
            with CurrentBodyFile(repository.workspace, material, expected_workspace=repository.database_identity[0]) as original:
                if not material.available or not original.verify():
                    raise _ConversionFailed('The original PDF is missing.', [])
                original_stat = _original_stat(original)
                with files.stage(job.task_id) as output, _converter(
                    original.descriptor, output.descriptor, output.receipt_descriptor
                ) as (process, control):
                    with registry.paper_gate():
                        job.verify()
                        material, state = self._current(repository, job)
                        if not material.available or not original.verify() or _original_stat(original) != original_stat:
                            raise _ConversionFailed('The original PDF changed before processing.', [])
                        save_processing(repository, paper_id, material, state | {'status': 'running'})
                        os.write(control, b'1')
                    exit_code = _wait_for_child(process, job.stop)
                    images, warnings = _receipt(output, exit_code)
                    with registry.paper_gate():
                        job.verify()
                        material, state = self._current(repository, job)
                        if not material.available or not original.verify() or _original_stat(original) != original_stat:
                            raise _ConversionFailed('The original PDF changed during processing.', warnings)
                        result = output.publish(images)
                        save_processing(repository, paper_id, material,
                                        dict(status='succeeded', task_id=job.task_id, result=result, warnings=warnings))
                        output.associated = True
                    self._retire(files, state)

    @staticmethod
    def _retire(files, state):
        if state is not None and (result := state.get('result')) is not None:
            try:
                files.retire(result)
            except (OSError, PaperStorageError):
                _LOG.warning('A replaced document result could not be safely removed')

    def close(self):
        self._serial.shutdown(wait=True)
