from datetime import datetime, timedelta, timezone

from devops_agent.integrations.loki_client import query_loki


async def collect_loki_logs(namespace: str) -> list[dict]:
    """Collect Loki logs for the incident namespace."""

    # Query logs from the last 5 minutes.
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=5)

    # Collect all log levels from the incident namespace.
    logql = f'{{namespace="{namespace}"}}'

    return await query_loki(
        logql=logql,
        start=start.isoformat(),
        end=end.isoformat(),
    )