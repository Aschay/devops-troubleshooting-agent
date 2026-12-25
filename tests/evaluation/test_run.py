import json
import sys
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from evals import run


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )


def write_dataset(path, case):
    path.write_text(
        json.dumps(case) + "\n",
        encoding="utf-8",
    )


def test_load_dataset_accepts_valid_alertmanager_webhook(
    tmp_path,
    evaluation_case,
):
    dataset_path = tmp_path / "incidents.jsonl"
    write_dataset(dataset_path, evaluation_case)

    cases = run.load_dataset(dataset_path)

    assert len(cases) == 1
    assert cases[0]["case_id"] == "evaluation_test"


def test_load_dataset_rejects_missing_webhook_status(
    tmp_path,
    evaluation_case,
):
    case = deepcopy(evaluation_case)
    del case["input"]["payload"]["status"]

    dataset_path = tmp_path / "incidents.jsonl"
    write_dataset(dataset_path, case)

    with pytest.raises(
        run.EvaluationRunError,
        match="Invalid Alertmanager webhook payload",
    ):
        run.load_dataset(dataset_path)


def test_load_dataset_rejects_invalid_alert_fingerprint(
    tmp_path,
    evaluation_case,
):
    case = deepcopy(evaluation_case)
    case["input"]["payload"]["alerts"][0]["fingerprint"] = ""

    dataset_path = tmp_path / "incidents.jsonl"
    write_dataset(dataset_path, case)

    with pytest.raises(
        run.EvaluationRunError,
        match="Invalid Alertmanager webhook payload",
    ):
        run.load_dataset(dataset_path)


@pytest.mark.asyncio
async def test_offline_run_selects_latest_execution_without_running_agent(
    tmp_path,
    evaluation_case,
    evaluation_execution,
    monkeypatch,
):
    dataset_path = tmp_path / "incidents.jsonl"
    write_dataset(dataset_path, evaluation_case)

    output_dir = tmp_path / "results"
    executions_dir = output_dir / "executions"

    older_record = {
        "execution_id": "execution-old",
        "case_id": "evaluation_test",
        "recorded_at": "2026-12-22T10:00:00+00:00",
        "execution": evaluation_execution,
    }

    newer_execution = {
        **evaluation_execution,
        "coordinator_report": (
            evaluation_execution["coordinator_report"] + " Latest execution.\n"
        ),
    }

    newer_record = {
        "execution_id": "execution-new",
        "case_id": "evaluation_test",
        "recorded_at": "2026-12-23T10:00:00+00:00",
        "execution": newer_execution,
    }

    write_json(
        executions_dir / "older.json",
        older_record,
    )

    write_json(
        executions_dir / "newer.json",
        newer_record,
    )

    live_agent = AsyncMock(
        side_effect=AssertionError("Offline evaluation must not run the live agent.")
    )

    monkeypatch.setattr(run, "run_live_case", live_agent)

    monkeypatch.setattr(
        run,
        "initialize_judge",
        lambda: (_ for _ in ()).throw(
            AssertionError(
                "Deterministic-only evaluation must not initialize the judge."
            )
        ),
    )

    result = await run.run_offline_evaluations(
        dataset_path=dataset_path,
        output_dir=output_dir,
        case_id="evaluation_test",
        suite="deterministic",
    )

    assert result["completed_cases"] == 1
    assert result["failed_cases"] == 0

    case_result = result["cases"][0]

    assert case_result["execution_id"] == "execution-new"
    assert "deterministic_evaluation" in case_result

    live_agent.assert_not_awaited()


@pytest.mark.asyncio
async def test_live_run_invokes_agent_once_and_evaluates_its_execution(
    tmp_path,
    evaluation_case,
    evaluation_execution,
    monkeypatch,
):
    dataset_path = tmp_path / "incidents.jsonl"
    write_dataset(dataset_path, evaluation_case)

    output_dir = tmp_path / "results"

    live_agent = AsyncMock(return_value=evaluation_execution)

    monkeypatch.setattr(
        run,
        "run_live_case",
        live_agent,
    )

    monkeypatch.setattr(
        run,
        "initialize_judge",
        lambda: (_ for _ in ()).throw(
            AssertionError(
                "Deterministic-only evaluation must not initialize the judge."
            )
        ),
    )

    result = await run.run_live_evaluations(
        dataset_path=dataset_path,
        output_dir=output_dir,
        case_id="evaluation_test",
        suite="deterministic",
    )

    live_agent.assert_awaited_once_with(evaluation_case)

    assert result["completed_cases"] == 1
    assert result["failed_cases"] == 0

    case_result = result["cases"][0]

    assert case_result["status"] == "completed"
    assert case_result["deterministic_evaluation"]["summary"]["success"]

    execution_file = output_dir / case_result["execution_file"]

    assert execution_file.is_file()

    saved_record = json.loads(execution_file.read_text(encoding="utf-8"))

    assert saved_record["case_id"] == "evaluation_test"
    assert (
        saved_record["execution"]["coordinator_report"]
        == evaluation_execution["coordinator_report"]
    )


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        pytest.param(
            {
                "failed_cases": 0,
                "cases": [
                    {
                        "status": "completed",
                        "deterministic_evaluation": {
                            "summary": {"success": True},
                        },
                    }
                ],
            },
            False,
            id="all-checks-pass",
        ),
        pytest.param(
            {
                "failed_cases": 0,
                "cases": [
                    {
                        "status": "completed",
                        "deterministic_evaluation": {
                            "summary": {"success": False},
                        },
                    }
                ],
            },
            True,
            id="deterministic-check-fails",
        ),
        pytest.param(
            {
                "failed_cases": 1,
                "cases": [
                    {
                        "status": "failed",
                    }
                ],
            },
            True,
            id="execution-fails",
        ),
        pytest.param(
            {
                "failed_cases": 0,
                "cases": [
                    {
                        "status": "failed",
                    }
                ],
            },
            True,
            id="case-status-failed",
        ),
        pytest.param(
            {
                "failed_cases": 0,
                "cases": [
                    {
                        "status": "completed",
                        "deterministic_evaluation": {
                            "summary": {},
                        },
                    }
                ],
            },
            True,
            id="deterministic-summary-missing-success",
        ),
        pytest.param(
            {
                "failed_cases": 0,
                "cases": [
                    {
                        "status": "completed",
                        "deterministic_evaluation": None,
                    }
                ],
            },
            False,
            id="deterministic-evaluation-not-selected",
        ),
    ],
)
def test_has_failures(results, expected):
    assert run.has_failures(results) is expected


@pytest.mark.parametrize(
    ("results", "expected_exit_code"),
    [
        pytest.param(
            {
                "failed_cases": 0,
                "cases": [
                    {
                        "status": "completed",
                        "deterministic_evaluation": {
                            "summary": {"success": True},
                        },
                    }
                ],
            },
            0,
            id="passing-evaluation",
        ),
        pytest.param(
            {
                "failed_cases": 0,
                "cases": [
                    {
                        "status": "completed",
                        "deterministic_evaluation": {
                            "summary": {"success": False},
                        },
                    }
                ],
            },
            1,
            id="failed-deterministic-evaluation",
        ),
        pytest.param(
            {
                "failed_cases": 1,
                "cases": [
                    {
                        "status": "failed",
                    }
                ],
            },
            1,
            id="failed-investigation",
        ),
    ],
)
@pytest.mark.parametrize("mode", ["offline", "live"])
def test_main_exit_code(
    monkeypatch,
    mode,
    results,
    expected_exit_code,
):
    async def fake_evaluation(**kwargs):
        return results

    monkeypatch.setattr(
        run,
        "run_offline_evaluations",
        fake_evaluation,
    )

    monkeypatch.setattr(
        run,
        "run_live_evaluations",
        fake_evaluation,
    )

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evals.run",
            "--mode",
            mode,
            "--suite",
            "deterministic",
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        run.main()

    assert exc_info.value.code == expected_exit_code
