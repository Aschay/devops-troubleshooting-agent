
import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from devops_agent.database.engine import AsyncSessionFactory
from devops_agent.database.models import AlertEvent
from devops_agent.database.repositories.incident_repository import (
    IncidentRepository,
)


class IncidentService:

    async def process_alert_events(
        self,
        alerts: list[dict[str, Any]],
    ) -> dict[str, UUID]:
        """Persist alert events and return fingerprints mapped to new incident IDs."""

        incidents_to_investigate: dict[str, UUID] = {}

        async with AsyncSessionFactory() as session:
            async with session.begin():
                repository = IncidentRepository(session)

                # Acquire fingerprint locks in a consistent order to avoid deadlocks.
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

                    # Ignore an exact duplicate of the latest event.
                    if (
                        association is not None
                        and association.last_event_hash == event_hash
                    ):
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
                            repository.update_alert_association(
                                association,
                                status="open",
                                event_hash=event_hash,
                                received_at=received_at,
                            )
                            continue

                        # Create a new incident for a new or previously resolved alert.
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

    @staticmethod
    def _event_hash(alert: dict[str, Any]) -> str:
        serialized = json.dumps(
            alert,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
