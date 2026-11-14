from langchain.mcp import MCPAdapter

from devops_agent.core.config import settings


async def get_prometheus_tools():
    """Connect to Prometheus MCP and return its LangChain tools."""
    async with MCPAdapter(settings.prometheus_mcp_url) as adapter:
        return await adapter.list_tools()