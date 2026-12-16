
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from devops_agent.database.models import Incident, Investigation


@pytest.mark.asyncio
async def test_startup_recovery_marks_interrupted_investigation_failed(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()
    fingerprint = "startup-recovery-001"
    thread_id = "startup-recovery-thread-001"

    # Create an incident.
    result = await service.process_alert_events([{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    incident_id = result[fingerprint]

    # Start an investigation and leave it running,
    # simulating an application interruption.
    claimed = await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
    )

    assert claimed == [incident_id]

    # Backdate started_at so startup recovery considers it stale.
    stale_started_at = datetime.now(timezone.utc) - timedelta(minutes=31)

    await db_session.execute(
        update(Investigation)
        .where(Investigation.thread_id == thread_id)
        .values(started_at=stale_started_at)
    )
    await db_session.commit()

    # Invoke the same recovery service used during application startup.
    recovered_count = await service.recover_stale_investigations(
        stale_after_minutes=30,
    )

    assert recovered_count == 1

    # Verify investigation state.
    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()

    assert investigation.status == "failed"
    assert investigation.error == (
        "Investigation marked stale during startup recovery."
    )
    assert investigation.completed_at is not None

    # Verify the associated incident state.
    incident = await db_session.get(Incident, incident_id)

    assert incident is not None
    assert incident.status == "open"
    assert incident.investigation_status == "failed"
    assert incident.investigation_thread_id == thread_id
