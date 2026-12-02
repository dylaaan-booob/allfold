"""Read the current Run, the target Workspace's saved result, and next inputs."""

from allfold.application.coordinators.run_coordinator import CoordinatorStatus
from allfold.application.integrated_run import validate_selection
from allfold.application.run_inputs import RunInputs
from allfold.application.run_state import read_last_run_snapshot
from allfold.application.run_summary import build_run_result_summary
from allfold.config import ConfigurationError
from allfold.keywords import parse_keyword_expression
from allfold.providers.integrated import compile_query
from allfold.providers.wos import compile_wos_query


def preview_run_queries(text: str):
    try:
        ast = parse_keyword_expression(text)
    except ValueError as error:
        return {'error': str(error), 'expressions': {}}
    expressions = {}
    for provider in ('pubmed', 'openalex', 'wos'):
        try:
            query = compile_wos_query(ast) if provider == 'wos' else compile_query(ast, provider)
            expressions[provider] = dict(expression=query, error=None)
        except ValueError as error:
            expressions[provider] = dict(expression=None, error=str(error))
    return {'error': None, 'expressions': expressions}


def project_run(host, snapshot):
    current = None
    if snapshot.status is CoordinatorStatus.FINISHED:
        error = snapshot.unexpected_error
        current = build_run_result_summary(snapshot.result, failure=error.message if error else None,
                                           finished_at=snapshot.finished_at)

    accepted = host.accepted
    workspace = None
    inputs, message = None, None
    try:
        if accepted is None:
            raise ConfigurationError(host.configuration_error or 'Workspace configuration has not been accepted')
        if accepted.workspace_issue is not None:
            raise ConfigurationError(accepted.workspace_issue)
        config = accepted.config
        if accepted.workspace_location.identity is not None:
            if not accepted.workspace_location.same_directory(host.inspect_workspace(config)):
                raise ConfigurationError('Accepted Workspace directory was replaced')
            workspace = config.output_dir
        inputs = RunInputs.from_config(config)
        validate_selection(config)
    except (ValueError, OSError) as error:
        message = str(error)
    if not snapshot.resources_released and message is None:
        message = ('已有 Run 正在运行。' if snapshot.status is CoordinatorStatus.RUNNING
                   else 'Run 已结束，仍在等待资源释放。')
    if message is None and not host.admission_open(browser='wos' in inputs.enabled_providers):
        message = '当前维护操作暂时暂停 Run 准入。'
    latest = (build_run_result_summary(read_last_run_snapshot(workspace)) if workspace is not None
              else dict(availability='not_found', error=None))
    return dict(
        snapshot=dict(status=snapshot.status, task_id=snapshot.task_id,
            started_at=snapshot.started_at, finished_at=snapshot.finished_at,
            browser_active=snapshot.browser_active, waiting_for_user=snapshot.waiting_for_user,
            cancel_requested=snapshot.cancel_requested, resources_released=snapshot.resources_released,
            inputs=snapshot.inputs),
        current_result=current, latest_result=latest,
        next_run=dict(available=message is None, message=message, inputs=inputs))
