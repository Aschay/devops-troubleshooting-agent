
"""Main entry point for DevOps Assistant evaluations."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from evals.evaluators.deterministic import evaluate_deterministic
from evals.evaluators.llm_judge import evaluate_investigation_quality
from evals.evaluators.judge_model import create_judge_model
from evals.targets.live_agent import run_live_case


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = PROJECT_ROOT / "evals" / "datasets" / "incidents.jsonl"
DEFAULT_RESULTS_DIR = PROJECT_ROOT / "evals" / "results"


class EvaluationRunError(RuntimeError):
    """Raised when an evaluation run cannot be completed."""


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def load_dataset(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise EvaluationRunError(f"Dataset not found: {path}")

    cases = []
    seen_ids = set()

    with path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue

            try:
                case = json.loads(line)
            except json.JSONDecodeError as exc:
                raise EvaluationRunError(
                    f"Invalid JSON on line {line_number}: {exc}"
                ) from exc

            if not isinstance(case, dict):
                raise EvaluationRunError(
                    f"Line {line_number} must contain a JSON object."
                )

            case_id = case.get("case_id")
            if not isinstance(case_id, str) or not case_id.strip():
                raise EvaluationRunError(
                    f"Line {line_number} has no valid case_id."
                )

            if case_id in seen_ids:
                raise EvaluationRunError(
                    f"Duplicate case_id {case_id!r} on line {line_number}."
                )

            seen_ids.add(case_id)
            cases.append(case)

    if not cases:
        raise EvaluationRunError("Dataset contains no incident cases.")

    return cases


def write_json(data: dict[str, Any], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )


def save_execution_record(
    *,
    case_id: str,
    execution: dict[str, Any],
    output_dir: Path,
) -> Path:
    safe_case_id = re.sub(
        r"[^A-Za-z0-9_-]+", "_", case_id
    ).strip("_")

    output_path = (
        output_dir
        / "executions"
        / f"{safe_case_id}_{utc_timestamp()}.json"
    )

    record = {
        "schema_version": "1.0",
        "case_id": case_id,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "execution": execution,
        "deterministic_evaluation": None,
        "llm_judge_evaluation": None,
    }

    write_json(record, output_path)
    return output_path


def save_run_summary(
    results: dict[str, Any],
    output_dir: Path,
) -> Path:
    output_path = (
        output_dir
        / "evaluations"
        / f"evaluation_{utc_timestamp()}.json"
    )
    write_json(results, output_path)
    return output_path


def save_judge_result(
    *,
    case_id: str,
    execution_path: Path,
    judge_result: dict[str, Any],
    output_dir: Path,
) -> Path:
    safe_case_id = re.sub(
        r"[^A-Za-z0-9_-]+", "_", case_id
    ).strip("_")

    execution_timestamp = execution_path.stem.removeprefix(
        f"{safe_case_id}_"
    )

    judgment_timestamp = datetime.now(timezone.utc).strftime(
        "%Y-%m-%d_%H-%M-%S-%f_UTC"
    )

    output_path = (
        output_dir
        / "judgments"
        / (
            f"{safe_case_id}_{execution_timestamp}_"
            f"{judgment_timestamp}.json"
        )
    )

    write_json(
        {
            "schema_version": "1.0",
            "case_id": case_id,
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
            "execution_file": str(execution_path),
            "llm_judge_evaluation": judge_result,
        },
        output_path,
    )
    return output_path


def update_execution_record(
    execution_path: Path,
    *,
    deterministic_result: dict[str, Any] | None = None,
) -> None:
    """Persist deterministic evaluation alongside the execution."""

    record = json.loads(execution_path.read_text(encoding="utf-8"))

    if deterministic_result is not None:
        record["deterministic_evaluation"] = deterministic_result

    write_json(record, execution_path)


def initialize_judge() -> Any:
    judge_model = create_judge_model()
    if judge_model is None:
        raise EvaluationRunError(
            "Judge model is not configured. Check EVAL_JUDGE_API_KEY "
            "and EVAL_JUDGE_MODEL."
        )
    return judge_model


def select_cases(
    cases: list[dict[str, Any]],
    case_id: str | None,
) -> list[dict[str, Any]]:
    if case_id is None:
        return cases

    selected = [case for case in cases if case["case_id"] == case_id]
    if not selected:
        raise EvaluationRunError(f"Case {case_id!r} was not found.")
    return selected


async def run_agent_evaluations(
    *,
    dataset_path: Path,
    output_dir: Path,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Execute the live agent and run deterministic evaluations."""

    cases = select_cases(load_dataset(dataset_path), case_id)
    case_results = []
    started_at = datetime.now(timezone.utc)

    for case in cases:
        current_case_id = case["case_id"]
        execution_path = None

        print(f"\nRunning agent evaluation: {current_case_id}")

        try:
            execution = await run_live_case(case)
            if not isinstance(execution, dict):
                raise EvaluationRunError(
                    "run_live_case() must return a dictionary."
                )

            execution_path = save_execution_record(
                case_id=current_case_id,
                execution=execution,
                output_dir=output_dir,
            )

            deterministic_result = evaluate_deterministic(case, execution)
            update_execution_record(
                execution_path,
                deterministic_result=deterministic_result,
            )

            case_results.append(
                {
                    "case_id": current_case_id,
                    "status": "completed",
                    "execution_file": str(execution_path),
                    "deterministic_evaluation": deterministic_result,
                }
            )

            print(
                f"Completed: {current_case_id} | "
                f"Deterministic checks: {deterministic_result['summary']}"
            )
            print(f"Execution record: {execution_path}")

        except Exception as exc:
            case_results.append(
                {
                    "case_id": current_case_id,
                    "status": "failed",
                    "execution_file": (
                        str(execution_path) if execution_path else None
                    ),
                    "error": {
                        "type": type(exc).__name__,
                        "message": str(exc),
                    },
                }
            )
            print(f"Failed: {current_case_id} | {type(exc).__name__}: {exc}")

    completed = sum(item["status"] == "completed" for item in case_results)

    results = {
        "schema_version": "1.0",
        "evaluation_type": "agent_execution",
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "dataset": str(dataset_path),
        "total_cases": len(cases),
        "completed_cases": completed,
        "failed_cases": len(cases) - completed,
        "cases": case_results,
    }

    summary_path = save_run_summary(results, output_dir)
    results["result_file"] = str(summary_path)

    print(f"\nAgent evaluation run finished: {summary_path}")
    return results


def load_execution_records(
    executions_dir: Path,
    case_id: str | None = None,
) -> list[tuple[Path, dict[str, Any]]]:
    if not executions_dir.is_dir():
        raise EvaluationRunError(
            f"Execution directory not found: {executions_dir}"
        )

    records = []

    for execution_path in sorted(executions_dir.glob("*.json")):
        try:
            record = json.loads(execution_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise EvaluationRunError(
                f"Could not read execution record {execution_path}: {exc}"
            ) from exc

        if not isinstance(record, dict):
            raise EvaluationRunError(
                f"Execution record must be a JSON object: {execution_path}"
            )

        record_case_id = record.get("case_id")
        if not isinstance(record_case_id, str):
            raise EvaluationRunError(
                f"Execution record has no valid case_id: {execution_path}"
            )

        if case_id is not None and record_case_id != case_id:
            continue

        execution = record.get("execution")
        if not isinstance(execution, dict):
            raise EvaluationRunError(
                f"Execution data is missing or invalid: {execution_path}"
            )

        records.append((execution_path, record))

    if not records:
        target = f" for case {case_id!r}" if case_id else ""
        raise EvaluationRunError(
            f"No execution records found{target} in {executions_dir}."
        )

    return records


async def run_llm_judge_evaluations(
    *,
    dataset_path: Path,
    output_dir: Path,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Evaluate previously saved executions without running the live agent."""

    cases = {
        case["case_id"]: case
        for case in load_dataset(dataset_path)
    }

    records = load_execution_records(
        output_dir / "executions",
        case_id,
    )

    judge_model = initialize_judge()
    started_at = datetime.now(timezone.utc)
    case_results = []

    for execution_path, record in records:
        current_case_id = record["case_id"]
        case = cases.get(current_case_id)

        if case is None:
            case_results.append(
                {
                    "case_id": current_case_id,
                    "status": "failed",
                    "execution_file": str(execution_path),
                    "error": (
                        "No matching case in the evaluation dataset."
                    ),
                }
            )
            continue

        print(f"\nJudging saved execution: {current_case_id}")
        try:
            judge_result = await evaluate_investigation_quality(
                judge_model=judge_model,
                case=case,
                execution=record["execution"],
            )

            judge_result["status"] = "completed"

            judgment_path = save_judge_result(
                case_id=current_case_id,
                execution_path=execution_path,
                judge_result=judge_result,
                output_dir=output_dir,
            )

            case_results.append(
                {
                    "case_id": current_case_id,
                    "status": "completed",
                    "execution_file": str(execution_path),
                    "judgment_file": str(judgment_path),
                    "llm_judge_evaluation": judge_result,
                }
            )

            print(
                f"Judge score: {judge_result['overall_score']} | "
                f"Saved: {judgment_path}"
            )

        except Exception as exc:
            case_results.append(
                {
                    "case_id": current_case_id,
                    "status": "failed",
                    "execution_file": str(execution_path),
                    "error": {
                        "type": type(exc).__name__,
                        "message": str(exc),
                    },
                }
            )
            print(
                f"Judge failed: {current_case_id} | "
                f"{type(exc).__name__}: {exc}"
            )

    completed = sum(item["status"] == "completed" for item in case_results)

    results = {
        "schema_version": "1.0",
        "evaluation_type": "llm_judge",
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "dataset": str(dataset_path),
        "total_executions": len(records),
        "completed_judgments": completed,
        "failed_judgments": len(records) - completed,
        "cases": case_results,
    }

    summary_timestamp = datetime.now(timezone.utc).strftime(
        "%Y-%m-%d_%H-%M-%S-%f_UTC"
    )

    summary_path = (
        output_dir
        / "judgments"
        / f"judge_evaluation_{summary_timestamp}.json"
    )

    results["result_file"] = str(summary_path)
    write_json(results, summary_path)

    print(f"\nLLM-as-judge evaluation finished: {summary_path}")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run DevOps Assistant evaluations."
    )

    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    parser.add_argument(
        "--case-id",
        type=str,
        help="Run only the specified incident case.",
    )
    parser.add_argument(
        "--judge-only",
        action="store_true",
        help="Evaluate existing execution records without running the agent.",
    )

    args = parser.parse_args()

    if args.judge_only:
        asyncio.run(
            run_llm_judge_evaluations(
                dataset_path=args.dataset,
                output_dir=args.output_dir,
                case_id=args.case_id,
            )
        )
    else:
        asyncio.run(
            run_agent_evaluations(
                dataset_path=args.dataset,
                output_dir=args.output_dir,
                case_id=args.case_id,
            )
        )


if __name__ == "__main__":
    main()
