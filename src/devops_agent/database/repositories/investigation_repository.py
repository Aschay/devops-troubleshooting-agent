
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from devops_agent.database.models import (
    Investigation,
    InvestigationIncident,
)


class InvestigationRepository:

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_investigation(
        self,
        incident_ids: list[UUID],
        thread_id: str,
    ) -> Investigation:
        investigation = Investigation(
            thread_id=thread_id,
            status="running",
        )

        self.session.add(investigation)
        await self.session.flush()

        self.session.add_all(
            [
                InvestigationIncident(
                    investigation_id=investigation.id,
                    incident_id=incident_id,
                )
                for incident_id in incident_ids
            ]
        )

        return investigation

    async def complete_investigation(
        self,
        thread_id: str,
        report: str,
        evidence: dict[str, Any] | None = None,
        specialist_failures: dict[str, Any] | None = None,
    ) -> None:
        await self.session.execute(
            update(Investigation)
            .where(
                Investigation.thread_id == thread_id,
                Investigation.status == "running",
            )
            .values(
                status="completed",
                report=report,
                evidence=evidence,
                specialist_failures=specialist_failures,
                completed_at=datetime.now(timezone.utc),
                error=None,
            )
        )

    async def fail_investigation(
        self,
        thread_id: str,
        error: str | None = None,
        specialist_failures: dict[str, Any] | None = None,
    ) -> None:
        await self.session.execute(
            update(Investigation)
            .where(
                Investigation.thread_id == thread_id,
                Investigation.status == "running",
            )
            .values(
                status="failed",
                error=error,
                specialist_failures=specialist_failures,
                completed_at=datetime.now(timezone.utc),
            )
        )

    async def recover_stale_investigations(
        self,
        stale_after_minutes: int = 30,
    ) -> list[str]:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(minutes=stale_after_minutes)

        result = await self.session.execute(
            update(Investigation)
            .where(
                Investigation.status == "running",
                Investigation.started_at < cutoff,
            )
            .values(
                status="failed",
                error="Investigation marked stale during startup recovery.",
                completed_at=now,
            )
            .returning(Investigation.thread_id)
        )

        return list(result.scalars().all())
