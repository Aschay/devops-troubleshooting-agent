
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from devops_agent.database.models import Incident, IncidentAlert


class IncidentRepository:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_alert_association(
        self,
        fingerprint: str,
    ) -> IncidentAlert | None:
        return await self.session.get(
            IncidentAlert,
            fingerprint,
        )

    async def get_alert_context(
        self,
        fingerprints: list[str],
    ) -> dict[str, dict[str, str]]:
        """Retrieve persisted timing context for the requested alerts."""

        if not fingerprints:
            return {}

        statement = select(IncidentAlert).where(
            IncidentAlert.fingerprint.in_(fingerprints)
        )

        result = await self.session.scalars(statement)
        associations = result.all()

        return {
            association.fingerprint: {
                "starts_at": association.starts_at.isoformat(),
            }
            for association in associations
        }

    async def get_incident(
        self,
        incident_id: UUID,
    ) -> Incident | None:
        return await self.session.get(Incident, incident_id)

    async def create_incident(self) -> Incident:
        incident = Incident(status="open")
        self.session.add(incident)
        await self.session.flush()
        return incident

    def create_alert_association(
        self,
        fingerprint: str,
        starts_at: datetime,
        incident_id: UUID,
        received_at: datetime,
    ) -> IncidentAlert:
        association = IncidentAlert(
            fingerprint=fingerprint,
            starts_at=starts_at,
            incident_id=incident_id,
            last_received_at=received_at,
        )
        self.session.add(association)
        return association

    def update_alert_association(
        self,
        association: IncidentAlert,
        received_at: datetime,
        incident_id: UUID | None = None,
        starts_at: datetime | None = None,
    ) -> None:
        association.last_received_at = received_at

        if starts_at is not None:
            association.starts_at = starts_at

        if incident_id is not None:
            association.incident_id = incident_id

    def update_incident_status(
        self,
        incident: Incident,
        status: str,
    ) -> None:
        incident.status = status

    async def lock_fingerprint(self, fingerprint: str) -> None:
        await self.session.execute(
            text(
                "SELECT pg_advisory_xact_lock("
                "hashtextextended(:fingerprint, 0))"
            ),
            {"fingerprint": fingerprint},
        )

    async def claim_pending_incidents(
        self,
        incident_ids: list[UUID],
        thread_id: str,
    ) -> list[UUID]:
        if not incident_ids:
            return []

        statement = (
            update(Incident)
            .where(
                Incident.id.in_(incident_ids),
                Incident.status == "open",
                Incident.investigation_status == "pending",
            )
            .values(
                investigation_status="running",
                investigation_thread_id=thread_id,
            )
            .returning(Incident.id)
        )

        result = await self.session.execute(statement)
        return list(result.scalars().all())

    async def update_investigation_status(
        self,
        incident_ids: list[UUID],
        thread_id: str,
        status: str,
        last_investigated_at: datetime | None = None,
    ) -> int:
        if not incident_ids:
            return 0

        values: dict[str, Any] = {
            "investigation_status": status,
        }

        if last_investigated_at is not None:
            values["last_investigated_at"] = last_investigated_at

        result = await self.session.execute(
            update(Incident)
            .where(
                Incident.id.in_(incident_ids),
                Incident.investigation_status == "running",
                Incident.investigation_thread_id == thread_id,
            )
            .values(**values)
        )

        return result.rowcount or 0

    async def fail_stale_incident_investigations(
        self,
        thread_ids: list[str],
    ) -> int:
        if not thread_ids:
            return 0

        result = await self.session.execute(
            update(Incident)
            .where(
                Incident.investigation_status == "running",
                Incident.investigation_thread_id.in_(thread_ids),
            )
            .values(investigation_status="failed")
        )

        return result.rowcount or 0
