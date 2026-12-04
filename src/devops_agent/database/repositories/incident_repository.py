
from datetime import datetime
from uuid import UUID

from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession

from devops_agent.database.models import (
    AlertEvent,
    Incident,
    IncidentAlert,
)


class IncidentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_alert_association(
        self,
        fingerprint: str,
    ) -> IncidentAlert | None:
        return await self.session.get(IncidentAlert, fingerprint)

    async def get_incident(
        self,
        incident_id: UUID,
    ) -> Incident | None:
        return await self.session.get(Incident, incident_id)

    def add_alert_event(self, event: AlertEvent) -> None:
        self.session.add(event)

    async def create_incident(self) -> Incident:
        incident = Incident(status="open")
        self.session.add(incident)
        await self.session.flush()
        return incident

    def create_alert_association(
        self,
        fingerprint: str,
        incident_id: UUID,
        event_hash: str,
    ) -> IncidentAlert:
        association = IncidentAlert(
            fingerprint=fingerprint,
            incident_id=incident_id,
            status="open",
            last_event_hash=event_hash,
        )
        self.session.add(association)
        return association

    def update_alert_association(
        self,
        association: IncidentAlert,
        status: str,
        event_hash: str,
        received_at: datetime,
        incident_id: UUID | None = None,
    ) -> None:
        association.status = status
        association.last_event_hash = event_hash
        association.last_received_at = received_at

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
