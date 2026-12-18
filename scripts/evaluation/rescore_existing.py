
import asyncio

from langsmith import aevaluate_existing

from scripts.evaluation.run_evaluation import (
    specialist_selection_evaluator,
    final_report_evaluator,
    specialist_failure_evaluator,
)


async def main():
    results = await aevaluate_existing(
        "devops-agent-step-7-dd8fede2",
        evaluators=[
            specialist_selection_evaluator,
            final_report_evaluator,
            specialist_failure_evaluator,
        ],
        max_concurrency=1,
    )

    print("Re-evaluation completed.")
    print(results)


if __name__ == "__main__":
    asyncio.run(main())
