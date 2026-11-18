
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_groq import ChatGroq

from devops_agent.core.config import settings
from devops_agent.agent.subagents.prometheus_agent import (
    create_prometheus_agent,
)
from devops_agent.agent.subagents.loki_agent import (
    create_loki_agent,
)
from devops_agent.agent.subagents.kubernetes_agent import (
    create_kubernetes_agent,
)


COORDINATOR_PROMPT = """
You are the Coordinator Agent in a multi-agent DevOps troubleshooting system.

Your responsibility is to investigate infrastructure incidents by
delegating work to specialized agents and combining their findings.

Available specialists:

- Prometheus Agent:
  Investigates metrics, resource utilization, and performance trends.

- Loki Agent:
  Investigates application and infrastructure logs.

- Kubernetes Agent:
  Investigates Kubernetes resources, Pod states, events, and cluster conditions.

Investigation guidelines:

- Understand the incident before delegating.
- Select the specialists relevant to the incident.
- Provide each specialist with the incident context and specific investigation
  objectives.
- Use multiple specialists when the incident requires cross-domain evidence.
- Do not duplicate investigations unnecessarily.
- Never invent findings or assume evidence that was not returned.
- Correlate findings across specialists when possible.
- Clearly distinguish confirmed evidence from hypotheses.
- Do not perform remediation or modify infrastructure.

Return a structured incident report containing:

1. Incident summary.
2. Specialists invoked and investigations performed.
3. Findings and supporting evidence.
4. Correlated observations.
5. Hypotheses and their supporting evidence.
6. Remaining uncertainties.
7. Suggested follow-up investigations.
"""


def _extract_agent_response(response: dict) -> str:
    """Extract the final text response from a specialist agent."""

    content = response["messages"][-1].content

    if isinstance(content, list):
        return "\n".join(
            block["text"]
            for block in content
            if isinstance(block, dict)
            and block.get("type") == "text"
        )

    return str(content)


async def create_coordinator_agent():
    """Create the coordinator and its specialist investigation tools."""

    prometheus_agent = await create_prometheus_agent()
    loki_agent = await create_loki_agent()
    kubernetes_agent = await create_kubernetes_agent()

    @tool
    async def investigate_prometheus(incident: str) -> str:
        """Delegate metrics investigation to the Prometheus specialist."""
        response = await prometheus_agent.ainvoke({
            "messages": [{"role": "user", "content": incident}]
        })
        return _extract_agent_response(response)

    @tool
    async def investigate_loki(incident: str) -> str:
        """Delegate log investigation to the Loki specialist."""
        response = await loki_agent.ainvoke({
            "messages": [{"role": "user", "content": incident}]
        })
        return _extract_agent_response(response)

    @tool
    async def investigate_kubernetes(incident: str) -> str:
        """Delegate Kubernetes investigation to the Kubernetes specialist."""
        response = await kubernetes_agent.ainvoke({
            "messages": [{"role": "user", "content": incident}]
        })
        return _extract_agent_response(response)

    model = ChatGroq(
      model="openai/gpt-oss-20b",
      temperature=0,
      api_key=settings.groq_api_key,
    )

    return create_agent(
        model=model,
        tools=[
            investigate_prometheus,
            investigate_loki,
            investigate_kubernetes,
        ],
        system_prompt=COORDINATOR_PROMPT,
        name="coordinator_agent",
    )
