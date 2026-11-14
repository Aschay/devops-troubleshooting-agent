from langgraph.graph import END, START, StateGraph

from devops_agent.agent.state import InvestigationState
from devops_agent.services.kubernetes_service import collect_kubernetes_evidence
from devops_agent.services.prometheus_service import collect_prometheus_metrics
from devops_agent.services.loki_service import collect_loki_logs


def initialize_investigation(state: InvestigationState) -> dict:
    """Initialize the evidence fields for a new investigation."""
    return {
        "kubernetes_evidence": [],
        "metrics_evidence": [],
        "logs_evidence": [],
        "root_causes": [],
        "report": {},
    }


async def collect_kubernetes_node(state: InvestigationState) -> dict:
    namespace = state.get("incident", {}).get("namespace")

    if not namespace:
        return {"kubernetes_evidence": []}

    evidence = await collect_kubernetes_evidence(namespace)

    return {"kubernetes_evidence": evidence}


async def collect_metrics_node(state: InvestigationState) -> dict:
    namespace = state.get("incident", {}).get("namespace")

    if not namespace:
        return {"metrics_evidence": []}

    evidence = await collect_prometheus_metrics(namespace)

    return {"metrics_evidence": evidence}

async def collect_logs_node(state: InvestigationState) -> dict:
    """Collect Loki logs for the incident."""

    namespace = state.get("incident", {}).get("namespace")

    if not namespace:
        return {"logs_evidence": []}

    evidence = await collect_loki_logs(namespace)

    return {"logs_evidence": evidence}

def build_graph():
    builder = StateGraph(InvestigationState)

    builder.add_node("initialize", initialize_investigation)
    builder.add_node("collect_kubernetes", collect_kubernetes_node)
    builder.add_node("collect_metrics", collect_metrics_node)
    builder.add_node("collect_logs", collect_logs_node)

    builder.add_edge(START, "initialize")

    # Run Kubernetes and Prometheus collectors in parallel.
    builder.add_edge("initialize", "collect_kubernetes")
    builder.add_edge("initialize", "collect_metrics")

    # Wait for other two collectors before collecting logs.
    builder.add_edge(
        ["collect_kubernetes", "collect_metrics"],"collect_logs",)

    builder.add_edge("collect_logs", END)

    return builder.compile()

graph = build_graph()


