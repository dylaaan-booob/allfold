"""Finite processing state attached to the current original in the Repository."""

import json
from uuid import UUID

from allfold.persistence.paper_repository import StaleWriteError


ACTIVE_PROCESSING = frozenset({'pending', 'queued', 'running'})


def recover_processing(repository):
    """Interrupt admitted work once on bind and return only pending first attempts."""
    with repository._database.transaction(write=True) as connection:
        rows = connection.execute("""SELECT * FROM paper_material
            WHERE json_extract(processing, '$.status') IN ('pending', 'queued', 'running')""").fetchall()
        pending, changed = [], set()
        for row in rows:
            paper_id = UUID(row['paper_id'])
            material = repository._decode_material(row)
            if material.processing['status'] == 'pending':
                pending.append((paper_id, material))
            else:
                _write(connection, paper_id, material.suffix,
                       material.processing | {'status': 'interrupted', 'reason': 'Document processing was interrupted.'})
                changed.add(paper_id)
        for paper_id in changed:
            repository._changed(connection, paper_id)
        return pending


def save_processing(repository, paper_id, material, state):
    with repository._database.transaction(write=True) as connection:
        current = repository._material(connection, paper_id, material.material_id)
        if not material.same_original(current) or current.processing != material.processing:
            raise StaleWriteError('Original or document task changed before processing could settle')
        _write(connection, paper_id, material.suffix, state)
        repository._changed(connection, paper_id)


def _write(connection, paper_id, suffix, state):
    connection.execute('UPDATE paper_material SET processing = ? WHERE paper_id = ? AND suffix = ?',
                       (json.dumps(state, separators=(',', ':')), str(paper_id), suffix))


def processing_payload(material, *, result_available=None, ended_before_save=False):
    if material is None or material.processing is None:
        return None
    state = material.processing
    result = state.get('result')
    status = 'failed' if ended_before_save else state['status']
    reason = 'The document task ended before its status could be saved.' if ended_before_save else state.get('reason')
    return dict(status=status, task_id=state['task_id'], reason=reason,
                warnings=state.get('warnings', []), can_cancel=status in ACTIVE_PROCESSING,
                result_id=result['task_id'] if result else None, result_available=result_available,
                result_source_version=material.source_version if result else None)
