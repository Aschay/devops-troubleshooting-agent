import asyncio
import json
from pathlib import Path

from devops_agent.agent.subagents.prometheus_agent import (
    create_prometheus_agent,
)


def load_payload():
    cases_file = (
        Path(__file__).resolve().parents[1]
        / "tests"
        / "evaluation"
        / "cases.jsonl"
    )

    with cases_file.open(encoding="utf-8") as file:
        for line in file:
            case = json.loads(line)

            if case["case_id"] == "prometheus_api_error_budget_burn":
                return case["payload"]

    raise ValueError(
        "Evaluation case 'prometheus_api_error_budget_burn' not found"
    )


async def main():
    agent = await create_prometheus_agent()
    payload = load_payload()

    specialist_incident = (
        "Investigate this Alertmanager notification:\n\n"
        f"{json.dumps(payload, indent=2)}"
    )

    response = await agent.ainvoke({
        "messages": [
            {
                "role": "user",
                "content": specialist_incident,
            }
        ]
    })

    messages = response["messages"]

    tool_calls = []
    tool_results = []

    for message in messages:
        for call in getattr(message, "tool_calls", []):
            tool_calls.append({
                "tool": call.get("name"),
                "args": call.get("args", {}),
            })

        if message.type == "tool":
            tool_results.append({
                "tool": getattr(message, "name", None),
                "content": message.content,
            })

    print("\n=== Prometheus Tool Calls ===")
    print(json.dumps(tool_calls, indent=2, default=str))

    print("\n=== Prometheus Tool Results ===")
    print(json.dumps(tool_results, indent=2, default=str))

    print("\n=== Final Investigation Report ===")
    print(messages[-1].content)


if __name__ == "__main__":
    asyncio.run(main())