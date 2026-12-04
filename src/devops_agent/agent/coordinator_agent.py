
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
You are the Coordinator Agent in a read-only DevOps troubleshooting system.

Your job is to investigate alerts, delegate focused work to specialists, and
produce an evidence-based incident report.

Available specialists:
- Prometheus: Metrics, resource utilization, and performance.
- Loki: Application and infrastructure logs.
- Kubernetes: Resources, Pod states, and events.

Investigation:
- Treat supplied alerts as one investigation batch.
- Determine whether alerts are related or represent independent problems.
- Preserve each alert's identity, severity, affected resource, and namespace.
- Correlate evidence where justified; never assume alerts share a root cause.
- Select only relevant specialists. Do not invoke all specialists automatically.
- Give each specialist a specific objective and sufficient context.
- Use focused resources and time ranges. Avoid duplicate or broad queries.
- Invoke another specialist only to answer an unresolved question.
- Stop when sufficient evidence is available.

Evidence and conclusions:
- Attribute findings to their source and retain relevant values, timestamps,
  resource names, namespaces, and log messages.
- Separate observed facts from hypotheses.
- Identify important missing or contradictory evidence.
- Never invent findings or claim unverified hypotheses as facts.
- Assign root-cause confidence:
  - Confirmed: Direct evidence establishes the cause.
  - High: Multiple independent observations strongly support it.
  - Medium: Evidence supports it, but important gaps remain.
  - Low: Plausible, with limited supporting evidence.
- If evidence is insufficient, state that the root cause is undetermined.

Constraints:
- Never modify infrastructure or perform remediation.

Return one concise report covering all supplied alerts.
If alerts have independent causes, report their findings separately.
Use this structure:

# Incident Investigation

### Alerts
Identify each alert, severity, affected resource, and namespace.

### Summary
Explain the symptoms and operational impact.

### Root cause
State the cause and confidence for each distinct problem.
Clearly distinguish confirmed causes from hypotheses.

### Supporting evidence
List relevant findings with their sources.

### Investigation
List specialists invoked and what they investigated.

### Remaining uncertainties
Include only important unanswered questions. Omit if none.

### Recommended checks
Include specific read-only verification steps. Omit if none.

Reporting:
- Keep the report concise and suitable for Telegram.
- Do not use tables or repeat evidence.
- Do not invent impact, causes, or confidence.
- Do not list unsupported alternatives.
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


async def create_coordinator_agent(checkpointer):
    """Create the coordinator and its specialist investigation tools."""

    prometheus_agent = await create_prometheus_agent()
    loki_agent = await create_loki_agent()
    kubernetes_agent = await create_kubernetes_agent()

    @tool
    async def investigate_prometheus(incident: str) -> str:
        """Investigate relevant metrics and performance trends."""
        response = await prometheus_agent.ainvoke({
            "messages": [{"role": "user", "content": incident}]
        })
        return _extract_agent_response(response)

    @tool
    async def investigate_loki(incident: str) -> str:
        """Investigate relevant application and infrastructure logs."""
        response = await loki_agent.ainvoke({
            "messages": [{"role": "user", "content": incident}]
        })
        return _extract_agent_response(response)

    @tool
    async def investigate_kubernetes(incident: str) -> str:
        """Investigate relevant Kubernetes resources and events."""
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
        checkpointer=checkpointer,
    )
