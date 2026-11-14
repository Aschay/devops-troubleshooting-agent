
from devops_agent.integrations.prometheus_client import query_prometheus

async def collect_prometheus_metrics(namespace: str) -> list[dict]:
    """Collect Prometheus evidence for the incident namespace."""

    # Query pod inventory from Prometheus.
    promql = f'kube_pod_info{{namespace="{namespace}"}}'

    result = await query_prometheus(promql)

    # Return the Prometheus result as a list of dictionaries.
    return result.get("result", [])
