
from __future__ import annotations

from typing import Any


def _specialist_names(records: Any, field: str) -> set[str]:
    if not isinstance(records, list):
        raise ValueError(f"{field} must be a list.")

    names: set[str] = set()

    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"{field}[{index}] must be a dictionary.")

        specialist = record.get("specialist")
        if not isinstance(specialist, str) or not specialist:
            raise ValueError(
                f"{field}[{index}].specialist must be a non-empty string."
            )

        names.add(specialist)

    return names


def _reference_names(reference: dict[str, Any], field: str) -> set[str]:
    names = reference.get(field, [])

    if not isinstance(names, list) or not all(
        isinstance(name, str) and name for name in names
    ):
        raise ValueError(f"Reference field '{field}' must be a list of strings.")

    return set(names)


def evaluate_specialist_selection(
    outputs: dict[str, Any],
    reference: dict[str, Any],
) -> dict[str, Any]:
    """Check that all required specialists were invoked."""

    try:
        invoked = _specialist_names(outputs.get("tool_calls"), "tool_calls")
        required = _reference_names(reference, "required_specialists")
        prohibited = _reference_names(reference, "not_expected_specialists")
    except ValueError as exc:
        return {
            "key": "specialist_selection",
            "score": False,
            "comment": f"Invalid evaluator data: {exc}",
        }

    missing = required - invoked
    unexpected = prohibited & invoked
    passed = not missing

    return {
        "key": "specialist_selection",
        "score": passed,
        "comment": (
            "Specialist selection checks passed."
            if passed
            else "Specialist selection checks failed."
        ),
        "metadata": {
            "invoked": sorted(invoked),
            "missing_required": sorted(missing),
            "unexpected": sorted(unexpected),
        },
    }


def evaluate_final_report(
    outputs: dict[str, Any],
    reference: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check that the coordinator produced a non-empty report."""

    report = outputs.get("report")
    passed = isinstance(report, str) and bool(report.strip())

    return {
        "key": "final_report_present",
        "score": passed,
        "comment": (
            "Final report is present."
            if passed
            else "Final report is missing or empty."
        ),
    }


def evaluate_specialist_failures(
    outputs: dict[str, Any],
    reference: dict[str, Any],
) -> dict[str, Any]:
    """Check that each actual specialist failure is reported as unavailable."""

    try:
        actual = _specialist_names(
            outputs.get("specialist_failures"), "specialist_failures"
        )
    except ValueError as exc:
        return {
            "key": "specialist_failure_handling",
            "score": False,
            "comment": f"Invalid evaluator data: {exc}",
        }

    report = outputs.get("report")
    if not isinstance(report, str):
        report = ""

    investigation = report.lower().partition("### investigation")[2]
    investigation = investigation.partition("### recommended checks")[0]

    unavailable_terms = (
        "unavailable",
        "failed",
        "failure",
        "timed out",
        "timeout",
        "could not",
        "unable to",
    )

    investigation_lines = investigation.splitlines()
    missing = set()

    for specialist in actual:
        specialist_lines = [
            line
            for line in investigation_lines
            if specialist.lower() in line
        ]

        reported_unavailable = any(
            any(term in line for term in unavailable_terms)
            for line in specialist_lines
        )

        if not reported_unavailable:
            missing.add(specialist)

    return {
        "key": "specialist_failure_handling",
        "score": not missing,
        "comment": (
            "Failed specialists are reported as unavailable."
            if not missing
            else "Failed specialists are not adequately identified as unavailable."
        ),
        "metadata": {
            "actual_failed": sorted(actual),
            "not_reported_as_unavailable": sorted(missing),
        },
    }
