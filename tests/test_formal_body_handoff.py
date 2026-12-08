"""Version handoff through Research MCP with controlled Provider and Session responses."""

import asyncio
from pathlib import Path
from threading import Event
from concurrent.futures import Future

import httpx
import pymupdf
import pytest

from electron_test_helpers import PendingBridge
from safety_config_helpers import current_library
from test_research_mcp import call, mcp_action, mcp_session, research_read, research_server
from test_research_notes import save_note
from test_research_promotion_mcp import (ARXIV, FORMAL, arxiv, arxiv_search, completion, crossref, crossref_paper,
                                        formal_search, screen, workspace)


PUBLISHED = 'https://publisher.example.org/final.pdf'


def pdf_with_text(text):
    with pymupdf.open() as document:
        document.new_page().insert_textbox(pymupdf.Rect(72, 180, 480, 440),
            text + ' The experiment ran across several independent study sites. '
            'Observations remained stable throughout the trial.', fontsize=13)
        return document.tobytes()


def transfer(bridge, data, content, *, final_url=None):
    output = data['output']
    path = Path(data['workspace_root'], output['temporary'])
    path.write_bytes(content)
    stat = path.stat()
    bridge.future.set_result(dict(kind='pdf', outcome='stream_complete', pdf_type=True,
        transfer_complete=True, output_file=[stat.st_dev, stat.st_ino], size_bytes=stat.st_size,
        final_url=final_url or data['url']))


async def read_paper(session, target):
    return (await research_read(session, 'paper', **target))['paper']


async def body_observation(session, target, ready):
    async with asyncio.timeout(6):
        while True:
            paper = await read_paper(session, target)
            body = next((item for item in paper['materials']['items'] if item['kind'] == 'body'), None)
            task = next((item for item in paper['materials']['tasks'] if item['kind'] == 'body'), None)
            if ready(body, task):
                return body, task
            await asyncio.sleep(.02)


def formal_record(*, pdf=PUBLISHED, version='vor'):
    return {**crossref_paper(), 'link': [
        {'URL': pdf, 'content-type': 'application/pdf', 'content-version': version}]}


def provider(request, *, revealed=True):
    if request.url.host.endswith('arxiv.org'):
        return arxiv(FORMAL if revealed else None)
    if request.url.host == 'api.openalex.org':
        return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
    if request.url.host == 'api.crossref.org':
        return crossref(formal_record())
    return httpx.Response(404, json={})


async def stream_call(bridge):
    assert await asyncio.to_thread(bridge.dispatched.wait, 3), bridge.calls
    bridge.dispatched.clear()
    action, data = bridge.calls[-1]
    assert action == 'stream_paper_body'
    return data


async def processed_body(session, target, task_id=None):
    return await body_observation(session, target, lambda body, task:
        task and (task_id is None or task['task_id'] == task_id) and task['status'] == 'completed'
        and task['release_state'] == 'released' and body and body['processing']['result_available'])


async def locate(session, target, body, *, processed=False):
    options = {'representation': 'processed', 'result_id': body['processing']['result_id']} if processed else {}
    found = await call(session, 'locate_material', target=target, material_id=body['material_id'], **options)
    assert found['status'] == 'available'
    return Path(found['path'])

@pytest.mark.parametrize('entry_delayed', [False, True])
def test_first_select_with_confirmed_versions_acquires_and_processes_the_formal_body(tmp_path, entry_delayed):
    bridge = PendingBridge()
    entrance = not entry_delayed
    content = pdf_with_text('A verified published version became the current body.')

    def respond(request):
        if request.url.host == 'api.crossref.org' and not entrance:
            return crossref(crossref_paper())
        return provider(request)

    with research_server(tmp_path, respond, provider=('arxiv', 'crossref', 'openalex'), native=bridge) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal entrance
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Both versions were known before Select')
                await formal_search(session, ws)
                selected = await screen(session, ws, 'select', await arxiv_search(session, ws))
                target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                if entry_delayed:
                    assert (await completion(session, target))['status'] == 'completed'
                    assert (await read_paper(session, target))['materials']['tasks'] == []
                    entrance = True
                    await call(session, 'complete_metadata', target=target, operation='api', refresh=True)
                data = await stream_call(bridge)
                assert data['url'] == PUBLISHED
                mirror = 'https://archives.example.org/published.pdf'
                bridge.future.set_result({'kind': 'redirect', 'response': {
                    'url': PUBLISHED, 'status': 302, 'location': mirror}})
                data = await stream_call(bridge)
                assert data['url'] == mirror
                transfer(bridge, data, content)
                body, task = await processed_body(session, target)
                assert task['mode'] == 'initial' and task['status'] == 'completed'
                assert body['source_version'] == 'vor' and body['pdf_source'] == 'P2' and not body['fallback_used']
                assert (await locate(session, target, body)).read_bytes() == content
                assert 'A verified published version became the current body.' in (
                    await locate(session, target, body, processed=True)).read_text()

        asyncio.run(exercise())


async def import_body(session, target, content, *, version=None):
    handoff = await call(session, 'material_handoff', target=target)
    path = Path(handoff['path'])
    path.write_bytes(content)
    path.chmod(0o600)
    accepted = await call(session, 'acquire_material', target=target, request={
        'kind': 'body', 'operation': 'import', 'handoff_id': handoff['handoff_id'], 'source_version': version})
    return (await processed_body(session, target, accepted['task_id']))[0]


@pytest.mark.parametrize(('prior_version', 'removed'), [(None, False), ('Version of Record', False), ('preprint', True)])
def test_existing_original_uses_its_own_version_and_availability_to_choose_reuse_or_repair(tmp_path, prior_version, removed):
    bridge = PendingBridge()
    revealed = False
    original = pdf_with_text('The earlier original remains independently usable.')
    published = pdf_with_text('The repair associates proven published content.')

    with research_server(tmp_path, lambda request: provider(request, revealed=revealed),
                         provider=('arxiv', 'crossref', 'openalex'), native=bridge) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal revealed
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Observed original')
                result = await screen(session, ws, 'select', await arxiv_search(session, ws))
                target = {'repository_id': ws['repository_id'], 'paper_id': result['paper_id']}
                assert (await completion(session, target))['status'] == 'completed'
                before = await import_body(session, target, original, version=prior_version)
                path = await locate(session, target, before)
                if removed:
                    path.unlink()
                revealed = True
                await call(session, 'complete_metadata', target=target, operation='api', refresh=True)
                assert (await completion(session, target))['status'] == 'completed'

                if removed:
                    data = await stream_call(bridge)
                    body, task = await body_observation(session, target, lambda body, task: task and task['mode'] == 'repair')
                    assert not body['available']
                    transfer(bridge, data, published)
                    repaired, _ = await processed_body(session, target, task['task_id'])
                    assert repaired['material_id'] == before['material_id']
                    assert (await locate(session, target, repaired)).read_bytes() == published
                else:
                    [body] = (await read_paper(session, target))['materials']['items']
                    assert body['original_task_id'] == before['original_task_id']
                    assert body['source_version'] == prior_version
                    assert path.read_bytes() == original
                    assert not bridge.calls

        asyncio.run(exercise())


@pytest.mark.parametrize(('terminal', 'failure'), [
    ('failed', 'unverified-publication-version'), ('failed', 'non-pdf'), ('cancelled', None)])
def test_failed_or_cancelled_replacement_survives_reads_discovery_and_restart_until_explicit_retry(
        tmp_path, terminal, failure):
    class Bridge(PendingBridge):
        def execute(self, action, data, progress=None, **kwargs):
            if action == 'extract_paper_pdf_clues':
                future = Future()
                future.set_result({'diagnostic': {'code': 'http_error', 'status': 404}})
                return future
            return super().execute(action, data, progress, **kwargs)

    bridge = Bridge()
    config = current_library(tmp_path)[0]
    original = pdf_with_text('Keep the preprint and its reading notes after a failed or cancelled transfer.')
    published = pdf_with_text('A new document after an explicitly requested retry.')
    revealed, updated = False, False

    def respond(request):
        if request.url.host == 'api.crossref.org':
            if updated:
                return crossref(formal_record(pdf=PUBLISHED + '?updated=1'))
            version = 'acceptedVersion' if failure == 'unverified-publication-version' else 'vor'
            return crossref(formal_record(version=version))
        return provider(request, revealed=revealed)

    with research_server(tmp_path, respond, config=config, provider=('arxiv', 'crossref', 'openalex'),
                         native=bridge) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal revealed
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Preserve preceding original')
                result = await screen(session, ws, 'select', await arxiv_search(session, ws))
                target = {'repository_id': ws['repository_id'], 'paper_id': result['paper_id']}
                assert (await completion(session, target))['status'] == 'completed'
                previous = await import_body(session, target, original, version='preprint')
                old_file = await locate(session, target, previous)
                old_result = await locate(session, target, previous, processed=True)

                revealed = True
                await call(session, 'complete_metadata', target=target, operation='api', refresh=True)
                data = await stream_call(bridge)
                _, attempt = await body_observation(session, target, lambda body, task: task and task['mode'] == 'replace')
                if failure == 'unverified-publication-version':
                    transfer(bridge, data, pdf_with_text('An accepted manuscript is insufficient version evidence.'))
                elif failure == 'non-pdf':
                    # A writer reported PDF, but its managed inode no longer contains PDF.
                    transfer(bridge, data, b'Unexpected contents at file publication.')
                else:
                    assert (await call(session, 'cancel_paper_task', target=target,
                                       task_id=attempt['task_id'], attempt=attempt['attempt']))['accepted']
                    bridge.future.set_result({'kind': 'cancelled'})
                body, ended = await body_observation(session, target, lambda body, task:
                    task and task['task_id'] == attempt['task_id'] and task['release_state'] == 'released')
                assert ended['status'] == terminal
                if failure is not None:
                    assert ended['reason'] == failure
                    assert not Path(data['workspace_root'], data['output']['target']).exists()
                assert await locate(session, target, body) == old_file
                assert await locate(session, target, body, processed=True) == old_result
                assert (await completion(session, target))['status'] == 'completed'
                await formal_search(session, ws)
                return target, old_file, old_result, attempt

        target, old_file, old_result, attempt = asyncio.run(exercise())

    restarted = Bridge()
    with research_server(tmp_path, respond, config=config, provider=('arxiv', 'crossref', 'openalex'),
                         native=restarted) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise_reopened():
            async with mcp_session(access) as session:
                paper = await read_paper(session, target)
                [body] = paper['materials']['items']
                assert paper['materials']['tasks'][0]['task_id'] == attempt['task_id']
                assert await locate(session, target, body) == old_file
                assert await locate(session, target, body, processed=True) == old_result
                await call(session, 'complete_metadata', target=target, operation='api', refresh=True)
                assert (await completion(session, target))['status'] == 'completed'
                assert (await read_paper(session, target))['materials']['tasks'][0]['task_id'] == attempt['task_id']
                assert not restarted.calls
                retry = await call(session, 'acquire_material', target=target, request={
                    'kind': 'body', 'operation': 'download', 'mode': 'replace', 'expected_material_id': body['material_id'],
                    'expected_original_task_id': body['original_task_id']})
                assert retry['attempt'] == attempt['attempt'] + 1
                stream = await stream_call(restarted)
                assert stream['url'] == PUBLISHED + '?updated=1'
                transfer(restarted, stream, published)
                replacement, _ = await processed_body(session, target, retry['task_id'])
                assert (await locate(session, target, replacement)).read_bytes() == published
                assert not old_file.exists() and not old_result.exists()

        updated = True
        asyncio.run(exercise_reopened())


def test_promotion_replaces_the_preprint_after_success_without_changing_its_note(tmp_path):
    bridge = PendingBridge()
    preprint_pdf = pdf_with_text('Text actually present in the preprint.')
    published_pdf = pdf_with_text('Text actually present in the published version.')
    revealed = False

    with research_server(tmp_path, lambda request: provider(request, revealed=revealed),
                         provider=('arxiv', 'crossref', 'openalex'), native=bridge) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal revealed
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Use preprint while publishing')
                selected = await screen(session, ws, 'select', await arxiv_search(session, ws))
                target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                assert (await completion(session, target))['status'] == 'completed'
                acquired = await call(session, 'acquire_material', target=target, request={
                    'kind': 'body', 'operation': 'download'})
                data = await stream_call(bridge)
                assert data['url'].startswith('https://arxiv.org/pdf/' + ARXIV)
                transfer(bridge, data, preprint_pdf, final_url='https://arxiv.org/pdf/' + ARXIV + 'v1')
                old_body, old_task = await processed_body(session, target, acquired['task_id'])
                old_file = await locate(session, target, old_body)
                old_result = await locate(session, target, old_body, processed=True)
                note = (await save_note(session, target, 0, 'Scientific observations written before publication.'))['note']

                revealed = True
                await call(session, 'complete_metadata', target=target, operation='api', refresh=True)
                data = await stream_call(bridge)
                current, queued = await body_observation(session, target, lambda body, task:
                    task and task['task_id'] != old_task['task_id'])
                assert queued['mode'] == 'replace' and queued['status'] == 'running'
                assert data['url'] == PUBLISHED
                assert await locate(session, target, current) == old_file
                assert await locate(session, target, current, processed=True) == old_result
                assert old_file.read_bytes() == preprint_pdf
                transfer(bridge, data, published_pdf)

                body, _ = await processed_body(session, target, queued['task_id'])
                assert body['material_id'] == old_body['material_id']
                assert body['original_task_id'] != old_body['original_task_id']
                assert body['processing']['result_id'] != old_body['processing']['result_id']
                assert body['source_version'] == 'vor'
                assert (await locate(session, target, body)).read_bytes() == published_pdf
                assert 'Text actually present in the published version.' in (
                    await locate(session, target, body, processed=True)).read_text()
                assert not old_file.exists() and not old_result.exists()
                [item] = (await research_read(session, 'paper_notes', **target))['items']
                assert item['note'] == note

        asyncio.run(exercise())


def test_promotion_waits_for_the_old_writer_and_keeps_the_supplement_owner(tmp_path):
    bridge = PendingBridge()
    preprint_pdf = pdf_with_text('Old writer finished after promotion.')
    published_pdf = pdf_with_text('Only this formal PDF acquired write authority.')
    supplement_bytes = b'variable,value\npublished,43\n'
    revealed = False
    supplement_started, supplement_release = Event(), Event()

    class Supplement:
        def receive(self, url, writer, *, guard, progress, deadline):
            writer.write(supplement_bytes)
            supplement_started.set()
            assert supplement_release.wait(8)
            guard()
            return url

        def interrupt(self):
            supplement_release.set()

    with research_server(tmp_path, lambda request: provider(request, revealed=revealed),
                         provider=('arxiv', 'crossref', 'openalex'), native=bridge,
                         supplement_transport=Supplement) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal revealed
            try:
                async with mcp_session(access) as session:
                    ws = await workspace(session, 'Concurrent old Body and Supplement')
                    selected = await screen(session, ws, 'select', await arxiv_search(session, ws))
                    target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                    assert (await completion(session, target))['status'] == 'completed'
                    old = await call(session, 'acquire_material', target=target, request={
                        'kind': 'body', 'operation': 'download'})
                    old_stream = await stream_call(bridge)
                    supplement = await call(session, 'acquire_material', target=target, request={
                        'kind': 'supplement', 'operation': 'download', 'url': 'https://publisher.example.org/data.csv'})
                    assert await asyncio.to_thread(supplement_started.wait, 3)

                    revealed = True
                    discovered = await arxiv_search(session, ws)
                    assert discovered['paper_id'] == target['paper_id']
                    async with asyncio.timeout(4):
                        while (await read_paper(session, target))['summary']['identity']['value'] != FORMAL:
                            await asyncio.sleep(.02)
                    body, draining = await body_observation(session, target, lambda body, task:
                        task and task['status'] == 'cancelling')
                    assert body is None and draining['task_id'] == old['task_id']
                    assert draining['release_state'] == 'pending' and not bridge.dispatched.is_set()
                    assert bridge.cancels == 1

                    # A late valid PDF still belongs to the retired attempt.
                    transfer(bridge, old_stream, preprint_pdf)
                    new_stream = await stream_call(bridge)
                    assert new_stream['url'] == PUBLISHED
                    assert not Path(old_stream['workspace_root'], old_stream['output']['temporary']).exists()
                    body, live = await body_observation(session, target, lambda body, task:
                        task and task['task_id'] != old['task_id'])
                    assert body is None and live['attempt'] == old['attempt'] + 1
                    transfer(bridge, new_stream, published_pdf)
                    supplement_release.set()
                    body, _ = await processed_body(session, target, live['task_id'])
                    assert (await locate(session, target, body)).read_bytes() == published_pdf

                    async with asyncio.timeout(4):
                        while True:
                            materials = (await read_paper(session, target))['materials']
                            if any(task['task_id'] == supplement['task_id'] and task['release_state'] == 'released'
                                   for task in materials['tasks']):
                                break
                            await asyncio.sleep(.02)
                    [data] = [item for item in materials['items'] if item['kind'] == 'supplement']
                    assert data['material_id'] == supplement['material_id']
                    assert (await locate(session, target, data)).read_bytes() == supplement_bytes
            finally:
                supplement_release.set()
                if bridge.future is not None and not bridge.future.done():
                    bridge.future.set_result({'kind': 'cancelled'})

        asyncio.run(exercise())


def test_the_registered_publisher_document_identifies_its_formal_pdf_without_a_version_label(tmp_path):
    bridge = PendingBridge()
    registered = 'http://www.publisher.example.org/legacy/entry'
    canonical = 'https://publisher.example.org/article/published'
    content = pdf_with_text('The registered publication page supplied this PDF.')

    def respond(request):
        if request.url.host == 'api.crossref.org':
            return crossref({**crossref_paper(), 'resource': {'primary': {'URL': registered}}})
        return provider(request)

    with research_server(tmp_path, respond, provider=('arxiv', 'crossref', 'openalex'), native=bridge) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            try:
                async with mcp_session(access) as session:
                    ws = await workspace(session, 'Registered publisher')
                    await formal_search(session, ws)
                    selected = await screen(session, ws, 'select', await arxiv_search(session, ws))
                    target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                    assert await asyncio.to_thread(bridge.dispatched.wait, 3)
                    bridge.dispatched.clear()
                    action, data = bridge.calls[-1]
                    assert action == 'extract_paper_pdf_clues' and data['identity']['doi'] == FORMAL
                    bridge.future.set_result({'outcome': 'retrieved', 'pdf_clues': {
                        'status': 'complete', 'landing_url': canonical, 'platform': None, 'content_type': 'journal-article',
                        'observed_at': '2026-12-08T07:00:00.000Z', 'identifiers': [], 'diagnostics': [],
                        'candidates': [{'stage': 'P3', 'rule_id': 'GENERIC', 'url': PUBLISHED,
                                        'field': 'citation_pdf_url'}]}})
                    transfer(bridge, await stream_call(bridge), content)
                    body, _ = await processed_body(session, target)
                    assert body['source_version'] == 'publishedVersion' and body['pdf_source'] == 'P3'
                    assert (await locate(session, target, body)).read_bytes() == content
            finally:
                if bridge.future is not None and not bridge.future.done():
                    bridge.future.set_result({'kind': 'cancelled'})

        asyncio.run(exercise())


def test_search_body_handoff_never_crosses_to_a_physical_copy_of_the_repository(tmp_path, monkeypatch):
    from contextlib import closing
    from sqlite3 import connect

    from allfold.application.body_downloads import BodyDownloadService

    bridge = PendingBridge()
    switched = Event()
    config, *_ = current_library(tmp_path)
    copy = tmp_path / 'replacement'
    copy.mkdir()
    entrance = False
    metadata_updated = BodyDownloadService.metadata_updated

    def respond(request):
        if request.url.host == 'api.crossref.org' and not entrance:
            return crossref(crossref_paper())
        return provider(request)

    def switch_after_search(service, before, after, **kwargs):
        if entrance and not switched.is_set() and before.metadata.discovery_facts != after.metadata.discovery_facts:
            host = service.host
            workspace = host.accepted.config.output_dir
            with closing(connect(workspace / 'papers.sqlite')) as original, closing(connect(copy / 'papers.sqlite')) as replica:
                original.backup(replica)
            config.write_text(config.read_text().replace('output_dir: workspace', 'output_dir: replacement'))
            change = host.begin_change(whole=True)
            try:
                host.drain_change(change)
                accepted = host.read_configuration()
                assert accepted.config.output_dir == copy
                host.publish_configuration(accepted)
            finally:
                host.finish_change(change)
            try:
                metadata_updated(service, before, after, **kwargs)
            finally:
                switched.set()
            return
        metadata_updated(service, before, after, **kwargs)

    monkeypatch.setattr(BodyDownloadService, 'metadata_updated', switch_after_search)
    with research_server(tmp_path, respond, config=config, provider=('arxiv', 'crossref', 'openalex'),
                         native=bridge) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal entrance
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Original repository')
                await formal_search(session, ws)
                selected = await screen(session, ws, 'select', await arxiv_search(session, ws))
                target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                assert (await completion(session, target))['status'] == 'completed'
                assert (await read_paper(session, target))['materials']['tasks'] == []
                entrance = True
                await call(session, 'search', target=ws, query={'query_type': 'exact', 'provider': 'crossref',
                    'namespace': 'doi', 'identifiers': [FORMAL]})
                assert await asyncio.to_thread(switched.wait, 4)
                assert (await read_paper(session, target))['materials']['tasks'] == []

        try:
            asyncio.run(exercise())
        finally:
            if bridge.future is not None and not bridge.future.done():
                bridge.future.set_result({'kind': 'cancelled'})
