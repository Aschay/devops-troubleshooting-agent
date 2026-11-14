
from devops_agent.integrations.kubernetes_client import get_core_v1_api

async def collect_kubernetes_evidence(namespace: str) -> list[dict]:
    """Collect pod information from a Kubernetes namespace."""

    async with get_core_v1_api() as v1:
        pods = await v1.list_namespaced_pod(namespace=namespace)

        evidence = []

        for pod in pods.items:
            evidence.append({
                "name": pod.metadata.name,
                "namespace": pod.metadata.namespace,
                "phase": pod.status.phase,
                "node": pod.spec.node_name,
                "pod_ip": pod.status.pod_ip,
                "container_statuses": [
                    {
                        "name": container.name,
                        "ready": container.ready,
                        "restart_count": container.restart_count,
                        # Convert the Kubernetes model object into JSON-compatible Python data.
                        "state": v1.api_client.sanitize_for_serialization(
                            container.state
                        ),
                    }
                    for container in (pod.status.container_statuses or [])
                ],
            })

    return evidence
