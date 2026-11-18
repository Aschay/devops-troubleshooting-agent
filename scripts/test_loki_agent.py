
import asyncio

from devops_agent.agent.subagents.loki_agent import (
    create_loki_agent,
)


async def main():
    agent = await create_loki_agent()

    result = await agent.ainvoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Investigate recent errors in the devops-agent namespace. "
                        "Use Loki to identify error messages, affected pods, "
                        "and any recurring problems. "
                        "The Loki data source UID is P8E80F9AEF21F6940."
                    ),
                }
            ]
        }
    )

    print(result["messages"][-1].content)


if __name__ == "__main__":
    asyncio.run(main())
