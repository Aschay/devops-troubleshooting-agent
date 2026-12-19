
import logging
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
from devops_agent.database.repositories.notification_repository import (
    NotificationRepository,
)

logger = logging.getLogger(__name__)

MAX_RECOVERY_ATTEMPTS = 2


def parse_alert_starts_at(value: Any) -> datetime | None:
    """Parse an Alertmanager startsAt value and normalize it to UTC."""

    if not isinstance(value, str) or not value:
        return None

    try:
        starts_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None

    if starts_at.tzinfo is None:
        return None

    return starts_at.astimezone(timezone.utc)


class IncidentService:

    async def process_alert_events(
        self,
        alerts: list[dict[str, Any]],
    ) -> dict[str, UUID]:
        """Persist alert lifecycle changes and return pending incidents."""

        incidents_to_investigate: dict[str, UUID] = {}
        parsed_alerts: dict[str, tuple[str, datetime, dict[str, Any]]] = {}

        for alert in alerts:
            fingerprint = alert.get("fingerprint")
            status = alert.get("status")
            starts_at = parse_alert_starts_at(alert.get("startsAt"))

            if not fingerprint or status not in {"firing", "resolved"}:
                continue

            if starts_at is None:
                logger.warning(
                    "Skipping alert with missing or invalid startsAt: "
                    "fingerprint=%s status=%s",
                    fingerprint,
                    status,
                )
                continue

            current = parsed_alerts.get(fingerprint)

            if current is None or (
                current[0] == "firing" and status == "resolved"
            ):
                parsed_alerts[fingerprint] = (
                    status,
                    starts_at,
                    alert,
                )

        async with AsyncSessionFactory() as session:
            async with session.begin():
                repository = IncidentRepository(session)

                for fingerprint in sorted(parsed_alerts):
                    status, starts_at, alert = parsed_alerts[fingerprint]

                    await repository.lock_fingerprint(fingerprint)

                    received_at = datetime.now(timezone.utc)

                    association = await repository.get_alert_association(
                        fingerprint,
                    )

                    if status == "firing":
                        if association is not None:
                            incident = await repository.get_incident(
                                association.incident_id
                            )

                            if (
                                incident is not None
                                and incident.status == "resolved"
                            ):
                                incident = await repository.create_incident()

                                repository.update_alert_association(
                                    association,
                                    received_at=received_at,
                                    incident_id=incident.id,
                                    starts_at=starts_at,
                                )
                            else:
                                repository.update_alert_association(
                                    association,
                                    received_at=received_at,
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

                        incident = await repository.create_incident()

                        repository.create_alert_association(
                            fingerprint=fingerprint,
                            starts_at=starts_at,
                            incident_id=incident.id,
                            received_at=received_at,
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

    async def get_alert_context(
        self,
        fingerprints: list[str],
    ) -> dict[str, dict[str, str]]:
        """Retrieve persisted alert timing context."""

        async with AsyncSessionFactory() as session:
            repository = IncidentRepository(session)
            return await repository.get_alert_context(fingerprints)

    async def claim_and_start_investigation(
        self,
        incident_ids: list[UUID],
        thread_id: str,
        alertmanager_payload: dict[str, Any],
        incidents_to_investigate: dict[str, UUID],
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

                claimed_id_set = set(claimed_ids)

                fingerprints = sorted(
                    fingerprint
                    for fingerprint, incident_id
                    in incidents_to_investigate.items()
                    if incident_id in claimed_id_set
                )

                await investigation_repository.create_investigation(
                    claimed_ids,
                    thread_id,
                    alertmanager_payload,
                    fingerprints=fingerprints,
                )

                return claimed_ids

    async def prepare_investigation_recovery(
        self,
    ) -> list[dict[str, Any]]:
        """Retrieve running investigations without reserving attempts."""

        async with AsyncSessionFactory() as session:
            investigation_repository = InvestigationRepository(session)

            running_investigations = (
                await investigation_repository.get_running_investigations()
            )

            return [
                {
                    "thread_id": item["investigation"].thread_id,
                    "incident_ids": item["incident_ids"],
                    "fingerprints": item["fingerprints"],
                    "alertmanager_payload": (
                        item["investigation"].alertmanager_payload
                    ),
                }
                for item in running_investigations
            ]

    async def reserve_investigation_recovery(
        self,
        thread_id: str,
        incident_ids: list[UUID],
    ) -> int | None:
        """Atomically reserve one recovery attempt."""

        async with AsyncSessionFactory() as session:
            async with session.begin():
                incident_repository = IncidentRepository(session)
                investigation_repository = InvestigationRepository(session)

                attempt = await investigation_repository.increment_recovery_attempt(
                    thread_id=thread_id,
                    max_attempts=MAX_RECOVERY_ATTEMPTS,
                )

                if attempt is not None:
                    logger.info(
                        "Reserved investigation recovery: "
                        "thread_id=%s attempt=%d/%d",
                        thread_id,
                        attempt,
                        MAX_RECOVERY_ATTEMPTS,
                    )
                    return attempt

                failed = await investigation_repository.fail_exhausted_recovery(
                    thread_id=thread_id,
                    max_attempts=MAX_RECOVERY_ATTEMPTS,
                )

                if failed:
                    await incident_repository.update_investigation_status(
                        incident_ids=incident_ids,
                        thread_id=thread_id,
                        status="failed",
                    )

                    logger.error(
                        "Investigation recovery limit exhausted: "
                        "thread_id=%s attempts=%d",
                        thread_id,
                        MAX_RECOVERY_ATTEMPTS,
                    )

                return None

    async def complete_investigation(
        self,
        incident_ids: list[UUID],
        thread_id: str,
        report: str,
        evidence: dict[str, Any] | None = None,
        specialist_failures: dict[str, Any] | None = None,
    ) -> bool:
        """Complete investigation and create its notification atomically."""

        async with AsyncSessionFactory() as session:
            async with session.begin():
                investigation_repository = InvestigationRepository(session)
                incident_repository = IncidentRepository(session)
                notification_repository = NotificationRepository(session)

                investigation_id = (
                    await investigation_repository.complete_investigation(
                        thread_id=thread_id,
                        report=report,
                        evidence=evidence,
                        specialist_failures=specialist_failures,
                    )
                )

                if investigation_id is None:
                    logger.info(
                        "Investigation was already finalized; "
                        "no notification created: thread_id=%s",
                        thread_id,
                    )
                    return False

                await incident_repository.update_investigation_status(
                    incident_ids=incident_ids,
                    thread_id=thread_id,
                    status="completed",
                    last_investigated_at=datetime.now(timezone.utc),
                )

                await notification_repository.create_notification(
                    investigation_id=investigation_id,
                )

                return True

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
