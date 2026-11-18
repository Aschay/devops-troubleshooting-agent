import asyncio

from devops_agent.integrations.grafana_mcp_client import (
    get_prometheus_tools,
    get_loki_tools,
)


async def main():
    print("\n=== Prometheus MCP Tools ===")
    prometheus_tools = await get_prometheus_tools()

    for tool in prometheus_tools:
        print(f"- {tool.name}: {tool.description}")

    print(f"Total: {len(prometheus_tools)}")

    print("\n=== Loki MCP Tools ===")
    loki_tools = await get_loki_tools()

    for tool in loki_tools:
        print(f"- {tool.name}: {tool.description}")

    print(f"Total: {len(loki_tools)}")


if __name__ == "__main__":
    asyncio.run(main())