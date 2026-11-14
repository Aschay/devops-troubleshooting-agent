from langchain.tools import tool

from devops_agent.services.kubernetes_service import (
    collect_kubernetes_evidence,
)


@tool
async def get_pod_evidence(namespace: str) -> list[dict]:
    """Retrieve pod and container status evidence from a Kubernetes namespace."""

    return await collect_kubernetes_evidence(namespace)