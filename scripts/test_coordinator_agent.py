
import asyncio

from devops_agent.agent.coordinator_agent import (
    create_coordinator_agent,
)


async def main():
    agent = await create_coordinator_agent()

    response = await agent.ainvoke({
        "messages": [
            {
                "role": "user",
                "content": (
                    "Investigate whether the Pods in the devops-agent "
                    "namespace are healthy. Check their Kubernetes status."
                ),
            }
        ]
    })

    print("\n--- Coordinator Findings ---\n")

    content = response["messages"][-1].content

    if isinstance(content, list):
        print("\n".join(
            block["text"]
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ))
    else:
        print(content)


if __name__ == "__main__":
    asyncio.run(main())
