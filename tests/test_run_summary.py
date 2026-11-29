"""Current retrieval and capture classifications shared by results and History."""
import pytest

from allfold.application.monitor import RunOutcome, RunResult
from allfold.application.run_state import RunFacts, RunIssueFact
from allfold.application.run_summary import build_run_result_summary


@pytest.mark.parametrize('retrieval,outcome,issues,expected', [
    ('complete', RunOutcome.COMPLETED, (), 'completed'),
    ('empty', RunOutcome.COMPLETED, (), 'completed'),
    ('partial', RunOutcome.COMPLETED_WITH_ERRORS,
     (RunIssueFact(category='discovery', severity='error', message='europe_pmc / Test: unavailable'),), 'incomplete'),
    ('failed', RunOutcome.FAILED,
     (RunIssueFact(category='discovery', severity='error', message='openalex / Test: unavailable'),), 'failed'),
    ('cancelled', RunOutcome.CANCELLED, (), 'cancelled'),
    ('complete', RunOutcome.COMPLETED_WITH_ERRORS,
     (RunIssueFact(category='write', severity='error', message='Paper write failed'),), 'capture_issues'),
    ('complete', RunOutcome.COMPLETED_WITH_WARNINGS,
     (RunIssueFact(category='snapshot_write', message='Latest result not saved'),), 'completed_with_notices'),
])
def test_integrated_summary_uses_current_facts(retrieval, outcome, issues, expected):
    facts = RunFacts(created_papers=0, existing_papers=1, statistics={
        'integrated_candidates': 1, 'integrated_deduplicated': 1}, issues=issues,
        details={'discovery_status': retrieval, 'provider_runs': []})
    result = RunResult(None, (), (), outcome, facts)
    summary = build_run_result_summary(result)
    assert summary['status'] == expected and summary['coverage_status'] == retrieval
    assert summary['created_papers'] == 0 and summary['existing_papers'] == 1
    assert summary['statistics'] == {'integrated_candidates': 1, 'integrated_deduplicated': 1}
    assert 'coverage' not in summary


def test_unexpected_run_error_is_failed_with_unknown_counts():
    summary = build_run_result_summary({'provider': 'integrated', 'result': None,
        'unexpected_error': {'message': 'Run stopped unexpectedly'}})
    assert summary['status'] == 'failed' and summary['coverage_status'] == 'unknown'
    assert summary['created_papers'] is None and summary['existing_papers'] is None
    assert summary['issues'] == [{'category': 'runtime', 'severity': 'error', 'message': 'Run stopped unexpectedly'}]
