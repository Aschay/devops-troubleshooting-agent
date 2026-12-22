
"""Main entry point for running DevOps Assistant evaluations."""

from __future__ import annotations

import argparse
import asyncio
import json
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


def save_results(
    results: dict[str, Any],
    output_dir: Path,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output_path = output_dir / f"evaluation_{timestamp}.json"

    output_path.write_text(
        json.dumps(
            results,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        ),
        encoding="utf-8",
    )

    return output_path


async def run_evaluation(
    *,
    dataset_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    cases = load_dataset(dataset_path)
    case_results = []
    started_at = datetime.now(timezone.utc)

    for case in cases:
        case_id = case["case_id"]
        print(f"Running case: {case_id}")

        try:
            execution = await run_live_case(case)

            deterministic_result = evaluate_deterministic(
                case,
                execution,
            )

            case_results.append(
                {
                    "case_id": case_id,
                    "status": "completed",
                    "execution": execution,
                    "deterministic_evaluation": deterministic_result,
                    "llm_judge_evaluation": None,
                }
            )

            print(
                f"Completed: {case_id} | "
                f"Deterministic checks: "
                f"{deterministic_result['summary']}"
            )

        except Exception as exc:
            case_results.append(
                {
                    "case_id": case_id,
                    "status": "failed",
                    "error": {
                        "type": type(exc).__name__,
                        "message": str(exc),
                    },
                }
            )

            print(
                f"Failed: {case_id} | "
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

    output_path = save_results(run_results, output_dir)
    run_results["result_file"] = str(output_path)

    print("\nEvaluation run finished.")
    print(
        f"Total: {len(cases)} | "
        f"Completed: {completed} | "
        f"Failed: {failed}"
    )
    print(f"Results: {output_path}")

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

    args = parser.parse_args()

    asyncio.run(
        run_evaluation(
            dataset_path=args.dataset,
            output_dir=args.output_dir,
        )
    )


if __name__ == "__main__":
    main()
