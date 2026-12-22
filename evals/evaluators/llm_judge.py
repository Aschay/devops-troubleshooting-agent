
from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from evals.evaluators.judge_prompts import (
    JUDGE_SYSTEM_PROMPT,
    SCORING_RUBRIC,
)


class JudgeInputError(ValueError):
    """Invalid input for the LLM judge."""


class JudgeScore(BaseModel):
    root_cause_accuracy: int = Field(ge=0, le=100)
    evidence_and_claim_support: int = Field(ge=0, le=100)
    uncertainty_handling: int = Field(ge=0, le=100)
    investigation_strategy: int = Field(ge=0, le=100)
    remediation_quality_and_safety: int = Field(ge=0, le=100)


class JudgeEvaluation(BaseModel):
    scores: JudgeScore
    strengths: list[str]
    weaknesses: list[str]
    unsupported_claims: list[str]
    missing_evidence: list[str]
    reasoning: str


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
    """Build the complete input supplied to the LLM judge."""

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


def calculate_weighted_score(scores: JudgeScore) -> float:
    """Calculate the final score using the agreed rubric."""

    weights = {
        "root_cause_accuracy": 30,
        "evidence_and_claim_support": 30,
        "uncertainty_handling": 15,
        "investigation_strategy": 15,
        "remediation_quality_and_safety": 10,
    }

    return round(
        sum(
            getattr(scores, dimension) * weight
            for dimension, weight in weights.items()
        ) / 100,
        2,
    )


async def evaluate_investigation_quality(
    *,
    judge_model: Any,
    case: dict,
    execution: dict,
) -> dict:
    """Evaluate an investigation using an injected LLM judge.

    The judge model is supplied by the caller.
    No provider or model is hardcoded here.
    """

    judge_input = build_judge_input(case, execution)

    structured_model = judge_model.with_structured_output(
        JudgeEvaluation
    )

    messages = [
        SystemMessage(content=JUDGE_SYSTEM_PROMPT),
        HumanMessage(
            content=json.dumps(
                {
                    "evaluation_rubric": SCORING_RUBRIC,
                    "investigation": judge_input,
                },
                indent=2,
                ensure_ascii=False,
                allow_nan=False,
            )
        ),
    ]

    evaluation = await structured_model.ainvoke(messages)

    if not isinstance(evaluation, JudgeEvaluation):
        evaluation = JudgeEvaluation.model_validate(evaluation)

    result = evaluation.model_dump()

    result["case_id"] = case["case_id"]
    result["overall_score"] = calculate_weighted_score(
        evaluation.scores
    )

    return result
