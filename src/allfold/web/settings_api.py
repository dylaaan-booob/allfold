"""UI projections of the shared Settings operations."""
from pathlib import Path
from typing import Literal
from dataclasses import replace
import os
import hmac
import secrets

from fastapi import Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from allfold.application.journal_covers import cover_details, cover_details_for_journals
from allfold.application.settings import accepted_settings, load_settings, SettingsIssueSource, SettingsIssue
from allfold.application.journal_lookup import local_journal_metadata
from allfold.application.library_sources import SourceChange, change_source, read_library_sources, search_library_sources
from allfold.providers.openalex import OpenAlexError
from allfold.config import ConfigurationError, WORKFLOW_CONCURRENCY_FIELDS, resolve_workspace_path
from allfold.persistence.paper_repository import PaperStorageError
from allfold.persistence.safe_write import ContentChangedError, read_text_exact
from allfold.persistence.user_state import compare_write_user_state, read_user_state
from allfold.web.settings_form import settings_form_from_draft
from allfold.web.business_state import CONTEXT_HEADER, require_library_context
from allfold.web.settings_guard import (
    ConfigurationBusy, accept_task_configuration, commit_repository_rebuild, commit_settings_plan, commit_user_state,
    drain_settings_effects, prepare_authentication_change, repository_rebuild_preview, settings_input_active,
    settle_settings_effects,
)


def json_response(data, status_code=200):
    return JSONResponse(jsonable_encoder(data), status_code=status_code,
                        headers={"Cache-Control": "no-store"})


def settings_error(message: str, status_code=403):
    return json_response({"message": message}, status_code)


def saved_cover_path(app, journal_key: str) -> Path:
    accepted = app.state.workspace_tasks.accepted
    if accepted is None or not any(journal.key == journal_key for journal in accepted.browser.journals):
        raise ValueError('Saved Journal is unavailable.')
    return accepted.config.cover_assets_dir


def settings_state(config_path: Path, csrf_token: str, *, disk=None):
    disk = disk or load_settings(config_path)
    workspace = None
    if not any(issue.source == SettingsIssueSource.MONITOR_CONFIG for issue in disk.issues):
        try:
            workspace = resolve_workspace_path(disk.config_path, disk.draft.output_dir)
        except ConfigurationError:
            pass  # The draft retains the original text for repair.
    return dict(values=settings_form_from_draft(disk.draft), issues=disk.issues,
                csrf_token=csrf_token, config_path=disk.config_path,
                saved_workspace=workspace)


def library_state(disk, csrf_token):
    values = settings_form_from_draft(disk.draft)
    journals = disk.draft.journals
    issues = list(disk.issues)
    metadata = {}
    for journal in journals:
        try:
            metadata[journal.key] = local_journal_metadata(disk.journal_registry, journal)
        except ConfigurationError as error:
            issue = SettingsIssue(SettingsIssueSource.LIBRARY, str(error), field="journal_registry")
            if issue not in issues:
                issues.append(issue)
    return dict(library=values.library, library_revision_exists=values.library_revision_exists,
                library_revision_digest=values.library_revision_digest, journal_metadata=metadata,
                covers=cover_details_for_journals(disk.cover_assets_dir, [journal.key for journal in journals]),
                issues=issues, csrf_token=csrf_token)


def settings_response(request: Request, context, *, status_code=200, saved=False):
    """Project the existing Settings result onto the UI JSON contract."""
    state = settings_state(request.app.state.config_path, context["csrf_token"],
                           disk=context.get("settings_disk_state"))
    state['logging'] = logging_state(request.app)
    state['repository_rebuildable'] = repository_rebuildable(request.app)
    state.update(saved=saved, values=replace(context["settings_form"], openalex_api_key=None, pubmed_api_key=None), issues=tuple((*state["issues"], *context["settings_issues"])),
                 message=context["settings_message"], save=context["settings_save"],
                 validation=context["settings_validation"],
                 deletion_plan=context["settings_deletion_plan"],
                 deletion_proof=context["settings_deletion_proof"],
                 import_plan=context["markdown_plan"],
                 import_payload=context["markdown_payload"],
                 import_filename=context["markdown_filename"],
                 import_proof=context["markdown_proof"], dirty=context["markdown_dirty"],
                 export_guard=context["markdown_export_guard"],
                 reload_guard=context["markdown_reload_guard"])
    return json_response(state, status_code)


def logging_state(app):
    return {'effective_level': app.state.diagnostics.level,
            'environment_override': 'ALLFOLD_LOG_LEVEL' in os.environ,
            'restart_required': True}


def repository_rebuildable(app):
    accepted = app.state.workspace_tasks.accepted
    return accepted is not None and accepted.workspace_retired


class _RebuildConfirmation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    csrf_token: str = Field(max_length=128)
    rebuild_token: str = Field(max_length=128)


def install_repository_rebuild_api(app, csrf_token):
    proof_key = secrets.token_bytes(32)

    def proof(accepted, target):
        return hmac.digest(proof_key, repr((accepted.browser.scope['config_revision'], target)).encode(), 'sha256').hex()

    @app.get('/api/ui/settings/repository-rebuild')
    def preview_rebuild():
        try:
            with app.state.settings_write_lock:
                accepted, target = repository_rebuild_preview(app)
        except (RuntimeError, ValueError, OSError, PaperStorageError) as error:
            return settings_error(str(error), 409)
        return json_response({'path': target.location.path, 'repository_id': target.repository_id,
            'original_count': len(target.originals), 'rebuild_token': proof(accepted, target)})

    @app.post('/api/ui/settings/repository-rebuild')
    def apply_rebuild(confirmation: _RebuildConfirmation):
        if not confirmation.csrf_token.isascii() or not hmac.compare_digest(confirmation.csrf_token, csrf_token):
            return settings_error('Invalid CSRF token')

        def verify_token(accepted, target):
            token = confirmation.rebuild_token
            if not token.isascii() or not hmac.compare_digest(token, proof(accepted, target)):
                raise ContentChangedError('Repository rebuild confirmation is stale. Review the current Repository.')

        try:
            result, stamp = commit_repository_rebuild(app, verify_token)
        except (RuntimeError, ValueError, OSError, PaperStorageError) as error:
            return settings_error(str(error), 409)
        response = json_response(result)
        response.headers[CONTEXT_HEADER] = stamp
        return response


class _SourceConversion(BaseModel):
    model_config = ConfigDict(extra='forbid')
    csrf_token: str
    base_revision: str


def install_settings_api(app, config_path, csrf_token, *, reset_preview):
    install_repository_rebuild_api(app, csrf_token)
    install_resource_api(app, config_path, csrf_token)
    install_autosave_api(app, config_path, csrf_token)
    install_credential_api(app, csrf_token)

    @app.get("/api/ui/settings")
    def get_settings(accepted: bool = False):
        with app.state.settings_write_lock:
            configuration = app.state.workspace_tasks.accepted if accepted else None
            disk = accepted_settings(configuration) if configuration else load_settings(config_path)
            maintenance = settings_input_active(app)
        state = settings_state(config_path, csrf_token, disk=disk)
        state.update(logging=logging_state(app), maintenance=maintenance,
                     repository_rebuildable=repository_rebuildable(app))
        return json_response(state)

    @app.get("/api/ui/library")
    def get_library():
        with app.state.settings_write_lock:
            configuration = app.state.workspace_tasks.accepted
            if configuration is None:
                disk = load_settings(config_path)
                return settings_error(disk.issues[0].message if disk.issues
                                      else 'Library configuration has not been accepted.', 409)
            disk = accepted_settings(configuration)
        return json_response(library_state(disk, csrf_token))

    @app.get('/api/ui/library/sources')
    def source_directory(request: Request):
        try:
            accepted, projection, repository_id, issue = read_library_sources(app.state.workspace_tasks)
            require_library_context(request)
            items = sorted(projection.sources.values(),
                           key=lambda row: (row.name.casefold(), row.key))
            return json_response(dict(items=items, repository_id=repository_id, repository_issue=issue,
                                      revision=accepted.browser.revision.digest, csrf_token=csrf_token,
                                      association_revision=projection.association_revision,
                                      services=accepted.browser.services, retired_access=accepted.browser.retired_access))
        except (ConfigurationError, ContentChangedError) as error:
            return settings_error(str(error), 409)

    @app.get('/api/ui/library/sources/search')
    def search_sources(request: Request, q: str = Query(min_length=1, max_length=300)):
        try:
            accepted, projection, _, _ = read_library_sources(app.state.workspace_tasks)
            candidates, issue = search_library_sources(accepted, q, projection.sources)
            require_library_context(request)
            return json_response({'candidates': candidates, 'registry_issue': issue})
        except (ConfigurationError, ContentChangedError, OpenAlexError, OSError, ValueError) as error:
            return settings_error(str(error), 409)

    @app.post('/api/ui/library/sources/configuration')
    def save_source(request: Request, body: SourceChange):
        if not body.csrf_token or not body.csrf_token.isascii() or not hmac.compare_digest(body.csrf_token, csrf_token):
            return settings_error('Invalid CSRF token')
        try:
            accepted, projection, _, _ = read_library_sources(app.state.workspace_tasks,
                include_repository=body.action == 'add')
            revision = accepted.browser.revision
            if revision.digest != body.base_revision:
                raise ContentChangedError('Library changed. Review the saved Sources and try again.')

            def preflight():
                if read_text_exact(config_path) != accepted.browser.config_contents:
                    raise ContentChangedError('Library configuration changed. Reload Settings.')
                current = read_user_state(config_path)
                if current.revision != revision:
                    raise ContentChangedError('Library changed. Review the saved Sources and try again.')
                return current

            require_library_context(request)
            proposed, source_key = change_source(preflight().state, body, accepted.config.journal_registry, projection)

            def write():
                preflight()
                return compare_write_user_state(config_path, proposed, revision)

            saved = commit_user_state(app, services=proposed.access_services, preflight=preflight, write=write,
                                      verify_context=lambda: require_library_context(request))
            return json_response(dict(revision=saved.revision.digest, source_key=source_key))
        except (ConfigurationError, ContentChangedError, OpenAlexError, OSError, RuntimeError,
                PaperStorageError, ValueError) as error:
            return settings_error(str(error), 409)

    @app.post('/api/ui/library/sources/convert')
    def convert_sources(request: Request, body: _SourceConversion):
        if not body.csrf_token.isascii() or not hmac.compare_digest(body.csrf_token, csrf_token):
            return settings_error('Invalid CSRF token')
        try:
            accepted, _, _, _ = read_library_sources(app.state.workspace_tasks, include_repository=False)
            revision = accepted.browser.revision
            if body.base_revision != revision.digest or not accepted.browser.retired_access:
                raise ContentChangedError('Open the current Library conversion and review the mappings again.')

            def preflight():
                if read_text_exact(config_path) != accepted.browser.config_contents:
                    raise ContentChangedError('Library configuration changed. Reload Settings.')
                current = read_user_state(config_path)
                if current.revision != revision or current.retired_access != accepted.browser.retired_access:
                    raise ContentChangedError('Library changed. Review the current conversion.')
                return current

            def write():
                current = preflight()
                return compare_write_user_state(config_path, current.state, revision, confirm_conversion=True)

            saved = commit_user_state(app, services=accepted.browser.services, preflight=preflight,
                                     write=write, verify_context=lambda: require_library_context(request))
            return json_response(dict(revision=saved.revision.digest))
        except (ConfigurationError, ContentChangedError, OSError, RuntimeError, PaperStorageError, ValueError) as error:
            return settings_error(str(error), 409)

    @app.get('/api/ui/library/covers/{journal_key}/detail')
    def saved_cover_detail(journal_key: str):
        try:
            path = saved_cover_path(app, journal_key)
        except (ValueError, OSError) as error:
            return settings_error(str(error), 404)
        return json_response({'cover': cover_details(path, journal_key)})

    @app.get('/api/ui/browser-services')
    def browser_services():
        from allfold.persistence.safe_write import ContentChangedError
        try:
            snapshot = app.state.workspace_tasks.read_browser_services()
            return json_response({'scope': snapshot.scope, 'services': [
                {'id': service.id, 'name': service.name,
                 'access_method': service.access_method, 'access_url': service.access_url}
                for service in snapshot.services]})
        except (ConfigurationError, ContentChangedError, ValueError, OSError):
            return settings_error('Saved Browser Services are unavailable; check Settings.', 409)


    @app.get("/api/ui/settings/diagnostics/{kind}")
    def diagnostics(kind: str):
        if kind == "health":
            return json_response(app.state.paper_projection.health())
        return json_response({"message": "Unknown diagnostic"}, 404)

    @app.get("/api/ui/settings/reset-preview")
    def get_reset_preview(scope: Literal['logs'] = 'logs'):
        return json_response(reset_preview())


def install_resource_api(app, config_path, csrf_token):
    """Public resource evidence and revision-guarded, configuration-local choices."""
    import hmac
    from starlette.datastructures import FormData
    from starlette.concurrency import run_in_threadpool
    from allfold.application.carsi_catalog import get_carsi_catalog
    from allfold.application.journal_resolver import resolve_journal
    from allfold.persistence.safe_write import ContentChangedError
    from allfold.application.journal_services import choose_journal_service
    from allfold.web.settings_form import settings_form_from_submission, settings_draft_from_form

    async def validated_form(request):
        form = await request.form()
        if not hmac.compare_digest(str(form.get('csrf_token', '')), csrf_token):
            raise PermissionError('Invalid CSRF token')
        return form

    @app.post('/api/ui/library/catalog')
    async def catalog(request: Request):
        try:
            await validated_form(request)
            resources = await run_in_threadpool(get_carsi_catalog)
            return json_response({"resources": tuple(resources.values())})
        except PermissionError as error:
            return settings_error(str(error))
        except (ConfigurationError, ValueError, OSError) as error:
            return settings_error(str(error), 409)

    @app.post('/api/ui/library/journals/{key}/resolve')
    async def resolve(request: Request, key: str):
        try:
            await validated_form(request)
            configuration = app.state.workspace_tasks.accepted
            journal = next((j for j in configuration.browser.journals if j.key == key), None) if configuration else None
            if journal is None:
                return settings_error('Save the Journal before querying resources', 409)
            result = await run_in_threadpool(resolve_journal, journal)
            require_library_context(request)
            return json_response(result)
        except PermissionError as error:
            return settings_error(str(error))
        except (ContentChangedError, ConfigurationError, ValueError, OSError) as error:
            return settings_error(str(error), 409)

    @app.post('/api/ui/library/journals/{key}/service')
    async def choose(request: Request, key: str):
        try:
            form = await validated_form(request)
            disk = load_settings(config_path)
            settings_form = FormData([(key, value) for key, value in form.multi_items() if key not in {'selection_method', 'selection_name', 'selection_url'}])
            submitted, issues = settings_draft_from_form(settings_form_from_submission(settings_form), workflow_base=disk.draft.workflow)
            if issues or disk.issues or submitted != disk.draft:
                raise ContentChangedError('Save or Reload unsaved/stale Settings before choosing a Service')
            def commit_choice():
                choose_journal_service(config_path, key,
                    method=str(form.get('selection_method', '')), name=str(form.get('selection_name', '')),
                    url=str(form.get('selection_url', '')), expected_revision=disk.draft.library_revision,
                    expected_monitor_revision=disk.draft.monitor_revision,
                    commit=lambda **change: commit_user_state(app, **change,
                        verify_context=lambda: require_library_context(request)))
            await run_in_threadpool(commit_choice)
            return json_response(dict(settings_state(config_path, csrf_token), saved=True, message='Journal Service saved'))
        except PermissionError as error:
            return settings_error(str(error))
        except (ConfigurationError, ContentChangedError, ValueError, OSError, RuntimeError, PaperStorageError) as error:
            return settings_error(str(error), 409)


# These are ordinary configuration values. Secrets and Workspace path changes
# deliberately remain on the explicit Preview/Confirm operation boundary.
AUTOSAVE_FIELDS = frozenset({
    'name', 'log_level',
    'crossref_mailto', 'provider_aliases', 'provider_order',
    *WORKFLOW_CONCURRENCY_FIELDS,
    'institution_name', 'institution_idp_entity_id', 'institution_use_shibboleth',
    'institution_product_tenant_id', 'institution_gale_location_id', 'institution_resource_url',
    'library',
})
REVISION_FIELDS = ('monitor_revision_exists', 'monitor_revision_digest',
                   'library_revision_exists', 'library_revision_digest')


def install_autosave_api(app, config_path, csrf_token):
    import hmac
    from starlette.concurrency import run_in_threadpool
    from allfold.application.settings import prepare_settings_save, SettingsSaveOutcome, plan_settings_deletions
    from allfold.web.settings_form import settings_draft_from_form, SettingsJournalRow, SettingsAccessServiceRow

    def apply_patch(body, effects):
        with app.state.settings_write_lock:
            disk = load_settings(config_path)
        def refusal(outcome, message, issues=()):
            state = settings_state(config_path, csrf_token, disk=disk)
            state['logging'] = logging_state(app)
            state['repository_rebuildable'] = repository_rebuildable(app)
            return json_response(dict(state, saved=False, outcome=outcome, message=message, issues=issues))
        changes, base = body.get('changes'), body.get('base')
        if (not isinstance(changes, dict) or not set(changes) <= AUTOSAVE_FIELDS
                or not isinstance(base, dict) or set(base) != set(REVISION_FIELDS)):
            return refusal('INVALID_DRAFT', 'Only ordinary configuration fields can be autosaved.')
        values = settings_form_from_draft(disk.draft)
        if any(base[key] != getattr(values, key) for key in REVISION_FIELDS):
            return refusal('REVISION_CONFLICT', 'Saved configuration changed. Review the saved state before reapplying the retained draft.')
        try:
            updates = dict(changes)
            if any(key in updates and updates[key] != getattr(values, key)
                   for key in ('institution_name', 'institution_idp_entity_id')):
                for key in ('institution_product_tenant_id', 'institution_gale_location_id', 'institution_resource_url'):
                    updates.setdefault(key, '')
            if 'library' in updates:
                library = updates['library']
                convert_collection = {
                    'journals': lambda rows: tuple(SettingsJournalRow(**row) for row in rows),
                    'access_services': lambda rows: tuple(SettingsAccessServiceRow(**row) for row in rows),
                }
                if (not isinstance(library, dict) or not library.keys() <= convert_collection.keys()
                        or any(not isinstance(rows, list) for rows in library.values())):
                    raise ValueError('Invalid Library collections')
                updates['library'] = replace(values.library, **{
                    field: convert_collection[field](rows) for field, rows in library.items()
                })
            if 'provider_order' in updates:
                updates['provider_order'] = tuple(updates['provider_order'])
            values = replace(values, **updates)
            draft, issues = settings_draft_from_form(values, workflow_base=disk.draft.workflow)
        except (TypeError, ValueError, AttributeError):
            return refusal('INVALID_DRAFT', 'Configuration patch has invalid field values.')
        if draft is None or issues:
            return refusal('INVALID_DRAFT', 'Configuration validation failed; the draft is retained.', issues)
        if plan_settings_deletions(disk.draft, draft).required:
            return refusal('INVALID_DRAFT', 'Review and confirm the deletion in Settings.')
        try:
            prepared = prepare_settings_save(config_path, draft,
                                             protected_paths=app.state.workspace_tasks.protected_paths)
            try:
                result = commit_settings_plan(app, effects, draft, prepared)
            finally:
                settle_settings_effects(app, effects)
        except ConfigurationBusy as error:
            return refusal('TASK_ACTIVE', str(error))
        except (ValueError, OSError, ContentChangedError) as error:
            return refusal('WRITE_FAILED', str(error))
        state = settings_state(config_path, csrf_token, disk=result.state)
        state['logging'] = logging_state(app)
        state['repository_rebuildable'] = repository_rebuildable(app)
        message = ('Saved' if result.outcome is SettingsSaveOutcome.SAVED
                   else 'Configuration was not fully saved; the draft is retained.')
        return json_response(dict(state, saved=result.outcome is SettingsSaveOutcome.SAVED,
            outcome=result.outcome.value, save=result, validation=result.validation,
            message=' '.join((message, *effects.get('warnings', ()))),
            issues=tuple((*state['issues'], *result.issues))))

    @app.post('/api/ui/settings/autosave')
    async def autosave(request: Request):
        try:
            body = await request.json()
        except ValueError:
            return settings_error('Invalid configuration patch', 400)
        if not isinstance(body, dict) or not hmac.compare_digest(str(body.get('csrf_token', '')), csrf_token):
            return settings_error('Invalid CSRF token')
        def commit():
            effects = {}
            try:
                return apply_patch(body, effects)
            except (ValueError, RuntimeError, OSError, PaperStorageError) as error:
                return settings_error(str(error), 409)
        return await run_in_threadpool(commit)


def install_credential_api(app, csrf_token):
    """Explicit native credential mutation owns admission through settlement."""
    import hmac
    from starlette.concurrency import run_in_threadpool
    from allfold.application.browser_runtime import ElectronDisconnected
    from allfold.application.carsi_entry import school_identity

    def commit(body):
        effects = {}
        attempted = False
        bridge, host = app.state.electron_bridge, app.state.workspace_tasks
        try:
            try:
                if not bridge.connected:
                    raise ElectronDisconnected()
                with app.state.settings_write_lock:
                    if settings_input_active(app):
                        raise ConfigurationBusy('Configuration maintenance is in progress')
                    disk = host.read_configuration(allow_unavailable_credentials=True)
                    previous = host.capture_inputs(credentials=False) if host.accepted is not None else None
                school = school_identity(disk.config.institution)
                payload = {
                    **{key: body[key] for key in ('operation', 'username', 'password', 'expected_revision')},
                    'institution_name': school[0] if body['operation'] == 'save' else None,
                    'idp_entity_id': school[1] if body['operation'] == 'save' else None,
                }
                checked = bridge.execute('cas_credentials', {**payload, 'validate_only': True}).result()
                if checked.get('ok') is not True:
                    return json_response({key: checked[key] for key in ('ok', 'error', 'revision') if key in checked})
                accept_task_configuration(app)
                with app.state.settings_write_lock:
                    captured = host.capture_inputs(credentials=False)
                    if captured.config.institution != disk.config.institution:
                        raise ContentChangedError('The selected institution changed before credential Save')
                    if previous is not None and previous.config.institution == captured.config.institution:
                        previous.verify(authentication=True, workspace=False)
                    prepare_authentication_change(app, effects)
                drain_settings_effects(app, effects)
                attempted = True
                result = bridge.execute('cas_credentials', {**payload, 'authentication_paused': True}).result()
            finally:
                try:
                    settle_settings_effects(app, effects)
                finally:
                    if attempted:
                        # Actual mutation results, including ambiguous native failures,
                        # ask the renderer to confirm availability through existing IPC.
                        app.state.business_changes.publish('credentials')
            reply = {key: result[key] for key in ('ok', 'error', 'configured', 'username', 'revision') if key in result}
            if effects.get('warnings'):
                reply['message'] = ' '.join(effects['warnings'])
            return json_response(reply)
        except ConfigurationBusy:
            return json_response({'ok': False, 'error': 'cas_task_active'}, 409)
        except (ElectronDisconnected, ValueError, RuntimeError, OSError, PaperStorageError):
            return json_response({'ok': False, 'error': 'cas_store_unavailable',
                'message': 'Credential result could not be confirmed. Re-read status before retrying.'}, 409)

    @app.post('/api/ui/settings/credentials')
    async def credentials(request: Request):
        try:
            body = await request.json()
        except ValueError:
            return settings_error('Invalid credential operation', 400)
        if not isinstance(body, dict) or not hmac.compare_digest(str(body.get('csrf_token', '')), csrf_token):
            return settings_error('Invalid CSRF token')
        if (body.get('operation') not in ('save', 'clear') or any(
                not isinstance(body.get(key), str) for key in ('username', 'password', 'expected_revision'))
                or len(body['username']) > 1024 or len(body['password']) > 16384
                or len(body['expected_revision']) > 128):
            return settings_error('Invalid credential operation', 400)
        return await run_in_threadpool(commit, body)
