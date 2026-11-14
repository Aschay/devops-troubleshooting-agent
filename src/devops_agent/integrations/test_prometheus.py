import asyncio

from devops_agent.integrations.prometheus_mcp_client import get_prometheus_tools


async def main() -> None:
    tools = await get_prometheus_tools()

    print("Available Prometheus MCP tools:")
    for tool in tools:
        print(f"- {tool.name}: {tool.description}")

    query_tool = next(tool for tool in tools if tool.name == "query")

    result = await query_tool.ainvoke({"query": "up"})

    print("\nQuery result:")
    print(result)


if __name__ == "__main__":
    asyncio.run(main())