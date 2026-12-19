
from fastmcp import Client
from langchain.mcp import MCPAdapter
from langchain_core.tools import BaseTool

from devops_agent.core.config import settings


KUBERNETES_TOOL_NAMES = {
    "api_resources_list",
    "events_list",
    "namespaces_list",
    "pods_get",
    "pods_list",
    "pods_list_in_namespace",
    "pods_log",
    "resources_get",
    "resources_list",
}


async def get_kubernetes_tools() -> list[BaseTool]:
    """Connect to Kubernetes MCP and return permitted investigation tools."""

    client = Client(settings.kubernetes_mcp_url)
    adapter = MCPAdapter(client)

    async with adapter:
        tools = await adapter.list_tools()

    selected = [
        tool
        for tool in tools
        if tool.name in KUBERNETES_TOOL_NAMES
    ]
    if not selected:
        raise RuntimeError("Kubernetes MCP returned none of the expected tools")
    return selected