
import httpx

from devops_agent.core.config import settings


async def query_prometheus(promql: str) -> dict:
    """Execute an instant PromQL query against Prometheus."""

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            f"{settings.prometheus_url}/api/v1/query",
            params={"query": promql},
        )

        response.raise_for_status()
        result = response.json()

    if result["status"] != "success":
        raise RuntimeError(f"Prometheus query failed: {result}")

    return result["data"]
