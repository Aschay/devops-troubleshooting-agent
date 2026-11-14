import asyncio
from datetime import datetime, timedelta, timezone

from devops_agent.integrations.loki_client import query_loki


async def main() -> None:
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=5)

    logs = await query_loki(
        logql='{namespace="devops-agent"}',
        start=start.isoformat(),
        end=end.isoformat(),
    )

    for stream in logs:
        for timestamp, message in stream["values"]:
            print(
                f"{stream['stream'].get('namespace', ''):<20} "
                f"{stream['stream'].get('pod', ''):<40} "
                f"{message}"
            )


if __name__ == "__main__":
    asyncio.run(main())