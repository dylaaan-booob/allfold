"""Inspect the disposable native fixture's on-disk event and its recent diagnostics ZIP."""
import io
import json
from pathlib import Path
import sys
import zipfile

from allfold.diagnostics import DiagnosticStore


def check_export(root, runtime_id, marker):
    store = DiagnosticStore(root / 'fixture.yaml', root=root / 'logs', runtime_id=runtime_id)
    raw = (store.root / 'scopes' / store.scope_id / 'electron' / 'events.0.jsonl').read_bytes()
    assert marker not in raw
    [event] = [json.loads(line) for line in raw.splitlines()]
    assert event == dict(schema_version=1, time=event['time'], level='error', source='electron',
                         event='ui_exception', code='ui_exception', runtime_id=runtime_id,
                         scope_id=store.scope_id, ui_category='runtime', ui_error_type='TypeError',
                         ui_viewport_width=event['ui_viewport_width'], ui_viewport_height=event['ui_viewport_height'])

    with zipfile.ZipFile(io.BytesIO(store.export())) as bundle:
        events = [json.loads(line) for line in bundle.read('events.jsonl').splitlines()]
        assert [row for row in events if row['event'] == 'ui_exception'] == [event]
        assert json.loads(bundle.read('summary.json'))['key_errors'] == [{'code': 'ui_exception'}]
        assert all(marker not in bundle.read(name) for name in bundle.namelist())


if __name__ == '__main__':
    check_export(Path(sys.argv[1]), sys.argv[2], sys.argv[3].encode())
