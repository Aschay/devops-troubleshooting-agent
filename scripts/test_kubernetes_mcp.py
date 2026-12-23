import asyncio

from devops_agent.integrations.k8s_mcp_client import (
    get_kubernetes_tools,
)


async def main():
    tools = await get_kubernetes_tools()

    print(f"\nDiscovered/returned tools: {len(tools)}")

    for tool in tools:
        print(f"\nTool: {tool.name}")
        print(f"Description: {tool.description}")

    if not tools:
        print("\nERROR: No Kubernetes tools survived filtering.")
        return

    # Test one read-only operation.
    tool = next(
        (t for t in tools if t.name == "pods_list_in_namespace"),
        None,
    )

    if tool is None:
        print("\nERROR: pods_list_in_namespace was not returned.")
        return

    print("\nTesting pods_list_in_namespace...")
    try:
        result = await tool.ainvoke(
            {
                "namespace": "agent-test",
            }
        )
        print("SUCCESS:")
        print(result)
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
