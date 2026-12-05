"""Current physical page configuration and live effective limits."""
import pytest
from pydantic import ValidationError
from allfold.config import WorkflowConfig


def test_current_page_limits_validate_dimensions_independently():
    workflow = WorkflowConfig.model_validate({
        'prepare_service_concurrency': 3, 'pdf_concurrency': 4})
    assert workflow.managed_page_global_limit == 16
    assert workflow.managed_page_service_limit == 4
    assert workflow.page_limits() == {'global_limit': 16, 'service_limit': 4, 'user_limit': 16}
    large = WorkflowConfig(managed_page_global_limit=72, managed_page_service_limit=17, user_page_limit=2)
    assert large.page_limits() == {'global_limit': 72, 'service_limit': 17, 'user_limit': 2}
    with pytest.raises(ValidationError):
        WorkflowConfig(scheduler_limit=1, scheduler_group_limit=2)
    for field, values in (
        ('managed_page_global_limit', (3, 2**53, True, '16')),
        ('managed_page_service_limit', (2, 2**53, True, '4')),
    ):
        for value in values:
            with pytest.raises(ValidationError):
                WorkflowConfig.model_validate({field: value})


def test_page_limit_autosave_preserves_services_and_publishes_one_effective_pair(tmp_path):
    from concurrent.futures import Future
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from safety_config_helpers import current_library
    from test_settings_autosave import patch_body

    class LimitsBridge(OfflineBridge):
        def __init__(self):
            self.published = []

        def refresh_page_limits(self, limits):
            self.published.append(limits)
            result = Future()
            result.set_result(None)
            return result

    config, _, _, service = current_library(tmp_path)
    config.write_text(config.read_text() + '\nworkflow:\n  prepare_service_concurrency: 3\n  pdf_concurrency: 8\n'
                      '  user_page_limit: 2\n  browser_task_seconds: 15\n  page_load_seconds: 5\n')
    bridge = LimitsBridge()
    with TestClient(create_app(config, electron_bridge=bridge), base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        saved = client.post('/api/ui/settings/autosave', json=patch_body(
            opened, managed_page_global_limit='4', managed_page_service_limit='3')).json()
        assert saved['saved']
        assert 'pdf_concurrency' not in saved['values']
        assert 'pdf_concurrency' not in config.read_text()
        assert 'browser_task_seconds: 15.0' in config.read_text()
        assert bridge.workflow_timing['task_ms'] == 15_000
        assert bridge.workflow_timing['page_load_ms'] == 5_000
        assert saved['values']['library']['access_services'] == opened['values']['library']['access_services']
        assert saved['values']['library']['access_services'][0]['id'] == service.id
        assert bridge.published == [{'global_limit': 4, 'service_limit': 3, 'user_limit': 2}]
        retired = client.post('/api/ui/settings/autosave', json=patch_body(saved, pdf_concurrency='1')).json()
        assert retired['outcome'] == 'INVALID_DRAFT' and not retired['saved']
        unchanged = client.post('/api/ui/settings/autosave', json=patch_body(
            saved, managed_page_global_limit='4', managed_page_service_limit='3')).json()
        assert unchanged['saved']
        assert 'prepare_service_concurrency' not in config.read_text()
        assert bridge.published == [{'global_limit': 4, 'service_limit': 3, 'user_limit': 2}]
        refused = client.post('/api/ui/settings/autosave', json=patch_body(
            unchanged, managed_page_global_limit='3')).json()
        assert refused['outcome'] == 'INVALID_DRAFT'
        assert bridge.published == [{'global_limit': 4, 'service_limit': 3, 'user_limit': 2}]
        actual = client.get('/api/ui/settings').json()
        assert actual['values']['managed_page_global_limit'] == '4'
        assert actual['values']['managed_page_service_limit'] == '3'


def test_bridge_uses_accepted_limits_despite_external_edit_after_publication(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from safety_config_helpers import current_library
    from test_settings_autosave import patch_body
    import yaml

    config, *_ = current_library(tmp_path)
    class EditingBridge(OfflineBridge):
        def refresh_page_limits(self, limits):
            values = yaml.safe_load(config.read_text())
            values['workflow'].update(managed_page_global_limit=48, managed_page_service_limit=12)
            config.write_text(yaml.safe_dump(values))
            self.notification = limits

    bridge = EditingBridge()
    with TestClient(create_app(config, electron_bridge=bridge), base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        saved = client.post('/api/ui/settings/autosave', json=patch_body(
            opened, managed_page_global_limit='4', managed_page_service_limit='3')).json()
        assert saved['saved']
        assert yaml.safe_load(config.read_text())['workflow']['managed_page_global_limit'] == 48
        assert bridge.notification == bridge.page_limits() == {'global_limit': 4, 'service_limit': 3, 'user_limit': 16}
