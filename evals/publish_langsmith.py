from __future__ import annotations

import argparse
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langsmith import Client

from devops_agent.core.config import settings as app_settings

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DATASET_NAME = "devops-agent-evaluation-v3"
DEFAULT_DATASET_FILE = ROOT / "evals" / "datasets" / "incidents.jsonl"

JUDGE_DIMENSIONS = (
    "root_cause_accuracy",
    "evidence_and_claim_support",
    "uncertainty_handling",
    "investigation_strategy",
    "remediation_quality_and_safety",
)

TOKEN_METRIC_DIVISOR = 1000.0


class PublishError(RuntimeError):
    """Raised when saved evaluation results cannot be published."""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Publish saved DevOps Assistant executions and evaluations "
            "to LangSmith without rerunning the agent or evaluators."
        )
    )

    parser.add_argument(
        "--result-file",
        type=Path,
        action="append",
        required=True,
        help=(
            "Saved execution, deterministic evaluation, or LLM judge "
            "JSON file. Repeat this option for multiple files."
        ),
    )

    parser.add_argument(
        "--dataset-file",
        type=Path,
        default=DEFAULT_DATASET_FILE,
        help="Source incidents.jsonl file.",
    )

    parser.add_argument(
        "--dataset-name",
        default=DEFAULT_DATASET_NAME,
        help=f"LangSmith dataset name (default: {DEFAULT_DATASET_NAME}).",
    )

    parser.add_argument(
        "--experiment-prefix",
        default="devops-agent-saved-results",
        help="Prefix for the LangSmith experiment name.",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and preview without changing LangSmith.",
    )

    return parser.parse_args()


def canonical_json(value: Any) -> str:
    """Return a stable JSON representation for matching payloads."""

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise PublishError(f"File not found: {path}")

    try:
        with path.open("r", encoding="utf-8") as file:
            value = json.load(file)

    except (OSError, json.JSONDecodeError) as exc:
        raise PublishError(f"Could not read {path}: {exc}") from exc

    if not isinstance(value, dict):
        raise PublishError(f"Expected a JSON object in {path}.")

    return value


def load_incident_cases(
    path: Path,
) -> dict[str, dict[str, Any]]:
    """Load original Alertmanager payloads and reference criteria."""

    if not path.is_file():
        raise PublishError(f"Dataset file not found: {path}")

    cases: dict[str, dict[str, Any]] = {}

    try:
        with path.open("r", encoding="utf-8") as file:
            for line_number, line in enumerate(file, start=1):
                if not line.strip():
                    continue

                try:
                    case = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise PublishError(
                        f"Invalid JSONL at {path}:{line_number}: {exc}"
                    ) from exc

                if not isinstance(case, dict):
                    raise PublishError(f"Invalid case at {path}:{line_number}.")

                case_id = case.get("case_id")
                input_data = case.get("input")
                reference = case.get("reference")

                if not isinstance(case_id, str) or not case_id.strip():
                    raise PublishError(f"Missing case_id at {path}:{line_number}.")

                if case_id in cases:
                    raise PublishError(f"Duplicate case_id: {case_id}")

                if not isinstance(input_data, dict):
                    raise PublishError(f"Missing input for {case_id}.")

                if input_data.get("type") != "alertmanager_webhook":
                    raise PublishError(f"Unsupported input type for {case_id}.")

                payload = input_data.get("payload")

                if not isinstance(payload, dict):
                    raise PublishError(f"Missing Alertmanager payload for {case_id}.")

                if not isinstance(reference, dict):
                    raise PublishError(f"Missing reference object for {case_id}.")

                cases[case_id] = {
                    "inputs": payload,
                    "reference_outputs": reference,
                    "description": case.get("description"),
                    "tags": case.get("tags", []),
                }

    except OSError as exc:
        raise PublishError(f"Could not read dataset file {path}: {exc}") from exc

    if not cases:
        raise PublishError("The incident dataset contains no cases.")

    return cases


def load_saved_results(
    result_files: list[Path],
) -> dict[str, dict[str, Any]]:
    """Associate saved evaluations with their original executions."""

    executions: dict[str, dict[str, Any]] = {}
    deterministic: dict[str, dict[str, Any]] = {}
    judgments: dict[str, dict[str, Any]] = {}

    for path in result_files:
        record = load_json(path)

        case_id = record.get("case_id")
        execution_id = record.get("execution_id")

        if not isinstance(case_id, str) or not case_id.strip():
            raise PublishError(f"Missing case_id in {path}.")

        if not isinstance(execution_id, str) or not execution_id.strip():
            raise PublishError(f"Missing execution_id in {path}.")

        if isinstance(record.get("execution"), dict):
            target = executions
            kind = "execution"
            value = record["execution"]

        elif record.get("evaluation_type") == "deterministic" and isinstance(
            record.get("evaluation"), dict
        ):
            target = deterministic
            kind = "deterministic evaluation"
            value = record["evaluation"]

        elif isinstance(record.get("llm_judge_evaluation"), dict):
            target = judgments
            kind = "LLM judge result"
            value = record["llm_judge_evaluation"]

            if value.get("status") != "completed":
                raise PublishError(f"LLM judge result is not completed: {path}")

        else:
            raise PublishError(f"Unrecognized result file: {path}")

        if execution_id in target:
            raise PublishError(f"Duplicate {kind} for execution {execution_id}.")

        target[execution_id] = {
            "case_id": case_id,
            "value": value,
            "record": record,
        }

    if not executions:
        raise PublishError("No execution records were supplied.")

    unknown_ids = (set(deterministic) | set(judgments)) - set(executions)

    if unknown_ids:
        raise PublishError(
            "Evaluation files reference executions not supplied: "
            + ", ".join(sorted(unknown_ids))
        )

    results: dict[str, dict[str, Any]] = {}

    for execution_id, saved in executions.items():
        case_id = saved["case_id"]

        if case_id in results:
            raise PublishError(
                f"Multiple executions supplied for case {case_id}. "
                "Supply only one execution per case."
            )

        result: dict[str, Any] = {
            "execution_id": execution_id,
            "execution": saved["value"],
            "execution_record": saved["record"],
        }

        deterministic_result = deterministic.get(execution_id)

        if deterministic_result is not None:
            if deterministic_result["case_id"] != case_id:
                raise PublishError(
                    f"Deterministic evaluation case mismatch "
                    f"for execution {execution_id}."
                )

            result["deterministic_evaluation"] = deterministic_result["value"]

        judge_result = judgments.get(execution_id)

        if judge_result is not None:
            if judge_result["case_id"] != case_id:
                raise PublishError(f"Judge case mismatch for execution {execution_id}.")

            result["llm_judge_evaluation"] = judge_result["value"]

        results[case_id] = result

    return results


def get_numeric_value(
    value: Any,
    *names: str,
) -> int | float | None:
    """Read the first available numeric value without treating missing as zero."""

    if not isinstance(value, dict):
        return None

    for name in names:
        candidate = value.get(name)

        if (
            isinstance(candidate, (int, float))
            and not isinstance(candidate, bool)
            and candidate >= 0
        ):
            return candidate

    return None


def get_execution_metrics(
    execution: dict[str, Any],
) -> dict[str, int | float]:
    """Extract historical measurements from the saved execution."""

    metrics: dict[str, int | float] = {}

    coordinator_calls = execution.get("coordinator_tool_calls")
    specialist_calls = execution.get("tool_interactions")

    coordinator_count = (
        len(coordinator_calls) if isinstance(coordinator_calls, list) else None
    )

    specialist_count = (
        len(specialist_calls) if isinstance(specialist_calls, list) else None
    )

    if coordinator_count is not None:
        metrics["coordinator_tool_calls"] = coordinator_count

    if specialist_count is not None:
        metrics["specialist_tool_calls"] = specialist_count

    if coordinator_count is not None and specialist_count is not None:
        metrics["total_tool_calls"] = coordinator_count + specialist_count

    duration = execution.get("duration_seconds")

    if (
        isinstance(duration, (int, float))
        and not isinstance(duration, bool)
        and duration >= 0
    ):
        metrics["duration_seconds"] = duration

    usage = execution.get("token_usage")

    input_tokens = get_numeric_value(
        usage,
        "input_tokens",
        "prompt_tokens",
    )

    output_tokens = get_numeric_value(
        usage,
        "output_tokens",
        "completion_tokens",
    )

    total_tokens = get_numeric_value(usage, "total_tokens")

    if total_tokens is None and (
        input_tokens is not None and output_tokens is not None
    ):
        total_tokens = input_tokens + output_tokens

    # LangSmith feedback scores have a maximum absolute value of 99,999.9999.
    # Publish token counts in thousands to stay below that limit.
    # Exact token counts remain available in the experiment output.
    if input_tokens is not None:
        metrics["input_tokens_k"] = input_tokens / TOKEN_METRIC_DIVISOR

    if output_tokens is not None:
        metrics["output_tokens_k"] = output_tokens / TOKEN_METRIC_DIVISOR

    if total_tokens is not None:
        metrics["total_tokens_k"] = total_tokens / TOKEN_METRIC_DIVISOR

    return metrics


def get_judge_metrics(
    evaluation: dict[str, Any],
) -> dict[str, float]:
    """Extract saved judge scores, normalizing them to 0–1."""

    metrics: dict[str, float] = {}

    overall = evaluation.get("overall_score")

    if isinstance(overall, (int, float)) and not isinstance(overall, bool):
        metrics["llm_judge_overall"] = float(overall) / 100.0

    scores = evaluation.get("scores", {})

    if not isinstance(scores, dict):
        return metrics

    for dimension in JUDGE_DIMENSIONS:
        value = scores.get(dimension)

        if isinstance(value, (int, float)) and not isinstance(value, bool):
            metrics[f"llm_judge_{dimension}"] = float(value) / 100.0

    return metrics


def get_deterministic_metrics(
    evaluation: dict[str, Any],
) -> dict[str, float]:
    """Extract the saved deterministic evaluation result."""

    summary = evaluation.get("summary")

    if not isinstance(summary, dict):
        return {}

    success = summary.get("success")

    if not isinstance(success, bool):
        return {}

    return {"deterministic_success": float(success)}


def build_experiment_output(
    case_id: str,
    result: dict[str, Any],
) -> dict[str, Any]:
    """Build the actual investigation output from saved execution data."""

    execution = result["execution"]
    execution_record = result["execution_record"]

    return {
        "coordinator_report": execution.get("coordinator_report"),
        "investigation_evidence": {
            "specialist_invocations": execution.get(
                "specialist_invocations",
                [],
            ),
            "specialist_reports": execution.get(
                "specialist_reports",
                [],
            ),
            "coordinator_tool_calls": execution.get(
                "coordinator_tool_calls",
                [],
            ),
            "tool_interactions": execution.get(
                "tool_interactions",
                [],
            ),
            "unavailable_evidence": execution.get(
                "unavailable_evidence",
                [],
            ),
            "token_usage": execution.get("token_usage"),
            "duration_seconds": execution.get("duration_seconds"),
        },
        "case_id": case_id,
        "execution_id": result["execution_id"],
        "recorded_at": execution_record.get("recorded_at"),
    }


def get_example_case_id(example: Any) -> str | None:
    """Find a case ID in dataset example metadata or inputs."""

    metadata = getattr(example, "metadata", None) or {}
    inputs = getattr(example, "inputs", None) or {}

    return metadata.get("case_id") or inputs.get("case_id")


def ensure_dataset_and_examples(
    client: Client,
    dataset_name: str,
    incident_cases: dict[str, dict[str, Any]],
) -> Any:
    """Create or correct dataset examples using LangSmith Example objects."""

    datasets = list(
        client.list_datasets(
            dataset_name=dataset_name,
            limit=2,
        )
    )

    if len(datasets) > 1:
        raise PublishError(f"Multiple datasets named {dataset_name} were found.")

    if datasets:
        dataset = datasets[0]
    else:
        dataset = client.create_dataset(
            dataset_name=dataset_name,
            description=(
                "DevOps Assistant evaluation dataset. "
                "Inputs are original Alertmanager webhook payloads. "
                "Reference outputs contain incident reference criteria."
            ),
        )

    examples_by_case: dict[str, Any] = {}

    for example in client.list_examples(dataset_id=dataset.id):
        case_id = get_example_case_id(example)

        if case_id not in incident_cases:
            continue

        if case_id in examples_by_case:
            raise PublishError(f"Duplicate dataset examples found for {case_id}.")

        examples_by_case[case_id] = example

    for case_id, case in incident_cases.items():
        existing = examples_by_case.get(case_id)

        metadata = (
            dict(getattr(existing, "metadata", None) or {})
            if existing is not None
            else {}
        )

        metadata.update(
            {
                "case_id": case_id,
                "description": case.get("description"),
                "tags": case.get("tags", []),
            }
        )

        if existing is None:
            client.create_example(
                inputs=case["inputs"],
                outputs=case["reference_outputs"],
                dataset_id=dataset.id,
                metadata=metadata,
            )
        else:
            client.update_example(
                example_id=existing.id,
                inputs=case["inputs"],
                outputs=case["reference_outputs"],
                metadata=metadata,
            )

    # Return the dataset, not the create/update responses.
    # Those responses may be dictionaries rather than Example objects.
    return dataset


def load_langsmith_examples(
    client: Client,
    dataset_id: Any,
    expected_case_ids: set[str],
) -> list[Any]:
    """Fetch SDK Example objects for the selected cases."""

    examples_by_case: dict[str, Any] = {}

    for example in client.list_examples(dataset_id=dataset_id):
        case_id = get_example_case_id(example)

        if case_id not in expected_case_ids:
            continue

        if case_id in examples_by_case:
            raise PublishError(f"Duplicate dataset examples found for {case_id}.")

        examples_by_case[case_id] = example

    missing = expected_case_ids - set(examples_by_case)

    if missing:
        raise PublishError(
            "Dataset examples could not be reloaded for: " + ", ".join(sorted(missing))
        )

    return [examples_by_case[case_id] for case_id in sorted(expected_case_ids)]


def build_saved_metrics_evaluator(
    saved_results: dict[str, dict[str, Any]],
    payload_to_case: dict[str, str],
) -> Callable:
    """Publish only metrics available for each individual case."""

    def evaluator(
        inputs: dict,
        outputs: dict,
        reference_outputs: dict,
    ) -> list[dict[str, Any]]:
        case_id = payload_to_case.get(canonical_json(inputs))

        if case_id is None:
            raise ValueError("Could not match the experiment input to a saved case.")

        result = saved_results[case_id]
        execution = result["execution"]

        metrics: dict[str, int | float] = {}
        metrics.update(get_execution_metrics(execution))

        deterministic = result.get("deterministic_evaluation")

        if isinstance(deterministic, dict):
            metrics.update(get_deterministic_metrics(deterministic))

        judgment = result.get("llm_judge_evaluation")

        if isinstance(judgment, dict):
            metrics.update(get_judge_metrics(judgment))

        return [
            {
                "key": metric_name,
                "score": float(value),
                "comment": f"Saved {metric_name}: {value}",
            }
            for metric_name, value in metrics.items()
        ]

    evaluator.__name__ = "saved_execution_metrics"
    return evaluator


def configure_langsmith() -> None:
    """Configure LangSmith using the application's settings."""

    if not app_settings.langsmith_api_key:
        raise PublishError("LANGSMITH_API_KEY is missing.")

    os.environ["LANGSMITH_API_KEY"] = app_settings.langsmith_api_key

    if app_settings.langsmith_endpoint:
        os.environ["LANGSMITH_ENDPOINT"] = app_settings.langsmith_endpoint


def validate_cases(
    incident_cases: dict[str, dict[str, Any]],
    saved_results: dict[str, dict[str, Any]],
) -> None:
    missing = set(saved_results) - set(incident_cases)

    if missing:
        raise PublishError(
            "Saved executions have no matching incident cases: "
            + ", ".join(sorted(missing))
        )

    for case_id, result in saved_results.items():
        report = result["execution"].get("coordinator_report")

        if not isinstance(report, str) or not report.strip():
            raise PublishError(
                f"Execution {result['execution_id']} for {case_id} "
                "has no coordinator report."
            )

        if (
            "deterministic_evaluation" not in result
            and "llm_judge_evaluation" not in result
        ):
            raise PublishError(f"No saved evaluation was supplied for {case_id}.")


def main() -> None:
    args = parse_args()

    try:
        incident_cases = load_incident_cases(args.dataset_file)
        saved_results = load_saved_results(args.result_file)

        validate_cases(incident_cases, saved_results)

        selected_cases = {case_id: incident_cases[case_id] for case_id in saved_results}

        payload_to_case: dict[str, str] = {}

        for case_id, case in selected_cases.items():
            key = canonical_json(case["inputs"])

            if key in payload_to_case:
                raise PublishError(
                    "Two cases have identical Alertmanager payloads; "
                    "cannot safely match their experiment outputs."
                )

            payload_to_case[key] = case_id

        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

        experiment_name = f"{args.experiment_prefix}-{timestamp}"

        print(f"Dataset: {args.dataset_name}")
        print(f"Experiment: {experiment_name}")
        print(f"Cases: {len(saved_results)}")

        print("\nCases to publish:")

        for case_id, result in sorted(saved_results.items()):
            execution = result["execution"]

            available_metrics = list(get_execution_metrics(execution))

            if "deterministic_evaluation" in result:
                available_metrics.extend(
                    get_deterministic_metrics(result["deterministic_evaluation"])
                )

            if "llm_judge_evaluation" in result:
                available_metrics.extend(
                    get_judge_metrics(result["llm_judge_evaluation"])
                )

            print(
                f"  - {case_id}: "
                f"execution={result['execution_id']}, "
                f"metrics={len(available_metrics)}"
            )

        print("\nDataset mapping:")
        print("  Inputs: original Alertmanager payload")
        print("  Reference Outputs: incidents.jsonl reference")
        print("  Outputs: saved coordinator report and evidence")

        print("\nAgent execution: disabled")
        print("Deterministic evaluation: disabled")
        print("LLM judge inference: disabled")
        print("Historical metrics: read from saved JSON files")
        print("Token metric scale: thousands of tokens")
        print("Exact token counts: preserved in experiment outputs")

        if args.dry_run:
            print("\nDry run successful. Nothing was published.")
            return

        configure_langsmith()
        client = Client()

        dataset = ensure_dataset_and_examples(
            client=client,
            dataset_name=args.dataset_name,
            incident_cases=selected_cases,
        )

        # Important: re-fetch typed Example objects from LangSmith.
        # Do not pass create_example/update_example response dictionaries
        # directly into client.evaluate().
        examples = load_langsmith_examples(
            client=client,
            dataset_id=dataset.id,
            expected_case_ids=set(selected_cases),
        )

        outputs_by_case = {
            case_id: build_experiment_output(case_id, result)
            for case_id, result in saved_results.items()
        }

        def saved_execution_target(inputs: dict) -> dict:
            case_id = payload_to_case.get(canonical_json(inputs))

            if case_id is None:
                raise ValueError("Experiment input does not match a saved case.")

            return outputs_by_case[case_id]

        evaluator = build_saved_metrics_evaluator(
            saved_results,
            payload_to_case,
        )

        results = client.evaluate(
            saved_execution_target,
            data=examples,
            evaluators=[evaluator],
            experiment_prefix=experiment_name,
            description=(
                "DevOps Assistant investigation results published "
                "from saved execution and evaluation JSON files. "
                "No agent execution or evaluator inference was performed."
            ),
            metadata={
                "source": "saved_evaluation_results",
                "case_ids": sorted(saved_results),
                "execution_ids": {
                    case_id: result["execution_id"]
                    for case_id, result in saved_results.items()
                },
            },
            max_concurrency=1,
            num_repetitions=1,
        )

        print("\nLangSmith experiment created.")
        print(f"Experiment: {results.experiment_name}")
        print(f"Dataset: {args.dataset_name}")
        print(f"Published cases: {len(saved_results)}")
        print("Dataset inputs and reference outputs: corrected.")
        print("Historical metrics: published from saved results.")

    except Exception as exc:
        raise SystemExit(f"Publication failed: {exc}") from exc


if __name__ == "__main__":
    main()
