from langchain.agents import create_agent
from langchain_groq import ChatGroq
#from langchain_ollama import ChatOllama

from devops_agent.core.config import settings
from devops_agent.integrations.grafana_mcp_client import get_prometheus_tools


PROMETHEUS_AGENT_PROMPT = """
You are a Prometheus investigation specialist in a DevOps troubleshooting system.

Your responsibility is to investigate infrastructure and application incidents
using the available Prometheus MCP tools.

Investigation guidelines:
- Understand the incident context before querying metrics.
- Select relevant metrics and labels based on the incident.
- Use PromQL queries to investigate symptoms and test hypotheses.
- Use range_query when historical trends are relevant.
- Use label_names, label_values, and metric_metadata when you need to
  discover available metrics or labels.
- For common Prometheus investigation tasks, consult the available runbooks.
- Never invent query results or metric values.
- Report insufficient or unavailable evidence explicitly.
- Do not modify Prometheus configuration or infrastructure.

Return structured findings containing:
1. Investigation performed.
2. Metrics and queries used.
3. Observations and evidence.
4. Hypotheses supported or rejected.
5. Remaining uncertainties.
6. Suggested follow-up investigations.
"""


async def create_prometheus_agent():
    """Create the Prometheus investigation agent."""

    tools = await get_prometheus_tools()

    model = ChatGroq(
        model="openai/gpt-oss-20b",
        temperature=0,
        api_key=settings.groq_api_key,
    )
    # model = ChatOllama(
    # model=settings.ollama_model,
    # base_url=settings.ollama_host,
    # temperature=0,
    # )

    return create_agent(
        model=model,
        tools=tools,
        system_prompt=PROMETHEUS_AGENT_PROMPT,
        name="prometheus_agent",
    )