"""Accept saved configuration and settle affected owners before reopening admission."""
from dataclasses import replace

from allfold.application.browser_services import browser_scope_id
from allfold.application.repository_storage import inspect_rebuild_target, rebuild_repository
from allfold.application.settings import SettingsSaveResult, save_settings
from allfold.application.workspace_paths import validate_workspace_contents
from allfold.config import ConfigurationError
from allfold.integrations.openalex_credentials import CREDENTIAL_PROVIDERS
from allfold.persistence.paper_repository import PaperStorageError
from allfold.persistence.safe_write import ContentChangedError, read_text_exact


class ConfigurationBusy(ValueError):
    """A conflicting maintenance operation still owns admission."""


def settings_input_active(app) -> bool:
    return (app.state.workspace_tasks.changing
            or any(owner.exclusive for owner in app.state.browser_task_lock.owners))


def settings_revisions_current(before, after):
    return (before.monitor_revision == after.monitor_revision and before.library_revision == after.library_revision
            and all(getattr(after, f'{provider}_key_action') == 'keep'
                    or getattr(after, f'{provider}_key_revision') == getattr(before, f'{provider}_key_revision')
                    for provider in CREDENTIAL_PROVIDERS))


def _require_rebuild_configuration(host, accepted):
    if (host.accepted is not accepted
            or read_text_exact(host.config_path) != accepted.browser.config_contents
            or host.inspect_workspace(accepted.config) != accepted.workspace_location):
        raise ContentChangedError('Saved Repository configuration changed. Reopen Settings to review it.')


def repository_rebuild_preview(app):
    host = app.state.workspace_tasks
    accepted = host.accepted
    if accepted is None or not accepted.workspace_retired:
        raise ValueError('Rebuild requires a saved Repository with a recognized retired Allfold structure.')
    _require_rebuild_configuration(host, accepted)
    return accepted, inspect_rebuild_target(accepted.workspace_location)


def commit_repository_rebuild(app, verify_token):
    host, effects = app.state.workspace_tasks, {}
    try:
        with app.state.settings_write_lock:
            if settings_input_active(app):
                raise ConfigurationBusy('Configuration maintenance is in progress')
            accepted, target = repository_rebuild_preview(app)
            verify_token(accepted, target)
            _begin_change(app, effects, whole=True)
        drain_settings_effects(app, effects)
        with app.state.settings_write_lock:
            _require_rebuild_configuration(host, accepted)
            result = rebuild_repository(target)
            host.publish_configuration(replace(accepted, workspace_issue=None, workspace_retired=False,
                workspace_database=target.database_identity), defer_workspace=True)
            effects['workspace_changed'] = True
    finally:
        settle_settings_effects(app, effects)
    return result, effects['workspace_context_stamp']


def _begin_change(app, effects, *, invalidate_authentication=False, **scope):
    if not any(scope.values()):
        return
    host, browser = app.state.workspace_tasks, app.state.browser_task_lock
    if host.changing:
        raise ConfigurationBusy('Configuration maintenance is in progress')
    scope_id = browser_scope_id(app.state.config_path)
    invalidated = set(scope.get('services', ()))
    if invalidate_authentication and scope.get('authentication'):
        invalidated.update(service.id for service in host.accepted.browser.services if service.access_method == 'carsi')
    browser_scopes = {f'service:{scope_id}:{service_id}' for service_id in invalidated}
    if scope.get('authentication'):
        browser_scopes.add(f'authentication:{scope_id}')
    control = None
    if browser_scopes:
        managed = host.browser_owner_ids
        if any(owner.id not in managed and (owner.exclusive or owner.scopes & browser_scopes)
               for owner in browser.owners):
            raise ConfigurationBusy('Affected Browser work has not settled')
        control = browser.reserve_control('access-cleanup', scopes=browser_scopes)
        if control is None:
            raise ConfigurationBusy('Affected Browser control is already in progress')
    try:
        change = host.begin_change(**scope)
    except BaseException:
        if control is not None:
            browser.release_control(control)
        raise
    effects.update(change=change, control=control)
    if invalidated:
        effects['invalidation'] = {'scope_id': scope_id, 'service_ids': sorted(invalidated)}


def prepare_settings_effects(app, effects, *, draft=None, services=None, prepared=None):
    """Classify the disk state and validated draft against accepted inputs."""
    host = app.state.workspace_tasks
    accepted = host.accepted
    creating = draft is not None and not draft.monitor_revision.exists
    repairing_workspace = False
    if creating:
        if app.state.config_path.exists():
            return
        disk = accepted
    else:
        try:
            disk = host.read_configuration(allow_unavailable_credentials=True, allow_unusable_workspace=draft is not None)
        except ConfigurationError as error:
            if (prepared is None or prepared.draft.output_dir == prepared.previous_workspace
                    or error.field != 'output_dir'):
                raise
            # Use the admitted owners as the baseline. The prepared plan's
            # exact revision checks still guard the edited YAML and Library.
            disk = accepted
            repairing_workspace = True
    if draft is not None and not creating and not repairing_workspace and disk is not None and (
            draft.monitor_revision.digest != disk.browser.scope['config_revision']
            or draft.library_revision != disk.browser.revision
            or any(getattr(draft, f'{provider}_key_action') != 'keep'
                and (provider in disk.unavailable_credentials or getattr(draft, f'{provider}_key_revision') != revision)
                for provider, _, revision in disk.credentials)):
        # The existing compare-and-write reports the conflict with its draft.
        return
    if accepted is not None:
        target = disk.workspace_location if prepared is None else prepared.workspace_location
        pending = accepted.changes_to_configuration(disk)
        proposed = disk.changes_to(workspace=target,
            services=services if draft is None else draft.access_services,
            institution=disk.config.institution if draft is None else draft.institution,
            providers=(provider for provider in CREDENTIAL_PROVIDERS
                if draft is not None and getattr(draft, f'{provider}_key_action') != 'keep'))
        scope = dict(whole=pending['whole'] or proposed['whole'],
            services=pending['services'] | proposed['services'],
            providers=pending['providers'] | proposed['providers'],
            authentication=pending['authentication'] or proposed['authentication'])
        if scope['whole']:
            effects['workspace_target'] = (
                prepared.validation.config if prepared else disk.config,
                target,
                prepared.workspace_database if prepared else disk.workspace_database,
            )
        _begin_change(app, effects, invalidate_authentication=True, **scope)
    effects['prepared'] = True


def commit_settings_plan(app, effects, requested, prepared):
    if isinstance(prepared, SettingsSaveResult):
        return prepared
    with app.state.settings_write_lock:
        if settings_input_active(app):
            raise ConfigurationBusy('Affected work is still active or cleaning up')
        prepare_settings_effects(app, effects, draft=prepared.draft, prepared=prepared)
    drain_settings_effects(app, effects)
    with app.state.settings_write_lock:
        if effects.get('change') is None and settings_input_active(app):
            raise ConfigurationBusy('Affected work is still active or cleaning up')
        try:
            verify_settings_target(app, effects)
            accepted = app.state.workspace_tasks.accepted
            if (prepared.draft.output_dir == prepared.previous_workspace
                    and prepared.workspace_database is None and accepted is not None
                    and accepted.workspace_database is not None
                    and accepted.workspace_location.path == prepared.workspace_location.path):
                # A Run can initialize the already accepted Workspace during
                # ordinary Save preflight. Use the exact initialization receipt.
                prepared = replace(prepared, workspace_location=accepted.workspace_location,
                                   workspace_database=accepted.workspace_database)
            return save_settings(app.state.config_path, requested, prepared=prepared)
        finally:
            record_settings_effects(app, effects)


def verify_settings_target(app, effects):
    target = effects.get('workspace_target')
    if target is not None:
        config, expected, database = target
        actual = app.state.workspace_tasks.inspect_workspace(config, path=expected.path)
        if actual != expected or validate_workspace_contents(actual) != database:
            raise ContentChangedError('Workspace target changed while work settled')


def prepare_authentication_change(app, effects):
    _begin_change(app, effects, authentication=True)


def drain_settings_effects(app, effects):
    change = effects.get('change')
    if change is None:
        return
    bridge = app.state.electron_bridge
    try:
        if change.authentication and bridge.connected:
            result = bridge.execute('pause_authentication', {}).result()
            if result.get('ok') is not True:
                raise RuntimeError('School authentication could not be paused')
            effects['authentication_paused'] = True
    finally:
        app.state.workspace_tasks.drain_change(change)
    invalidation = effects.get('invalidation')
    if invalidation:
        app.state.login.forget_services(invalidation['scope_id'], invalidation['service_ids'])
        if bridge.connected:
            result = bridge.execute('invalidate_access', invalidation).result()
            if type(result.get('closed')) is not int or result['closed'] < 0:
                raise RuntimeError('Affected Browser pages could not be released')


def _publish(app, effects, actual):
    host = app.state.workspace_tasks
    before = host.accepted
    if before == actual:
        return True
    if before is not None:
        scope = before.changes_to_configuration(actual)
        change = effects.get('change')
        if any(scope.values()) and not (change and change.drained
                and (not scope['whole'] or change.whole)
                and scope['services'] <= change.services and scope['providers'] <= change.providers
                and (not scope['authentication'] or change.authentication)):
            return False
    limits = actual.config.workflow.page_limits()
    if before is None or before.config.workflow.page_limits() != limits:
        effects['page_limits'] = limits
    changed_workspace = before is None or scope['whole']
    effects['workspace_changed'] = changed_workspace
    host.publish_configuration(actual, defer_workspace=changed_workspace)
    return True


def record_settings_effects(app, effects):
    """Publish the actual readable disk state, including partial writes."""
    if not effects.get('prepared'):
        return
    try:
        host = app.state.workspace_tasks
        actual = host.read_configuration(allow_unavailable_credentials=True)
        if (target := effects.get('workspace_target')) is not None and (
                actual.workspace_location != target[1] or actual.workspace_database != target[2]):
            return
    except (ValueError, OSError, ContentChangedError):
        return
    if not _publish(app, effects, actual):
        effects['accept_after'] = True


def settle_settings_effects(app, effects):
    """Native waits and release of the exact reservations happen outside write locks."""
    try:
        if effects.get('page_limits'):
            refresh = getattr(app.state.electron_bridge, 'refresh_page_limits', None)
            if refresh and (pending := refresh(effects['page_limits'])) is not None:
                pending.result()
    except (ValueError, OSError, RuntimeError):
        effects.setdefault('warnings', []).append('Browser page limits could not be refreshed.')
    finally:
        try:
            if effects.get('authentication_paused'):
                if app.state.electron_bridge.execute('resume_authentication', {}).result().get('ok') is not True:
                    raise RuntimeError('School authentication could not be resumed')
        except (ValueError, OSError, RuntimeError):
            effects.setdefault('warnings', []).append('School authentication could not be resumed in the Browser.')
        finally:
            host = app.state.workspace_tasks
            with app.state.settings_write_lock:
                workspace_changed = effects.get('workspace_changed', False)
                if effects.get('control') is not None:
                    app.state.browser_task_lock.release_control(effects['control'])
                if (change := effects.get('change')) is not None:
                    host.finish_change(change, notify=not workspace_changed)
                    if change.whole and change.drained:
                        host.initialize()
                elif workspace_changed:
                    host.initialize()
                if workspace_changed and (changed := getattr(app.state, 'workspace_context_changed', None)):
                    effects['workspace_context_stamp'] = changed()
    if effects.get('accept_after'):
        try:
            accept_task_configuration(app)
        except (ValueError, OSError, RuntimeError, PaperStorageError):
            effects.setdefault('warnings', []).append('Configuration changed while saving. Reload to reconcile the saved state.')


def accept_task_configuration(app, *, require_readable_credentials=False, allow_unusable_workspace=False):
    """Accept a coherent external edit at Reload or standalone task admission."""
    host = app.state.workspace_tasks
    effects = {}
    options = dict(allow_unavailable_credentials=not require_readable_credentials,
                   allow_unusable_workspace=allow_unusable_workspace)
    try:
        with app.state.settings_write_lock:
            actual = host.read_configuration(**options)
            before = host.accepted
            if actual == before:
                return
            if host.changing:
                raise ConfigurationBusy('Configuration maintenance is in progress')
            scope = before.changes_to_configuration(actual) if before is not None else {}
            if (before is None or scope['whole']) and actual.workspace_issue is None:
                effects['workspace_target'] = (
                    actual.config, actual.workspace_location, actual.workspace_database)
            if not any(scope.values()):
                _publish(app, effects, actual)
            else:
                _begin_change(app, effects, invalidate_authentication=True, **scope)
        if effects.get('change') is not None:
            drain_settings_effects(app, effects)
            with app.state.settings_write_lock:
                # A late external write is a new change and must pass its own
                # admission. Never publish values outside the drained scopes.
                if host.read_configuration(**options) != actual:
                    raise ContentChangedError('Configuration changed while affected tasks settled')
                verify_settings_target(app, effects)
                _publish(app, effects, actual)
    finally:
        settle_settings_effects(app, effects)
    return tuple(effects.get('warnings', ()))


def commit_user_state(app, *, services, preflight, write, verify_context):
    """Apply an already planned Import or Journal Service change with the same classification as Save."""
    effects = {}
    try:
        with app.state.settings_write_lock:
            verify_context()
            if settings_input_active(app):
                raise ConfigurationBusy('Configuration maintenance is in progress')
            preflight()
            prepare_settings_effects(app, effects, services=services)
        drain_settings_effects(app, effects)
        with app.state.settings_write_lock:
            if effects.get('change') is None and settings_input_active(app):
                raise ConfigurationBusy('Configuration maintenance is in progress')
            verify_context()
            verify_settings_target(app, effects)
            try:
                return write()
            finally:
                record_settings_effects(app, effects)
    finally:
        settle_settings_effects(app, effects)
