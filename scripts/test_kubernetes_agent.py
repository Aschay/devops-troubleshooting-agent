import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

import argparse
import asyncio
import json
import logging
from typing import Any

from devops_agent.agent.subagents.kubernetes_agent import (
    create_kubernetes_agent,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


def print_message(message: Any) -> None:
    """Print specialist output and tool calls."""

    message_type = type(message).__name__

    print(f"\n--- {message_type} ---")

    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        for call in tool_calls:
            print(f"Tool: {call.get('name')}")
            print(
                "Arguments:",
                json.dumps(call.get("args", {}), indent=2, default=str),
            )

    content = getattr(message, "content", None)
    if content:
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    print(block.get("text", ""))
        else:
            print(content)


async def main(namespace: str, pod_name: str) -> None:
    print("Creating Kubernetes specialist...")
    agent = await create_kubernetes_agent()

    task = """
Investigate this Kubernetes alert using the available read-only tools.

Alert:
- alertname: KubeContainerWaiting
- namespace: agent-test
- pod: image-pull-test320
- container: test
- reason: ImagePullBackOff
- severity: critical
- instance: 10.1.1.47:8443
- job: kube-state-metrics
- prometheus: monitoring/k8s
- uid: eed32f28-1487-4142-9a3b-a319d0aa6528
- timestamp: 2026-12-08T15:24:11.215Z

Determine the current Pod state and investigate the reported image pull failure.

Use only relevant Kubernetes evidence. Do not assume the alert still
reflects the current state.

Remain strictly read-only. Do not perform remediation.

Distinguish observed evidence from hypotheses.
"""

    print(f"\nInvestigating Pod {namespace}/{pod_name}...\n")

    response = await agent.ainvoke(
        {
            "messages": [
                {"role": "user", "content": task}
            ]
        }
    )

    for message in response.get("messages", []):
        print_message(message)

    print("\n--- Investigation finished ---")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run the Kubernetes specialist independently."
    )
    parser.add_argument("--namespace", default="agent-test")
    parser.add_argument("--pod", required=True)

    args = parser.parse_args()

    try:
        asyncio.run(main(args.namespace, args.pod))
    except KeyboardInterrupt:
        print("\nInvestigation interrupted.")
    except Exception:
        logging.exception("Kubernetes specialist execution failed")
        raise
