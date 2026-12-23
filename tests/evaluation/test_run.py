import json
from unittest.mock import AsyncMock

import pytest

from evals import run


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_offline_run_selects_latest_execution_without_running_agent(
    tmp_path,
    evaluation_case,
    evaluation_execution,
    monkeypatch,
):
    dataset_path = tmp_path / "incidents.jsonl"
    dataset_path.write_text(
        json.dumps(evaluation_case) + "\n",
        encoding="utf-8",
    )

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
    dataset_path.write_text(
        json.dumps(evaluation_case) + "\n",
        encoding="utf-8",
    )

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
