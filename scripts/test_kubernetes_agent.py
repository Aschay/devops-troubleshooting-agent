
import asyncio
import json

from devops_agent.agent.subagents.kubernetes_agent import (
    create_kubernetes_agent,
)
from tests.evaluation.test_llm_judge import (
    evaluate_investigation_quality,
)


async def main():
    agent = await create_kubernetes_agent()

    payload = {
        "receiver": "DevOpsAgent",
        "status": "firing",
        "groupKey": "evaluation-kubernetes",
        "alerts": [
            {
                "status": "firing",
                "fingerprint": "eval-kubernetes-001",
                "labels": {
                    "alertname": "KubeContainerWaiting",
                    "severity": "critical",
                    "namespace": "agent-test",
                    "pod": "image-pull-test320",
                    "container": "test",
                    "reason": "ImagePullBackOff",
                },
                "annotations": {
                    "summary": (
                        "Container is waiting because its image "
                        "cannot be pulled."
                    )
                },
                "startsAt": "2026-12-18T13:58:08.907Z",
                "endsAt": "0001-01-01T00:00:00Z",
                "generatorURL": "http://prometheus.example/graph",
            }
        ],
    }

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
    report = messages[-1].content

    tool_calls = []
    tool_results = []

    for message in messages:
        for call in getattr(message, "tool_calls", []):
            tool_calls.append({
                "specialist": "Kubernetes",
                "tool": call.get("name"),
                "args": call.get("args", {}),
            })

        if message.type == "tool":
            tool_results.append({
                "tool": getattr(message, "name", None),
                "content": message.content,
            })

    class EvaluationRun:
        outputs = {
            "report": report,
            "tool_calls": tool_calls,
            "tool_results": tool_results,
            "specialist_failures": [],
        }

    class EvaluationExample:
        inputs = {"payload": payload}
        outputs = {
            "required_specialists": ["Kubernetes"],
            "not_expected_specialists": ["Prometheus", "Loki"],
        }

    print("\n=== Kubernetes Investigation ===")
    print(report)

    print("\n=== LLM Judge ===")
    result = await evaluate_investigation_quality(
        EvaluationRun(),
        EvaluationExample(),
    )

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(main())
