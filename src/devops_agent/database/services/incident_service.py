
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from devops_agent.database.engine import AsyncSessionFactory
from devops_agent.database.repositories.incident_repository import (
    IncidentRepository,
)
from devops_agent.database.repositories.investigation_repository import (
    InvestigationRepository,
)


class IncidentService:

    async def process_alert_events(
        self,
        alerts: list[dict[str, Any]],
    ) -> dict[str, UUID]:
        """Persist alert lifecycle changes and return pending incidents."""

        incidents_to_investigate: dict[str, UUID] = {}

        async with AsyncSessionFactory() as session:
            async with session.begin():
                repository = IncidentRepository(session)

                for alert in sorted(
                    alerts,
                    key=lambda item: item.get("fingerprint", ""),
                ):
                    fingerprint = alert.get("fingerprint")
                    status = alert.get("status")

                    if not fingerprint or status not in {"firing", "resolved"}:
                        continue

                    await repository.lock_fingerprint(fingerprint)

                    received_at = datetime.now(timezone.utc)

                    association = await repository.get_alert_association(
                        fingerprint
                    )

                    if status == "firing":
                        if association is not None:
                            incident = await repository.get_incident(
                                association.incident_id
                            )

                            if incident is not None and incident.status == "open":
                                repository.update_alert_association(
                                    association,
                                    received_at=received_at,
                                )

                                if incident.investigation_status == "pending":
                                    incidents_to_investigate[fingerprint] = (
                                        incident.id
                                    )

                                continue

                        incident = await repository.create_incident()

                        if association is None:
                            repository.create_alert_association(
                                fingerprint=fingerprint,
                                incident_id=incident.id,
                                received_at=received_at,
                            )
                        else:
                            repository.update_alert_association(
                                association,
                                received_at=received_at,
                                incident_id=incident.id,
                            )

                        incidents_to_investigate[fingerprint] = incident.id

                    else:
                        if association is None:
                            continue

                        repository.update_alert_association(
                            association,
                            received_at=received_at,
                        )

                        incident = await repository.get_incident(
                            association.incident_id
                        )

                        if incident is not None and incident.status == "open":
                            repository.update_incident_status(
                                incident,
                                "resolved",
                            )

        return incidents_to_investigate

    async def claim_and_start_investigation(
        self,
        incident_ids: list[UUID],
        thread_id: str,
    ) -> list[UUID]:
        """Atomically claim incidents and create their investigation."""

        if not incident_ids:
            return []

        async with AsyncSessionFactory() as session:
            async with session.begin():
                incident_repository = IncidentRepository(session)
                investigation_repository = InvestigationRepository(session)

                claimed_ids = await incident_repository.claim_pending_incidents(
                    incident_ids,
                    thread_id,
                )

                if not claimed_ids:
                    return []

                await investigation_repository.create_investigation(
                    claimed_ids,
                    thread_id,
                )

                return claimed_ids

    async def recover_stale_investigations(
        self,
        stale_after_minutes: int = 30,
    ) -> int:
        """Mark stale investigations and their owned incidents as failed."""

        async with AsyncSessionFactory() as session:
            async with session.begin():
                incident_repository = IncidentRepository(session)
                investigation_repository = InvestigationRepository(session)

                stale_thread_ids = (
                    await investigation_repository.recover_stale_investigations(
                        stale_after_minutes
                    )
                )

                if not stale_thread_ids:
                    return 0

                return await incident_repository.fail_stale_incident_investigations(
                    stale_thread_ids
                )

    async def complete_investigation(
        self,
        incident_ids: list[UUID],
        thread_id: str,
        report: str,
        evidence: dict[str, Any] | None = None,
        specialist_failures: dict[str, Any] | None = None,
    ) -> None:
        """Persist investigation completion and its incident states."""

        async with AsyncSessionFactory() as session:
            async with session.begin():
                incident_repository = IncidentRepository(session)
                investigation_repository = InvestigationRepository(session)

                await incident_repository.update_investigation_status(
                    incident_ids=incident_ids,
                    thread_id=thread_id,
                    status="completed",
                    last_investigated_at=datetime.now(timezone.utc),
                )

                await investigation_repository.complete_investigation(
                    thread_id=thread_id,
                    report=report,
                    evidence=evidence,
                    specialist_failures=specialist_failures,
                )

    async def fail_investigation(
        self,
        incident_ids: list[UUID],
        thread_id: str,
        error: str | None = None,
        specialist_failures: dict[str, Any] | None = None,
    ) -> None:
        """Persist investigation failure and its incident states."""

        async with AsyncSessionFactory() as session:
            async with session.begin():
                incident_repository = IncidentRepository(session)
                investigation_repository = InvestigationRepository(session)

                await incident_repository.update_investigation_status(
                    incident_ids=incident_ids,
                    thread_id=thread_id,
                    status="failed",
                )

                await investigation_repository.fail_investigation(
                    thread_id=thread_id,
                    error=error,
                    specialist_failures=specialist_failures,
                )
