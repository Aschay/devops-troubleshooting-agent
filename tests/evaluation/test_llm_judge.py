import pytest

from evals.evaluators import judge_model
from evals.evaluators.llm_judge import (
    JudgeEvaluation,
    JudgeInputError,
    JudgeScore,
    build_judge_input,
    calculate_weighted_score,
    evaluate_investigation_quality,
)


def test_build_judge_input_preserves_alert_and_reference(
    evaluation_case,
    evaluation_execution,
):
    result = build_judge_input(
        evaluation_case,
        evaluation_execution,
    )

    assert result["case"]["case_id"] == "evaluation_test"

    assert result["alert_payload"] == evaluation_case["input"]["payload"]

    assert result["reference"] == evaluation_case["reference"]

    assert (
        result["investigation"]["coordinator_report"]
        == evaluation_execution["coordinator_report"]
    )


def test_build_judge_input_rejects_missing_execution_fields(
    evaluation_case,
    evaluation_execution,
):
    del evaluation_execution["tool_interactions"]

    with pytest.raises(
        JudgeInputError,
        match="Missing execution fields",
    ):
        build_judge_input(
            evaluation_case,
            evaluation_execution,
        )


@pytest.mark.asyncio
async def test_judge_returns_structured_scores_and_weighted_result(
    evaluation_case,
    evaluation_execution,
):
    expected_scores = JudgeScore(
        root_cause_accuracy=80,
        evidence_and_claim_support=90,
        uncertainty_handling=70,
        investigation_strategy=80,
        remediation_quality_and_safety=100,
    )

    expected_evaluation = JudgeEvaluation(
        scores=expected_scores,
        strengths=["Evidence is clearly presented."],
        weaknesses=["Some evidence is missing."],
        unsupported_claims=[],
        missing_evidence=["Additional telemetry."],
        reasoning="Test evaluation.",
    )

    class FakeStructuredModel:
        async def ainvoke(self, messages):
            return expected_evaluation

    class FakeJudgeModel:
        def with_structured_output(self, schema):
            assert schema is JudgeEvaluation
            return FakeStructuredModel()

    result = await evaluate_investigation_quality(
        judge_model=FakeJudgeModel(),
        case=evaluation_case,
        execution=evaluation_execution,
    )

    assert result["case_id"] == "evaluation_test"
    assert result["scores"]["root_cause_accuracy"] == 80
    assert result["strengths"] == ["Evidence is clearly presented."]

    expected_score = (80 * 30 + 90 * 30 + 70 * 15 + 80 * 15 + 100 * 10) / 100

    assert result["overall_score"] == expected_score

    assert calculate_weighted_score(expected_scores) == expected_score



def test_create_judge_model_uses_evaluation_configuration(
    monkeypatch,
):
    captured = {}

    def fake_chat_cohere(**kwargs):
        captured.update(kwargs)
        return "fake-model"

    monkeypatch.setattr(
        judge_model.settings,
        "eval_judge_api_key",
        "test-api-key",
    )

    monkeypatch.setattr(
        judge_model.settings,
        "eval_judge_model",
        "command-a-03-2025",
    )

    monkeypatch.setattr(
        judge_model,
        "ChatCohere",
        fake_chat_cohere,
    )

    result = judge_model.create_judge_model()

    assert result == "fake-model"
    assert captured == {
        "model": "command-a-03-2025",
        "cohere_api_key": "test-api-key",
        "temperature": 0,
    }


def test_create_judge_model_returns_none_without_configuration(
    monkeypatch,
):
    monkeypatch.setattr(
        judge_model.settings,
        "eval_judge_api_key",
        None,
    )

    monkeypatch.setattr(
        judge_model.settings,
        "eval_judge_model",
        None,
    )

    result = judge_model.create_judge_model()

    assert result is None
