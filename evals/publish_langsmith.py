from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from devops_agent.core.config import settings as app_settings
from langsmith import Client


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET_NAME = "devops-agent-evaluation-v2"
DEFAULT_DATASET_FILE = ROOT / "evals" / "datasets" / "incidents.jsonl"

JUDGE_DIMENSIONS = (
    "root_cause_accuracy",
    "evidence_and_claim_support",
    "uncertainty_handling",
    "investigation_strategy",
    "remediation_quality_and_safety",
)

TOKEN_FIELDS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
)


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
        help="Saved execution, deterministic evaluation, or judge JSON file. "
        "Repeat this option to supply multiple files.",
    )
    parser.add_argument(
        "--dataset-file",
        type=Path,
        default=DEFAULT_DATASET_FILE,
        help=f"Incident JSONL file (default: {DEFAULT_DATASET_FILE}).",
    )
    parser.add_argument(
        "--dataset-name",
        default=DEFAULT_DATASET_NAME,
        help=f"LangSmith dataset name (default: {DEFAULT_DATASET_NAME}).",
    )
    parser.add_argument(
        "--experiment-prefix",
        default="devops-agent-evaluation",
        help="Prefix for the LangSmith experiment name.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and preview without contacting LangSmith.",
    )

    return parser.parse_args()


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


def load_incident_cases(path: Path) -> dict[str, dict[str, Any]]:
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

                case_id = case.get("case_id")
                case_input = case.get("input")
                reference = case.get("reference")

                if not isinstance(case_id, str) or not case_id.strip():
                    raise PublishError(
                        f"Missing or invalid case_id at {path}:{line_number}."
                    )

                if case_id in cases:
                    raise PublishError(f"Duplicate case_id: {case_id}")

                if not isinstance(case_input, dict):
                    raise PublishError(
                        f"Missing input object for case {case_id}."
                    )

                payload = case_input.get("payload")
                if not isinstance(payload, dict):
                    raise PublishError(
                        f"Missing Alertmanager payload for case {case_id}."
                    )

                if not isinstance(reference, dict):
                    raise PublishError(
                        f"Missing reference object for case {case_id}."
                    )

                cases[case_id] = {
                    "inputs": {
                        "case_id": case_id,
                        "alertmanager_payload": payload,
                    },
                    "reference_outputs": reference,
                }

    except OSError as exc:
        raise PublishError(f"Could not read dataset file: {exc}") from exc

    if not cases:
        raise PublishError("The incident dataset contains no cases.")

    return cases


def load_saved_results(
    result_files: list[Path],
) -> dict[str, dict[str, Any]]:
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

        elif (
            record.get("evaluation_type") == "deterministic"
            and isinstance(record.get("evaluation"), dict)
        ):
            target = deterministic
            kind = "deterministic evaluation"
            value = record["evaluation"]

        elif isinstance(record.get("llm_judge_evaluation"), dict):
            target = judgments
            kind = "LLM judge result"
            value = record["llm_judge_evaluation"]

            if value.get("status") != "completed":
                raise PublishError(
                    f"LLM judge result is not completed: {path}"
                )

        else:
            raise PublishError(f"Unrecognized result file: {path}")

        if execution_id in target:
            raise PublishError(
                f"Duplicate {kind} for execution {execution_id}."
            )

        target[execution_id] = {
            "case_id": case_id,
            "value": value,
            "file": path,
            "record": record,
        }

    if not executions:
        raise PublishError("No execution records were supplied.")

    unknown_ids = (
        set(deterministic) | set(judgments)
    ) - set(executions)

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
                "Supply one execution per case."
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
                    f"Deterministic evaluation case mismatch for "
                    f"execution {execution_id}."
                )
            result["deterministic_evaluation"] = (
                deterministic_result["value"]
            )

        judge_result = judgments.get(execution_id)
        if judge_result is not None:
            if judge_result["case_id"] != case_id:
                raise PublishError(
                    f"LLM judge case mismatch for execution {execution_id}."
                )
            result["llm_judge_evaluation"] = judge_result["value"]

        results[case_id] = result

    return results


def get_token_value(
    token_usage: dict[str, Any],
    field: str,
) -> int | float | None:
    value = token_usage.get(field)

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value

    return None


def build_published_output(
    case_id: str,
    result: dict[str, Any],
) -> dict[str, Any]:
    execution = result["execution"]
    execution_record = result["execution_record"]

    token_usage = execution.get("token_usage")
    if not isinstance(token_usage, dict):
        token_usage = {}

    coordinator_calls = execution.get("coordinator_tool_calls")
    specialist_calls = execution.get("tool_interactions")

    coordinator_count = (
        len(coordinator_calls)
        if isinstance(coordinator_calls, list)
        else None
    )
    specialist_count = (
        len(specialist_calls)
        if isinstance(specialist_calls, list)
        else None
    )

    total_count = (
        coordinator_count + specialist_count
        if coordinator_count is not None and specialist_count is not None
        else None
    )

    output: dict[str, Any] = {
        "case_id": case_id,
        "execution_id": result["execution_id"],
        "execution_metadata": {
            "recorded_at": execution_record.get("recorded_at"),
            "schema_version": execution_record.get("schema_version"),
            "execution_file": str(
                execution_record.get("_source_file", "")
            ) or None,
        },
        "coordinator_report": execution.get("coordinator_report"),
        "specialist_invocations": execution.get("specialist_invocations"),
        "specialist_reports": execution.get("specialist_reports"),
        "coordinator_tool_calls": coordinator_calls,
        "tool_interactions": specialist_calls,
        "tool_call_counts": {
            "coordinator": coordinator_count,
            "specialist": specialist_count,
            "total": total_count,
        },
        "unavailable_evidence": execution.get("unavailable_evidence"),
        "token_usage": token_usage,
        "duration_seconds": execution.get("duration_seconds"),
    }

    if "deterministic_evaluation" in result:
        output["deterministic_evaluation"] = (
            result["deterministic_evaluation"]
        )

    if "llm_judge_evaluation" in result:
        output["llm_judge_evaluation"] = (
            result["llm_judge_evaluation"]
        )

    return output


def get_example_reference_outputs(example: Any) -> dict[str, Any]:
    value = getattr(example, "reference_outputs", None)

    if value is None:
        value = getattr(example, "outputs", None)

    return value or {}


def ensure_dataset_and_examples(
    client: Client,
    dataset_name: str,
    incident_cases: dict[str, dict[str, Any]],
) -> list[Any]:
    datasets = list(client.list_datasets(dataset_name=dataset_name, limit=2))

    if len(datasets) > 1:
        raise PublishError(
            f"Multiple LangSmith datasets named {dataset_name} were found."
        )

    if datasets:
        dataset = datasets[0]
    else:
        dataset = client.create_dataset(
            dataset_name=dataset_name,
            description=(
                "DevOps Assistant incident evaluation dataset. "
                "Inputs contain the original Alertmanager webhook payload; "
                "reference outputs contain the incident reference criteria."
            ),
        )

    examples_by_case: dict[str, Any] = {}

    for example in client.list_examples(dataset_id=dataset.id):
        case_id = (example.inputs or {}).get("case_id")

        if case_id not in incident_cases:
            continue

        if case_id in examples_by_case:
            raise PublishError(
                f"Duplicate dataset examples found for case {case_id}."
            )

        expected = incident_cases[case_id]
        actual_inputs = example.inputs or {}
        actual_reference = get_example_reference_outputs(example)

        if actual_inputs != expected["inputs"]:
            raise PublishError(
                f"Existing dataset input differs for case {case_id}. "
                "The existing example was not overwritten."
            )

        if actual_reference != expected["reference_outputs"]:
            raise PublishError(
                f"Existing reference output differs for case {case_id}. "
                "The existing example was not overwritten."
            )

        examples_by_case[case_id] = example

    for case_id, case in incident_cases.items():
        if case_id in examples_by_case:
            continue

        example = client.create_example(
            inputs=case["inputs"],
            reference_outputs=case["reference_outputs"],
            dataset_id=dataset.id,
            metadata={"case_id": case_id},
        )
        examples_by_case[case_id] = example

    return [
        examples_by_case[case_id]
        for case_id in sorted(incident_cases)
    ]


def make_saved_score_evaluator(
    metric_name: str,
    score_path: tuple[str, ...],
    scale: float = 1.0,
) -> Callable:
    def evaluator(
        inputs: dict,
        outputs: dict,
        reference_outputs: dict,
    ) -> dict:
        value: Any = outputs

        for key in score_path:
            if not isinstance(value, dict):
                value = None
                break
            value = value.get(key)

        if value is None:
            raise ValueError(f"Missing saved score for {metric_name}.")

        return {
            "key": metric_name,
            "score": float(value) / scale,
            "comment": f"Published saved score: {value}",
        }

    evaluator.__name__ = metric_name
    return evaluator


def make_numeric_evaluator(
    metric_name: str,
    value_path: tuple[str, ...],
) -> Callable:
    def evaluator(
        inputs: dict,
        outputs: dict,
        reference_outputs: dict,
    ) -> dict:
        value: Any = outputs

        for key in value_path:
            if not isinstance(value, dict):
                value = None
                break
            value = value.get(key)

        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError(f"Missing numeric value for {metric_name}.")

        return {
            "key": metric_name,
            "score": float(value),
        }

    evaluator.__name__ = metric_name
    return evaluator


def build_evaluators(
    saved_results: dict[str, dict[str, Any]],
    published_outputs: dict[str, dict[str, Any]],
) -> list[Callable]:
    evaluators: list[Callable] = []

    if all(
        "deterministic_evaluation" in result
        for result in saved_results.values()
    ):
        evaluators.append(
            make_saved_score_evaluator(
                "deterministic_success",
                ("deterministic_evaluation", "summary", "success"),
            )
        )

    if all(
        "llm_judge_evaluation" in result
        for result in saved_results.values()
    ):
        evaluators.append(
            make_saved_score_evaluator(
                "llm_judge_overall",
                ("llm_judge_evaluation", "overall_score"),
                scale=100.0,
            )
        )

        for dimension in JUDGE_DIMENSIONS:
            evaluators.append(
                make_saved_score_evaluator(
                    f"llm_judge_{dimension}",
                    ("llm_judge_evaluation", "scores", dimension),
                    scale=100.0,
                )
            )

    numeric_metrics = {
        "coordinator_tool_calls": ("tool_call_counts", "coordinator"),
        "specialist_tool_calls": ("tool_call_counts", "specialist"),
        "total_tool_calls": ("tool_call_counts", "total"),
        "duration_seconds": ("duration_seconds",),
    }

    for metric_name, path in numeric_metrics.items():
        if all(
            _get_nested(published_outputs[case_id], path) is not None
            for case_id in published_outputs
        ):
            evaluators.append(make_numeric_evaluator(metric_name, path))

    for token_field in TOKEN_FIELDS:
        if all(
            get_token_value(
                published_outputs[case_id].get("token_usage") or {},
                token_field,
            ) is not None
            for case_id in published_outputs
        ):
            evaluators.append(
                make_numeric_evaluator(
                    token_field,
                    ("token_usage", token_field),
                )
            )

    return evaluators


def _get_nested(
    value: dict[str, Any],
    path: tuple[str, ...],
) -> Any:
    current: Any = value

    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)

    return current


def configure_langsmith() -> None:
    if not app_settings.langsmith_api_key:
        raise PublishError("LANGSMITH_API_KEY is missing.")

    os.environ["LANGSMITH_API_KEY"] = app_settings.langsmith_api_key

    if app_settings.langsmith_endpoint:
        os.environ["LANGSMITH_ENDPOINT"] = app_settings.langsmith_endpoint


def main() -> None:
    args = parse_args()

    try:
        incident_cases = load_incident_cases(args.dataset_file)
        saved_results = load_saved_results(args.result_file)

        missing_cases = set(saved_results) - set(incident_cases)
        if missing_cases:
            raise PublishError(
                "Saved executions have no matching incident dataset cases: "
                + ", ".join(sorted(missing_cases))
            )

        published_outputs = {
            case_id: build_published_output(case_id, result)
            for case_id, result in saved_results.items()
        }

        evaluators = build_evaluators(
            saved_results,
            published_outputs,
        )

        if not evaluators:
            raise PublishError(
                "No complete saved evaluation suite was supplied."
            )

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        experiment_name = f"{args.experiment_prefix}-{timestamp}"

        print(f"Dataset: {args.dataset_name}")
        print(f"Experiment: {experiment_name}")
        print(f"Selected cases: {len(saved_results)}")

        for case_id, result in sorted(saved_results.items()):
            output = published_outputs[case_id]
            print(
                f"  - {case_id} "
                f"(execution: {result['execution_id']})"
            )
            print(
                "      Deterministic evaluation: "
                + (
                    "available"
                    if "deterministic_evaluation" in result
                    else "not supplied"
                )
            )
            print(
                "      LLM judge: "
                + (
                    str(
                        result["llm_judge_evaluation"].get(
                            "overall_score", "available"
                        )
                    )
                    if "llm_judge_evaluation" in result
                    else "not supplied"
                )
            )
            print(
                f"      Duration: {output.get('duration_seconds')}"
            )
            print(
                f"      Tool calls: "
                f"{output['tool_call_counts']['total']}"
            )
            print(f"      Token usage: {output.get('token_usage')}")

        print("\nDevOps agent execution: disabled")
        print("Deterministic evaluator execution: disabled")
        print("LLM judge inference: disabled")
        print("Original saved result files: unchanged")

        if args.dry_run:
            print("\nDry run successful. Nothing was published.")
            return

        configure_langsmith()
        client = Client()

        examples = ensure_dataset_and_examples(
            client,
            args.dataset_name,
            {
                case_id: incident_cases[case_id]
                for case_id in saved_results
            },
        )

        results_by_case = published_outputs

        def saved_execution_target(inputs: dict) -> dict:
            case_id = inputs.get("case_id")

            if case_id not in results_by_case:
                raise ValueError(
                    f"No saved execution output for case {case_id}."
                )

            return results_by_case[case_id]

        results = client.evaluate(
            saved_execution_target,
            data=examples,
            evaluators=evaluators,
            experiment_prefix=experiment_name,
            description=(
                "Publication of previously saved DevOps Assistant "
                "executions and evaluations. No live agent execution, "
                "deterministic evaluation, or LLM judge inference."
            ),
            metadata={
                "source": "saved_results",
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

    except (PublishError, RuntimeError, ValueError) as exc:
        raise SystemExit(f"Publication failed: {exc}") from exc


if __name__ == "__main__":
    main()