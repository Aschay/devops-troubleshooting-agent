import httpx

from devops_agent.core.config import settings


async def query_loki(
    logql: str,
    start: str,
    end: str,
    limit: int = 100,
) -> list[dict]:
    """Execute an asynchronous LogQL range query against Loki."""

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            f"{settings.loki_url}/loki/api/v1/query_range",
            params={
                "query": logql,
                "start": start,
                "end": end,
                "limit": limit,
                "direction": "backward",
            },
        )

        response.raise_for_status()
        result = response.json()

    if result["status"] != "success":
        raise RuntimeError(f"Loki query failed: {result}")

    return result["data"]["result"]