"""Managed body ownership and durable completion, using disposable real files/SQLite."""
from uuid import uuid4
from dataclasses import replace
import pytest
from library_helpers import admit_test_paper, read_material_acquisition, seed_body, seed_paper
from allfold.models import ExternalIds
from allfold.persistence.paper_repository import InvalidPaperState, PaperRepository, PaperMetadata, StaleWriteError
from allfold.persistence.body_files import ManagedBodyFiles


def test_download_completion_keeps_manual_edits_and_never_replaces(tmp_path):
    with PaperRepository.create(tmp_path) as repo:
        paper = seed_paper(repo, direct_ids=ExternalIds(doi='10.5555/body'), metadata=PaperMetadata(title='Saved'))
        token = repo.begin_download(paper.token, lifecycle_id=uuid4())
        with ManagedBodyFiles(tmp_path, token) as files:
            proof = files.prepare()
            repo.record_download_output(token, proof)
            # Native stream owns these synthetic bytes; no PDF content validation.
            (tmp_path / proof.temporary).write_bytes(b'synthetic body')
            repo.mark_download_running(token)
            edited = repo.fill_missing_abstract(paper.token, 'My abstract')
            repo.require_download(token)
            size = files.publish(proof)
            saved = repo.complete_download(token, size_bytes=size, is_pdf=files.verify_published(proof, size), source_url='https://publisher.example/body')
            assert saved.metadata == edited.metadata
            assert saved.body.relative_path == token.relative_path
            assert saved.download.status == 'completed'
            assert repo.complete_download(token, size_bytes=size, is_pdf=False) == saved
            with pytest.raises(InvalidPaperState, match='already has a body'):
                repo.begin_download(saved.token, lifecycle_id=uuid4())
            assert repo.get(paper.id) == saved
            files.cleanup(proof, associated=True)
            assert (tmp_path / saved.body.relative_path).read_bytes() == b'synthetic body'


def make_paper(repo, doi='10.5555/body'):
    return seed_paper(repo, direct_ids=ExternalIds(doi=doi), metadata=PaperMetadata(title='Same title'))


@pytest.mark.parametrize('race', ['before', 'after'])
def test_target_conflict_never_overwrites_or_claims(tmp_path, race):
    with PaperRepository.create(tmp_path) as repo:
        paper = make_paper(repo)
        token = repo.begin_download(paper.token, lifecycle_id=uuid4())
        final = tmp_path / token.relative_path
        if race == 'before':
            final.parent.mkdir(parents=True); final.write_bytes(b'unrelated')
        with ManagedBodyFiles(tmp_path, token) as files:
            if race == 'before':
                with pytest.raises(FileExistsError): files.prepare()
            else:
                proof = files.prepare();repo.record_download_output(token, proof)
                (tmp_path / proof.temporary).write_bytes(b'new')
                final.write_bytes(b'unrelated')
                with pytest.raises(FileExistsError):files.publish(proof)
        assert final.read_bytes() == b'unrelated' and repo.get(paper.id).body is None


@pytest.mark.parametrize('changed', ['Documents', '.downloads', 'paper', 'material', 'file'])
def test_replaced_output_objects_are_never_written_published_or_removed(tmp_path, changed):
    from allfold.persistence.paper_database import UnsafePaperDatabase
    with PaperRepository.create(tmp_path) as repo:
        paper=make_paper(repo); token=repo.begin_download(paper.token,lifecycle_id=uuid4())
        with ManagedBodyFiles(tmp_path, token) as files:
            proof=files.prepare()
            final = tmp_path / proof.target
            target = {'Documents': tmp_path / 'Documents', '.downloads': tmp_path / 'Documents/.downloads',
                      'paper': final.parent.parent, 'material': final.parent,
                      'file': tmp_path / proof.temporary}[changed]
            moved=target.with_name(target.name+'.old'); target.rename(moved)
            if changed=='file':target.write_bytes(b'external')
            else:target.mkdir()
            with pytest.raises((UnsafePaperDatabase,FileNotFoundError)):files.publish(proof)
            with pytest.raises((UnsafePaperDatabase,FileNotFoundError)):files.cleanup(proof)
            if changed=='file':assert target.read_bytes()==b'external'
            assert repo.get(paper.id).body is None


@pytest.mark.parametrize('component', ['Documents', '.downloads', 'paper', 'material'])
def test_output_parent_symlink_is_refused(tmp_path, component):
    with PaperRepository.create(tmp_path) as repo:
        paper=make_paper(repo)
        outside=tmp_path/'outside';outside.mkdir()
        documents = tmp_path / 'Documents'
        target = {'Documents': documents, '.downloads': documents / '.downloads',
                  'paper': documents / str(paper.id), 'material': documents / str(paper.id) / 'body'}[component]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(outside, target_is_directory=True)
        token = repo.begin_download(paper.token, lifecycle_id=uuid4())
        with ManagedBodyFiles(tmp_path, token) as files:
            with pytest.raises(OSError):files.prepare()
        assert list(outside.iterdir())==[]


@pytest.mark.parametrize('phase', ['temporary','published'])
def test_process_interruption_keeps_only_proven_outputs_without_replay(tmp_path,phase):
    import subprocess,sys
    with PaperRepository.create(tmp_path) as repo:
        paper=make_paper(repo)
    script='''from pathlib import Path
import os,sys
from uuid import uuid4
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.body_files import ManagedBodyFiles
workspace=Path(sys.argv[1])
with PaperRepository.open(workspace) as repo:
 paper=repo.list_papers()[0];token=repo.begin_download(paper.token,lifecycle_id=uuid4())
 with ManagedBodyFiles(workspace, token) as files:
  proof=files.prepare();repo.record_download_output(token,proof)
  (workspace/proof.temporary).write_bytes(b'partial or closed')
  if sys.argv[2]=='published':files.publish(proof)
  os._exit(17)
'''
    assert subprocess.run([sys.executable,'-c',script,str(tmp_path),phase],check=False).returncode==17
    with PaperRepository.open(tmp_path) as repo:
        repo.interrupt_downloads(uuid4())
        saved=repo.get(paper.id)
        assert saved.download.status=='failed' and saved.download.reason=='interrupted' and saved.body is None
        original = saved.download.output
        new = repo.begin_download(saved.token, lifecycle_id=uuid4())
        assert new.attempt == 2 and new.relative_path != original.target
        with ManagedBodyFiles(tmp_path, new) as files:
            proof = files.prepare()
            assert proof.temporary != original.temporary
            files.cleanup(proof)
        with ManagedBodyFiles(tmp_path, saved.download.token) as files:
            files.cleanup(original)
        assert not (tmp_path / original.temporary).exists() and not (tmp_path / original.target).exists()
        with pytest.raises(StaleWriteError):
            repo.record_download_output(saved.download.token, None)


class ControlledNative:
    """External native boundary, with real Futures and filesystem output."""
    connected = True
    def __init__(self):
        from threading import Event
        self.started=Event();self.clues_started=Event();self.calls=[];self.cancels=[]
    def execute(self,action,data,progress=None,**kwargs):
        from concurrent.futures import Future
        self.calls.append((action,data))
        assert action != 'release_workflow_pages'
        self.result = Future()
        self.started.set()
        if action == 'extract_paper_pdf_clues':
            self.clues_started.set()
        return self.result
    def cancel_task(self,workflow,task):self.cancels.append((workflow,task))
    def finish(self,kind='pdf'):
        data=self.calls[-1][1]
        from pathlib import Path
        output=data['output']
        (Path(data['workspace_root'])/output['temporary']).write_bytes(b'body')
        self.result.set_result(dict(kind=kind,outcome='stream_complete' if kind=='pdf' else kind,
            pdf_type=kind=='pdf',transfer_complete=kind=='pdf',size_bytes=4,
            output_file=output['file'],final_url=data['url']))


def application_host(tmp_path, *, metadata=None, publish_paper_changes=None, additional_identities=()):
    from safety_config_helpers import current_library
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.pdf_rules import PdfCandidate,PdfTarget
    config,*_=current_library(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    if metadata is None:
        metadata = PaperMetadata(title='Same title', abstract='Saved Abstract')
    with PaperRepository.create(workspace) as repo:
        paper=seed_paper(repo, direct_ids=ExternalIds(doi='10.5555/body'),
            metadata=metadata, additional_identities=additional_identities)
    bridge=ControlledNative();host=WorkspaceTaskHost(config,bridge=bridge,publish_paper_changes=publish_paper_changes)
    target=PdfTarget(str(paper.id),doi='10.5555/body',direct_identities=tuple((i.namespace,i.value) for i in paper.identities))
    candidate=PdfCandidate(target,'P1','GENERIC','generic','https://publisher.example.org/body')
    return host,workspace,paper,bridge,candidate


def prepared_application_host(tmp_path, *, metadata=None, service_updates=None, pdf_source=None, prepare=True):
    from allfold.application.browser_runtime import BrowserTaskLock
    from allfold.application.coordinators.login import LoginCoordinator
    from allfold.persistence.user_state import load_user_state, compare_write_user_state
    from test_login import Native, opened
    host, workspace, paper, bridge, candidate = application_host(tmp_path, metadata=metadata)
    saved = load_user_state(host.config_path)
    service = saved.state.access_services[0].model_copy(
        update={'access_method': 'manual'} | (service_updates or {}))
    compare_write_user_state(host.config_path, replace(saved.state, access_services=(service,)), saved.revision)
    native, lock = Native(), BrowserTaskLock()
    login = LoginCoordinator(native, lock)
    if prepare:
        login.start(host.config_path, service_ids=(service.id,))
        result = opened(17)
        if pdf_source:
            result['pdf_source'] = pdf_source
        native.operations.get(timeout=2)[2].set_result(result)
        login.join()
    host.login, host.browser_lock = login, lock
    authority = host._capture_authority(service.id, ())
    return host, workspace, paper, bridge, replace(candidate, access=authority)


@pytest.mark.parametrize('new_request_context', [True, False])
def test_download_revisits_a_challenge_only_when_the_request_context_advances(tmp_path, new_request_context):
    from concurrent.futures import Future
    from pathlib import Path
    from allfold.application.body_downloads import submit_body_download
    host, workspace, paper, bridge, candidate = application_host(tmp_path)

    def execute(action, data, *_args, **_kwargs):
        assert action == 'stream_paper_body'
        bridge.calls.append((action, data))
        result = Future()
        calls = len(bridge.calls)
        if calls < 3:
            advanced = calls == 2 and new_request_context
            result.set_result(dict(outcome='response', kind='response', response=dict(url=candidate.url,
                content_type='text/html', body='Verification', status=403, access='challenge',
                context_changed=False, context_key=('b' if advanced else 'a') * 64)))
        else:
            body, output = b'%PDF-completed-after-access', data['output']
            (Path(data['workspace_root']) / output['temporary']).write_bytes(body)
            result.set_result(dict(outcome='stream_complete', kind='pdf', pdf_type=True,
                transfer_complete=True, size_bytes=len(body), output_file=output['file'], final_url=candidate.url))
        return result

    bridge.execute = execute
    try:
        task = submit_body_download(host, paper, candidates=(candidate,))
        result = task.future.result(3)
        if new_request_context:
            assert result.status == 'completed'
            assert (workspace / result.paper.body.relative_path).read_bytes() == b'%PDF-completed-after-access'
        else:
            assert result.status == 'failed'
        assert [data.get('recover_access', False) for _, data in bridge.calls] == (
            [False, True, True] if new_request_context else [False, True])
    finally:
        host.shutdown()
        host.join()


@pytest.mark.parametrize(('institutional_referer', 'ebsco', 'direct', 'publisher_available'), [
    ('record', 'body', None, False), (None, 'body', None, False), (None, 'no-body', None, False),
    (None, 'body', 'available', False), (None, 'body', 'authorization', False),
    (None, 'body', 'challenge', False), (None, 'body', None, True), (None, 'no-body', None, True),
    (None, 'closed', None, True), (None, 'busy', None, True), (None, 'unknown-type', None, True),
    (None, 'direct-entry', None, False), (None, 'direct-entry', None, True),
])
def test_public_download_tries_prepared_ebsco_before_other_sources(
        tmp_path, institutional_referer, ebsco, direct, publisher_available):
    from concurrent.futures import Future
    from datetime import datetime, timezone
    from pathlib import Path
    import httpx
    from allfold.application.body_downloads import BodyDownloadService
    from allfold.pdf_facts import PdfCandidateFact, PdfDiscoveryFacts
    from safety_config_helpers import A

    doi = '10.5555/body'
    now = datetime.now(timezone.utc)
    article = 'https://publisher.example.org/doi/' + doi
    denied = article + '/article.pdf'
    preprint = 'https://repository.example.org/preprint.pdf'
    record = 'https://research.ebsco.com/c/test-profile/search/details/record'
    search = 'https://research.ebsco.com/c/test-profile/search/results?q=10.5555%2Fbody'
    licensed_pdf = 'https://content.ebscohost.com/cds/retrieve?token=temporary'
    referer = record if institutional_referer == 'record' else institutional_referer
    blocked_direct = direct in {'authorization', 'challenge'}
    facts = (
        PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
            observed_at=now, target_doi=doi, landing_url=article,
            candidates=(PdfCandidateFact(stage='P4', rule_id='GENERIC', url=denied),)),
        PdfDiscoveryFacts(source='openalex', capability='openalex-locations', status='complete',
            observed_at=now, target_doi=doi,
            candidates=(PdfCandidateFact(stage='P5', rule_id='OPENALEX', url=preprint),)),
    )
    prepare = ebsco != 'direct-entry'
    has_licensed_body = ebsco in {'body', 'unknown-type'} or not prepare and not publisher_available
    metadata = PaperMetadata(title='Same title', abstract='Saved Abstract', publication_type=None if ebsco == 'unknown-type' else 'journal',
        journal_issns=(A,), discovery_facts=facts)
    host, workspace, paper, bridge, bound = prepared_application_host(tmp_path, metadata=metadata,
        service_updates={'name': 'Licensed Library', 'access_url': 'https://proxy.example.org/library'},
        pdf_source='ebsco', prepare=prepare)
    if ebsco == 'closed':
        host.login.invalidate_pages((17,))
    owner = None
    if ebsco == 'busy':
        owner = host.browser_lock.acquire('login', scopes=(bound.access.service_scope,))
        assert owner is not None

    def execute(action, data, progress=None, **kwargs):
        bridge.calls.append((action, data))
        result = Future()
        if action == 'extract_paper_pdf_clues':
            source = data.get('prepared_source')
            institutional = source in {'ebsco', 'ebsco-viewer'}
            link = direct and source == 'ebsco'
            if institutional:
                assert data['service_id'] == bound.access.service_id
                assert data['access_url'] == 'https://proxy.example.org/library'
                assert data['identity']['doi'] == doi and data['target_title'] == metadata.title
                if source == 'ebsco-viewer':
                    assert data['prepared_record'] == record
                if not has_licensed_body:
                    result.set_result(dict(outcome='no_result',
                        diagnostic={'kind': 'navigation', 'reason': 'content_access_blocked'}))
                    return result
            result.set_result(dict(outcome='retrieved', pdf_clues=dict(status='complete',
                observed_at='2026-11-19T08:00:00.000Z', landing_url=record if institutional else article,
                platform='ebsco' if institutional else 'generic', content_type='journal-article',
                identifiers=[], diagnostics=[], candidates=[dict(stage='P4', rule_id='R073',
                    url=licensed_pdf, referer=search if link else referer,
                    field='ebsco_download_link' if link else None)] if institutional else [])))
        elif data['url'] == denied and not publisher_available:
            result.set_result(dict(kind='response', outcome='response', response=dict(url=denied,
                status=403, content_type='text/html', body='Access required', access='authorization')))
        else:
            assert action == 'stream_paper_body'
            if data['url'] == licensed_pdf:
                assert data['service_id'] == bound.access.service_id
                if blocked_direct and data['referer'] == search:
                    result.set_result(dict(kind='response', outcome='response', response=dict(url=licensed_pdf,
                        status=403, content_type='text/html', body='Use the Reader', access=direct)))
                    return result
                assert data['referer'] == (search if direct == 'available' else referer)
                body = b'%PDF-licensed'
            elif data['url'] == denied:
                assert 'service_id' not in data
                body = b'%PDF-publisher'
            else:
                assert data['url'] == preprint and 'service_id' not in data
                body = b'%PDF-preprint'
            output = data['output']
            (Path(data['workspace_root']) / output['temporary']).write_bytes(body)
            result.set_result(dict(kind='pdf', outcome='stream_complete', pdf_type=True,
                transfer_complete=True, size_bytes=len(body), output_file=output['file'], final_url=data['url']))
        return result

    bridge.execute = execute
    try:
        service = BodyDownloadService(host, http_options={'resolver': lambda *_: ('8.8.8.8',),
            'transport': httpx.MockTransport(lambda _: httpx.Response(404))})
        task = service.start_material(paper.id, paper.repository_id, kind='body', operation='download')
        result = task.future.result(3)
        assert result.status == 'completed'
        if has_licensed_body:
            expected = b'%PDF-licensed'
        elif publisher_available:
            expected = b'%PDF-publisher'
        else:
            expected = b'%PDF-preprint'
        assert (workspace / result.paper.body.relative_path).read_bytes() == expected
        assert result.paper.id == paper.id
        assert result.paper.body.pdf_source == ('P4' if has_licensed_body or publisher_available else 'P5')
        if ebsco in {'no-body', 'closed'}:
            assert result.paper.body.fallback_used
        if ebsco == 'busy':
            assert not result.paper.body.fallback_used
        document_sources = [data.get('prepared_source') for action, data in bridge.calls if action == 'extract_paper_pdf_clues']
        if not prepare:
            assert bridge.calls[0][1].get('url') == denied
            assert document_sources == ([] if publisher_available else ['ebsco'])
        elif ebsco == 'busy':
            assert document_sources == []
        else:
            first_action, first_request = bridge.calls[0]
            assert first_action == 'extract_paper_pdf_clues' and first_request['prepared_source'] == 'ebsco'
            expected_sources = ['ebsco', 'ebsco-viewer'] if blocked_direct else ['ebsco']
            assert document_sources == (expected_sources if has_licensed_body or publisher_available else ['ebsco', None])
        assert not any(data.get('recover_access') for _, data in bridge.calls)
        assert any(data.get('url') == denied for _, data in bridge.calls) is (not prepare or not has_licensed_body)
        assert any(data.get('url') == preprint for _, data in bridge.calls) is (not has_licensed_body and not publisher_available)
        assert len(host.browser_lock.owners) == int(owner is not None)
    finally:
        if owner is not None:
            host.browser_lock.release(owner)
        host.shutdown()
        host.join()


def test_service_change_stops_only_active_access_and_releases_scope_before_oa(tmp_path):
    from threading import Event, Thread
    from dataclasses import replace
    from allfold.application.body_downloads import submit_body_download, BodyDownloadService
    host, workspace, paper, bridge, bound = prepared_application_host(tmp_path)
    independent = replace(bound, url='https://repository.example.org/body.pdf', stage='P5', access=None)
    canceled, drained, errors = Event(), Event(), []
    cancel = bridge.cancel_task
    def cancel_native(workflow, task):
        cancel(workflow, task)
        canceled.set()
    bridge.cancel_task = cancel_native
    try:
        task = submit_body_download(host, paper, candidates=(bound, independent))
        assert bridge.started.wait(2)
        operation = task.access_operation
        data = bridge.calls[-1][1]
        assert data['service_id'] == bound.access.service_id
        assert task.authority.service_id is None and not task.authority.native_access().payload()
        unrelated = host.begin_change(services=('svc_'+'f'*32,))
        assert not unrelated.targets
        host.drain_change(unrelated); host.finish_change(unrelated)
        operation.guard()
        assert not canceled.is_set()
        change = host.begin_change(services=(bound.access.service_id,))
        assert change.targets == (operation,) and not task.cancel_event.is_set()
        def drain():
            try:
                host.drain_change(change)
            except BaseException as error:
                errors.append(error)
            finally:
                drained.set()
        worker = Thread(target=drain); worker.start()
        assert canceled.wait(2) and not drained.is_set() and not task.future.done()
        bridge.started.clear()
        bridge.result.set_result(dict(kind='cancelled', outcome='cancelled', resource_closed=True))
        assert bridge.started.wait(2) and len(bridge.calls) == 2
        assert drained.wait(2)
        worker.join(); assert not errors
        host.finish_change(change)
        assert 'service_id' not in bridge.calls[-1][1]
        assert not host.browser_lock.conflicts((bound.access.service_scope,))
        # Changing the previous Service again cannot address the new OA owner.
        later = host.begin_change(services=(bound.access.service_id,))
        assert not later.targets and len(bridge.cancels) == 1
        host.drain_change(later); host.finish_change(later)
        bridge.finish()
        result = task.future.result(3)
        assert result.status == 'completed' and result.paper.body.pdf_source == 'P5' and result.paper.body.fallback_used
        from allfold.application.paper_projection import PaperProjection
        sources = PaperProjection(host).single(result.paper.id, result.paper.repository_id)['paper']['download']['source_observations']
        assert any(item['pdf_reason'] == 'service-invalidated' and item['service_id'] == bound.access.service_id for item in sources)
        assert task.access_operation is None and not task.cancel_event.is_set() and not host.browser_lock.owners
        assert (workspace/result.paper.body.relative_path).read_bytes() == b'body'
    finally:
        if hasattr(bridge, 'result') and not bridge.result.done():
            bridge.result.set_result(dict(kind='cancelled', outcome='cancelled'))
        if host._change is not None:
            host.finish_change(host._change)
        host.shutdown(); host.join()


def test_completed_access_is_released_before_service_change_during_publication(tmp_path, monkeypatch):
    from allfold.application.body_downloads import submit_body_download
    host, workspace, paper, bridge, bound = prepared_application_host(tmp_path)
    publish, changes = ManagedBodyFiles.publish, []
    def after_transfer(files, output):
        change = host.begin_change(services=(bound.access.service_id,))
        changes.append(change)
        assert not change.targets and not host.browser_lock.owners
        host.drain_change(change); host.finish_change(change)
        return publish(files, output)
    monkeypatch.setattr(ManagedBodyFiles, 'publish', after_transfer)
    try:
        task = submit_body_download(host, paper, candidates=(bound,))
        assert bridge.started.wait(2)
        bridge.finish()
        result = task.future.result(3)
        assert result.status == 'completed' and len(changes) == 1 and result.paper.id == paper.id
        assert result.paper.download.token == task.download_token and not bridge.cancels and not host.active
    finally:
        if hasattr(bridge, 'result') and not bridge.result.done():
            bridge.result.set_result(dict(kind='cancelled', outcome='cancelled'))
        if host._change is not None:
            host.finish_change(host._change)
        host.shutdown(); host.join()


def test_current_ieee_reader_response_finishes_the_same_body_attempt(tmp_path):
    from dataclasses import replace
    import time
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    article='https://ieeexplore.ieee.org/document/12345'
    reader='https://ieeexplore.ieee.org/stamp/stamp.jsp?arnumber=12345'
    pdf='https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?arnumber=12345'
    candidate=replace(candidate,target=replace(candidate.target,article_url=article),
        url=reader,platform='ieee',rule_id='R025')
    try:
        task=submit_body_download(host,paper,candidates=(candidate,))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=reader,content_type='text/html',status=200,
            body='<html><iframe src="'+pdf+'"></iframe></html>',access=None)))
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:
            time.sleep(.005)
        assert len(bridge.calls)==2, 'A qualified current reader must continue to its PDF'
        assert bridge.calls[-1][1]['url']==pdf
        assert bridge.calls[-1][1]['attempt']==task.download_token.attempt
        bridge.finish()
        result=task.future.result(2)
        assert result.status=='completed'
        assert (workspace/result.paper.body.relative_path).read_bytes()==b'body'
        from allfold.application.body_downloads import BodyDownloadService
        from allfold.application.paper_projection import PaperProjection
        observations=PaperProjection(host).single(result.paper.id, result.paper.repository_id)['paper']['download']['source_observations']
        assert {item['pdf_attempt'] for item in observations}=={1}
        assert not any(item['subsequent_attempted'] for item in observations)
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():
            bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


@pytest.mark.parametrize('url,location,source',[
    ('https://academic.oup.com/nar/article-pdf/51/2/870/48929720/gkac1225.pdf',
        'https://watermark02.silverchair.com/gkac1225.pdf?token=transient','https://watermark02.silverchair.com/'),
    ('https://www.sciencedirect.com/science/article/pii/S0047259X2400006X/pdfft?md5=transient',
        'https://pdf.sciencedirectassets.com/272481/1-s2.0-S0047259X2400006X/main.pdf?token=transient','https://pdf.sciencedirectassets.com/'),
    ('https://publisher.example.org/body', 'https://files.example.net/Changed/Body.PDF?Signature=A%2FB',
        'https://files.example.net/'),
])
def test_observed_publisher_cdn_redirect_is_requalified_before_the_next_get(tmp_path,url,location,source):
    from dataclasses import replace
    import time
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    candidate=replace(candidate,url=url)
    try:
        task=submit_body_download(host,paper,candidates=(candidate,))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='redirect',outcome='response',response=dict(
            url=url,status=302,location=location)))
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:
            time.sleep(.005)
        assert len(bridge.calls)==2, 'An observed public redirect needs a newly checked request'
        assert bridge.calls[-1][1]['url']==location
        bridge.finish()
        result=task.future.result(2)
        assert result.status=='completed'
        assert result.paper.body.pdf_source==candidate.stage and not result.paper.body.fallback_used
        assert result.paper.body.source_url==source
        assert 'transient' not in str(result.paper.body)
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():
            bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


@pytest.mark.parametrize('location', ['https://files.example.net/body.pdf', 'https://api.elsevier.com/unscoped/body.pdf'])
def test_observed_api_redirect_retains_source_without_forwarding_scoped_key(tmp_path,location):
    from dataclasses import replace
    import time
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    candidate=replace(candidate,url='https://api.elsevier.com/content/article/doi/10.5555/body',
        stage='P2',rule_id='API06',platform='sciencedirect',credential='elsevier')
    try:
        task=submit_body_download(host,paper,candidates=(candidate,),http_options={'credentials':(('elsevier','fixture-key'),)})
        assert bridge.started.wait(2)
        assert bridge.calls[-1][1]['pdf_credential']=={'kind':'elsevier','value':'fixture-key'}
        bridge.result.set_result(dict(kind='redirect',response=dict(url=candidate.url,status=302,location=location)))
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==2 and bridge.calls[-1][1]['url']==location
        assert 'pdf_credential' not in bridge.calls[-1][1]
        bridge.finish()
        result=task.future.result(2)
        assert result.status=='completed' and result.paper.body.pdf_source=='P2' and not result.paper.body.fallback_used
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


@pytest.mark.parametrize('tracking',['','?ref=pdf_download&fr=RR-2'])
def test_sciencedirect_article_return_refreshes_current_signed_pdf_from_document(tmp_path,tracking):
    from dataclasses import replace
    import time
    from test_document_metadata import envelope,pdf_clues
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    article='https://www.sciencedirect.com/science/article/pii/S0047259X2400006X'
    candidate=replace(candidate,target=replace(candidate.target,article_url=article),url=article)
    try:
        task=submit_body_download(host,paper,candidates=(candidate,))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=article+tracking,content_type='text/html',status=200,body='<title>ScienceDirect article</title>',access=None)))
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==2 and bridge.calls[-1][0]=='extract_paper_pdf_clues'
        assert 'reader' not in bridge.calls[-1][1]
        assert bridge.calls[-1][1]['identity']['confirmed_article_url']==article
        pdf='https://pdf.sciencedirectassets.com/1-s2.0-S0047259X2400006X/main.pdf?token=transient'
        bridge.result.set_result(envelope() | {'pdf_clues':pdf_clues(platform='sciencedirect',landing_url=article,
            candidates=[dict(stage='P1',rule_id='R024',url=pdf)])})
        until=time.monotonic()+2
        while (bridge.calls[-1][0]!='stream_paper_body' or len(bridge.calls)<3) and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert bridge.calls[-1][0]=='stream_paper_body' and bridge.calls[-1][1]['url']==pdf
        bridge.finish()
        assert task.future.result(2).status=='completed'
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


@pytest.mark.parametrize('signed',[True,False])
def test_ordinary_sciencedirect_get_streams_before_any_article_or_reader_read(tmp_path,signed):
    from dataclasses import replace
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    article='https://www.sciencedirect.com/science/article/pii/S0047259X2400006X'
    url=article+'/pdfft'+('?md5=CuR%2Brent&Expires=9999999999' if signed else '')
    candidate=replace(candidate,target=replace(candidate.target,article_url=article),url=url,
        platform='sciencedirect',rule_id='R024',referer=article)
    try:
        task=submit_body_download(host,paper,candidates=(candidate,))
        assert bridge.started.wait(2)
        assert bridge.calls[-1][0]=='stream_paper_body'
        assert bridge.calls[-1][1]['url']==url and bridge.calls[-1][1]['referer']==article
        bridge.finish()
        assert task.future.result(2).status=='completed'
        assert len(bridge.calls)==1
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


def test_sciencedirect_article_backlink_uses_reader_then_session(tmp_path):
    from dataclasses import replace
    import time
    from test_document_metadata import envelope,pdf_clues
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    article='https://www.sciencedirect.com/science/article/pii/S0047259X2400006X'
    candidate=replace(candidate,target=replace(candidate.target,article_url=article),url=article+'/pdfft?md5=current')
    pdf='https://pdf.sciencedirectassets.com/1-s2.0-S0047259X2400006X/main.pdf?token=current'
    try:
        task=submit_body_download(host,paper,candidates=(candidate,))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=candidate.url,content_type='text/html',status=200,access=None,
            body='<div id="redirect-message"><a href="'+article+'?ref=pdf">View article</a></div>')))
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert bridge.calls[-1][0]=='extract_paper_pdf_clues'
        assert bridge.calls[-1][1]['reader']['url']==candidate.url
        bridge.result.set_result(envelope() | {'pdf_clues':pdf_clues(platform='sciencedirect',landing_url=candidate.url,
            candidates=[dict(stage='P4',rule_id='R024',url=pdf,referer=candidate.url)])})
        until=time.monotonic()+2
        while bridge.calls[-1][0]!='stream_paper_body' and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert bridge.calls[-1][0]=='stream_paper_body' and bridge.calls[-1][1]['url']==pdf
        bridge.finish()
        assert task.future.result(2).status=='completed'
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


@pytest.mark.parametrize('destination', ['same', 'https://files.example.net/Body.PDF?Signature=A%2FB'])
def test_reader_navigation_or_access_progress_returns_to_session_without_dom_links(tmp_path,destination):
    from dataclasses import replace
    import time
    from test_document_metadata import envelope,pdf_clues
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    article='https://www.sciencedirect.com/science/article/pii/S0047259X2400006X'
    candidate=replace(candidate,target=replace(candidate.target,article_url=article),url=article+'/pdfft',
        rule_id='R024',platform='sciencedirect')
    url=candidate.url if destination=='same' else destination
    def dispatched(count):
        until=time.monotonic()+2
        while len(bridge.calls)<count and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==count
    try:
        task=submit_body_download(host,paper,candidates=(candidate,))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=candidate.url,content_type='text/html',status=200,body='<title>Reader</title>')))
        dispatched(2)
        assert bridge.calls[-1][0]=='extract_paper_pdf_clues'
        bridge.result.set_result(envelope() | {'pdf_clues':pdf_clues(platform='sciencedirect',landing_url=url),
            'reader_result':dict(url=url,referer=candidate.url,context_changed=destination=='same',context_key='a'*64)})
        dispatched(3)
        assert bridge.calls[-1][0]=='stream_paper_body'
        assert (bridge.calls[-1][1]['url'],bridge.calls[-1][1]['referer'])==(url,candidate.url)
        bridge.finish()
        result=task.future.result(2)
        assert result.status=='completed' and result.paper.body.pdf_source==candidate.stage
        assert not result.paper.body.fallback_used
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


@pytest.mark.parametrize('location',[
    'ftp://files.example.net/body.pdf',
    'http://127.0.0.1/private.pdf',
    'https://username:fixture@files.example.net/body.pdf',
])
def test_invalid_native_redirect_dto_never_starts_another_request(tmp_path,location):
    from dataclasses import replace
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    url='https://academic.oup.com/nar/article-pdf/51/2/870/48929720/gkac1225.pdf'
    try:
        task=submit_body_download(host,paper,candidates=(replace(candidate,url=url),))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='redirect',outcome='response',response=dict(
            url=url,status=302,location=location)))
        result=task.future.result(2)
        # Main must refuse these targets itself. A malformed trusted bridge DTO
        # is also refused before it can become a new network capability.
        assert result.status=='local_failure' and len(bridge.calls)==1
        with PaperRepository.open(workspace) as repo:
            assert repo.get(paper.id).body is None and repo.get(paper.id).download.output is None
    finally:
        host.shutdown();host.join()


def test_current_reader_cycle_settles_without_repeating_the_request(tmp_path):
    from dataclasses import replace
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    url='https://ieeexplore.ieee.org/stamp/stamp.jsp?arnumber=12345'
    try:
        task=submit_body_download(host,paper,candidates=(replace(candidate,url=url),))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=url,content_type='text/html',status=200,
            body='<iframe src="'+url+'"></iframe>',access=None)))
        result=task.future.result(2)
        assert result.status!='completed' and len(bridge.calls)==1
        assert not host.active
    finally:
        host.shutdown();host.join()


@pytest.mark.parametrize('access',[None,'challenge'])
def test_reader_alternatives_continue_after_empty_or_blocked_response(tmp_path,access):
    from dataclasses import replace
    import time
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    reader='https://ieeexplore.ieee.org/stamp/stamp.jsp?arnumber=12345'
    empty='https://cdn.example.org/empty.pdf';good='https://cdn.example.org/good.pdf'
    try:
        task=submit_body_download(host,paper,candidates=(replace(candidate,url=reader),))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=reader,content_type='text/html',status=200,
            body='<iframe src="'+empty+'"></iframe><iframe src="'+good+'"></iframe>',access=None)))
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==2
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=empty,content_type='text/html',status=200,body='<html>No PDF here</html>',access=access)))
        until=time.monotonic()+2
        while len(bridge.calls)<3 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        expected = 3
        if access == 'challenge':
            action, payload = bridge.calls[-1]
            assert action == 'stream_paper_body' and payload['url'] == empty and payload['recover_access'] is True
            bridge.result.set_result(dict(kind='failed', outcome='failed', diagnostic_code='access-challenge'))
            expected = 4
            while len(bridge.calls)<expected and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==expected and bridge.calls[-1][1]['url']==good
        bridge.finish()
        result=task.future.result(2)
        assert result.status=='completed' and result.paper.body.fallback_used
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


def test_challenged_cdn_runs_owned_browser_recovery_before_resuming_stream(tmp_path):
    import time
    from allfold.application.body_downloads import submit_body_download

    host, workspace, paper, bridge, candidate = application_host(tmp_path)
    cdn = 'https://cdn.example.org/article.pdf?Signature=test'
    article = 'https://publisher.example.org/article'

    def next_request(count):
        until = time.monotonic() + 2
        while len(bridge.calls) < count and not task.future.done() and time.monotonic() < until:
            time.sleep(.005)
        assert len(bridge.calls) == count
        return bridge.calls[-1]

    try:
        task = submit_body_download(host, paper, candidates=(replace(candidate, url=cdn, referer=article),))
        next_request(1)
        bridge.result.set_result(dict(kind='response', outcome='response', response=dict(
            url=cdn, content_type='text/html', status=403, body='<title>Just a moment...</title>', access='challenge')))
        action, recovery = next_request(2)
        assert action == 'stream_paper_body'
        assert (recovery['url'], recovery['referer'], recovery['recover_access']) == (cdn, article, True)
        assert recovery['paper_id'] == str(paper.id)
        assert recovery['parent_task_id'] == bridge.calls[0][1]['parent_task_id'] == task.task_id
        assert recovery['workflow_id'] == bridge.calls[0][1]['workflow_id']
        assert not task.future.done()
        bridge.finish()
        result = task.future.result(2)
        assert result.status == 'completed'
        assert (workspace / result.paper.body.relative_path).is_file()
    finally:
        if hasattr(bridge, 'result') and not bridge.result.done():
            bridge.result.set_result(dict(kind='cancelled', outcome='cancelled'))
        host.shutdown()
        host.join()


@pytest.mark.parametrize('reason',['cancelled','expired'])
def test_known_reader_cancellation_retains_its_terminal_after_native_cleanup(tmp_path,reason):
    from dataclasses import replace
    import time
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    reader='https://ieeexplore.ieee.org/stamp/stamp.jsp?arnumber=12345'
    try:
        task=submit_body_download(host,paper,candidates=(replace(candidate,url=reader),),caller_deadline=time.monotonic()+.5)
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=reader,content_type='text/html',status=200,
            body='<title>Just a moment...</title>',access='challenge')))
        until=time.monotonic()+.3
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==2 and bridge.calls[-1][0]=='extract_paper_pdf_clues'
        if reason=='cancelled':task.registry._cancel_target(task)
        else:assert task.cancel_event.wait(1)
        assert host.active and not task.future.done() and not task.future.cancel()
        bridge.result.set_result(dict(diagnostic=dict(code='canceled' if reason=='cancelled' else 'timeout',stage='navigation')))
        result=task.future.result(2)
        assert result.status==reason
        with PaperRepository.open(workspace) as repo:
            saved=repo.get(paper.id)
            assert saved.download.status=='cancelled' and saved.download.reason==reason
            assert saved.body is None and saved.download.output is None
        assert not host.active and bridge.calls[-1][0]=='extract_paper_pdf_clues'
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


@pytest.mark.parametrize('operation', ['shutdown', 'switch', 'unconfirmed', 'replaced-repository'])
def test_download_reader_retains_original_identity_and_waits_for_native_settlement(tmp_path, operation):
    from concurrent.futures import ThreadPoolExecutor
    from allfold.application.body_downloads import submit_body_download
    from allfold.application.browser_runtime import BrowserTaskLock
    from allfold.persistence.paper_database import UnsafePaperDatabase
    from allfold.persistence.paper_models import DirectIdentity

    host, workspace, paper, bridge, candidate = application_host(tmp_path,
        additional_identities=(DirectIdentity('doi', '10.1111/alias'),))
    host.browser_lock = BrowserTaskLock()
    article = 'https://ieeexplore.ieee.org/document/12345'
    reader = 'https://ieeexplore.ieee.org/stamp/stamp.jsp?arnumber=12345'
    candidate = replace(candidate, target=replace(candidate.target, article_url=article), url=reader)
    assert paper.identities[0].value == '10.1111/alias' and paper.primary_identity.value == '10.5555/body'
    closed = {'diagnostic': {'code': 'canceled', 'stage': 'navigation'}, 'resource_closed': True}
    task = submit_body_download(host, paper, candidates=(candidate,))
    try:
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response', outcome='response', response=dict(
            url=reader, content_type='text/html', status=200,
            body='<title>Just a moment...</title>', access='challenge')))
        assert bridge.clues_started.wait(2)
        action, data = bridge.calls[-1]
        assert action == 'extract_paper_pdf_clues'
        assert data['identity'] == {'doi': '10.5555/body', 'doi_aliases': ['10.1111/alias'], 'confirmed_article_url': article}
        assert data['paper_id'] == str(paper.id) and len(data['workspace_identity']) == 64
        assert data['workflow_id'] == task.workflow_id and data['parent_task_id'] == task.task_id
        assert data['task_id'] != task.task_id and 'wantAbstract' not in data
        assert host.browser_owner_ids and host.active and not task.future.done()

        if operation == 'unconfirmed':
            bridge.result.set_result(closed | {'resource_closed': False})
            assert task.future.result(3).status == 'local_failure'
            assert host.active and host.browser_owner_ids and task.cleanup_failed and not task.released
            assert any(fault['phase'] == 'body-reader-cleanup' for fault in task.registry.faults)
            with pytest.raises(InvalidPaperState, match='could not be confirmed'):
                task.registry.release(task)
            return

        if operation == 'replaced-repository':
            workspace.rename(tmp_path / 'original-workspace')
            workspace.mkdir()
            with PaperRepository.create(workspace) as repository:
                replacement_id = repository.repository_id
            bridge.result.set_result(closed)
            with pytest.raises(UnsafePaperDatabase, match='replaced'):
                task.future.result(3)
            assert not host.active and not host.browser_owner_ids and task.released
            with PaperRepository.open(workspace) as repository:
                assert repository.repository_id == replacement_id and repository.list_papers() == ()
            return

        change = None
        with ThreadPoolExecutor(max_workers=1) as pool:
            if operation == 'shutdown':
                host.shutdown()
                pending = pool.submit(host.join)
            else:
                change = host.begin_change(whole=True)
                pending = pool.submit(host.drain_change, change)
            try:
                assert task.cancel_event.wait(2)
                assert not pending.done() and host.browser_owner_ids and not task.future.done()
                assert host.settings_lock.acquire(timeout=1)
                host.settings_lock.release()
                with PaperRepository.open(workspace) as repository:
                    assert repository.get(paper.id).body is None
            finally:
                bridge.result.set_result(closed)
            pending.result(3)
        assert (data['workflow_id'], data['task_id']) in bridge.cancels
        assert task.future.result(3).status == 'cancelled'
        assert not host.active and not host.browser_owner_ids
        assert [action for action, _ in bridge.calls] == ['stream_paper_body', 'extract_paper_pdf_clues']
        with PaperRepository.open(workspace) as repository:
            saved = repository.get(paper.id)
            assert saved.metadata == paper.metadata and saved.body is None
        if change is not None:
            text = host.config_path.read_text()
            host.config_path.write_text(text.replace('output_dir: workspace', 'output_dir: other-repository'))
            replacement = tmp_path / 'other-repository'
            replacement.mkdir()
            with PaperRepository.create(replacement) as repository:
                new_repository_id = repository.repository_id
            host.publish_configuration(host.read_configuration())
            host.finish_change(change)
            assert host.current().repository_id == new_repository_id != task.registry.repository_id
            with pytest.raises(StaleWriteError, match='Repository'):
                submit_body_download(host, paper, candidates=(candidate,))
    finally:
        if hasattr(bridge, 'result') and not bridge.result.done():
            bridge.result.set_result(closed)
        if host._change is not None:
            host.finish_change(host._change)
        host.shutdown()
        if operation == 'unconfirmed' and task.cleanup_failed:
            with pytest.raises(RuntimeError, match='could not be settled'):
                host.join()
        else:
            host.join()


@pytest.mark.parametrize('code',['content_access_blocked','site_restricted'])
def test_native_document_access_barrier_continues_queued_body_alternatives(tmp_path,code):
    from dataclasses import replace
    import time
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    reader='https://ieeexplore.ieee.org/stamp/stamp.jsp?arnumber=12345'
    try:
        task=submit_body_download(host,paper,candidates=(replace(candidate,url=reader),candidate))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=reader,content_type='text/html',status=200,body='<html>Reader</html>',access=None)))
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==2
        bridge.result.set_result(dict(diagnostic=dict(code=code,stage='navigation')))
        until=time.monotonic()+2
        while len(bridge.calls)<3 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==3
        bridge.finish()
        result=task.future.result(2)
        assert result.status=='completed' and result.paper.body.fallback_used
        assert [a for a,_ in bridge.calls]==['stream_paper_body','extract_paper_pdf_clues','stream_paper_body']
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


@pytest.mark.parametrize('status,body',[
    (418,'<title>Unusual Traffic Detected (Error 418)</title>'),
    (200,'<p>CPE00001</p><p>There was a problem providing the content you requested</p>'),
    (200,'<iframe src="/_Incapsula_Resource?edet=15&incident_id=123-456">Request unsuccessful. Incapsula incident ID: 123-456</iframe>'),
])
def test_http_access_barriers_continue_queued_body_alternatives(tmp_path,status,body):
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    from dataclasses import replace
    try:
        task=submit_body_download(host,paper,candidates=(candidate,replace(candidate,url=candidate.url+'?next=1')))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=candidate.url,content_type='text/html',status=status,body=body,access=None)))
        import time
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==2
        bridge.finish()
        result=task.future.result(2)
        assert result.status=='completed' and result.paper.body.fallback_used
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


@pytest.mark.parametrize('body',[
    '<div hidden>CPE00001 There was a problem providing the content you requested</div><p>Article</p>',
    '<div aria-hidden="true">CPE00001 There was a problem providing the content you requested</div><p>Article</p>',
    '<div style="display:none">CPE00001 There was a problem providing the content you requested</div><p>Article</p>',
    '<script>const error="CPE00001";</script>'+'<p>Article</p>'*4100,
    '<p>Article</p>'*4100+'<iframe src="/_Incapsula_Resource?edet=15">Request unsuccessful. Incapsula incident ID: 123-456</iframe>',
],ids=['hidden','aria-hidden','style-hidden','large-script','large-side-frame'])
def test_unconfirmed_access_hints_do_not_drop_qualified_alternatives(tmp_path,body):
    from dataclasses import replace
    import time
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    try:
        task=submit_body_download(host,paper,candidates=(candidate,replace(candidate,url=candidate.url+'?next=1')))
        assert bridge.started.wait(2)
        bridge.result.set_result(dict(kind='response',outcome='response',response=dict(
            url=candidate.url,content_type='text/html',status=200,body=body,access=None)))
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==2
        bridge.finish()
        assert task.future.result(2).status=='completed'
    finally:
        if hasattr(bridge,'result') and not bridge.result.done():bridge.result.set_result(dict(kind='cancelled',outcome='cancelled'))
        host.shutdown();host.join()


def test_completed_body_survives_temporary_cleanup_and_late_cancellation(tmp_path, monkeypatch):
    import allfold.persistence.body_files as bf
    from allfold.application.body_downloads import submit_body_download
    from allfold.application.local_body import LocalBodyService
    from concurrent.futures import Future
    host, workspace, paper, bridge, candidate = application_host(tmp_path)
    complete = PaperRepository.complete_download
    try:
        task = submit_body_download(host, paper, candidates=(candidate,))
        assert bridge.started.wait(2)
        with monkeypatch.context() as patch:
            def denied(*args, **kwargs):
                raise PermissionError('controlled temporary unlink failure')
            patch.setattr(bf.os, 'unlink', denied)
            def complete_then_cancel(*args, **kwargs):
                saved = complete(*args, **kwargs)
                task.cancel_event.set()
                return saved
            patch.setattr(PaperRepository, 'complete_download', complete_then_cancel)
            bridge.finish()
            result = task.future.result(3)
        assert result.status == 'completed' and not host.active
        final = workspace / result.paper.body.relative_path
        assert final.read_bytes() == b'body' and final.stat().st_nlink == 2
        assert host.current().faults[-1]['phase'] == 'body-file-cleanup'
        def local(action, data, *args, **kwargs):
            assert action == 'local_paper_body'
            done = Future()
            done.set_result({'outcome': 'opened' if data['action'] == 'open' else 'locate_requested'})
            return done
        bridge.execute = local
        assert LocalBodyService(host)(result.paper).status == 'opened'
        assert LocalBodyService(host)(result.paper, action='locate').status == 'locate_requested'
    finally:
        host.shutdown(); host.join()


@pytest.mark.parametrize('auxiliary', ['.downloads', '.downloads/.cleanup'])
def test_published_body_settles_after_an_auxiliary_directory_moves(tmp_path, monkeypatch, auxiliary):
    import allfold.persistence.body_files as body_files
    from allfold.application.body_downloads import submit_body_download

    host, workspace, paper, bridge, candidate = application_host(tmp_path)
    documents = workspace / 'Documents'
    active = documents / auxiliary
    moved = active.with_name('moved-auxiliary')
    final_path = None
    real_fsync = body_files.os.fsync

    def fsync_then_move(descriptor):
        real_fsync(descriptor)
        if final_path is not None and final_path.exists() and not moved.exists():
            active.rename(moved)
            active.mkdir(mode=0o700)
            (active / 'unrelated').write_bytes(b'untouched')

    monkeypatch.setattr(body_files.os, 'fsync', fsync_then_move)
    try:
        task = submit_body_download(host, paper, candidates=(candidate,))
        assert bridge.started.wait(2)
        final_path = workspace / task.download_token.relative_path
        temporary = workspace / bridge.calls[-1][1]['output']['temporary']
        bridge.finish()
        result = task.future.result(3)
        assert result.status == 'completed' and not host.active
        assert (workspace / result.paper.body.relative_path).read_bytes() == b'body'
        assert (active / 'unrelated').read_bytes() == b'untouched'
        retained_temporary = moved / temporary.name if auxiliary == '.downloads' else temporary
        assert retained_temporary.read_bytes() == b'body'
        if auxiliary == '.downloads/.cleanup':
            assert list(moved.iterdir()) == []
    finally:
        if hasattr(bridge, 'result') and not bridge.result.done():
            bridge.result.set_result({'kind': 'cancelled', 'outcome': 'cancelled'})
        host.shutdown()
        host.join()


@pytest.mark.parametrize(('kind', 'phase'), [
    ('supplement', 'temporary'), ('supplement', 'published'), ('body', 'published'),
])
def test_explicit_repair_settles_only_the_interrupted_target(tmp_path, kind, phase):
    from pathlib import Path
    from allfold.application.body_downloads import BodyDownloadService
    from allfold.application.workspace_tasks import WorkspaceTaskHost

    host, workspace, paper, _, _ = application_host(tmp_path)
    selected = tmp_path / ('original.pdf' if kind == 'body' else 'data.csv')
    signature = b'%PDF-' if kind == 'body' else b''
    selected.write_bytes(signature + b'original data')
    try:
        service = BodyDownloadService(host)
        imported = service.start_material(paper.id, paper.repository_id, kind=kind, operation='import',
            selected_path=selected)
        assert imported.future.result(3).status == 'completed'
        material, = read_material_acquisition(service, paper).materials
        Path(service.locate(paper.id, paper.repository_id, material.material_id).path).unlink()
        assert service.locate(paper.id, paper.repository_id, material.material_id).status == 'missing'
    finally:
        host.shutdown()
        host.join()

    # Leave the same file and database evidence as a stopped process in the
    # prior lifecycle, with either an unfinished writer or an unassociated link.
    with PaperRepository.open(workspace) as repository:
        paper = repository.get(paper.id)
        interrupted = repository.begin_download(paper.token, lifecycle_id=uuid4(), kind=kind,
            operation='import', mode='repair', expected_material_id=material.material_id, display_name=selected.name)
        with ManagedBodyFiles(workspace, interrupted) as files:
            proof = files.prepare()
            repository.record_download_output(interrupted, proof)
            (workspace / proof.temporary).write_bytes(b'interrupted bytes')
            if phase == 'published':
                files.publish(proof)

    previous_file = workspace / (proof.temporary if phase == 'temporary' else proof.target)
    parked = previous_file.with_name(previous_file.name + '.held')
    previous_file.rename(parked)
    previous_file.write_bytes(b'unrelated')
    restarted = WorkspaceTaskHost(host.config_path)
    service = BodyDownloadService(restarted)

    def repair():
        return service.start_material(paper.id, paper.repository_id, kind=kind, operation='import',
            mode='repair', expected_material_id=material.material_id,
            expected_original_task_id=material.original_task_id, selected_path=selected)

    try:
        with pytest.raises(InvalidPaperState, match='Previous material output'):
            repair()
        assert previous_file.read_bytes() == b'unrelated' and parked.read_bytes() == b'interrupted bytes'
        with PaperRepository.open(workspace) as repository:
            saved_materials, attempts = repository.materials(paper.id, offset=0, limit=10)
            assert [(item.material_id, item.available) for item in saved_materials] == [(material.material_id, False)]
            previous = next(item for item in attempts if item.token.task_id == interrupted.task_id)
            assert previous.status == 'failed' and previous.reason == 'interrupted' and previous.output == proof
            with pytest.raises(InvalidPaperState, match='Previous material output'):
                repository.begin_download(paper.token, lifecycle_id=uuid4(), kind=kind,
                    operation='import', mode='repair', expected_material_id=material.material_id)
        previous_file.unlink()
        parked.rename(previous_file)
        selected.write_bytes(signature + b'repaired data')
        replacement = repair()
        assert replacement.future.result(3).status == 'completed'
        assert replacement.download_token.attempt == interrupted.attempt + 1
        assert not previous_file.exists()
        current, = read_material_acquisition(service, paper).materials
        assert current.material_id == material.material_id and current.available
        assert Path(service.locate(paper.id, paper.repository_id, current.material_id).path).read_bytes() == signature + b'repaired data'
    finally:
        restarted.shutdown()
        restarted.join()


def test_parent_cancellation_before_body_association_settles_original_output(tmp_path, monkeypatch):
    from threading import Event
    from allfold.application.body_downloads import submit_body_download

    host, workspace, paper, bridge, candidate = application_host(tmp_path)
    publishing, finish = Event(), Event()
    publish = ManagedBodyFiles.publish

    def held(files, proof):
        publishing.set()
        assert finish.wait(3)
        return publish(files, proof)

    monkeypatch.setattr(ManagedBodyFiles, 'publish', held)
    try:
        task = submit_body_download(host, paper, candidates=(candidate,))
        assert bridge.started.wait(2)
        bridge.finish()
        assert publishing.wait(2)
        assert task.registry._cancel_target(task)
        finish.set()
        assert task.future.result(3).status == 'cancelled'
        with PaperRepository.open(workspace) as repository:
            saved = repository.get(paper.id)
            assert saved.download.status == 'cancelled' and saved.body is None and saved.download.output is None
        assert not (workspace / task.download_token.relative_path).exists()
    finally:
        finish.set()
        if hasattr(bridge, 'result') and not bridge.result.done():
            bridge.result.set_result({'kind': 'cancelled', 'outcome': 'cancelled'})
        host.shutdown()
        host.join()


def test_completed_transfer_stops_network_timer_and_needs_no_post_commit_read(tmp_path, monkeypatch):
    from allfold.application.body_downloads import submit_body_download
    from allfold.persistence.paper_repository import PaperStorageError
    from threading import Event
    import time
    changes = []
    def report(domain, ids):
        changes.append((domain, tuple(ids)))
        raise RuntimeError('Controlled notification failure')
    host, workspace, paper, bridge, candidate = application_host(tmp_path, publish_paper_changes=report)
    publishing, finish = Event(), Event()
    publish, complete = ManagedBodyFiles.publish, PaperRepository.complete_download
    def held(files, proof):
        publishing.set()
        assert finish.wait(3)
        return publish(files, proof)
    def committed(repository, *args, **kwargs):
        saved = complete(repository, *args, **kwargs)
        def no_reread(*args, **kwargs):
            raise PaperStorageError('No post-commit reread')
        monkeypatch.setattr(repository, 'get', no_reread)
        return saved
    monkeypatch.setattr(ManagedBodyFiles, 'publish', held)
    monkeypatch.setattr(PaperRepository, 'complete_download', committed)
    try:
        task = submit_body_download(host, paper, candidates=(candidate,), caller_deadline=time.monotonic()+.3)
        assert bridge.started.wait(2)
        bridge.finish()
        assert publishing.wait(2)
        time.sleep(.35)
        assert not task.cancel_event.is_set() and not bridge.cancels
        assert host.active
        finish.set()
        saved = task.future.result(3)
        assert saved.status == 'completed' and not host.active
        assert (workspace/saved.paper.body.relative_path).read_bytes() == b'body'
        assert set(changes) == {('paper', (str(paper.id),))}
    finally:
        finish.set(); host.shutdown(); host.join()


def test_closed_unlink_fault_releases_budget_and_allows_independent_retry(tmp_path,monkeypatch):
    from allfold.application.body_downloads import submit_body_download
    import allfold.persistence.body_files as bf
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    try:
        task=submit_body_download(host,paper,candidates=(candidate,candidate))
        assert bridge.started.wait(2)
        real=bf.os.unlink
        def denied(*args,**kwargs):raise PermissionError('controlled unlink refusal')
        with monkeypatch.context() as patch:
            patch.setattr(bf.os,'unlink',denied)
            bridge.finish('failed')
            assert task.future.result(3).status=='local_failure'
            assert not host.active and host.current().faults[-1]['phase']=='body-file-cleanup'
            with PaperRepository.open(workspace) as repo:
                saved=repo.get(paper.id)
                assert saved.download.output is not None and saved.download.status=='failed'
            replacement=submit_body_download(host,saved,candidates=(candidate,))
        assert replacement.download_token.attempt==2
        # Old cancellation is scoped to its original owner.
        host.current().signal_cancel_targets((task,))
        assert not replacement.cancel_event.is_set()
        while len(bridge.calls)<2:__import__('time').sleep(.001)
        bridge.finish()
        assert replacement.future.result(3).status=='completed'
    finally:
        host.shutdown();host.join()


def test_final_database_failure_cleans_output_without_fallback_or_success(tmp_path,monkeypatch):
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    try:
        task=submit_body_download(host,paper,candidates=(candidate,candidate))
        assert bridge.started.wait(2)
        with monkeypatch.context() as patch:
            patch.setattr(PaperRepository,'complete_download',lambda *a,**k: (_ for _ in ()).throw(OSError('controlled commit failure')))
            bridge.finish()
            assert task.future.result(3).status=='local_failure'
        assert len(bridge.calls)==1 and not host.active
        with PaperRepository.open(workspace) as repo:
            saved=repo.get(paper.id)
            assert saved.body is None and saved.download.status=='failed' and saved.download.output is None
        assert list((workspace/'Documents').glob('*.pdf'))==[]
    finally:host.shutdown();host.join()


def test_submission_failure_settles_only_its_attempt(tmp_path,monkeypatch):
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    try:
        registry = host.current()
        with monkeypatch.context() as patch:
            patch.setattr(registry._scheduler,'submit',lambda *a,**k: (_ for _ in ()).throw(RuntimeError('controlled submit failure')))
            with pytest.raises(RuntimeError):submit_body_download(host,paper,candidates=(candidate,))
        with PaperRepository.open(workspace) as repo:
            saved=repo.get(paper.id)
            assert saved.download.status=='cancelled' and saved.download.reason=='submission-failed'
        assert bridge.calls==[] and not host.active
    finally:host.shutdown();host.join()


def test_existing_body_requires_no_new_access_capture_or_native_connection(tmp_path):
    from allfold.application.body_downloads import submit_body_download
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    try:
        with PaperRepository.open(workspace) as repo:
            saved=seed_body(repo, paper.token, 'Documents/fixture.pdf')
        bridge.connected=False
        result=submit_body_download(host,saved,candidates=(candidate,),service_id='no-longer-present')
        assert result.status=='completed' and result.paper.body==saved.body and bridge.calls==[]
    finally:host.shutdown();host.join()


def test_cleanup_quarantines_and_restores_replacement_between_check_and_removal(tmp_path,monkeypatch):
    import allfold.persistence.body_files as bf
    with PaperRepository.create(tmp_path) as repo:
        paper=make_paper(repo);token=repo.begin_download(paper.token,lifecycle_id=uuid4())
        with ManagedBodyFiles(tmp_path, token) as files:
            proof=files.prepare();repo.record_download_output(token,proof)
            temporary=tmp_path/proof.temporary;temporary.write_bytes(b'owned')
            moved=temporary.with_suffix('.old');original=bf._move_exclusive;swapped=False
            def race(source,destination,source_directory,destination_directory):
                nonlocal swapped
                if not swapped:
                    swapped=True;temporary.rename(moved);temporary.write_bytes(b'unrelated')
                return original(source,destination,source_directory,destination_directory)
            with monkeypatch.context() as patch:
                patch.setattr(bf,'_move_exclusive',race)
                with pytest.raises(bf.UnsafePaperDatabase):files.cleanup(proof)
            assert moved.read_bytes()==b'owned' and temporary.read_bytes()==b'unrelated'


@pytest.mark.parametrize('replacement', ['file', 'documents'])
def test_publication_of_replaced_inode_is_refused_without_removing_unknown_output(tmp_path,monkeypatch,replacement):
    from allfold.application.body_downloads import submit_body_download
    import allfold.persistence.body_files as bf
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    original=bf.os.link
    try:
        task=submit_body_download(host,paper,candidates=(candidate,))
        assert bridge.started.wait(2)
        def replaced(*args, **kwargs):
            original(*args, **kwargs)
            path=workspace / task.download_token.relative_path
            if replacement == 'documents':
                (workspace / 'Documents').rename(workspace / 'Documents.owned')
                path.parent.mkdir(parents=True)
            else:
                path.rename(path.with_suffix('.owned'))
            path.write_bytes(b'unrelated replacement')
        with monkeypatch.context() as patch:
            patch.setattr(bf.os,'link',replaced)
            bridge.finish()
            assert task.future.result(3).status=='local_failure'
        with PaperRepository.open(workspace) as repo:
            saved=repo.get(paper.id)
            assert saved.body is None and saved.download.status=='failed'
        assert (workspace / task.download_token.relative_path).read_bytes()==b'unrelated replacement'
        assert not host.active
    finally:host.shutdown();host.join()


def test_admission_binds_candidates_before_concurrent_registration(tmp_path,monkeypatch):
    from allfold.application.body_downloads import submit_body_download
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier,Event
    from dataclasses import replace
    host,workspace,paper,bridge,candidate=application_host(tmp_path)
    registry=host.current();original=registry.reserve_body_download
    both,created,reused=Barrier(2),Event(),Event()
    second=replace(candidate,url='https://publisher.example.org/SECOND')
    def reserve(*args,**kwargs):
        both.wait(3)
        if kwargs['body_request'].candidates[0]==candidate:
            task=original(*args,**kwargs);created.set();assert reused.wait(3);return task
        assert created.wait(3)
        task=original(*args,**kwargs);reused.set();return task
    try:
        with monkeypatch.context() as patch,ThreadPoolExecutor(2) as pool:
            patch.setattr(registry,'reserve_body_download',reserve)
            first=pool.submit(submit_body_download,host,paper,candidates=(candidate,))
            other=pool.submit(submit_body_download,host,paper,candidates=(second,))
            task=first.result(3);assert other.result(3) is task
        assert bridge.started.wait(2)
        assert bridge.calls[0][1]['url']==candidate.url
        bridge.finish()
        assert task.future.result(3).status=='completed'
    finally:host.shutdown();host.join()


@pytest.mark.parametrize('changes', [
    {'doi': '10.5555/alias'},
    {'direct_identities': (('openalex', 'W999'),)},
])
def test_download_refuses_a_target_that_does_not_bind_the_saved_paper(tmp_path, changes):
    import httpx
    from allfold.application.body_downloads import submit_body_download
    from allfold.persistence.paper_models import DirectIdentity

    host, workspace, paper, bridge, candidate = application_host(tmp_path,
        additional_identities=(DirectIdentity('doi', '10.5555/alias'),))
    requests = []

    def respond(request):
        requests.append(request.url)
        return httpx.Response(404)

    options = {'transport': httpx.MockTransport(respond), 'resolver': lambda *_: ('93.184.216.34',)}
    try:
        with PaperRepository.open(workspace, read_only=True) as repository:
            before = repository.snapshot(paper_id=paper.id)
        target = replace(candidate.target, **changes)
        with pytest.raises(ValueError, match='Original saved Paper target'):
            submit_body_download(host, paper, target=target, http_options=options)
        assert not host.active and not bridge.calls and not requests
        with PaperRepository.open(workspace, read_only=True) as repository:
            assert repository.snapshot(paper_id=paper.id) == before
    finally:
        host.shutdown()
        host.join()


def test_old_candidate_remains_qualified_after_new_verified_alias(tmp_path):
    from allfold.application.body_downloads import submit_body_download
    host, workspace, paper, bridge, candidate = application_host(tmp_path)
    try:
        with PaperRepository.open(workspace) as repository:
            current = admit_test_paper(repository, direct_ids=ExternalIds(doi='10.5555/body', pmid='456'),
                                       metadata=paper.metadata).paper
        assert current.id == paper.id and current.primary_identity == paper.primary_identity
        assert current.identities != paper.identities
        job = submit_body_download(host, paper, candidates=(candidate,))
        assert bridge.started.wait(2)
        assert bridge.calls[-1][1]['url'] == candidate.url
        bridge.finish()
        saved = job.future.result(2).paper
        assert saved.identities == current.identities and saved.body is not None
    finally:
        if hasattr(bridge, 'result') and not bridge.result.done():
            bridge.result.set_result(dict(kind='cancelled', outcome='cancelled'))
        host.shutdown()
        host.join()


@pytest.mark.parametrize('service_changed', [False, True])
def test_recognized_login_recovers_only_with_the_original_service_authority(tmp_path, service_changed):
    from concurrent.futures import Future
    from pathlib import Path
    from threading import Event
    from allfold.application.body_downloads import submit_body_download
    from allfold.persistence.user_state import compare_write_user_state, load_user_state

    host, workspace, paper, bridge, candidate = application_host(tmp_path)
    saved = load_user_state(host.config_path)
    service = saved.state.access_services[0]
    oa = replace(candidate, url='https://repository.example.org/body.pdf', stage='P5')
    first, dispatched = Future(), Event()

    def execute(action, data, *_args, **_kwargs):
        bridge.calls.append((action, data))
        if len(bridge.calls) == 1:
            dispatched.set()
            return first
        done = Future()
        data_out = data['output']
        body = b'%PDF-resumed'
        (Path(data['workspace_root']) / data_out['temporary']).write_bytes(body)
        done.set_result(dict(kind='pdf', outcome='stream_complete', pdf_type=True, transfer_complete=True,
            size_bytes=len(body), output_file=data_out['file'], final_url=data['url']))
        return done
    bridge.execute = execute
    try:
        task = submit_body_download(host, paper, candidates=(candidate, oa), service_id=service.id)
        assert dispatched.wait(2)
        if service_changed:
            change = host.begin_change(services=(service.id,))
            host.drain_change(change)
            new_service = service.model_copy(update={'access_url': 'https://replacement.example.org/'})
            compare_write_user_state(host.config_path,
                replace(saved.state, access_services=(new_service,)), saved.revision)
            host.publish_configuration(host.read_configuration())
            host.finish_change(change)
        first.set_result(dict(kind='response', outcome='response', response=dict(url=candidate.url,
            content_type='text/html', status=200, body='Sign in', access='login')))
        result = task.future.result(3)
        assert result.status == 'completed' and result.paper.id == paper.id
        assert (workspace / result.paper.body.relative_path).read_bytes() == b'%PDF-resumed'
        (original_action, original), (retry_action, retry) = bridge.calls
        assert original_action == retry_action == 'stream_paper_body'
        assert original['url'] == candidate.url
        if service_changed:
            assert 'recover_service' not in retry and 'service_id' not in retry and retry['url'] == oa.url
            assert result.paper.body.pdf_source == 'P5'
        else:
            assert retry['recover_service'] is True and retry['service_id'] == service.id and retry['url'] == candidate.url
        assert retry['workflow_id'] == original['workflow_id'] == task.workflow_id
        assert retry['attempt'] == original['attempt'] == task.download_token.attempt
        assert retry['deadline_ms'] == pytest.approx(original['deadline_ms'], abs=2)
    finally:
        if not first.done():
            first.set_result(dict(kind='cancelled', outcome='cancelled'))
        host.shutdown()
        host.join()


@pytest.mark.parametrize('final_url,accept', [
    ('https://epubs.siam.org/doi/pdf/10.5555/other', False),
    ('https://journals.plos.org/plosone/article/file?id=10.5555/body.s001&type=supplementary', False),
    ('https://file.example.org/a?sig=supplement', True),
    ('https://file.example.org/a?sig=role#p2', False),
    ('HTTPS://FILE.example.org:443/a?sig=role#reader', False),
    ('https://file.example.org:444/a?sig=role', True),
    ('http://file.example.org/a?sig=role', True),
    ('https://epubs.siam.org/doi/pdf/10.5555%2Faccepted', True),
])
def test_settled_final_resource_must_qualify_before_publication(tmp_path, final_url, accept):
    from concurrent.futures import Future
    from allfold.application.body_downloads import submit_body_download
    from allfold.persistence.paper_repository import DirectIdentity
    host, workspace, paper, bridge, entry = application_host(tmp_path,
        additional_identities=(DirectIdentity('doi', '10.5555/accepted'),))
    entry = replace(entry, excluded_urls=frozenset({'https://file.example.org/a?sig=role'}))
    mirror = replace(entry, url='https://mirror.example.org/body')
    requests = []
    def respond(action, data, *args, **kwargs):
        assert action == 'stream_paper_body'
        output = data['output']
        path = workspace / output['temporary']
        assert path.stat().st_size == 0
        requests.append(data['url'])
        body = b'%PDF-first' if len(requests) == 1 else b'%PDF-mirror'
        path.write_bytes(body)
        future = Future()
        future.set_result(dict(kind='pdf', outcome='stream_complete', pdf_type=True, transfer_complete=True,
            resource_closed=True, output_file=output['file'], size_bytes=len(body),
            final_url=final_url if len(requests) == 1 else mirror.url))
        return future
    bridge.execute = respond
    try:
        task = submit_body_download(host, paper, candidates=(entry, mirror))
        assert task.future.result(3).status == 'completed'
        assert requests == ([entry.url] if accept else [entry.url, mirror.url])
        with PaperRepository.open(workspace, read_only=True) as repo:
            saved = repo.get(paper.id)
            assert saved.download.token == task.download_token and saved.download.output is None
            assert saved.body.fallback_used == (not accept)
            assert (workspace / saved.body.relative_path).read_bytes() == (b'%PDF-first' if accept else b'%PDF-mirror')
        assert not list((workspace / 'Documents').rglob('*.part'))
    finally:
        host.shutdown()
        host.join()


@pytest.mark.parametrize('failures', [1, 8, 24])
def test_failed_transfers_release_candidate_pins_before_next_dispatch(tmp_path, monkeypatch, failures):
    import os
    from concurrent.futures import Future
    from pathlib import Path
    from allfold.application.body_downloads import submit_body_download

    fd_directory = Path('/dev/fd')
    if not fd_directory.is_dir():
        pytest.skip('Directory descriptor inspection requires /dev/fd')
    def pins(objects):
        count = 0
        for name in os.listdir(fd_directory):
            try:
                info = os.fstat(int(name))
            except OSError:
                continue
            count += (info.st_dev, info.st_ino) in objects
        return count

    host, workspace, paper, bridge, entry = application_host(tmp_path)
    # The descriptor probe also sees the independent conversion worker's pins
    # to Workspace and Documents. Isolate the Download owner for this check.
    monkeypatch.setattr(host.current(), 'on_original_associated', None)
    counts, directories = [], set()
    def respond(action, data, *args, **kwargs):
        assert action == 'stream_paper_body'
        output = data['output']
        directories.update(tuple(output[k]) for k in ('workspace', 'documents', 'staging', 'disposal'))
        counts.append(pins(directories))
        future = Future()
        if len(counts) <= failures:
            future.set_result(dict(kind='failed', diagnostic_code='interrupted', resource_closed=True))
        else:
            (workspace / output['temporary']).write_bytes(b'%PDF-final')
            future.set_result(dict(kind='pdf', outcome='stream_complete', pdf_type=True, transfer_complete=True,
                size_bytes=10, output_file=output['file'], final_url=data['url'], resource_closed=True))
        return future
    bridge.execute = respond
    try:
        entries = tuple(replace(entry, url=entry.url + str(i)) for i in range(failures + 1))
        result = submit_body_download(host, paper, candidates=entries).future.result(5)
        assert result.status == 'completed' and result.paper.body.fallback_used
        assert len(counts) == failures + 1 and counts[0] >= 4 and len(set(counts)) == 1
        assert pins(directories) == 0
        assert (workspace / result.paper.body.relative_path).read_bytes() == b'%PDF-final'
    finally:
        host.shutdown()
        host.join()


@pytest.mark.parametrize('terminal', ['closed', 'unconfirmed', 'future-cancelled'])
def test_cancelled_writer_keeps_original_output_until_settlement(tmp_path, terminal):
    from allfold.application.body_downloads import submit_body_download
    host, workspace, paper, bridge, entry = application_host(tmp_path)
    try:
        task = submit_body_download(host, paper, candidates=(entry, replace(entry, url=entry.url + '/mirror')))
        assert bridge.started.wait(2)
        proof = task.output
        temporary = workspace / proof.temporary
        temporary.write_bytes(b'%PDF-unfinished')
        task.registry._cancel_target(task)
        assert not task.future.done() and not task.released and len(bridge.calls) == 1
        assert (temporary.stat().st_dev, temporary.stat().st_ino) == proof.file
        if terminal == 'future-cancelled':
            assert bridge.result.cancel()
        else:
            bridge.result.set_result(dict(kind='cancelled', outcome='cancelled', resource_closed=terminal == 'closed'))
        task.future.result(2)
        assert len(bridge.calls) == 1 and not (workspace / proof.target).exists()
        with PaperRepository.open(workspace, read_only=True) as repo:
            saved = repo.get(paper.id)
        assert saved.body is None and saved.download.token == task.download_token
        if terminal == 'closed':
            assert task.released and not temporary.exists() and saved.download.output is None
        else:
            assert task.cleanup_failed and host.active and not task.released and saved.download.output == proof
            assert (temporary.stat().st_dev, temporary.stat().st_ino) == proof.file
    finally:
        if hasattr(bridge, 'result') and not bridge.result.done():
            bridge.result.set_result(dict(kind='cancelled', outcome='cancelled', resource_closed=True))
        host.shutdown()
        if terminal != 'closed' and task.cleanup_failed:
            with pytest.raises(RuntimeError, match='could not be settled'):
                host.join()
        else:
            host.join()
