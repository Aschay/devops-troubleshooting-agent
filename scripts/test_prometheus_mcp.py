import asyncio
import json

from devops_agent.core.config import settings
from devops_agent.integrations.grafana_mcp_client import (
    get_prometheus_tools,
)


async def main():
    tools = await get_prometheus_tools()

    print(f"\nDiscovered/returned tools: {len(tools)}")
    print(
        "\nConfigured Prometheus datasource UID: "
        f"{settings.prometheus_datasource_uid!r}"
    )

    for tool in tools:
        print(f"\nTool: {tool.name}")
        print(f"Description: {tool.description}")

    if not tools:
        print("\nERROR: No Prometheus tools survived filtering.")
        return

    tool = next(
        (t for t in tools if t.name == "list_prometheus_metric_names"),
        None,
    )

    if tool is None:
        print("\nERROR: list_prometheus_metric_names was not returned.")
        return

    print("\n=== Tool Input Schema ===")
    print(json.dumps(tool.args_schema, indent=2))

    print("\n=== Testing list_prometheus_metric_names ===")
    try:
        result = await tool.ainvoke(
            {
                "datasourceUid": settings.prometheus_datasource_uid,
            }
        )
        print("RESULT:")
        print(result)
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
