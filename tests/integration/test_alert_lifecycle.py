from sqlalchemy import func, select

import pytest

from devops_agent.database.models import Incident, IncidentAlert, Investigation


@pytest.mark.asyncio
async def test_new_firing_alert_creates_incident(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-new-001"

    result = await service.process_alert_events([{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    assert fingerprint in result

    incident = await db_session.get(Incident, result[fingerprint])
    alert = await db_session.get(IncidentAlert, fingerprint)

    assert incident is not None
    assert incident.status == "open"
    assert incident.investigation_status == "pending"
    assert alert is not None
    assert alert.incident_id == incident.id


@pytest.mark.asyncio
async def test_repeated_firing_alert_reuses_existing_incident(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-repeat-001"

    payload = [{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-16T10:00:00Z",
    }]

    first = await service.process_alert_events(payload)
    second = await service.process_alert_events(payload)

    assert first[fingerprint] == second[fingerprint]

    count = await db_session.scalar(
        select(func.count()).select_from(Incident)
    )
    assert count == 1


@pytest.mark.asyncio
async def test_repeated_firing_after_completion_does_not_reinvestigate(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-completed-001"
    thread_id = "lifecycle-completed-thread-001"

    result = await service.process_alert_events([{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    incident_id = result[fingerprint]

    claimed = await service.claim_and_start_investigation(
        [incident_id], thread_id
    )
    assert claimed == [incident_id]

    await service.complete_investigation(
        incident_ids=[incident_id],
        thread_id=thread_id,
        report="Investigation completed.",
        evidence={},
        specialist_failures={},
    )

    repeated = await service.process_alert_events([{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    assert repeated == {}

    count = await db_session.scalar(
        select(func.count()).select_from(Investigation)
    )
    assert count == 1


@pytest.mark.asyncio
async def test_resolved_alert_marks_incident_as_resolved(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-resolved-001"

    result = await service.process_alert_events([{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    incident_id = result[fingerprint]

    resolved = await service.process_alert_events([{
        "fingerprint": fingerprint,
        "status": "resolved",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    assert resolved == {}

    incident = await db_session.get(Incident, incident_id)
    assert incident is not None
    assert incident.status == "resolved"


@pytest.mark.asyncio
async def test_unknown_resolved_fingerprint_does_not_create_incident(
    incident_service_factory, db_session
):
    service = incident_service_factory()

    result = await service.process_alert_events([{
        "fingerprint": "lifecycle-unknown-001",
        "status": "resolved",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    assert result == {}

    incident_count = await db_session.scalar(
        select(func.count()).select_from(Incident)
    )
    alert_count = await db_session.scalar(
        select(func.count()).select_from(IncidentAlert)
    )

    assert incident_count == 0
    assert alert_count == 0


@pytest.mark.asyncio
async def test_resolved_takes_precedence_over_firing_in_same_batch(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-batch-001"

    result = await service.process_alert_events([
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        },
        {
            "fingerprint": fingerprint,
            "status": "resolved",
            "startsAt": "2026-12-16T10:00:00Z",
        },
    ])

    assert result == {}

    incident_count = await db_session.scalar(
        select(func.count()).select_from(Incident)
    )
    alert_count = await db_session.scalar(
        select(func.count()).select_from(IncidentAlert)
    )

    assert incident_count == 0
    assert alert_count == 0


@pytest.mark.asyncio
async def test_different_fingerprints_create_independent_incidents(
    incident_service_factory, db_session
):
    service = incident_service_factory()

    result = await service.process_alert_events([
        {
            "fingerprint": "lifecycle-independent-001",
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        },
        {
            "fingerprint": "lifecycle-independent-002",
            "status": "firing",
            "startsAt": "2026-12-16T10:01:00Z",
        },
    ])

    assert len(result) == 2

    first_id = result["lifecycle-independent-001"]
    second_id = result["lifecycle-independent-002"]

    assert first_id != second_id

    first = await db_session.get(Incident, first_id)
    second = await db_session.get(Incident, second_id)

    assert first is not None
    assert second is not None
    assert first.status == "open"
    assert second.status == "open"


@pytest.mark.asyncio
async def test_firing_after_resolution_does_not_reopen_incident(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-reopen-001"

    first = await service.process_alert_events([{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    incident_id = first[fingerprint]

    await service.process_alert_events([{
        "fingerprint": fingerprint,
        "status": "resolved",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    repeated = await service.process_alert_events([{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-16T10:00:00Z",
    }])

    assert repeated == {}

    incident = await db_session.get(Incident, incident_id)
    assert incident is not None
    assert incident.status == "resolved"

    count = await db_session.scalar(
        select(func.count()).select_from(Incident)
    )
    assert count == 1