import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devops_agent.database.models import (
    Incident,
    IncidentAlert,
    Investigation,
    InvestigationIncident,
)
from devops_agent.database.services import (
    incident_service as incident_service_module,
)


@pytest.mark.asyncio
async def test_new_firing_alert_creates_incident(incident_service_factory, db_session):
    service = incident_service_factory()
    fingerprint = "lifecycle-new-001"

    result = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "firing",
                "startsAt": "2026-12-16T10:00:00Z",
            }
        ]
    )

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

    payload = [
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    first = await service.process_alert_events(payload)
    second = await service.process_alert_events(payload)

    assert first[fingerprint] == second[fingerprint]

    count = await db_session.scalar(
        select(func.count())
        .select_from(IncidentAlert)
        .where(IncidentAlert.fingerprint == fingerprint)
    )
    assert count == 1


@pytest.mark.asyncio
async def test_repeated_firing_after_completion_does_not_reinvestigate(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-completed-001"
    thread_id = "lifecycle-completed-thread-001"

    payload = [
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(payload)
    incident_id = result[fingerprint]

    alertmanager_payload = {
        "status": "firing",
        "alerts": payload,
    }

    claimed = await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        alertmanager_payload,
        incidents_to_investigate=result,
    )
    assert claimed == [incident_id]

    investigation = await db_session.scalar(
        select(Investigation).where(Investigation.thread_id == thread_id)
    )
    assert investigation is not None
    assert investigation.fingerprints == [fingerprint]

    await service.complete_investigation(
        incident_ids=[incident_id],
        thread_id=thread_id,
        report="Investigation completed.",
        evidence={},
        specialist_failures={},
    )

    repeated = await service.process_alert_events(payload)

    assert repeated == {}

    count = await db_session.scalar(
        select(func.count())
        .select_from(Investigation)
        .where(Investigation.thread_id == thread_id)
    )
    assert count == 1


@pytest.mark.asyncio
async def test_resolved_alert_marks_incident_as_resolved(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-resolved-001"

    result = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "firing",
                "startsAt": "2026-12-16T10:00:00Z",
            }
        ]
    )

    incident_id = result[fingerprint]

    resolved = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "resolved",
                "startsAt": "2026-12-16T10:00:00Z",
            }
        ]
    )

    assert resolved == {}

    incident = await db_session.get(Incident, incident_id)
    assert incident is not None
    assert incident.status == "resolved"


@pytest.mark.asyncio
async def test_unknown_resolved_fingerprint_does_not_create_incident(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-unknown-001"

    result = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "resolved",
                "startsAt": "2026-12-16T10:00:00Z",
            }
        ]
    )

    assert result == {}

    alert_count = await db_session.scalar(
        select(func.count())
        .select_from(IncidentAlert)
        .where(IncidentAlert.fingerprint == fingerprint)
    )

    assert alert_count == 0


@pytest.mark.asyncio
async def test_resolved_takes_precedence_over_firing_in_same_batch(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-batch-001"

    result = await service.process_alert_events(
        [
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
        ]
    )

    assert result == {}

    alert_count = await db_session.scalar(
        select(func.count())
        .select_from(IncidentAlert)
        .where(IncidentAlert.fingerprint == fingerprint)
    )

    assert alert_count == 0


@pytest.mark.asyncio
async def test_different_fingerprints_create_independent_incidents(
    incident_service_factory, db_session
):
    service = incident_service_factory()

    fingerprints = [
        "lifecycle-independent-001",
        "lifecycle-independent-002",
    ]

    result = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprints[0],
                "status": "firing",
                "startsAt": "2026-12-16T10:00:00Z",
            },
            {
                "fingerprint": fingerprints[1],
                "status": "firing",
                "startsAt": "2026-12-16T10:01:00Z",
            },
        ]
    )

    assert len(result) == 2

    first_id = result[fingerprints[0]]
    second_id = result[fingerprints[1]]

    assert first_id != second_id

    first = await db_session.get(Incident, first_id)
    second = await db_session.get(Incident, second_id)

    assert first is not None
    assert second is not None
    assert first.status == "open"
    assert second.status == "open"


@pytest.mark.asyncio
async def test_firing_after_resolution_creates_new_incident(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-reopen-001"

    original_starts_at = "2026-12-16T10:00:00Z"
    new_starts_at = "2026-12-18T10:00:00Z"

    first = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "firing",
                "startsAt": original_starts_at,
            }
        ]
    )

    original_incident_id = first[fingerprint]

    await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "resolved",
                "startsAt": original_starts_at,
            }
        ]
    )

    repeated = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "firing",
                "startsAt": new_starts_at,
            }
        ]
    )

    assert fingerprint in repeated

    new_incident_id = repeated[fingerprint]
    assert new_incident_id != original_incident_id

    original_incident = await db_session.get(Incident, original_incident_id)
    new_incident = await db_session.get(Incident, new_incident_id)
    alert = await db_session.get(IncidentAlert, fingerprint)

    assert original_incident is not None
    assert original_incident.status == "resolved"

    assert new_incident is not None
    assert new_incident.status == "open"
    assert new_incident.investigation_status == "pending"

    assert alert is not None
    assert alert.incident_id == new_incident_id
    assert alert.starts_at == datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_investigation_preserves_fingerprints_after_alert_reassignment(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-fingerprint-reassignment-001"
    thread_id = "lifecycle-fingerprint-reassignment-thread-001"

    original_payload = [
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    original_mapping = await service.process_alert_events(original_payload)
    original_incident_id = original_mapping[fingerprint]

    claimed = await service.claim_and_start_investigation(
        [original_incident_id],
        thread_id,
        {
            "status": "firing",
            "alerts": original_payload,
        },
        incidents_to_investigate=original_mapping,
    )
    assert claimed == [original_incident_id]

    investigation = await db_session.scalar(
        select(Investigation).where(Investigation.thread_id == thread_id)
    )
    assert investigation is not None
    assert investigation.fingerprints == [fingerprint]

    await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "resolved",
                "startsAt": "2026-12-16T10:00:00Z",
            }
        ]
    )

    new_mapping = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "firing",
                "startsAt": "2026-12-18T10:00:00Z",
            }
        ]
    )

    new_incident_id = new_mapping[fingerprint]
    assert new_incident_id != original_incident_id

    alert = await db_session.get(IncidentAlert, fingerprint)
    assert alert is not None
    assert alert.incident_id == new_incident_id

    await db_session.refresh(investigation)
    assert investigation.fingerprints == [fingerprint]


@pytest.mark.asyncio
async def test_concurrent_firing_alerts_create_one_incident_and_investigation(
    test_engine,
    monkeypatch,
):
    # Verify this test cannot accidentally write to another database.
    async with test_engine.connect() as connection:
        database_name = (
            await connection.execute(select(func.current_database()))
        ).scalar_one()

    assert database_name == "dev_test_db"

    # Use independent connections and transactions for real concurrency.
    independent_session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    monkeypatch.setattr(
        incident_service_module,
        "AsyncSessionFactory",
        independent_session_factory,
    )

    service = incident_service_module.IncidentService()

    fingerprint = "lifecycle-concurrent-001"
    thread_ids = [
        "lifecycle-concurrent-thread-001",
        "lifecycle-concurrent-thread-002",
    ]

    payload = [
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    alertmanager_payload = {
        "status": "firing",
        "alerts": payload,
    }

    incident_ids_query = select(IncidentAlert.incident_id).where(
        IncidentAlert.fingerprint == fingerprint
    )

    try:
        # Two concurrent requests process the same fingerprint.
        results = await asyncio.gather(
            service.process_alert_events(payload),
            service.process_alert_events(payload),
        )

        returned_ids = {
            result[fingerprint] for result in results if fingerprint in result
        }

        assert len(returned_ids) == 1
        incident_id = returned_ids.pop()

        async with independent_session_factory() as session:
            incident_count = await session.scalar(
                select(func.count())
                .select_from(Incident)
                .where(Incident.id.in_(incident_ids_query))
            )

            alert_count = await session.scalar(
                select(func.count())
                .select_from(IncidentAlert)
                .where(IncidentAlert.fingerprint == fingerprint)
            )

            incident = await session.get(Incident, incident_id)

            assert incident_count == 1
            assert alert_count == 1
            assert incident is not None
            assert incident.status == "open"
            assert incident.investigation_status == "pending"

        # Two concurrent claim attempts must produce only one investigation.
        claims = await asyncio.gather(
            *[
                service.claim_and_start_investigation(
                    [incident_id],
                    thread_id,
                    alertmanager_payload,
                    incidents_to_investigate={
                        fingerprint: incident_id,
                    },
                )
                for thread_id in thread_ids
            ]
        )

        assert sum(len(claim) for claim in claims) == 1

        async with independent_session_factory() as session:
            investigation_count = await session.scalar(
                select(func.count())
                .select_from(Investigation)
                .where(Investigation.thread_id.in_(thread_ids))
            )

            association_count = await session.scalar(
                select(func.count())
                .select_from(InvestigationIncident)
                .where(InvestigationIncident.incident_id == incident_id)
            )

            incident = await session.get(Incident, incident_id)

            assert investigation_count == 1
            assert association_count == 1
            assert incident.investigation_status == "running"

    finally:
        # These operations committed independently, so clean them up explicitly.
        async with independent_session_factory() as session, session.begin():
            # Materialize IDs before deleting alert associations.
            incident_ids = (
                await session.scalars(
                    select(IncidentAlert.incident_id).where(
                        IncidentAlert.fingerprint == fingerprint
                    )
                )
            ).all()

            await session.execute(
                delete(InvestigationIncident).where(
                    InvestigationIncident.incident_id.in_(incident_ids)
                )
            )

            await session.execute(
                delete(Investigation).where(Investigation.thread_id.in_(thread_ids))
            )

            await session.execute(
                delete(IncidentAlert).where(
                    IncidentAlert.fingerprint == fingerprint
                )
            )

            await session.execute(
                delete(Incident).where(Incident.id.in_(incident_ids))
            )


@pytest.mark.asyncio
async def test_resolving_alert_after_completion_preserves_completed_investigation(
    incident_service_factory, db_session
):
    service = incident_service_factory()
    fingerprint = "lifecycle-resolved-completed-001"
    thread_id = "lifecycle-resolved-completed-thread-001"

    payload = [
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(payload)
    incident_id = result[fingerprint]

    claimed = await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        {"status": "firing", "alerts": payload},
        incidents_to_investigate=result,
    )
    assert claimed == [incident_id]

    completed = await service.complete_investigation(
        incident_ids=[incident_id],
        thread_id=thread_id,
        report="Investigation completed.",
        evidence={},
        specialist_failures={},
    )
    assert completed is True

    resolved = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "resolved",
                "startsAt": "2026-12-16T10:00:00Z",
            }
        ]
    )

    assert resolved == {}

    incident = await db_session.get(Incident, incident_id)
    assert incident is not None
    assert incident.status == "resolved"
    assert incident.investigation_status == "completed"

    investigation_count = await db_session.scalar(
        select(func.count())
        .select_from(Investigation)
        .where(Investigation.thread_id == thread_id)
    )
    assert investigation_count == 1
