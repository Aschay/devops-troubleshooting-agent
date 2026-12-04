import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import update

from devops_agent.database.engine import AsyncSessionFactory
from devops_agent.database.models import (
    AlertEvent,
    Incident,
    Investigation,
    InvestigationIncident,
)
from devops_agent.database.repositories.incident_repository import (
    IncidentRepository,
)


class IncidentService:

    async def process_alert_events(
        self,
        alerts: list[dict[str, Any]],
    ) -> dict[str, UUID]:
        """Persist alert events and return incidents requiring investigation."""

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

                    event_hash = self._event_hash(alert)
                    received_at = datetime.now(timezone.utc)

                    association = await repository.get_alert_association(
                        fingerprint
                    )

                    if (
                        association is not None
                        and association.last_event_hash == event_hash
                    ):
                        if status == "firing" and association.status == "open":
                            incident = await repository.get_incident(
                                association.incident_id
                            )

                            if (
                                incident is not None
                                and incident.status == "open"
                                and incident.investigation_status == "pending"
                            ):
                                incidents_to_investigate[fingerprint] = (
                                    incident.id
                                )

                        continue

                    repository.add_alert_event(
                        AlertEvent(
                            fingerprint=fingerprint,
                            status=status,
                            event_hash=event_hash,
                            received_at=received_at,
                            payload=alert,
                        )
                    )

                    if status == "firing":
                        if association is not None and association.status == "open":
                            incident = await repository.get_incident(
                                association.incident_id
                            )

                            if incident is not None:
                                if incident.investigation_status != "running":
                                    incident.investigation_status = "pending"

                                if incident.investigation_status == "pending":
                                    incidents_to_investigate[fingerprint] = (
                                        incident.id
                                    )

                            repository.update_alert_association(
                                association,
                                status="open",
                                event_hash=event_hash,
                                received_at=received_at,
                            )
                            continue

                        incident = await repository.create_incident()

                        if association is None:
                            repository.create_alert_association(
                                fingerprint=fingerprint,
                                incident_id=incident.id,
                                event_hash=event_hash,
                            )
                        else:
                            repository.update_alert_association(
                                association,
                                status="open",
                                event_hash=event_hash,
                                received_at=received_at,
                                incident_id=incident.id,
                            )

                        incidents_to_investigate[fingerprint] = incident.id

                    elif status == "resolved":
                        if association is None or association.status == "resolved":
                            continue

                        repository.update_alert_association(
                            association,
                            status="resolved",
                            event_hash=event_hash,
                            received_at=received_at,
                        )

                        incident = await repository.get_incident(
                            association.incident_id
                        )

                        if incident is not None:
                            repository.update_incident_status(
                                incident,
                                "resolved",
                            )

        return incidents_to_investigate

    async def claim_incidents(
        self,
        incident_ids: list[UUID],
        thread_id: str,
    ) -> list[UUID]:
        """Atomically claim pending incidents for one investigation."""

        async with AsyncSessionFactory() as session:
            async with session.begin():
                repository = IncidentRepository(session)

                return await repository.claim_pending_incidents(
                    incident_ids,
                    thread_id,
                )

    async def start_investigation(
        self,
        incident_ids: list[UUID],
        thread_id: str,
    ) -> None:
        """Persist a new investigation and associate its incidents."""

        if not incident_ids:
            return

        async with AsyncSessionFactory() as session:
            async with session.begin():
                investigation = Investigation(
                    thread_id=thread_id,
                    status="running",
                )

                session.add(investigation)
                await session.flush()

                session.add_all(
                    [
                        InvestigationIncident(
                            investigation_id=investigation.id,
                            incident_id=incident_id,
                        )
                        for incident_id in incident_ids
                    ]
                )

    async def recover_stale_investigations(
        self,
        stale_after_minutes: int = 30,
    ) -> int:
        """Reset stale incidents and mark their investigations as failed."""

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(minutes=stale_after_minutes)

        async with AsyncSessionFactory() as session:
            async with session.begin():
                result = await session.execute(
                    update(Incident)
                    .where(
                        Incident.status == "open",
                        Incident.investigation_status == "running",
                        Incident.updated_at < cutoff,
                    )
                    .values(
                        investigation_status="pending",
                        investigation_thread_id=None,
                        updated_at=now,
                    )
                )

                await session.execute(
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
                )

                return result.rowcount or 0

    async def complete_investigation(
        self,
        incident_ids: list[UUID],
        thread_id: str,
        report: str,
        evidence: dict[str, Any] | None = None,
        specialist_failures: dict[str, Any] | None = None,
    ) -> None:
        """Persist report, evidence, specialist failures, and completion."""

        now = datetime.now(timezone.utc)

        async with AsyncSessionFactory() as session:
            async with session.begin():
                if incident_ids:
                    await session.execute(
                        update(Incident)
                        .where(
                            Incident.id.in_(incident_ids),
                            Incident.investigation_status == "running",
                            Incident.investigation_thread_id == thread_id,
                        )
                        .values(
                            investigation_status="completed",
                            last_investigated_at=now,
                        )
                    )

                await session.execute(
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
                        completed_at=now,
                        error=None,
                    )
                )

    async def fail_investigation(
        self,
        incident_ids: list[UUID],
        thread_id: str,
        error: str | None = None,
        specialist_failures: dict[str, Any] | None = None,
    ) -> None:
        """Persist investigation failure and any specialist failures."""

        now = datetime.now(timezone.utc)

        async with AsyncSessionFactory() as session:
            async with session.begin():
                if incident_ids:
                    await session.execute(
                        update(Incident)
                        .where(
                            Incident.id.in_(incident_ids),
                            Incident.investigation_status == "running",
                            Incident.investigation_thread_id == thread_id,
                        )
                        .values(
                            investigation_status="failed",
                            updated_at=now,
                        )
                    )

                await session.execute(
                    update(Investigation)
                    .where(
                        Investigation.thread_id == thread_id,
                        Investigation.status == "running",
                    )
                    .values(
                        status="failed",
                        error=error,
                        specialist_failures=specialist_failures,
                        completed_at=now,
                    )
                )

    @staticmethod
    def _event_hash(alert: dict[str, Any]) -> str:
        serialized = json.dumps(
            alert,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()