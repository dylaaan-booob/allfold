"""Framed transport through production Bridge, application host and Workspace projection."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import sys
import threading

import httpx
from fastapi import WebSocketDisconnect
from library_application_helpers import download_qualification
from allfold.web.electron_bridge import ElectronBridge
from allfold.web.app import create_app
from allfold.application.body_downloads import submit_body_download, BodyResult
from allfold.application.browser_services import BrowserServiceSnapshot
from allfold.models import ExternalIds
from allfold.pdf_rules import PdfTarget, PdfCandidate
from allfold.persistence.paper_repository import PaperRepository, PaperMetadata
from allfold.persistence.user_state import load_user_state, compare_write_user_state
from library_helpers import begin_test_completion, merge_test_completion, seed_body, seed_paper
from safety_config_helpers import A, current_library


class Socket:
    headers = {'host': 'fixture'}
    def __init__(self):
        self.ready = asyncio.Event()
    async def accept(self):
        pass
    async def close(self, **kwargs):
        pass
    async def receive_json(self):
        line = await asyncio.to_thread(sys.stdin.readline)
        if not line:
            raise WebSocketDisconnect()
        return json.loads(line)
    async def send_json(self, message):
        print(json.dumps(message), flush=True)
        if message.get('type') == 'ready':
            self.ready.set()


async def main():
    root, origin, secure_origin = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    config, _, _, service = current_library(root)
    workspace = root / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace):
        pass
    saved = load_user_state(config)
    service = service.model_copy(update={'access_method': 'manual'})
    compare_write_user_state(config, replace(saved.state, access_services=(service,)), saved.revision)
    socket = Socket()
    bridge = ElectronBridge('fixture-only', 'fixture')
    application = create_app(config, electron_bridge=bridge, diagnostics_root=root / 'logs')
    receiver = asyncio.create_task(bridge.connect(socket))
    await socket.ready.wait()
    login = application.state.login
    host = application.state.workspace_tasks
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url='http://localhost')
    try:
        # Run the shared body workflow through the authenticated Main Session
        # while an original metadata writer still holds its captured task.
        from datetime import datetime, timezone
        from allfold.pdf_facts import PdfDiscoveryFacts, PdfCandidateFact
        from allfold.persistence.paper_repository import StaleWriteError

        facts=PdfDiscoveryFacts(source='document',capability='document-pdf',status='complete',
            observed_at=datetime.now(timezone.utc),target_openalex='W777',landing_url=origin+'/article',
            candidates=(PdfCandidateFact(stage='P3',rule_id='GENERIC',url=origin.replace('pdf.','other.')+'/challenge',
                referer=origin+'/article',field='citation_pdf_url'),
                PdfCandidateFact(stage='P4',rule_id='GENERIC',url=origin+'/public',referer=origin+'/article')))
        public_ids = ExternalIds(openalex='W777')
        with PaperRepository.open(workspace) as repo:
            a = repo.create_workspace('First topic')
            b = repo.create_workspace('Second topic')
            public = repo.admit_paper(a.id, direct_ids=public_ids,
                metadata=PaperMetadata(title='Public PDF', journal='Biometrics', abstract='Fixture abstract',
                    ordinary_dates=('2026-01-02',), discovery_facts=(facts,))).paper
            captured = begin_test_completion(repo, public, 'web')
            assert repo.admit_paper(b.id, direct_ids=public_ids, metadata=public.metadata).paper.id == public.id
            repo.exclude(a.id, direct_ids=public_ids)
            assert repo.workspace_snapshot(a.id)[2] == ()
            assert repo.workspace_snapshot(b.id)[2] == (public.id,)
        state = (await client.get('/api/ui/workspace')).json()
        public_projection = next(paper for paper in state['papers'] if paper['id'] == str(public.id))
        public_request = dict(csrf_token=state['csrf_token'], repository_id=str(public.repository_id),
            qualification=download_qualification(public_projection['download']))
        accepted = await client.post(f'/api/papers/{public.id}/body/download', json=public_request)
        assert accepted.status_code == 200, accepted.text
        current = host.current()
        with current.paper_gate():
            public_task = current._reservations[public.id]
        assert (await asyncio.to_thread(public_task.future.result, 8)).status == 'completed'
        projection = (await client.get('/api/ui/workspace')).json()
        projected = next(paper for paper in projection['papers'] if paper['id'] == str(public.id))
        assert projected['download']['pdf_source'] == 'P4' and projected['download']['fallback_used'] is True
        observations=projected['download']['source_observations']
        assert any(item['pdf_reason']=='access-challenge' and item['subsequent_attempted'] for item in observations)
        assert projected['body_present'] and projected['body_acquired']
        assert not projected['download']['active'] and not projected['occupancy']['download']
        print(json.dumps({'type':'fixture_public','status':'completed','paper':str(public.id),
                          'original_path':public_task.download_token.relative_path}), flush=True)
        local_request = dict(csrf_token=state['csrf_token'], repository_id=str(public.repository_id),
            body_generation=projected['download']['qualification']['body_generation'])
        existing = await client.post(f'/api/papers/{public.id}/body/download', json=dict(csrf_token=state['csrf_token'],
            repository_id=str(public.repository_id), qualification=download_qualification(projected['download'])))
        assert existing.status_code == 200 and existing.json()['outcome'] == 'existing', existing.text
        opened = await client.post(f'/api/papers/{public.id}/body/open', json=local_request)
        assert opened.status_code == 200 and opened.json()['outcome'] == 'opened', opened.text
        located = await client.post(f'/api/papers/{public.id}/body/locate', json=local_request)
        assert located.status_code == 200 and located.json()['outcome'] == 'locate_requested', located.text
        shell_failed = await client.post(f'/api/papers/{public.id}/body/open', json=local_request)
        assert shell_failed.status_code == 409 and shell_failed.json()['paper']['body_present'], shell_failed.text
        with PaperRepository.open(workspace) as repo:
            try:
                merge_test_completion(repo, captured, ordinary_dates=('2026-02-01',))
            except StaleWriteError:
                pass
            else:
                raise AssertionError('Body association did not freeze late Completion facts')
            repo.finish_completion(public.id, captured.completion.task_id, status='cancelled')
            repo.remove_workspace(b.id)
        reading = await client.post(f'/api/papers/{public.id}/body/open', json=local_request)
        assert reading.status_code == 200 and reading.json()['outcome'] == 'opened', reading.text

        # Simulate external loss of a synthetic file. No product action removes
        # the original. Confirm absence and keep acquisition, identity and metadata.
        previous_material = projected['material']['id']
        (workspace / public_task.download_token.relative_path).unlink()
        missing = await client.post(f'/api/papers/{public.id}/body/locate', json=local_request)
        assert missing.status_code == 200 and missing.json()['outcome'] == 'missing', missing.text
        missing_paper = missing.json()['paper']
        assert not missing_paper['body_present'] and missing_paper['body_acquired']
        assert missing_paper['download']['repair_available']
        assert missing_paper['material']['id'] == previous_material and not missing_paper['material']['available']
        with PaperRepository.open(workspace) as repo:
            saved = repo.get(public.id)
            try:
                repo.fill_missing_abstract(saved.token, 'Unqualified replacement')
            except StaleWriteError:
                pass
            else:
                raise AssertionError('Missing body allowed a frozen metadata write')

        retried = await client.post(f'/api/papers/{public.id}/materials/acquire', json=dict(
            csrf_token=state['csrf_token'], repository_id=str(public.repository_id), material=dict(
                kind='body', operation='download', mode='repair', expected_material_id=previous_material,
                expected_original_task_id=projected['material']['original_task_id'])))
        assert retried.status_code == 202, retried.text
        with current.paper_gate():
            retry_task = current._reservations[public.id]
        assert (await asyncio.to_thread(retry_task.future.result, 8)).status == 'completed'
        assert retry_task.download_token.attempt == public_task.download_token.attempt + 1
        with PaperRepository.open(workspace) as repo:
            repaired = repo.get(public.id)
            assert repaired.material.material_id == previous_material
            assert repaired.body.relative_path != public_task.download_token.relative_path
            repo.restore_workspace(b.id)
        # A nested material is a legal local body and needs no network/Prepare.
        retained = workspace/'Documents'/'retained'/'nested.pdf'
        retained.parent.mkdir()
        retained.write_bytes(b'local body fixture')
        with PaperRepository.open(workspace) as repo:
            local_paper = seed_paper(repo, direct_ids=ExternalIds(openalex='W778'),
                metadata=PaperMetadata(title='Local material fixture'))
            local_paper = seed_body(repo, local_paper.token, 'Documents/retained/nested.pdf')
            retained = workspace / local_paper.body.relative_path
        local_nested = dict(csrf_token=state['csrf_token'], repository_id=str(public.repository_id),
                            body_generation=local_paper.body_generation)
        opened = await client.post(f'/api/papers/{local_paper.id}/body/open', json=local_nested)
        assert opened.status_code == 200 and opened.json()['outcome'] == 'opened', opened.text
        retained.unlink()
        missing = await client.post(f'/api/papers/{local_paper.id}/body/locate', json=local_nested)
        assert missing.status_code == 200 and missing.json()['outcome'] == 'missing', missing.text
        assert not missing.json()['paper']['body_present'] and missing.json()['paper']['body_acquired']
        print(json.dumps({'type':'fixture_local','status':'settled','retry_attempt':retry_task.download_token.attempt,
                          'repaired_path':repaired.body.relative_path}), flush=True)
        cases=[(path,origin+'/'+path,None) for path in ['redirect?Signature=A%2FB', 'range-part', 'range-full', 'encoded', 'chunked', 'html.pdf', 'unknown', 'truncated', 'cancel', 'expiry', 'cross', 'cross-private', 'cross-unsafe', 'bad-encoding', 'close-delimited', 'challenge', 'disk-write', 'disk-flush', 'slow-writer', 'cross-referer', 'completed-late-signals', 'octet', 'missing-mime', 'wrong-mime', 'split-prefix', 'fake-pdf', 'cookie-progress']]
        cases.extend([
            ('protected-cdn',secure_origin+'/protected.pdf?Signature=fixture',None),
            ('protected-cdn-warm',secure_origin+'/protected.pdf?Signature=renewed',None),
            ('protected-cdn-inline',secure_origin+'/protected.pdf?Signature=inline',None),
            ('unrelated-ready',origin+'/unrelated-ready',None),
            ('pending-challenge',origin+'/pending-challenge',None),
            ('cross-challenge',origin+'/cross-challenge',None),
            ('post-only-challenge',origin+'/post-only-challenge',None),
            ('long-public-url',origin+'/long?ticket='+'x'*9000+'%2FB',None),
            ('background-cloudflare',origin+'/background-cloudflare',None),
            ('oxford-cdn',origin.replace('pdf.example.org','academic.oup.com')+'/nar/article-pdf/51/2/870/123/body.pdf',None),
            ('oxford-private-dns',origin.replace('pdf.example.org','academic.oup.com')+'/nar/article-pdf/51/2/870/123/blocked.pdf',None),
            ('ieee-reader',origin.replace('pdf.example.org','ieeexplore.ieee.org')+'/stamp/stamp.jsp?arnumber=12345',
                origin.replace('pdf.example.org','ieeexplore.ieee.org')+'/document/12345')])
        for index, (path,url,article) in enumerate(cases):
            if path == 'cookie-progress':
                url += f'?doi=10.5555/body{index}'
            with PaperRepository.open(workspace) as repo:
                paper = seed_paper(repo, direct_ids=ExternalIds(doi=f'10.5555/body{index}'),
                    metadata=PaperMetadata(title='Same title',
                        abstract=None if path=='redirect?Signature=A%2FB' else 'Fixture abstract'))
            target = PdfTarget(str(paper.id), doi=f'10.5555/body{index}', article_url=article, direct_identities=tuple((i.namespace,i.value) for i in paper.identities))
            referer = secure_origin+'/article' if path.startswith('protected-cdn') else origin+'/article'
            if path=='cross-referer':
                referer=origin.replace('pdf.','other.')+'/article?InstitutionToken=synthetic'
            candidate = PdfCandidate(target, 'P1', 'GENERIC', 'generic', url, referer=referer)
            received, closing, waiting = threading.Event(), threading.Event(), threading.Event()
            def progress(value):
                if value.get('received_bytes',0)>0:received.set()
                if value.get('fixture_close_pending'):closing.set()
                if value.get('waiting_for_user'):waiting.set()
            task = await asyncio.to_thread(submit_body_download, host, paper, candidates=(candidate,), service_id=service.id,
                caller_deadline=__import__('time').monotonic() + (.3 if path=='expiry' else 8),
                progress=progress)
            if path in {'redirect?Signature=A%2FB','cancel','expiry'}:
                assert await asyncio.to_thread(received.wait, 3)
                # Observe bytes on disk while the real server is still streaming.
                for _ in range(100):
                    parts=list((workspace/'Documents/.downloads').glob('*.part'))
                    if any(item.stat().st_size>0 for item in parts):break
                    await asyncio.sleep(.001)
                assert any(item.stat().st_size>0 for item in parts) and not task.future.done()
                before = (await client.get('/api/ui/workspace')).json()
                in_flight = next(item for item in before['papers'] if item['id'] == str(paper.id))
                assert not in_flight['body_acquired'] and not in_flight['body_present']
                duplicate = await asyncio.to_thread(submit_body_download, host, paper, candidates=(candidate,), service_id=service.id)
                assert duplicate is task
                if path=='redirect?Signature=A%2FB':
                    with PaperRepository.open(workspace) as repo:
                        repo.fill_missing_abstract(paper.token, 'Manual abstract')
                        captured = begin_test_completion(repo, paper)
                        merged = merge_test_completion(repo, captured, ordinary_dates=('2026-05-01',))
                        assert merged.metadata.abstract == 'Manual abstract' and merged.metadata.ordinary_dates == ('2026-05-01',)
                        repo.finish_completion(paper.id, captured.completion.task_id, status='completed')
                if path=='cancel':
                    task.registry._cancel_target(task)
            if path=='slow-writer':
                assert await asyncio.to_thread(closing.wait,3)
                assert not task.future.done() and task.registry.active
                with PaperRepository.open(workspace) as repo:
                    assert repo.get(paper.id).body is None
            if path=='pending-challenge':
                assert await asyncio.to_thread(waiting.wait,3)
                assert not task.future.done()
                task.registry._cancel_target(task)
            result = await asyncio.to_thread(task.future.result, 10)
            with PaperRepository.open(workspace) as repo:
                saved = repo.get(paper.id)
            if path.startswith('disk-'):assert result.status=='local_failure'
            if path in {'challenge', 'html.pdf'}:
                reason = 'access-blocked' if path == 'challenge' else 'access-login'
                assert result.status == 'failed' and result.candidate_result.kind == 'failed'
                assert result.candidate_result.diagnostic == reason
                assert saved.download.reason == reason
            if path=='background-cloudflare':assert not saved.download.reason.startswith('access-')
            if path=='pending-challenge':assert result.status=='cancelled'
            success = path.startswith('protected-cdn') or path in {'redirect?Signature=A%2FB','range-full','encoded','chunked','cross','close-delimited','slow-writer','cross-referer','completed-late-signals','oxford-cdn','ieee-reader','octet','missing-mime','wrong-mime','split-prefix','cookie-progress','cross-challenge','long-public-url'}
            assert (result.status == 'completed') == success, (path,result)
            assert (saved.body is not None) == success
            if success:
                if path in {'cross','cookie-progress'}:assert saved.body.pdf_source=='P1' and not saved.body.fallback_used
                assert (workspace / saved.body.relative_path).stat().st_size == saved.body.size_bytes
                assert 'Signature' not in saved.body.source_url
                again = await asyncio.to_thread(submit_body_download, host, saved, candidates=(candidate,))
                assert isinstance(again,BodyResult) and again.paper.body == saved.body
            assert not task.registry.active
            if path == 'completed-late-signals':
                (root/'terminal-before-main-log').touch()
            projection = (await client.get('/api/ui/workspace')).json()
            encoded = json.dumps(projection)
            assert str(workspace) not in encoded and 'Signature' not in encoded and 'output_file' not in encoded
            assert saved.download.status == ('completed' if success else 'cancelled' if path in {'cancel','expiry','pending-challenge'} else 'failed'), (path, result, saved.download)
            if index==0:
                assert saved.metadata.abstract=='Manual abstract'
            print(json.dumps({'type':'fixture_case','path':path,'status':result.status,'paper':str(paper.id),
                              'original_path':saved.body.relative_path if saved.body else None}),flush=True)
        # Equal URL, separate native request/attempt/output. Cancel only A.
        pair=[]
        for index in range(2):
            with PaperRepository.open(workspace) as repo:
                paper=seed_paper(repo,direct_ids=ExternalIds(doi=f'10.5555/same{index}'),metadata=PaperMetadata(title='Same', abstract='Fixture abstract'))
            target=PdfTarget(str(paper.id),doi=f'10.5555/same{index}',direct_identities=tuple((i.namespace,i.value) for i in paper.identities))
            candidate=PdfCandidate(target,'P1','GENERIC','generic',origin+'/same',referer=origin+'/article')
            received=threading.Event()
            task=await asyncio.to_thread(submit_body_download,host,paper,candidates=(candidate,),
                progress=lambda value,event=received:event.set() if value.get('received_bytes',0)>0 else None)
            pair.append((paper,task,received))
        assert all([await asyncio.to_thread(event.wait,3) for _,_,event in pair])
        pair[0][1].registry._cancel_target(pair[0][1])
        values=await asyncio.gather(*(asyncio.to_thread(task.future.result,5) for _,task,_ in pair))
        assert [value.status for value in values]==['cancelled','completed']
        assert not any(task.registry.active for _, task, _ in pair)
        print(json.dumps({'type':'fixture_pair','statuses':[value.status for value in values]}),flush=True)

        # Same public operation, through an owned institution Browser record
        # and the selected Session, with an independent preprint available.
        saved = load_user_state(config)
        service = service.model_copy(update={'name': 'EBSCO',
            'access_url': 'https://research.ebsco.com/c/test-profile/search'})
        compare_write_user_state(config, replace(saved.state, access_services=(service,)), saved.revision)
        started = await client.post('/api/login/start', json=dict(csrf_token=state['csrf_token'], service_id=service.id))
        assert started.status_code == 200, started.text
        await asyncio.to_thread(login.join)
        access = login.snapshot(BrowserServiceSnapshot.read(config))['services'][0]['preparation']
        assert access.status == 'Opened' and access.page_id, access
        doi = '10.5555/licensed'
        ebsco_facts = (
            PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
                observed_at=datetime.now(timezone.utc), target_doi=doi, landing_url=origin+'/fixture-publisher',
                candidates=(PdfCandidateFact(stage='P4', rule_id='GENERIC', url=origin+'/fixture-publisher-pdf'),)),
            PdfDiscoveryFacts(source='openalex', capability='openalex-locations', status='complete',
                observed_at=datetime.now(timezone.utc), target_doi=doi,
                candidates=(PdfCandidateFact(stage='P5', rule_id='OPENALEX', url=origin+'/fixture-preprint'),)),
        )
        with PaperRepository.open(workspace) as repo:
            licensed = seed_paper(repo, direct_ids=ExternalIds(doi=doi),
                metadata=PaperMetadata(title='Licensed fixture', abstract='Fixture abstract', journal='Biometrics', publication_type='journal',
                    journal_issns=(A,), discovery_facts=ebsco_facts))
        state = (await client.get('/api/ui/workspace')).json()
        licensed_projection = next(paper for paper in state['papers'] if paper['id'] == str(licensed.id))
        accepted = await client.post(f'/api/papers/{licensed.id}/body/download', json=dict(
            csrf_token=state['csrf_token'], repository_id=str(licensed.repository_id),
            qualification=download_qualification(licensed_projection['download'])))
        assert accepted.status_code == 200, accepted.text
        with current.paper_gate():
            licensed_task = current._reservations[licensed.id]
        assert (await asyncio.to_thread(licensed_task.future.result, 8)).status == 'completed'
        with PaperRepository.open(workspace) as repo:
            licensed = repo.get(licensed.id)
        assert licensed.body.pdf_source == 'P4' and licensed.download.status == 'completed', licensed.download
        assert licensed.body.source_url == 'https://content.ebscohost.com/'
        assert (workspace / licensed.body.relative_path).read_bytes() == b'%PDF-licensed-ebsco'
        print(json.dumps({'type':'fixture_ebsco','status':'completed','paper':str(licensed.id),
                          'original_path':licensed.body.relative_path}),flush=True)

        with PaperRepository.open(workspace) as repo:
            paper=seed_paper(repo,direct_ids=ExternalIds(doi='10.5555/shutdown'),metadata=PaperMetadata(title='Shutdown', abstract='Fixture abstract'))
        target=PdfTarget(str(paper.id),doi='10.5555/shutdown',direct_identities=tuple((i.namespace,i.value) for i in paper.identities))
        candidate=PdfCandidate(target,'P1','GENERIC','generic',origin+'/shutdown',referer=origin+'/article')
        received=threading.Event()
        task=await asyncio.to_thread(submit_body_download,host,paper,candidates=(candidate,),service_id=service.id,
            progress=lambda value:received.set() if value.get('received_bytes',0)>0 else None)
        assert await asyncio.to_thread(received.wait,3)
        from allfold.web.electron_server import drain_application
        await drain_application(application)
        assert task.future.done() and task.future.result().status=='cancelled' and not host.active
        print(json.dumps({'type':'fixture_drain','status':'settled'}),flush=True)
        await asyncio.to_thread(host.shutdown)
        await asyncio.to_thread(host.join)
        print(json.dumps({'type':'fixture_complete'}),flush=True)
    finally:
        await client.aclose()
        await asyncio.to_thread(host.shutdown)
        await asyncio.to_thread(host.join)
    await receiver


async def checked():
    try:
        await main()
    except BaseException:
        import os, traceback
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)

asyncio.run(checked())
