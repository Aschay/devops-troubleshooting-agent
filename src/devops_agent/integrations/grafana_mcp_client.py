
from fastmcp import Client
from langchain.mcp import MCPAdapter
from langchain_core.tools import BaseTool

from devops_agent.core.config import settings


PROMETHEUS_TOOL_NAMES = {
    "query_prometheus",
    "query_prometheus_histogram",
    "list_prometheus_metric_names",
    "list_prometheus_metric_metadata",
    "list_prometheus_label_names",
    "list_prometheus_label_values",
}

LOKI_TOOL_NAMES = {
    "query_loki_logs",
    "query_loki_patterns",
    "query_loki_stats",
    "analyze_loki_labels",
    "list_loki_label_names",
    "list_loki_label_values",
}


async def _get_grafana_tools(allowed_tools: set[str]) -> list[BaseTool]:
    """Connect to Grafana MCP and return the requested tools."""
    client = Client(
        settings.grafana_mcp_url,
        auth=settings.grafana_mcp_server_token,
    )

    adapter = MCPAdapter(client)

    async with adapter:
        tools = await adapter.list_tools()

    selected = [tool for tool in tools if tool.name in allowed_tools]
    if not selected:
        raise RuntimeError("Grafana MCP returned none of the expected tools")
    return selected


async def get_prometheus_tools() -> list[BaseTool]:
    """Return Prometheus tools from Grafana MCP."""
    return await _get_grafana_tools(PROMETHEUS_TOOL_NAMES)


async def get_loki_tools() -> list[BaseTool]:
    """Return Loki tools from Grafana MCP."""
    return await _get_grafana_tools(LOKI_TOOL_NAMES)
