import asyncio

from devops_agent.agent.subagents.prometheus_agent import (
    create_prometheus_agent,
)


async def main():
    agent = await create_prometheus_agent()

    result = await agent.ainvoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Investigate whether the Prometheus targets are healthy. "
                         "The Prometheus data source UID is PBFA97CFB590B2093. "
                          "Use the available metrics to determine their status."
                    ),
                }
            ]
        }
    )

    print(result["messages"][-1].content)


if __name__ == "__main__":
    asyncio.run(main())