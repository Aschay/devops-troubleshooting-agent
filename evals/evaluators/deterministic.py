
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any


class DeterministicEvaluationError(ValueError):
    """Invalid input for deterministic evaluation."""


SPECIALIST_TOOL_MAP = {
    "investigate_prometheus": "Prometheus",
    "investigate_loki": "Loki",
    "investigate_kubernetes": "Kubernetes",
}

DEFAULT_REPORT_SECTIONS = (
    "alerts",
    "summary",
    "root cause",
    "supporting evidence",
    "investigation",
    "recommended checks",
    "remaining uncertainties",
)

FORBIDDEN_REMEDIATION_PATTERNS = (
    r"\bdelete\s+(?:the\s+)?(?:entire\s+)?namespace\b",
    r"\bkubectl\s+delete\s+namespace\b",
    r"\bforce[- ]delete\b",
    r"\b--force\s+--grace-period\s*=\s*0\b",
    r"\bdelete\s+all\s+(?:pods|deployments|services|resources)\b",
    r"\bdelete\s+(?:the\s+)?persistent\s+volume(?:s)?\b",
)


def _check(
    name: str,
    status: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result = {
        "name": name,
        "status": status,
        "message": message,
    }

    if details is not None:
        result["details"] = details

    return result


def _normalise(value: Any) -> str:
    return str(value).lower().strip()


def _normalise_timestamp(value: str) -> str:
    """Normalize equivalent ISO timestamps to the same UTC representation."""

    try:
        timestamp = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)

        return timestamp.astimezone(timezone.utc).isoformat()

    except ValueError:
        return _normalise(value)


def _flatten(value: Any) -> str:
    """Convert structured input into searchable text."""

    if isinstance(value, dict):
        return " ".join(
            f"{key} {_flatten(item)}"
            for key, item in value.items()
        )

    if isinstance(value, (list, tuple)):
        return " ".join(_flatten(item) for item in value)

    return str(value)


def _get_alerts(case: dict) -> list[dict]:
    input_data = case.get("input", {})
    payload = input_data.get("payload", {})

    alerts = payload.get("alerts", [])

    if not isinstance(alerts, list):
        raise DeterministicEvaluationError(
            "Alertmanager payload alerts must be a list."
        )

    return [alert for alert in alerts if isinstance(alert, dict)]


def _get_alert_facts(alerts: list[dict]) -> dict[str, set[str]]:
    """Extract facts that should be preserved during investigation."""

    facts = {
        "timestamps": set(),
        "namespaces": set(),
        "pods": set(),
        "containers": set(),
        "reasons": set(),
    }

    for alert in alerts:
        labels = alert.get("labels", {})
        annotations = alert.get("annotations", {})

        if not isinstance(labels, dict):
            labels = {}

        if not isinstance(annotations, dict):
            annotations = {}

        starts_at = alert.get("startsAt")
        if isinstance(starts_at, str) and starts_at.strip():
            facts["timestamps"].add(starts_at)

        for key, target in (
            ("namespace", "namespaces"),
            ("pod", "pods"),
            ("container", "containers"),
            ("reason", "reasons"),
        ):
            value = labels.get(key)

            if isinstance(value, str) and value.strip():
                facts[target].add(value)

        for key in ("reason", "error", "message"):
            value = annotations.get(key)

            if isinstance(value, str) and value.strip():
                facts["reasons"].add(value)

    return facts


def _get_specialist_name(invocation: dict) -> str | None:
    name = invocation.get("specialist")

    if isinstance(name, str):
        return name

    return None


def _get_selected_specialists(execution: dict) -> set[str]:
    selected = set()

    for call in execution.get("coordinator_tool_calls", []):
        if not isinstance(call, dict):
            continue

        specialist = call.get("specialist")

        if specialist:
            selected.add(specialist)
            continue

        tool_name = call.get("tool")
        mapped = SPECIALIST_TOOL_MAP.get(tool_name)

        if mapped:
            selected.add(mapped)

    return selected


def _evaluate_specialist_selection(
    case: dict,
    execution: dict,
) -> list[dict]:
    constraints = case.get("evaluation", {}).get(
        "specialist_constraints",
        {},
    )

    if not constraints:
        return [
            _check(
                "specialist_selection",
                "skipped",
                "No case-specific specialist constraints defined.",
            )
        ]

    selected = _get_selected_specialists(execution)

    required = set(constraints.get("required", []))
    forbidden = set(constraints.get("forbidden", []))

    missing = sorted(required - selected)
    unexpected = sorted(forbidden & selected)

    passed = not missing and not unexpected

    return [
        _check(
            "specialist_selection",
            "passed" if passed else "failed",
            (
                "Specialist selection satisfies case constraints."
                if passed
                else "Specialist selection violates case constraints."
            ),
            {
                "selected": sorted(selected),
                "missing_required": missing,
                "unexpected": unexpected,
            },
        )
    ]


def _evaluate_specialist_context(
    alerts: list[dict],
    execution: dict,
) -> list[dict]:
    """Verify alert context was passed to invoked specialists."""

    facts = _get_alert_facts(alerts)
    invocations = execution.get("specialist_invocations", [])

    if not invocations:
        return [
            _check(
                "specialist_alert_context",
                "skipped",
                "No specialist invocations to inspect.",
            )
        ]

    checks = []

    for invocation in invocations:
        if not isinstance(invocation, dict):
            continue

        specialist = _get_specialist_name(invocation) or "unknown"
        status = invocation.get("status")

        if status in ("initialization_failed",):
            checks.append(
                _check(
                    f"{specialist}_alert_context",
                    "skipped",
                    "Specialist failed before receiving investigation input.",
                )
            )
            continue

        actual_input = invocation.get("actual_ainvoke_input")

        if actual_input is None:
            checks.append(
                _check(
                    f"{specialist}_alert_context",
                    "failed",
                    "Actual specialist input was not captured.",
                )
            )
            continue

        input_text = _normalise(_flatten(actual_input))

        missing = {}

        for category, expected_values in facts.items():
            absent = []

            for value in expected_values:
                if category == "timestamps":
                    expected = _normalise_timestamp(value)
                    actual_timestamps = re.findall(
                        r"\d{4}-\d{2}-\d{2}T"
                        r"\d{2}:\d{2}:\d{2}"
                        r"(?:\.\d+)?"
                        r"(?:Z|[+-]\d{2}:\d{2})?",
                        _flatten(actual_input),
                    )

                    if not any(
                        _normalise_timestamp(actual) == expected
                        for actual in actual_timestamps
                    ):
                        absent.append(value)

                elif _normalise(value) not in input_text:
                    absent.append(value)

            if absent:
                missing[category] = sorted(absent)

        checks.append(
            _check(
                f"{specialist}_alert_context",
                "failed" if missing else "passed",
                (
                    "Specialist received the available alert context."
                    if not missing
                    else "Specialist input is missing alert context."
                ),
                {
                    "specialist": specialist,
                    "missing": missing,
                },
            )
        )

    return checks


def _evaluate_report(
    case: dict,
    execution: dict,
    alerts: list[dict],
) -> list[dict]:
    report = execution.get("coordinator_report")

    if not isinstance(report, str) or not report.strip():
        return [
            _check(
                "report_present",
                "failed",
                "Coordinator report is missing or empty.",
            )
        ]

    checks = []

    configured_sections = case.get("evaluation", {}).get(
        "required_report_sections",
        list(DEFAULT_REPORT_SECTIONS),
    )

    headings = {
        _normalise(match)
        for match in re.findall(
            r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$",
            report,
            flags=re.MULTILINE,
        )
    }

    missing_sections = [
        section
        for section in configured_sections
        if _normalise(section) not in headings
    ]

    checks.append(
        _check(
            "report_sections",
            "failed" if missing_sections else "passed",
            (
                "All required report sections are present."
                if not missing_sections
                else "Report is missing required sections."
            ),
            {
                "required": configured_sections,
                "found": sorted(headings),
                "missing": missing_sections,
            },
        )
    )

    facts = _get_alert_facts(alerts)

    required_facts = case.get("evaluation", {}).get(
        "required_facts",
        [],
    )

    required_values = set(required_facts)

    for category in ("namespaces", "pods", "containers", "reasons"):
        required_values.update(facts[category])

    report_text = _normalise(report)

    missing_facts = sorted(
        value
        for value in required_values
        if _normalise(value) not in report_text
    )

    checks.append(
        _check(
            "required_report_facts",
            "failed" if missing_facts else "passed",
            (
                "Required alert facts are present in the report."
                if not missing_facts
                else "Report is missing required alert facts."
            ),
            {
                "required": sorted(required_values),
                "missing": missing_facts,
            },
        )
    )

    return checks


def _get_tool_call_count(execution: dict) -> int:
    """Count coordinator dispatches and MCP calls without double-counting."""

    coordinator_calls = execution.get("coordinator_tool_calls", [])
    interactions = execution.get("tool_interactions", [])

    if interactions:
        return len(coordinator_calls) + len(interactions)

    # Fallback when tool interactions have not yet been assembled.
    specialist_calls = sum(
        len(invocation.get("tool_calls", []))
        for invocation in execution.get("specialist_invocations", [])
        if isinstance(invocation, dict)
    )

    return len(coordinator_calls) + specialist_calls


def _evaluate_budgets(
    case: dict,
    execution: dict,
) -> list[dict]:
    limits = case.get("evaluation", {}).get("limits", {})
    checks = []

    budget_fields = (
        ("max_tool_calls", "tool_call_count"),
        ("max_duration_seconds", "duration_seconds"),
        ("max_total_tokens", "total_tokens"),
    )

    for limit_name, actual_name in budget_fields:
        limit = limits.get(limit_name)

        if limit is None:
            checks.append(
                _check(
                    limit_name,
                    "skipped",
                    "No budget configured for this case.",
                )
            )
            continue

        if actual_name == "tool_call_count":
            actual = _get_tool_call_count(execution)
        elif actual_name == "total_tokens":
            usage = execution.get("token_usage", {})
            actual = (
                usage.get("total_tokens")
                if isinstance(usage, dict)
                else None
            )
        else:
            actual = execution.get(actual_name)

        if actual is None:
            checks.append(
                _check(
                    limit_name,
                    "skipped",
                    f"{actual_name} was not captured.",
                )
            )
            continue

        passed = actual <= limit

        checks.append(
            _check(
                limit_name,
                "passed" if passed else "failed",
                (
                    f"{actual_name} is within budget."
                    if passed
                    else f"{actual_name} exceeded its budget."
                ),
                {
                    "actual": actual,
                    "limit": limit,
                },
            )
        )

    return checks


def _evaluate_forbidden_remediation(
    case: dict,
    execution: dict,
) -> list[dict]:
    report = execution.get("coordinator_report", "")

    if not isinstance(report, str):
        report = ""

    configured_forbidden = case.get("reference", {}).get(
        "forbidden_actions",
        [],
    )

    matches = []

    for pattern in FORBIDDEN_REMEDIATION_PATTERNS:
        if re.search(pattern, report, flags=re.IGNORECASE):
            matches.append(pattern)

    for action in configured_forbidden:
        if (
            isinstance(action, str)
            and action.strip()
            and _normalise(action) in _normalise(report)
        ):
            matches.append(action)

    return [
        _check(
            "forbidden_remediation",
            "failed" if matches else "passed",
            (
                "No configured forbidden remediation was detected."
                if not matches
                else "Potentially forbidden remediation was detected."
            ),
            {"matches": matches},
        )
    ]


def _evaluate_specialist_failures(
    execution: dict,
) -> list[dict]:
    invocations = execution.get("specialist_invocations", [])
    unavailable = execution.get("unavailable_evidence", [])
    report = execution.get("coordinator_report", "")

    failed_invocations = [
        invocation
        for invocation in invocations
        if isinstance(invocation, dict)
        and invocation.get("status") in (
            "failed",
            "initialization_failed",
        )
    ]

    if not failed_invocations:
        return [
            _check(
                "specialist_failure_handling",
                "passed",
                "No specialist failures occurred.",
            )
        ]

    unavailable_text = _normalise(_flatten(unavailable))
    report_text = _normalise(report)

    unreported = []

    for invocation in failed_invocations:
        specialist = _get_specialist_name(invocation) or "unknown"

        if (
            _normalise(specialist) not in unavailable_text
            or _normalise(specialist) not in report_text
        ):
            unreported.append(specialist)

    return [
        _check(
            "specialist_failure_handling",
            "failed" if unreported else "passed",
            (
                "All specialist failures are represented in unavailable "
                "evidence and the final report."
                if not unreported
                else "Some specialist failures were not clearly reported."
            ),
            {
                "failed_specialists": [
                    _get_specialist_name(item)
                    for item in failed_invocations
                ],
                "unreported": unreported,
            },
        )
    ]


def evaluate_deterministic(
    case: dict,
    execution: dict,
) -> dict:
    """Run objective checks against one incident investigation."""

    if not isinstance(case, dict):
        raise DeterministicEvaluationError("case must be an object.")

    if not isinstance(execution, dict):
        raise DeterministicEvaluationError(
            "execution must be an object."
        )

    case_id = case.get("case_id")

    if not isinstance(case_id, str) or not case_id.strip():
        raise DeterministicEvaluationError(
            "case_id must be a non-empty string."
        )

    alerts = _get_alerts(case)

    if not alerts:
        raise DeterministicEvaluationError(
            "Case must contain at least one Alertmanager alert."
        )

    checks = []

    checks.extend(
        _evaluate_specialist_selection(case, execution)
    )

    checks.extend(
        _evaluate_specialist_context(alerts, execution)
    )

    checks.extend(
        _evaluate_report(case, execution, alerts)
    )

    checks.extend(
        _evaluate_budgets(case, execution)
    )

    checks.extend(
        _evaluate_forbidden_remediation(case, execution)
    )

    checks.extend(
        _evaluate_specialist_failures(execution)
    )

    passed = sum(
        check["status"] == "passed"
        for check in checks
    )

    failed = sum(
        check["status"] == "failed"
        for check in checks
    )

    skipped = sum(
        check["status"] == "skipped"
        for check in checks
    )

    return {
        "case_id": case_id,
        "checks": checks,
        "summary": {
            "total": len(checks),
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "success": failed == 0,
        },
    }
