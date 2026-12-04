import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Iterator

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


logger = logging.getLogger(__name__)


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

Specialist failures:
- A specialist tool may return a structured result with status "failed".
- Treat a failed specialist as an unavailable evidence source, not as a finding.
- Do not abandon the entire investigation because one specialist fails.
- Continue with other relevant specialists when useful.
- Do not invoke a specialist again if its result indicates it has failed.
- Never invent evidence to compensate for unavailable specialist evidence.
- Clearly identify unavailable specialists and their reported failure in the
  final report.
- Do not claim that a failed specialist found no problems.
- If remaining evidence is insufficient, state that the root cause is undetermined.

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
Identify specialists that were unavailable because of failures.

### Remaining uncertainties
Include important unanswered questions, including evidence unavailable because
a specialist failed. Omit if none.

### Recommended checks
Include specific read-only verification steps. Omit if none.

Reporting:
- Keep the report concise and suitable for Telegram.
- Do not use tables or repeat evidence.
- Do not invent impact, causes, or confidence.
- Do not list unsupported alternatives.
"""


@dataclass
class SpecialistExecutionState:
    """Failure and execution results scoped to one investigation."""

    failed_specialists: set[str] = field(default_factory=set)
    specialist_failures: dict[str, dict[str, str]] = field(
        default_factory=dict
    )


_specialist_state: ContextVar[SpecialistExecutionState | None] = ContextVar(
    "specialist_execution_state",
    default=None,
)


@contextmanager
def specialist_execution_context() -> Iterator[SpecialistExecutionState]:
    """Create isolated specialist state for one investigation."""

    state = SpecialistExecutionState()
    token = _specialist_state.set(state)

    try:
        yield state
    finally:
        _specialist_state.reset(token)


def _extract_agent_response(response: dict[str, Any]) -> str:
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


def _failure_result(
    specialist: str,
    error_type: str,
    message: str = "Specialist execution failed. See application logs for details.",
) -> str:
    """Build a structured failure result for the coordinator."""

    state = _specialist_state.get()

    if state is not None:
        state.failed_specialists.add(specialist)
        state.specialist_failures[specialist] = {
            "error_type": error_type,
            "message": message,
        }

    return json.dumps(
        {
            "specialist": specialist,
            "status": "failed",
            "evidence": None,
            "error": {
                "type": error_type,
                "message": message,
            },
        }
    )


async def _run_specialist(
    name: str,
    agent: Any | None,
    incident: str,
    initialization_error: Exception | None = None,
) -> str:
    """Run one specialist without propagating its execution failure."""

    state = _specialist_state.get()

    if state is not None and name in state.failed_specialists:
        return json.dumps(
            {
                "specialist": name,
                "status": "skipped",
                "evidence": None,
                "error": {
                    "type": "PreviouslyFailed",
                    "message": (
                        "This specialist already failed during this "
                        "investigation and will not be invoked again."
                    ),
                },
            }
        )

    if initialization_error is not None:
        logger.error(
            "%s specialist was unavailable during initialization",
            name,
            exc_info=(
                type(initialization_error),
                initialization_error,
                initialization_error.__traceback__,
            ),
        )
        return _failure_result(
            name,
            type(initialization_error).__name__,
        )

    if agent is None:
        logger.error("%s specialist agent is unavailable", name)
        return _failure_result(name, "AgentUnavailable")

    try:
        response = await agent.ainvoke(
            {
                "messages": [
                    {"role": "user", "content": incident}
                ]
            }
        )

        return json.dumps(
            {
                "specialist": name,
                "status": "success",
                "evidence": _extract_agent_response(response),
                "error": None,
            },
            default=str,
        )

    except Exception as exc:
        logger.exception("%s specialist execution failed", name)

        return _failure_result(
            name,
            type(exc).__name__,
        )


async def _initialize_specialist(name: str, factory):
    """Initialize a specialist without preventing coordinator startup."""

    try:
        return await factory(), None
    except Exception as exc:
        logger.exception("%s specialist initialization failed", name)
        return None, exc


async def create_coordinator_agent(checkpointer):
    """Create the coordinator and its specialist investigation tools."""

    prometheus_agent, prometheus_error = await _initialize_specialist(
        "Prometheus",
        create_prometheus_agent,
    )
    loki_agent, loki_error = await _initialize_specialist(
        "Loki",
        create_loki_agent,
    )
    kubernetes_agent, kubernetes_error = await _initialize_specialist(
        "Kubernetes",
        create_kubernetes_agent,
    )

    @tool
    async def investigate_prometheus(incident: str) -> str:
        """Investigate relevant metrics and performance trends."""
        return await _run_specialist(
            "Prometheus",
            prometheus_agent,
            incident,
            prometheus_error,
        )

    @tool
    async def investigate_loki(incident: str) -> str:
        """Investigate relevant application and infrastructure logs."""
        return await _run_specialist(
            "Loki",
            loki_agent,
            incident,
            loki_error,
        )

    @tool
    async def investigate_kubernetes(incident: str) -> str:
        """Investigate relevant Kubernetes resources and events."""
        return await _run_specialist(
            "Kubernetes",
            kubernetes_agent,
            incident,
            kubernetes_error,
        )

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