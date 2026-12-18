
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from langsmith import Client, aevaluate

from devops_agent.core.config import settings
from scripts.evaluation.agent_target import agent_target
from tests.evaluation.test_evaluators import (
    evaluate_final_report,
    evaluate_specialist_failures,
    evaluate_specialist_selection,
)
from tests.evaluation.test_llm_judge import evaluate_investigation_quality


ROOT = Path(__file__).resolve().parents[2]
CASES_FILE = ROOT / "tests" / "evaluation" / "cases.jsonl"
DATASET_NAME = "devops-agent-evaluation"


def load_cases() -> list[dict]:
    cases = []

    with CASES_FILE.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue

            case = json.loads(line)

            cases.append(
                {
                    "inputs": {
                        "case_id": case["case_id"],
                        "payload": case["payload"],
                    },
                    "outputs": {
                        "required_specialists": case.get(
                            "required_specialists", []
                        ),
                        "not_expected_specialists": case.get(
                            "not_expected_specialists", []
                        ),
                        "expected_failed_specialists": case.get(
                            "expected_failed_specialists", []
                        ),
                    },
                }
            )

    if not cases:
        raise ValueError(f"No evaluation cases found in {CASES_FILE}")

    return cases


def get_or_create_dataset(client: Client, cases: list[dict]):
    datasets = list(client.list_datasets(dataset_name=DATASET_NAME))

    if datasets:
        dataset = datasets[0]
    else:
        dataset = client.create_dataset(
            dataset_name=DATASET_NAME,
            description="Representative Alertmanager cases for DevOps agent evaluation.",
        )

    existing_case_ids = {
        example.inputs.get("case_id")
        for example in client.list_examples(dataset_id=dataset.id)
    }

    new_cases = [
        case for case in cases
        if case["inputs"]["case_id"] not in existing_case_ids
    ]

    if new_cases:
        client.create_examples(
            dataset_id=dataset.id,
            inputs=[case["inputs"] for case in new_cases],
            outputs=[case["outputs"] for case in new_cases],
        )

    return dataset


def specialist_selection_evaluator(run, example) -> dict:
    return evaluate_specialist_selection(
        outputs=run.outputs or {},
        reference=example.outputs or {},
    )


def final_report_evaluator(run, example) -> dict:
    return evaluate_final_report(
        outputs=run.outputs or {},
        reference=example.outputs or {},
    )


def specialist_failure_evaluator(run, example) -> dict:
    return evaluate_specialist_failures(
        outputs=run.outputs or {},
        reference=example.outputs or {},
    )


async def investigation_quality_evaluator(run, example) -> dict:
    return await evaluate_investigation_quality(run, example)


async def main() -> None:
    if not settings.langsmith_api_key:
        raise RuntimeError("LANGSMITH_API_KEY is not configured.")

    if not settings.langsmith_tracing:
        raise RuntimeError(
            "Enable LANGSMITH_TRACING in your environment before evaluation."
        )

    if not settings.cohere_api_key:
        raise RuntimeError("COHERE_API_KEY is not configured.")

    client = Client()
    cases = load_cases()
    dataset = get_or_create_dataset(client, cases)

    print(f"Dataset: {DATASET_NAME}")
    print(f"Cases loaded: {len(cases)}")
    print("Starting evaluation...")

    results = await aevaluate(
        agent_target,
        data=dataset.name,
        evaluators=[
            specialist_selection_evaluator,
            final_report_evaluator,
            specialist_failure_evaluator,
            investigation_quality_evaluator,
        ],
        experiment_prefix="devops-agent-step-7-llm-judge",
        client=client,
        max_concurrency=1,
    )

    print("Evaluation completed.")
    print(results)


if __name__ == "__main__":
    asyncio.run(main())
