
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from devops_agent.database.models import (
    IncidentAlert,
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
        alertmanager_payload: dict[str, Any],
    ) -> Investigation:
        investigation = Investigation(
            thread_id=thread_id,
            status="running",
            alertmanager_payload=alertmanager_payload,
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

    async def get_running_investigations(self) -> list[dict[str, Any]]:
        statement = (
            select(
                Investigation,
                InvestigationIncident.incident_id,
                IncidentAlert.fingerprint,
            )
            .outerjoin(
                InvestigationIncident,
                InvestigationIncident.investigation_id == Investigation.id,
            )
            .outerjoin(
                IncidentAlert,
                IncidentAlert.incident_id == InvestigationIncident.incident_id,
            )
            .where(Investigation.status == "running")
            .order_by(Investigation.started_at)
        )

        result = await self.session.execute(statement)

        investigations: dict[str, dict[str, Any]] = {}

        for investigation, incident_id, fingerprint in result:
            item = investigations.setdefault(
                investigation.thread_id,
                {
                    "investigation": investigation,
                    "incident_ids": set(),
                    "fingerprints": set(),
                },
            )

            if incident_id is not None:
                item["incident_ids"].add(incident_id)

            if fingerprint is not None:
                item["fingerprints"].add(fingerprint)

        return [
            {
                "investigation": item["investigation"],
                "incident_ids": list(item["incident_ids"]),
                "fingerprints": list(item["fingerprints"]),
            }
            for item in investigations.values()
        ]
    
    async def get_recovery_attempts(self, thread_id: str) -> int | None:
        statement = select(Investigation.recovery_attempts).where(
            Investigation.thread_id == thread_id,
            Investigation.status == "running",
        )

        result = await self.session.execute(statement)
        return result.scalar_one_or_none()
    
    async def get_recovery_attempts(self, thread_id: str) -> int | None:
        statement = select(Investigation.recovery_attempts).where(
            Investigation.thread_id == thread_id,
            Investigation.status == "running",
        )

        result = await self.session.execute(statement)
        return result.scalar_one_or_none()    

    async def increment_recovery_attempt(
        self,
        thread_id: str,
        max_attempts: int = 2,
    ) -> int | None:
        statement = (
            update(Investigation)
            .where(
                Investigation.thread_id == thread_id,
                Investigation.status == "running",
                Investigation.recovery_attempts < max_attempts,
            )
            .values(
                recovery_attempts=Investigation.recovery_attempts + 1,
            )
            .returning(Investigation.recovery_attempts)
        )

        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def fail_exhausted_recovery(
        self,
        thread_id: str,
        max_attempts: int = 2,
    ) -> bool:
        statement = (
            update(Investigation)
            .where(
                Investigation.thread_id == thread_id,
                Investigation.status == "running",
                Investigation.recovery_attempts >= max_attempts,
            )
            .values(
                status="failed",
                error="Maximum recovery attempts exhausted.",
                completed_at=datetime.now(timezone.utc),
            )
            .returning(Investigation.thread_id)
        )

        result = await self.session.execute(statement)
        return result.scalar_one_or_none() is not None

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
