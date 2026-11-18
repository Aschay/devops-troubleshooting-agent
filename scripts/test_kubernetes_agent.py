
import asyncio

from devops_agent.agent.subagents.kubernetes_agent import (
    create_kubernetes_agent,
)


async def main():
    agent = await create_kubernetes_agent()

    response = await agent.ainvoke({
        "messages": [
            {
                "role": "user",
                "content": (
                    "List the Pods in the devops-agent namespace. "
                    "Return only each Pod's name and current phase."
                ),
            }
        ]
    })

    print("\n--- Kubernetes Agent Findings ---\n")
    print(response["messages"][-1].content)


if __name__ == "__main__":
    asyncio.run(main())
