"""Prompt templates and instructions for the LLM evaluation judge."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any


class JudgeInputError(ValueError):
    """Invalid input for the LLM judge."""


def _require_dict(value: Any, field: str) -> dict:
    if not isinstance(value, dict):
        raise JudgeInputError(f"{field} must be an object.")
    return value


def _require_list(value: Any, field: str) -> list:
    if not isinstance(value, list):
        raise JudgeInputError(f"{field} must be a list.")
    return value


def build_judge_input(
    case: dict,
    execution: dict,
) -> dict:
    """Build the complete input supplied to the LLM judge.

    Expected execution structure:
        coordinator_report: str
        specialist_invocations: list
        specialist_reports: list
        tool_interactions: list
        unavailable_evidence: list
    """

    case = _require_dict(case, "case")
    execution = _require_dict(execution, "execution")

    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        raise JudgeInputError("case_id must be a non-empty string.")

    input_data = _require_dict(case.get("input"), "input")
    alert_payload = _require_dict(
        input_data.get("payload"),
        "input.payload",
    )
    reference = _require_dict(
        case.get("reference"),
        "reference",
    )

    required_fields = (
        "coordinator_report",
        "specialist_invocations",
        "specialist_reports",
        "tool_interactions",
        "unavailable_evidence",
    )

    missing = [
        field for field in required_fields
        if field not in execution
    ]
    if missing:
        raise JudgeInputError(
            f"Missing execution fields: {', '.join(missing)}"
        )

    report = execution["coordinator_report"]
    if not isinstance(report, str) or not report.strip():
        raise JudgeInputError(
            "coordinator_report must be a non-empty string."
        )

    investigation = {
        "coordinator_report": report,
        "specialist_invocations": _require_list(
            execution["specialist_invocations"],
            "specialist_invocations",
        ),
        "specialist_reports": _require_list(
            execution["specialist_reports"],
            "specialist_reports",
        ),
        "tool_interactions": _require_list(
            execution["tool_interactions"],
            "tool_interactions",
        ),
        "unavailable_evidence": _require_list(
            execution["unavailable_evidence"],
            "unavailable_evidence",
        ),
    }

    result = {
        "schema_version": "1.0",
        "case": {
            "case_id": case_id,
            "description": case.get("description", ""),
            "tags": deepcopy(case.get("tags", [])),
        },
        "alert_payload": deepcopy(alert_payload),
        "investigation": investigation,
        "reference": deepcopy(reference),
    }

    try:
        json.dumps(result, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise JudgeInputError(
            f"Judge input contains invalid JSON data: {exc}"
        ) from exc

    return result
