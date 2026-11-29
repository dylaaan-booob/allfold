"""Provider-independent Run result semantics shared by UI and durable history."""
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from enum import Enum


def _encode(value):
    if hasattr(value, 'model_dump'):
        return value.model_dump(mode='json')
    if is_dataclass(value):
        return _encode(asdict(value))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key:_encode(item) for key,item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_encode(item) for item in value]
    return value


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


def build_run_result_summary(record: object) -> dict[str, object] | None:
    """Project current or saved facts through one Provider-independent interface."""
    if record is None:
        return None
    raw = _encode(record)
    if raw.get("status") in ("not_found", "invalid", "unsupported"):
        return {"availability": raw["status"], "error": raw.get("error")}
    if "snapshot" in raw:
        return build_run_result_summary(raw["snapshot"])
    result = raw.get("result") if "result" in raw else raw
    if result is None:
        error = raw.get("unexpected_error")
        if not error:
            return None
        return dict(availability="available", provider=raw.get("provider"), status="failed",
            outcome="FAILED", coverage_status="unknown", created_papers=None, existing_papers=None,
            finished_at=raw.get("finished_at"), resolved_date_range=None, journals=[], statistics={},
            details={}, issues=[dict(category="runtime", severity="error", message=error["message"])])
    facts = result.get("facts") or {}
    outcome = result.get("outcome")
    provider = result.get("provider", raw.get("provider"))
    journals = _visible_journals(facts)
    issues = facts.get("issues", [])
    details = facts.get("details", {})
    coverage_status = details.get('discovery_status', 'unknown')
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
    return dict(availability="available", provider=provider, status=status, outcome=outcome,
        finished_at=facts.get("finished_at") or raw.get("finished_at"),
        resolved_date_range=result.get("resolved_date_range", raw.get("resolved_date_range")),
        created_papers=facts.get("created_papers"), existing_papers=facts.get("existing_papers"),
        coverage_status=coverage_status, journals=journals,
        issues=issues, statistics=facts.get("statistics", {}), details=details)


