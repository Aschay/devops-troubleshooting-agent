
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from devops_agent.agent.subagents.kubernetes_agent import (
    create_kubernetes_agent,
)


def load_payload():
    cases_file = (
        Path(__file__).resolve().parents[1]
        / "tests"
        / "evaluation"
        / "cases.jsonl"
    )

    content = cases_file.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    position = 0

    while position < len(content):
        while position < len(content) and content[position].isspace():
            position += 1

        if position >= len(content):
            break

        if content.startswith("//", position):
            newline = content.find("\n", position)
            position = len(content) if newline == -1 else newline + 1
            continue

        case, position = decoder.raw_decode(content, position)

        if case["case_id"] == "kubernetes_image_pull_failure":
            return case["payload"]

    raise ValueError(
        "Evaluation case 'kubernetes_image_pull_failure' not found."
    )


async def main():
    agent = await create_kubernetes_agent()
    payload = load_payload()

    payload["alerts"][0]["startsAt"] = (
        datetime.now(timezone.utc).isoformat()
    )

    specialist_incident = (
        "Investigate this Alertmanager notification:\n\n"
        f"{json.dumps(payload, indent=2)}"
    )

    response = await agent.ainvoke({
        "messages": [
            {"role": "user", "content": specialist_incident}
        ]
    })

    messages = response["messages"]

    tool_calls = []
    tool_results = []

    for message in messages:
        for tool_call in getattr(message, "tool_calls", []) or []:
            tool_calls.append({
                "tool": tool_call.get("name"),
                "args": tool_call.get("args"),
            })

        if getattr(message, "type", None) == "tool":
            tool_results.append({
                "tool": getattr(message, "name", None),
                "content": message.content,
            })

    print("\n=== Kubernetes Tool Calls ===")
    print(json.dumps(tool_calls, indent=2, default=str))

    print("\n=== Kubernetes Tool Results ===")
    print(json.dumps(tool_results, indent=2, default=str))

    print("\n=== Final Investigation Report ===")
    print(messages[-1].content)


if __name__ == "__main__":
    asyncio.run(main())
