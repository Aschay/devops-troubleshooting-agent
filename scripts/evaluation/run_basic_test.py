
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from scripts.evaluation.agent_target import agent_target


ROOT = Path(__file__).resolve().parents[2]
CASES_FILE = ROOT / "tests" / "evaluation" / "cases.jsonl"


async def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: uv run python -m scripts.evaluation.run_basic_test <case_id>"
        )

    case_id = sys.argv[1]

    with CASES_FILE.open(encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue

            case = json.loads(line)

            if case["case_id"] != case_id:
                continue

            result = await agent_target(
                {
                    "case_id": case["case_id"],
                    "description": case.get("description"),
                    "payload": case["payload"],
                    "required_specialists": case.get(
                        "required_specialists", []
                    ),
                    "not_expected_specialists": case.get(
                        "not_expected_specialists", []
                    ),
                }
            )

            print(
                json.dumps(
                    result,
                    indent=2,
                    ensure_ascii=False,
                    default=str,
                )
            )
            return

    raise ValueError(f"Evaluation case not found: {case_id}")


if __name__ == "__main__":
    asyncio.run(main())
