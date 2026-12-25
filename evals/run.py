"""Main entry point for DevOps Assistant evaluations."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from devops_agent.api.alerts import AlertmanagerWebhook
from evals.evaluators.deterministic import evaluate_deterministic
from evals.evaluators.judge_model import create_judge_model
from evals.evaluators.llm_judge import evaluate_investigation_quality
from evals.targets.live_agent import run_live_case

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = PROJECT_ROOT / "evals" / "datasets" / "incidents.jsonl"
DEFAULT_RESULTS_DIR = PROJECT_ROOT / "evals" / "results"

VALID_MODES = ("offline", "live")
VALID_SUITES = ("all", "deterministic", "llm_judge")


class EvaluationRunError(RuntimeError):
    """Raised when an evaluation run cannot be completed."""


def new_id() -> str:
    """Generate a short unique identifier."""
    return uuid.uuid4().hex[:8]


def utc_now() -> datetime:
    return datetime.now(UTC)


def utc_timestamp(value: datetime | None = None) -> str:
    """Return a readable UTC timestamp suitable for filenames."""
    timestamp = value or utc_now()
    return timestamp.strftime("%Y-%m-%d_%H-%M-%S-%f_UTC")


def safe_filename(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", value).strip("_")


def relative_results_path(path: Path, output_dir: Path) -> str:
    """Return a portable path relative to the results directory."""
    return path.resolve().relative_to(output_dir.resolve()).as_posix()


def validate_case_payload(
    case: dict[str, Any],
    line_number: int,
) -> None:
    """Validate an evaluation case against the production Alertmanager schema."""

    case_id = case["case_id"]
    input_data = case.get("input")

    if not isinstance(input_data, dict):
        raise EvaluationRunError(
            f"Evaluation case {case_id!r} on line {line_number} "
            "must contain an input object."
        )

    payload = input_data.get("payload")

    if not isinstance(payload, dict):
        raise EvaluationRunError(
            f"Evaluation case {case_id!r} on line {line_number} "
            "must contain an input.payload object."
        )

    try:
        AlertmanagerWebhook.model_validate(payload)
    except ValidationError as exc:
        raise EvaluationRunError(
            f"Invalid Alertmanager webhook payload for evaluation "
            f"case {case_id!r} on line {line_number}: {exc}"
        ) from exc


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
                raise EvaluationRunError(f"Line {line_number} has no valid case_id.")

            if case_id in seen_ids:
                raise EvaluationRunError(
                    f"Duplicate case_id {case_id!r} on line {line_number}."
                )

            validate_case_payload(case, line_number)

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


def select_cases(
    cases: list[dict[str, Any]],
    case_id: str | None,
) -> list[dict[str, Any]]:
    if case_id is None:
        return cases

    selected = [case for case in cases if case["case_id"] == case_id]

    if not selected:
        raise EvaluationRunError(f"Case {case_id!r} was not found in the dataset.")

    return selected


def save_execution_record(
    *,
    case_id: str,
    execution: dict[str, Any],
    output_dir: Path,
) -> tuple[Path, str]:
    """Save the original investigation execution without evaluation data."""

    execution_id = new_id()
    recorded_at = utc_now()
    safe_case_id = safe_filename(case_id)

    output_path = (
        output_dir
        / "executions"
        / (f"{safe_case_id}_{utc_timestamp(recorded_at)}_exec-{execution_id}.json")
    )

    record = {
        "schema_version": "1.0",
        "execution_id": execution_id,
        "case_id": case_id,
        "recorded_at": recorded_at.isoformat(),
        "execution": execution,
    }

    write_json(record, output_path)
    return output_path, execution_id


def save_case_evaluation(
    *,
    case_id: str,
    execution_id: str,
    evaluation_id: str,
    evaluation_type: str,
    execution_path: Path,
    evaluation_result: dict[str, Any],
    output_dir: Path,
) -> Path:
    """Save an individual deterministic evaluation result."""

    evaluated_at = utc_now()
    safe_case_id = safe_filename(case_id)

    output_path = (
        output_dir
        / "evaluations"
        / (
            f"{safe_case_id}_{utc_timestamp(evaluated_at)}"
            f"_deterministic_eval-{evaluation_id}.json"
        )
    )

    write_json(
        {
            "schema_version": "1.0",
            "execution_id": execution_id,
            "evaluation_id": evaluation_id,
            "case_id": case_id,
            "evaluation_type": evaluation_type,
            "evaluated_at": evaluated_at.isoformat(),
            "execution_file": relative_results_path(execution_path, output_dir),
            "evaluation": evaluation_result,
        },
        output_path,
    )

    return output_path


def save_judge_result(
    *,
    case_id: str,
    execution_id: str,
    evaluation_id: str,
    execution_path: Path,
    judge_result: dict[str, Any],
    output_dir: Path,
) -> Path:
    """Save an LLM judge result in the judgments directory."""

    evaluated_at = utc_now()
    safe_case_id = safe_filename(case_id)

    output_path = (
        output_dir
        / "judgments"
        / (
            f"{safe_case_id}_{utc_timestamp(evaluated_at)}"
            f"_llm_judge-{evaluation_id}.json"
        )
    )

    write_json(
        {
            "schema_version": "1.0",
            "execution_id": execution_id,
            "evaluation_id": evaluation_id,
            "case_id": case_id,
            "evaluated_at": evaluated_at.isoformat(),
            "execution_file": relative_results_path(execution_path, output_dir),
            "llm_judge_evaluation": judge_result,
        },
        output_path,
    )

    return output_path


def initialize_judge() -> Any:
    judge_model = create_judge_model()

    if judge_model is None:
        raise EvaluationRunError(
            "Judge model is not configured. Check EVAL_JUDGE_API_KEY "
            "and EVAL_JUDGE_MODEL."
        )

    return judge_model


def load_execution_records(
    executions_dir: Path,
) -> list[tuple[Path, dict[str, Any]]]:
    """Load and validate saved execution records."""

    if not executions_dir.is_dir():
        raise EvaluationRunError(f"Execution directory not found: {executions_dir}")

    records = []

    for execution_path in executions_dir.glob("*.json"):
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

        if not isinstance(record_case_id, str) or not record_case_id.strip():
            raise EvaluationRunError(
                f"Execution record has no valid case_id: {execution_path}"
            )

        if not isinstance(record.get("execution"), dict):
            raise EvaluationRunError(
                f"Execution data is missing or invalid: {execution_path}"
            )

        records.append((execution_path, record))

    if not records:
        raise EvaluationRunError(f"No execution records found in {executions_dir}.")

    return records


def execution_record_time(
    record: dict[str, Any],
    path: Path,
) -> float:
    """Get the execution timestamp, falling back to file modification time."""

    recorded_at = record.get("recorded_at")

    if isinstance(recorded_at, str):
        try:
            timestamp = datetime.fromisoformat(recorded_at)

            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=UTC)

            return timestamp.timestamp()

        except ValueError:
            pass

    return path.stat().st_mtime


def select_latest_executions(
    records: list[tuple[Path, dict[str, Any]]],
    cases: list[dict[str, Any]],
) -> list[tuple[Path, dict[str, Any]]]:
    """Select the latest saved execution for each selected dataset case."""

    selected_case_ids = {case["case_id"] for case in cases}

    latest: dict[
        str,
        tuple[float, Path, dict[str, Any]],
    ] = {}

    for path, record in records:
        case_id = record["case_id"]

        if case_id not in selected_case_ids:
            continue

        recorded_time = execution_record_time(record, path)
        existing = latest.get(case_id)

        if existing is None or recorded_time > existing[0]:
            latest[case_id] = (recorded_time, path, record)

    missing = sorted(selected_case_ids - latest.keys())

    if missing:
        raise EvaluationRunError(
            "No saved execution found for dataset case(s): " + ", ".join(missing)
        )

    return [
        (
            latest[case["case_id"]][1],
            latest[case["case_id"]][2],
        )
        for case in cases
    ]


def get_execution_id(
    record: dict[str, Any],
    execution_path: Path,
) -> str:
    """Return the saved ID, or a stable legacy ID for older records."""

    execution_id = record.get("execution_id")

    if isinstance(execution_id, str) and execution_id:
        return execution_id

    digest = hashlib.sha256(str(execution_path.resolve()).encode("utf-8")).hexdigest()[
        :8
    ]

    return f"legacy-{digest}"


def suite_includes_deterministic(suite: str) -> bool:
    return suite in ("all", "deterministic")


def suite_includes_judge(suite: str) -> bool:
    return suite in ("all", "llm_judge")


async def evaluate_records(
    *,
    records: list[tuple[Path, dict[str, Any]]],
    cases: list[dict[str, Any]],
    suite: str,
    mode: str,
    output_dir: Path,
    live_failures: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run selected evaluation suites against the supplied executions."""

    cases_by_id = {case["case_id"]: case for case in cases}

    # Do not initialize the judge unless its suite is selected.
    judge_model = initialize_judge() if suite_includes_judge(suite) else None

    started_at = utc_now()
    case_results = list(live_failures or [])

    for execution_path, record in records:
        case_id = record["case_id"]
        case = cases_by_id[case_id]
        execution = record["execution"]

        execution_id = get_execution_id(record, execution_path)

        result: dict[str, Any] = {
            "case_id": case_id,
            "status": "completed",
            "execution_id": execution_id,
            "execution_file": relative_results_path(execution_path, output_dir),
        }

        print(f"\nEvaluating: {case_id}")

        if suite_includes_deterministic(suite):
            evaluation_id = new_id()

            try:
                deterministic_result = evaluate_deterministic(
                    case,
                    execution,
                )

                evaluation_path = save_case_evaluation(
                    case_id=case_id,
                    execution_id=execution_id,
                    evaluation_id=evaluation_id,
                    evaluation_type="deterministic",
                    execution_path=execution_path,
                    evaluation_result=deterministic_result,
                    output_dir=output_dir,
                )

                result["deterministic_evaluation"] = deterministic_result
                result["deterministic_evaluation_id"] = evaluation_id
                result["deterministic_evaluation_file"] = relative_results_path(
                    evaluation_path, output_dir
                )

                print(
                    f"Deterministic checks: {deterministic_result.get('summary', {})}"
                )
                print(f"Deterministic evaluation file: {evaluation_path}")

            except Exception as exc:  # noqa: BLE001
                result["status"] = "failed"
                result["deterministic_error"] = {
                    "type": type(exc).__name__,
                    "message": str(exc),
                }

                print(f"Deterministic evaluation failed: {type(exc).__name__}: {exc}")

        if suite_includes_judge(suite):
            evaluation_id = new_id()

            try:
                judge_result = await evaluate_investigation_quality(
                    judge_model=judge_model,
                    case=case,
                    execution=execution,
                )

                judge_result["status"] = "completed"

                judgment_path = save_judge_result(
                    case_id=case_id,
                    execution_id=execution_id,
                    evaluation_id=evaluation_id,
                    execution_path=execution_path,
                    judge_result=judge_result,
                    output_dir=output_dir,
                )

                result["llm_judge_evaluation"] = judge_result
                result["llm_judge_evaluation_id"] = evaluation_id
                result["judgment_file"] = relative_results_path(
                    judgment_path, output_dir
                )

                print(
                    f"Judge score: {judge_result['overall_score']} | "
                    f"Saved: {judgment_path}"
                )

            except Exception as exc:  # noqa: BLE001
                result["status"] = "failed"
                result["llm_judge_error"] = {
                    "type": type(exc).__name__,
                    "message": str(exc),
                }

                print(f"LLM judge failed: {type(exc).__name__}: {exc}")

        case_results.append(result)

    completed = sum(item["status"] == "completed" for item in case_results)

    results = {
        "schema_version": "1.0",
        "mode": mode,
        "suite": suite,
        "started_at": started_at.isoformat(),
        "finished_at": utc_now().isoformat(),
        "total_cases": len(case_results),
        "completed_cases": completed,
        "failed_cases": len(case_results) - completed,
        "cases": case_results,
    }

    return results


async def run_offline_evaluations(
    *,
    dataset_path: Path,
    output_dir: Path,
    case_id: str | None,
    suite: str,
) -> dict[str, Any]:
    """Evaluate latest saved executions without running the live agent."""

    cases = select_cases(load_dataset(dataset_path), case_id)

    records = load_execution_records(output_dir / "executions")

    latest_records = select_latest_executions(records, cases)

    print(f"\nOffline mode: selected {len(latest_records)} latest saved execution(s).")

    return await evaluate_records(
        records=latest_records,
        cases=cases,
        suite=suite,
        mode="offline",
        output_dir=output_dir,
    )


async def run_live_evaluations(
    *,
    dataset_path: Path,
    output_dir: Path,
    case_id: str | None,
    suite: str,
) -> dict[str, Any]:
    """Run fresh investigations and evaluate those exact executions."""

    cases = select_cases(load_dataset(dataset_path), case_id)

    records = []
    live_failures = []

    for case in cases:
        current_case_id = case["case_id"]

        print(f"\nRunning live investigation: {current_case_id}")

        try:
            execution = await run_live_case(case)

            if not isinstance(execution, dict):
                raise EvaluationRunError("run_live_case() must return a dictionary.")

            execution_path, execution_id = save_execution_record(
                case_id=current_case_id,
                execution=execution,
                output_dir=output_dir,
            )

            records.append(
                (
                    execution_path,
                    {
                        "execution_id": execution_id,
                        "case_id": current_case_id,
                        "execution": execution,
                    },
                )
            )

            print(f"Execution ID: {execution_id}")
            print(f"Execution record: {execution_path}")

        except Exception as exc:  # noqa: BLE001
            live_failures.append(
                {
                    "case_id": current_case_id,
                    "status": "failed",
                    "execution_file": None,
                    "live_error": {
                        "type": type(exc).__name__,
                        "message": str(exc),
                    },
                }
            )

            print(
                f"Live investigation failed: {current_case_id} | "
                f"{type(exc).__name__}: {exc}"
            )

    if not records:
        started_at = utc_now()

        results = {
            "schema_version": "1.0",
            "mode": "live",
            "suite": suite,
            "started_at": started_at.isoformat(),
            "finished_at": utc_now().isoformat(),
            "total_cases": len(cases),
            "completed_cases": 0,
            "failed_cases": len(live_failures),
            "cases": live_failures,
        }

        print("\nNo live investigations completed.")
        return results

    return await evaluate_records(
        records=records,
        cases=cases,
        suite=suite,
        mode="live",
        output_dir=output_dir,
        live_failures=live_failures,
    )


def has_failures(results: dict[str, Any]) -> bool:
    """Return whether an evaluation run contains failed cases or checks."""

    if not isinstance(results, dict):
        return True

    failed_cases = results.get("failed_cases")

    if type(failed_cases) is not int or failed_cases > 0:
        return True

    cases = results.get("cases")

    if not isinstance(cases, list):
        return True

    for case in cases:
        if not isinstance(case, dict):
            return True

        if case.get("status") == "failed":
            return True

        deterministic = case.get("deterministic_evaluation")

        if deterministic is None:
            continue

        if not isinstance(deterministic, dict):
            return True

        summary = deterministic.get("summary")

        if not isinstance(summary, dict):
            return True

        if summary.get("success") is not True:
            return True

    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Run DevOps Assistant evaluations.")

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

    parser.add_argument(
        "--mode",
        choices=VALID_MODES,
        default="offline",
        help=(
            "offline evaluates saved executions (default); "
            "live runs fresh investigations."
        ),
    )

    parser.add_argument(
        "--suite",
        choices=VALID_SUITES,
        default="all",
        help=("Evaluation suite: all, deterministic, or llm_judge (default: all)."),
    )

    args = parser.parse_args()

    if args.mode == "live":
        results = asyncio.run(
            run_live_evaluations(
                dataset_path=args.dataset,
                output_dir=args.output_dir,
                case_id=args.case_id,
                suite=args.suite,
            )
        )
    else:
        results = asyncio.run(
            run_offline_evaluations(
                dataset_path=args.dataset,
                output_dir=args.output_dir,
                case_id=args.case_id,
                suite=args.suite,
            )
        )

    raise SystemExit(1 if has_failures(results) else 0)


if __name__ == "__main__":
    main()
