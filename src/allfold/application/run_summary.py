"""Provider-independent Run result semantics shared by UI and durable history."""
from dataclasses import asdict
from datetime import datetime

from allfold.application.monitor import RunResult
from allfold.application.run_state import LastRunReadResult, LastRunReadStatus, LastRunSnapshot


def _visible_journals(facts: dict) -> list:
    """Keep useful Journal notices from current Run facts."""
    journals = []
    for journal in facts.get("journals", []):
        identifiers = []
        for item in journal["identifiers"]:
            if (item["status"] != "unknown" or item.get("records", 0) or
                    item.get("source_id") or item.get("message")):
                identifiers.append(item)
        journal["identifiers"] = identifiers
        if journal["status"] != "unknown" or journal.get("records", 0) or identifiers:
            journals.append(journal)

    return journals


def build_run_result_summary(record: RunResult | LastRunSnapshot | LastRunReadResult | None,
                             *, failure: str | None = None, finished_at: datetime | None = None):
    """Project current and saved Run facts through the same contract."""
    if isinstance(record, LastRunReadResult):
        if record.status is not LastRunReadStatus.AVAILABLE:
            return dict(availability=record.status.value, error=record.error)
        record = record.snapshot
    if record is None:
        if failure is None:
            return None
        return dict(availability="available", status="failed", outcome="FAILED",
            coverage_status="unknown", created_papers=None, existing_papers=None,
            finished_at=finished_at.isoformat() if finished_at else None,
            resolved_date_range=None, journals=[], statistics={}, details={},
            issues=[dict(category="runtime", severity="error", message=failure)])
    facts = record.facts.model_dump(mode='json')
    outcome = record.outcome.value
    journals = _visible_journals(facts)
    issues = facts['issues']
    if isinstance(record, RunResult):
        presented = {(issue['category'], issue['severity'], issue['message']) for issue in issues}
        for issue in (*record.warnings, *record.errors):
            key = (issue.stage, issue.severity.value, issue.message)
            if key not in presented:
                issues.append(dict(zip(('category', 'severity', 'message'), key)))
                presented.add(key)
    details = facts['details']
    coverage_status = details.pop('discovery_status', 'unknown')
    if outcome == "CANCELLED":
        status = "cancelled"
    elif outcome == "FAILED" or coverage_status == "failed":
        status = "failed"
    elif coverage_status == "partial":
        status = "incomplete"
    elif any(i.get("severity") == "error" for i in issues):
        status = "capture_issues"
    elif any(i["category"] != "exclusion" for i in issues) or any(
        j["status"] not in ("complete", "empty", "observed", "unknown") or
        any(i["status"] not in ("resolved", "complete", "empty", "unknown") for i in j["identifiers"])
        for j in journals
    ):
        status = "completed_with_notices"
    else:
        status = "completed"
    date_range = (dict((key, value.isoformat()) for key, value in asdict(record.resolved_date_range).items())
                  if record.resolved_date_range is not None else None)
    return dict(availability="available", status=status, outcome=outcome,
        finished_at=facts['finished_at'], resolved_date_range=date_range,
        created_papers=facts['created_papers'], existing_papers=facts['existing_papers'],
        coverage_status=coverage_status, journals=journals,
        issues=issues, statistics=facts['statistics'], details=details)
