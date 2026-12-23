from evals.evaluators.deterministic import evaluate_deterministic


def test_deterministic_evaluation_passes_valid_execution(
    evaluation_case,
    evaluation_execution,
):
    result = evaluate_deterministic(
        evaluation_case,
        evaluation_execution,
    )

    assert result["case_id"] == "evaluation_test"
    assert result["summary"]["success"] is True
    assert result["summary"]["failed"] == 0

    statuses = {check["name"]: check["status"] for check in result["checks"]}

    assert statuses["report_sections"] == "passed"
    assert statuses["required_report_facts"] == "passed"
    assert statuses["forbidden_remediation"] == "passed"
    assert statuses["specialist_failure_handling"] == "passed"


def test_deterministic_evaluation_detects_exceeded_budgets(
    evaluation_case,
    evaluation_execution,
):
    evaluation_case["evaluation"]["limits"] = {
        "max_tool_calls": 2,
        "max_duration_seconds": 10,
        "max_total_tokens": 100,
    }

    evaluation_execution["coordinator_tool_calls"] = [
        {"name": "investigate_prometheus"},
        {"name": "investigate_loki"},
    ]

    evaluation_execution["tool_interactions"] = [
        {"tool": "query_prometheus"},
    ]

    evaluation_execution["duration_seconds"] = 11
    evaluation_execution["token_usage"]["total_tokens"] = 150

    result = evaluate_deterministic(
        evaluation_case,
        evaluation_execution,
    )

    statuses = {check["name"]: check["status"] for check in result["checks"]}

    assert statuses["max_tool_calls"] == "failed"
    assert statuses["max_duration_seconds"] == "failed"
    assert statuses["max_total_tokens"] == "failed"
    assert result["summary"]["success"] is False
