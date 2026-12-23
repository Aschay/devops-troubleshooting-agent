
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from devops_agent.core.config import settings as app_settings
from langsmith import Client


ROOT = Path(__file__).resolve().parents[1]

DATASET_NAME = "devops-agent-evaluation"

EXECUTIONS_DIR = ROOT / "evals" / "results" / "executions"
JUDGMENTS_DIR = ROOT / "evals" / "results" / "judgments"

SELECTED_EXECUTIONS = {
    "kubernetes_image_pull_failure":
        "kubernetes_image_pull_failure_20261222T121740193770Z.json",
    "loki_http_5xx_rate":
        "loki_http_5xx_rate_20261222T123158472902Z.json",
    "prometheus_high_cpu_throttling":
        "prometheus_high_cpu_throttling_20261222T142607135718Z.json",
}

JUDGE_DIMENSIONS = (
    "root_cause_accuracy",
    "evidence_and_claim_support",
    "uncertainty_handling",
    "investigation_strategy",
    "remediation_quality_and_safety",
)


def configure_langsmith() -> None:
    """Load LangSmith settings from the application's configuration."""

    if not app_settings.langsmith_api_key:
        raise RuntimeError("LANGSMITH_API_KEY is missing.")

    os.environ["LANGSMITH_API_KEY"] = app_settings.langsmith_api_key

    if app_settings.langsmith_endpoint:
        os.environ["LANGSMITH_ENDPOINT"] = (
            app_settings.langsmith_endpoint
        )


def load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_judgment(
    case_id: str,
    execution_filename: str,
) -> dict[str, Any]:
    matches = []

    for path in JUDGMENTS_DIR.glob("*.json"):
        record = load_json(path)

        if record.get("case_id") != case_id:
            continue

        if Path(record.get("execution_file", "")).name != execution_filename:
            continue

        evaluation = record.get("llm_judge_evaluation")

        if isinstance(evaluation, dict):
            matches.append(evaluation)

    if len(matches) != 1:
        raise RuntimeError(
            f"Expected exactly one completed judgment for "
            f"{case_id} / {execution_filename}; found {len(matches)}."
        )

    return matches[0]


def remove_obsolete_specialist_selection(
    evaluation: dict[str, Any],
) -> dict[str, Any]:
    """Remove the old deterministic specialist-selection check."""

    cleaned = dict(evaluation)

    checks = [
        check
        for check in evaluation.get("checks", [])
        if check.get("name") != "specialist_selection"
    ]

    cleaned["checks"] = checks

    passed = sum(
        check.get("status") == "passed"
        for check in checks
    )
    failed = sum(
        check.get("status") == "failed"
        for check in checks
    )
    skipped = sum(
        check.get("status") == "skipped"
        for check in checks
    )

    cleaned["summary"] = {
        "total": len(checks),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "success": failed == 0,
    }

    return cleaned


def load_saved_results() -> dict[str, dict[str, Any]]:
    """Load the selected executions and their existing evaluations."""

    results = {}

    for case_id, filename in SELECTED_EXECUTIONS.items():
        execution_record = load_json(EXECUTIONS_DIR / filename)

        if execution_record.get("case_id") != case_id:
            raise ValueError(
                f"Case ID mismatch in execution file: {filename}"
            )

        deterministic = execution_record.get(
            "deterministic_evaluation"
        )

        if not isinstance(deterministic, dict):
            raise ValueError(
                f"Missing deterministic evaluation: {filename}"
            )

        judgment = load_judgment(case_id, filename)

        results[case_id] = {
            "execution": execution_record["execution"],
            "deterministic_evaluation": (
                remove_obsolete_specialist_selection(deterministic)
            ),
            "llm_judge_evaluation": judgment,
        }

    return results


def get_case_id(example: Any) -> str | None:
    inputs = example.inputs or {}

    case_id = inputs.get("case_id")

    if case_id:
        return case_id

    metadata = example.metadata or {}
    return metadata.get("case_id")


def select_dataset_examples(
    client: Client,
) -> list[Any]:
    """Select exactly the three existing dataset examples."""

    examples_by_case = {}

    for example in client.list_examples(
        dataset_name=DATASET_NAME
    ):
        case_id = get_case_id(example)

        if case_id not in SELECTED_EXECUTIONS:
            continue

        if case_id in examples_by_case:
            raise RuntimeError(
                f"Duplicate dataset examples found for {case_id}."
            )

        examples_by_case[case_id] = example

    missing = set(SELECTED_EXECUTIONS) - set(examples_by_case)

    if missing:
        raise RuntimeError(
            "Missing dataset examples for: "
            + ", ".join(sorted(missing))
        )

    return [
        examples_by_case[case_id]
        for case_id in SELECTED_EXECUTIONS
    ]


def make_judge_evaluator(
    metric_name: str,
    score_field: str,
):
    def evaluator(
        inputs: dict,
        outputs: dict,
        reference_outputs: dict,
    ) -> dict:
        judge = outputs["llm_judge_evaluation"]
        scores = judge.get("scores", {})

        value = judge.get(score_field)

        if value is None:
            value = scores.get(score_field)

        if value is None:
            raise ValueError(
                f"Missing judge score: {score_field}"
            )

        return {
            "key": metric_name,
            "score": float(value) / 100.0,
            "comment": (
                f"Saved LLM judge score: {value}/100"
            ),
        }

    evaluator.__name__ = metric_name
    return evaluator


def deterministic_success(
    inputs: dict,
    outputs: dict,
    reference_outputs: dict,
) -> dict:
    evaluation = outputs["deterministic_evaluation"]
    summary = evaluation["summary"]

    return {
        "key": "deterministic_success",
        "score": bool(summary["success"]),
        "comment": (
            f"{summary['passed']} passed, "
            f"{summary['failed']} failed, "
            f"{summary['skipped']} skipped."
        ),
    }


def main() -> None:
    configure_langsmith()

    client = Client()

    saved_results = load_saved_results()

    examples = select_dataset_examples(client)

    # The target returns existing results.
    # It does NOT execute the DevOps agent.
    def saved_execution_target(inputs: dict) -> dict:
        case_id = inputs.get("case_id")

        if case_id not in saved_results:
            raise ValueError(
                f"No saved execution available for {case_id}"
            )

        return saved_results[case_id]

    evaluators = [
        make_judge_evaluator(
            "llm_judge_overall",
            "overall_score",
        ),
        *[
            make_judge_evaluator(
                f"llm_judge_{dimension}",
                dimension,
            )
            for dimension in JUDGE_DIMENSIONS
        ],
        deterministic_success,
    ]

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

    experiment_name = (
        f"devops-agent-saved-executions-{timestamp}"
    )

    print(f"Dataset: {DATASET_NAME}")
    print(f"Experiment: {experiment_name}")
    print(f"Selected saved executions: {len(saved_results)}")
    print("DevOps agent execution: disabled")
    print("LLM judge execution: disabled")
    print("Using existing deterministic and judge results.")

    results = client.evaluate(
        saved_execution_target,
        data=examples,
        evaluators=evaluators,
        experiment_prefix=experiment_name,
        description=(
            "Evaluation of three previously saved DevOps Assistant "
            "executions using their existing deterministic checks "
            "and LLM judge results. No agent execution or judge "
            "inference is performed."
        ),
        metadata={
            "source": "saved_executions",
            "case_ids": list(SELECTED_EXECUTIONS),
        },
        max_concurrency=1,
        num_repetitions=1,
    )

    print("\nLangSmith experiment created.")
    print(f"Experiment: {results.experiment_name}")
    print(f"Dataset: {DATASET_NAME}")
    print(f"Expected runs: {len(saved_results)}")


if __name__ == "__main__":
    main()
