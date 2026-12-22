
"""Main entry point for running DevOps Assistant evaluations."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from evals.evaluators.deterministic import evaluate_deterministic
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
        json.dumps(
            data,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        ),
        encoding="utf-8",
    )


def save_execution_record(
    *,
    case_id: str,
    execution: dict[str, Any],
    output_dir: Path,
) -> Path:
    safe_case_id = re.sub(r"[^A-Za-z0-9_-]+", "_", case_id).strip("_")
    timestamp = utc_timestamp()

    output_path = (
        output_dir
        / "executions"
        / f"{safe_case_id}_{timestamp}.json"
    )

    record = {
        "schema_version": "1.0",
        "case_id": case_id,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "execution": execution,
        "deterministic_evaluation": None,
    }

    write_json(record, output_path)
    return output_path


def save_run_summary(
    results: dict[str, Any],
    output_dir: Path,
) -> Path:
    output_path = (
        output_dir
        / f"evaluation_{utc_timestamp()}.json"
    )
    write_json(results, output_path)
    return output_path


async def run_evaluation(
    *,
    dataset_path: Path,
    output_dir: Path,
    case_id: str | None = None,
) -> dict[str, Any]:
    cases = load_dataset(dataset_path)

    if case_id is not None:
        cases = [
            case for case in cases
            if case["case_id"] == case_id
        ]

        if not cases:
            raise EvaluationRunError(
                f"Case {case_id!r} was not found in {dataset_path}."
            )

    case_results = []
    started_at = datetime.now(timezone.utc)

    for case in cases:
        current_case_id = case["case_id"]
        execution_path = None

        print(f"\nRunning case: {current_case_id}")

        try:
            execution = await run_live_case(case)

            if not isinstance(execution, dict):
                raise EvaluationRunError(
                    "run_live_case() must return a dictionary."
                )

            # Save the raw execution immediately.
            execution_path = save_execution_record(
                case_id=current_case_id,
                execution=execution,
                output_dir=output_dir,
            )

            # Run deterministic evaluation against the saved execution data.
            deterministic_result = evaluate_deterministic(
                case,
                execution,
            )

            # Add deterministic results to the execution record.
            record = json.loads(
                execution_path.read_text(encoding="utf-8")
            )
            record["deterministic_evaluation"] = deterministic_result
            write_json(record, execution_path)

            case_results.append(
                {
                    "case_id": current_case_id,
                    "status": "completed",
                    "execution_file": str(execution_path),
                    "deterministic_evaluation": deterministic_result,
                    "llm_judge_evaluation": None,
                }
            )

            print(
                f"Completed: {current_case_id} | "
                f"Deterministic checks: "
                f"{deterministic_result['summary']}"
            )
            print(f"Execution record: {execution_path}")

        except Exception as exc:
            case_results.append(
                {
                    "case_id": current_case_id,
                    "status": "failed",
                    "execution_file": (
                        str(execution_path)
                        if execution_path is not None
                        else None
                    ),
                    "error": {
                        "type": type(exc).__name__,
                        "message": str(exc),
                    },
                }
            )

            print(
                f"Failed: {current_case_id} | "
                f"{type(exc).__name__}: {exc}"
            )

    completed = sum(
        result["status"] == "completed"
        for result in case_results
    )
    failed = len(case_results) - completed

    run_results = {
        "schema_version": "1.0",
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "dataset": str(dataset_path),
        "total_cases": len(cases),
        "completed_cases": completed,
        "failed_cases": failed,
        "cases": case_results,
    }

    summary_path = save_run_summary(run_results, output_dir)

    run_results["result_file"] = str(summary_path)

    print("\nEvaluation run finished.")
    print(
        f"Total: {len(cases)} | "
        f"Completed: {completed} | "
        f"Failed: {failed}"
    )
    print(f"Run summary: {summary_path}")

    return run_results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run DevOps Assistant incident evaluations."
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET,
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_RESULTS_DIR,
    )
    parser.add_argument(
        "--case-id",
        type=str,
        help="Run only the specified incident case.",
    )

    args = parser.parse_args()

    asyncio.run(
        run_evaluation(
            dataset_path=args.dataset,
            output_dir=args.output_dir,
            case_id=args.case_id,
        )
    )


if __name__ == "__main__":
    main()
