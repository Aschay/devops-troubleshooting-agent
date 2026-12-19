from datetime import datetime, timezone
from devops_agent.database.services import incident_service as incident_service_module
import pytest
from sqlalchemy import select

from devops_agent.database.models import (
    Incident,
    IncidentAlert,
    Investigation,
    InvestigationIncident,
    Notification,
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

    alerts = [
        {
            "fingerprint": "db-persistence-test-002",
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)

    incident_id = result["db-persistence-test-002"]
    thread_id = "db-persistence-thread-002"

    alertmanager_payload = {
        "status": "firing",
        "alerts": alerts,
    }

    claimed = await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        alertmanager_payload,
        incidents_to_investigate=result,
    )

    assert claimed == [incident_id]

    incident = await db_session.get(Incident, incident_id)

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one_or_none()

    assert investigation is not None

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

    assert investigation.status == "running"
    assert investigation.alertmanager_payload == alertmanager_payload
    assert association is not None


@pytest.mark.asyncio
async def test_complete_investigation_persists_report_evidence_and_notification(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()

    alerts = [
        {
            "fingerprint": "db-persistence-test-003",
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)

    incident_id = result["db-persistence-test-003"]
    thread_id = "db-persistence-thread-003"

    alertmanager_payload = {
        "status": "firing",
        "alerts": alerts,
    }

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        alertmanager_payload,
        incidents_to_investigate=result,
    )

    report = "The investigation completed successfully."
    evidence = {
        "prometheus": {"status": "success"},
        "loki": {"status": "success"},
    }
    specialist_failures = {}

    completed = await service.complete_investigation(
        incident_ids=[incident_id],
        thread_id=thread_id,
        report=report,
        evidence=evidence,
        specialist_failures=specialist_failures,
    )

    assert completed is True

    incident = await db_session.get(Incident, incident_id)

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()

    notification_result = await db_session.execute(
        select(Notification).where(
            Notification.investigation_id == investigation.id,
            Notification.notification_type == "investigation_report",
        )
    )
    notifications = notification_result.scalars().all()

    assert incident is not None
    assert incident.investigation_status == "completed"
    assert incident.last_investigated_at is not None

    assert investigation.status == "completed"
    assert investigation.report == report
    assert investigation.evidence == evidence
    assert investigation.specialist_failures == specialist_failures
    assert investigation.completed_at is not None
    assert investigation.error is None

    assert len(notifications) == 1

    notification = notifications[0]
    assert notification.status == "pending"
    assert notification.attempts == 0
    assert notification.sent_at is None
    assert notification.investigation_id == investigation.id


@pytest.mark.asyncio
async def test_fail_investigation_persists_error(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()

    alerts = [
        {
            "fingerprint": "db-persistence-test-004",
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)

    incident_id = result["db-persistence-test-004"]
    thread_id = "db-persistence-thread-004"

    alertmanager_payload = {
        "status": "firing",
        "alerts": alerts,
    }

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        alertmanager_payload,
        incidents_to_investigate=result,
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


@pytest.mark.asyncio
async def test_repeated_completion_does_not_create_duplicate_notification(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()

    alerts = [
        {
            "fingerprint": "notification-duplicate-test-001",
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)
    incident_id = result["notification-duplicate-test-001"]
    thread_id = "notification-duplicate-thread-001"

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        {"status": "firing", "alerts": alerts},
        incidents_to_investigate=result,
    )

    first_result = await service.complete_investigation(
        incident_ids=[incident_id],
        thread_id=thread_id,
        report="Investigation completed.",
        evidence={},
        specialist_failures={},
    )

    second_result = await service.complete_investigation(
        incident_ids=[incident_id],
        thread_id=thread_id,
        report="Investigation completed again.",
        evidence={},
        specialist_failures={},
    )

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()

    notification_result = await db_session.execute(
        select(Notification).where(
            Notification.investigation_id == investigation.id
        )
    )
    notifications = notification_result.scalars().all()

    assert first_result is True
    assert second_result is False
    assert investigation.report == "Investigation completed."
    assert len(notifications) == 1


@pytest.mark.asyncio
async def test_notification_failure_rolls_back_investigation_completion(
    incident_service_factory,
    db_session,
    monkeypatch,
):
    service = incident_service_factory()

    alerts = [
        {
            "fingerprint": "notification-rollback-test-001",
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)
    incident_id = result["notification-rollback-test-001"]
    thread_id = "notification-rollback-thread-001"

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        {"status": "firing", "alerts": alerts},
        incidents_to_investigate=result,
    )

    async def fail_create_notification(
        self,
        investigation_id,
        notification_type="investigation_report",
    ):
        raise RuntimeError("Simulated notification persistence failure")

    monkeypatch.setattr(
        incident_service_module.NotificationRepository,
        "create_notification",
        fail_create_notification,
    )

    with pytest.raises(
        RuntimeError,
        match="Simulated notification persistence failure",
    ):
        await service.complete_investigation(
            incident_ids=[incident_id],
            thread_id=thread_id,
            report="Investigation completed.",
            evidence={},
            specialist_failures={},
        )

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()

    incident = await db_session.get(Incident, incident_id)

    notification_result = await db_session.execute(
        select(Notification).where(
            Notification.investigation_id == investigation.id
        )
    )
    notifications = notification_result.scalars().all()

    assert investigation.status == "running"
    assert investigation.report is None
    assert incident.investigation_status == "running"
    assert len(notifications) == 0
