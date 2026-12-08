"""Replace selected Supplements through the real loopback Research MCP."""
import asyncio
from pathlib import Path
from threading import Event
import time
from uuid import UUID

import httpx
import pymupdf
import pytest

from allfold.application import body_downloads
from allfold.application.material_transfer import MaterialTransferError
from library_application_helpers import create_paper
from test_research_mcp import call, mcp_action, mcp_session, research_read, research_server


def supplement_pdf(label):
    with pymupdf.open() as document:
        document.new_page().insert_textbox(pymupdf.Rect(72, 180, 480, 440),
            f'{label}. The experiment was conducted across several independent study sites. '
            'Observations remained stable throughout the trial.', fontsize=13)
        return document.tobytes()


async def import_supplement(session, target, content, *, filename='appendix.pdf', **options):
    handoff = await call(session, 'material_handoff', target=target)
    path = Path(handoff['path'])
    with path.open('xb') as stream:
        path.chmod(0o600)
        stream.write(content)
    receipt = await call(session, 'acquire_material', target=target, request=dict(
        kind='supplement', operation='import', handoff_id=handoff['handoff_id'], filename=filename,
        **options))
    assert receipt['outcome'] == 'accepted'
    return receipt


async def wait_for_supplement(session, target, receipt, *, status='completed', processed=False):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        page = (await research_read(session, 'paper', **target))['paper']['materials']
        task = next((item for item in page['tasks'] if item['task_id'] == receipt['task_id']), None)
        if task is not None and task['release_state'] == 'released':
            assert task['terminal_status'] == status, task
            if status != 'completed':
                return task
            material, = (item for item in page['items'] if item['material_id'] == receipt['material_id'])
            assert material['available'] and UUID(material['original_task_id']) == UUID(receipt['task_id'])
            if not processed or material['processing']['result_available']:
                return material
        await asyncio.sleep(.02)
    pytest.fail(f'Supplement did not settle: {receipt}')


async def locate(session, target, material, *, processed=False):
    options = (dict(representation='processed', result_id=material['processing']['result_id'])
               if processed else {})
    result = await call(session, 'locate_material', target=target, material_id=material['material_id'], **options)
    assert result['status'] == 'available'
    return result


def test_mcp_handoff_replaces_only_the_selected_supplement_and_its_result(tmp_path):
    config, _, paper = create_paper(tmp_path)
    target = dict(repository_id=str(paper.repository_id), paper_id=str(paper.id))
    old_pdf = supplement_pdf('Original appendix')
    replacement_pdf = supplement_pdf('Updated appendix')
    retained_pdf = supplement_pdf('Independent appendix')

    with research_server(tmp_path, lambda _: httpx.Response(404), config=config) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                imported = await import_supplement(session, target, old_pdf)
                old = await wait_for_supplement(session, target, imported, processed=True)
                old_path = Path((await locate(session, target, old))['path'])
                old_result = await locate(session, target, old, processed=True)
                assert 'Original appendix' in Path(old_result['path']).read_text()

                imported = await import_supplement(session, target, retained_pdf)
                retained = await wait_for_supplement(session, target, imported, processed=True)
                retained_original = await locate(session, target, retained)
                retained_result = await locate(session, target, retained, processed=True)

                receipt = await import_supplement(session, target, replacement_pdf, mode='replace',
                    expected_material_id=old['material_id'], expected_original_task_id=old['original_task_id'])
                assert receipt['material_id'] == old['material_id']
                current = await wait_for_supplement(session, target, receipt, processed=True)
                current_path = Path((await locate(session, target, current))['path'])
                current_result = await locate(session, target, current, processed=True)
                assert current_path != old_path and current_path.read_bytes() == replacement_pdf
                assert current_result['result_id'] != old_result['result_id']
                assert 'Updated appendix' in Path(current_result['path']).read_text()
                assert not old_path.exists() and not Path(old_result['directory']).exists()

                assert await locate(session, target, retained) == retained_original
                assert Path(retained_original['path']).read_bytes() == retained_pdf
                assert await locate(session, target, retained, processed=True) == retained_result
                assert 'Independent appendix' in Path(retained_result['path']).read_text()

        asyncio.run(exercise())


def test_mcp_url_replacement_checks_both_ids_and_preserves_original_until_success(tmp_path, monkeypatch):
    config, _, paper = create_paper(tmp_path)
    target = dict(repository_id=str(paper.repository_id), paper_id=str(paper.id))
    old_pdf = supplement_pdf('Original evidence')
    updated_csv = b'group,estimate\ncontrol,3\n'
    attempted, finish = Event(), Event()
    incomplete = 'https://publisher.example/incomplete'
    complete = 'https://publisher.example/dataset.csv'

    class ControlledTransfer:
        def receive(self, url, writer, *, guard, progress, deadline):
            guard()
            if url == incomplete:
                writer.write(b'group,')
                attempted.set()
                assert finish.wait(8)
                raise MaterialTransferError('incomplete-response')
            assert url == complete
            writer.write(updated_csv)
            progress(dict(received_bytes=len(updated_csv), total_bytes=len(updated_csv)))
            return url

        def interrupt(self):
            finish.set()

    monkeypatch.setattr(body_downloads, 'PublicMaterialTransfer', lambda **_: ControlledTransfer())
    with research_server(tmp_path, lambda _: httpx.Response(404), config=config) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                imported = await import_supplement(session, target, old_pdf)
                old = await wait_for_supplement(session, target, imported, processed=True)
                old_original = await locate(session, target, old)
                old_result = await locate(session, target, old, processed=True)
                replacement = dict(kind='supplement', operation='download', mode='replace',
                    expected_material_id=old['material_id'], expected_original_task_id=old['original_task_id'],
                    filename='dataset.csv', url=incomplete)

                async def rejected(message, **changes):
                    response = await session.call_tool('research_acquire_material',
                        dict(target=target, request=replacement | changes))
                    assert response.isError and message in response.content[0].text

                await rejected('Original material association changed', expected_material_id=f'{paper.id}-supplement-99')
                await rejected('The observed original material changed',
                               expected_original_task_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
                assert not attempted.is_set()

                failed = await call(session, 'acquire_material', target=target, request=replacement)
                try:
                    assert await asyncio.to_thread(attempted.wait, 3)
                    await rejected('Another operation owns this supplement', url=complete)
                    assert await locate(session, target, old) == old_original
                    assert await locate(session, target, old, processed=True) == old_result
                    imported = await import_supplement(session, target, b'independent data', filename='notes.txt')
                    independent = await wait_for_supplement(session, target, imported)
                finally:
                    finish.set()

                ended = await wait_for_supplement(session, target, failed, status='failed')
                assert ended['terminal_reason'] == 'incomplete-response'
                assert await locate(session, target, old) == old_original
                assert Path(old_original['path']).read_bytes() == old_pdf
                assert await locate(session, target, old, processed=True) == old_result

                receipt = await call(session, 'acquire_material', target=target, request=replacement | {'url': complete})
                assert receipt['material_id'] == old['material_id']
                current = await wait_for_supplement(session, target, receipt)
                assert Path((await locate(session, target, current))['path']).read_bytes() == updated_csv
                assert Path((await locate(session, target, independent))['path']).read_bytes() == b'independent data'
                assert current['processing'] is None
                assert not Path(old_original['path']).exists() and not Path(old_result['directory']).exists()
                await rejected('The observed original material changed', url=complete)

        asyncio.run(exercise())
