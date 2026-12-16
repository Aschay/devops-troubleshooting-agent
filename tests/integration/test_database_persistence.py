
from datetime import datetime, timezone
from uuid import UUID

import pytest
from sqlalchemy import select

from devops_agent.database.models import (
    Incident,
    IncidentAlert,
    Investigation,
    InvestigationIncident,
)


@pytest.mark.asyncio
async def test_process_alert_persists_incident_and_alert(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()

    fingerprint = "db-persistence-test-001"
    starts_at = "2026-12-16T10:00:00Z"

    result = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "firing",
                "startsAt": starts_at,
            }
        ]
    )

    assert fingerprint in result

    incident_id = result[fingerprint]

    incident = await db_session.get(Incident, incident_id)
    alert = await db_session.get(IncidentAlert, fingerprint)

    assert incident is not None
    assert incident.status == "open"
    assert incident.investigation_status == "pending"

    assert alert is not None
    assert alert.incident_id == incident_id
    assert alert.starts_at == datetime(
        2026, 12, 16, 10, 0, tzinfo=timezone.utc
    )
    assert alert.last_received_at is not None


@pytest.mark.asyncio
async def test_claim_and_start_investigation_persists_relationships(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()

    result = await service.process_alert_events(
        [
            {
                "fingerprint": "db-persistence-test-002",
                "status": "firing",
                "startsAt": "2026-12-16T10:00:00Z",
            }
        ]
    )

    incident_id = result["db-persistence-test-002"]
    thread_id = "db-persistence-thread-002"

    claimed = await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
    )

    assert claimed == [incident_id]

    incident = await db_session.get(Incident, incident_id)

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one_or_none()

    association_result = await db_session.execute(
        select(InvestigationIncident).where(
            InvestigationIncident.investigation_id == investigation.id,
            InvestigationIncident.incident_id == incident_id,
        )
    )
    association = association_result.scalar_one_or_none()

    assert incident is not None
    assert incident.investigation_status == "running"
    assert incident.investigation_thread_id == thread_id

    assert investigation is not None
    assert investigation.status == "running"
    assert association is not None


@pytest.mark.asyncio
async def test_complete_investigation_persists_report_and_evidence(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()

    result = await service.process_alert_events(
        [
            {
                "fingerprint": "db-persistence-test-003",
                "status": "firing",
                "startsAt": "2026-12-16T10:00:00Z",
            }
        ]
    )

    incident_id = result["db-persistence-test-003"]
    thread_id = "db-persistence-thread-003"

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
    )

    report = "The investigation completed successfully."
    evidence = {
        "prometheus": {"status": "success"},
        "loki": {"status": "success"},
    }
    specialist_failures = {}

    await service.complete_investigation(
        incident_ids=[incident_id],
        thread_id=thread_id,
        report=report,
        evidence=evidence,
        specialist_failures=specialist_failures,
    )

    incident = await db_session.get(Incident, incident_id)

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()

    assert incident is not None
    assert incident.investigation_status == "completed"
    assert incident.last_investigated_at is not None

    assert investigation.status == "completed"
    assert investigation.report == report
    assert investigation.evidence == evidence
    assert investigation.specialist_failures == specialist_failures
    assert investigation.completed_at is not None
    assert investigation.error is None


@pytest.mark.asyncio
async def test_fail_investigation_persists_error(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()

    result = await service.process_alert_events(
        [
            {
                "fingerprint": "db-persistence-test-004",
                "status": "firing",
                "startsAt": "2026-12-16T10:00:00Z",
            }
        ]
    )

    incident_id = result["db-persistence-test-004"]
    thread_id = "db-persistence-thread-004"

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
    )

    error = "Prometheus investigation failed."
    specialist_failures = {
        "prometheus": {
            "error": error,
        }
    }

    await service.fail_investigation(
        incident_ids=[incident_id],
        thread_id=thread_id,
        error=error,
        specialist_failures=specialist_failures,
    )

    incident = await db_session.get(Incident, incident_id)

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()

    assert incident is not None
    assert incident.investigation_status == "failed"

    assert investigation.status == "failed"
    assert investigation.error == error
    assert investigation.specialist_failures == specialist_failures
    assert investigation.completed_at is not None
