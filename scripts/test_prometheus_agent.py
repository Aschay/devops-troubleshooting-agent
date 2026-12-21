
import asyncio
import json
from datetime import datetime, timezone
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

        if case["case_id"] == "prometheus_high_cpu_throttling":
            return case["payload"]

    raise ValueError(
        "Evaluation case 'prometheus_high_cpu_throttling' not found."
    )


async def main():
    agent = await create_prometheus_agent()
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

    print("\n=== Full Agent Message History ===")

    for index, message in enumerate(messages):
        print(f"\n--- Message {index + 1} ---")
        print(f"Type: {type(message).__name__}")
        print(f"Role: {getattr(message, 'type', None)}")

        tool_calls = getattr(message, "tool_calls", None)

        if tool_calls:
            print("Tool calls:")
            print(json.dumps(
                tool_calls,
                indent=2,
                default=str,
            ))

        tool_call_id = getattr(message, "tool_call_id", None)
        if tool_call_id:
            print(f"Tool call ID: {tool_call_id}")

        tool_name = getattr(message, "name", None)
        if tool_name:
            print(f"Tool name: {tool_name}")

        print("Content:")
        print(message.content)

    print("\n=== Final Investigation Report ===")
    print(messages[-1].content)


if __name__ == "__main__":
    asyncio.run(main())
