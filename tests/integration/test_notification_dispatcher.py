from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from devops_agent.database.models import (
    Incident,
    IncidentAlert,
    Investigation,
    InvestigationIncident,
    Notification,
)
from devops_agent.database.repositories.notification_repository import (
    NotificationRepository,
)
from devops_agent.database.services import incident_service as incident_service_module
from devops_agent.services import (
    notification_dispatcher as dispatcher_module,
)


async def create_pending_notification(
    service,
    db_session,
    fingerprint,
    thread_id,
):
    alerts = [
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-18T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)
    incident_id = result[fingerprint]

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        {"status": "firing", "alerts": alerts},
        incidents_to_investigate=result,
    )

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

    notification_result = await db_session.execute(
        select(Notification).where(
            Notification.investigation_id == investigation.id
        )
    )
    notification = notification_result.scalar_one()

    return notification.id, alerts


@pytest.fixture
def dispatcher_dependencies(
    db_session_factory,
    monkeypatch,
):
    monkeypatch.setattr(
        dispatcher_module,
        "AsyncSessionFactory",
        db_session_factory,
    )

    send_alert_report = AsyncMock()

    monkeypatch.setattr(
        dispatcher_module,
        "send_alert_report",
        send_alert_report,
    )

    return send_alert_report


@pytest.mark.asyncio
async def test_dispatch_once_marks_notification_sent(
    incident_service_factory,
    db_session,
    dispatcher_dependencies,
):
    service = incident_service_factory()

    notification_id, alerts = await create_pending_notification(
        service,
        db_session,
        "dispatcher-success-001",
        "dispatcher-success-thread-001",
    )

    dispatcher = dispatcher_module.NotificationDispatcher()

    claimed_count = await dispatcher.dispatch_once()

    notification = await db_session.get(
        Notification,
        notification_id,
    )
    await db_session.refresh(notification)

    dispatcher_dependencies.assert_awaited_once_with(
        report="Investigation completed.",
        alerts=alerts,
    )

    assert claimed_count == 1
    assert notification.status == "sent"
    assert notification.attempts == 1
    assert notification.sent_at is not None
    assert notification.locked_at is None
    assert notification.last_error is None


@pytest.mark.asyncio
async def test_dispatch_preserves_original_alert_after_fingerprint_reassignment(
    incident_service_factory,
    db_session,
    dispatcher_dependencies,
):
    service = incident_service_factory()

    fingerprint = "dispatcher-reassigned-001"
    thread_id = "dispatcher-reassigned-thread-001"

    notification_id, original_alerts = await create_pending_notification(
        service,
        db_session,
        fingerprint,
        thread_id,
    )

    incident_alert_result = await db_session.execute(
        select(IncidentAlert).where(
            IncidentAlert.fingerprint == fingerprint
        )
    )
    incident_alert = incident_alert_result.scalar_one()
    original_incident_id = incident_alert.incident_id

    resolved_alert = {
        **original_alerts[0],
        "status": "resolved",
    }
    await service.process_alert_events([resolved_alert])

    reopened_alert = {
        **original_alerts[0],
        "status": "firing",
    }
    reopened_result = await service.process_alert_events([reopened_alert])

    new_incident_id = reopened_result[fingerprint]

    await db_session.refresh(incident_alert)
    assert new_incident_id != original_incident_id
    assert incident_alert.incident_id == new_incident_id

    dispatcher = dispatcher_module.NotificationDispatcher()

    claimed_count = await dispatcher.dispatch_once()

    notification = await db_session.get(
        Notification,
        notification_id,
    )
    await db_session.refresh(notification)

    dispatcher_dependencies.assert_awaited_once_with(
        report="Investigation completed.",
        alerts=original_alerts,
    )

    assert claimed_count == 1
    assert notification.status == "sent"


@pytest.mark.asyncio
async def test_dispatch_failure_schedules_retry(
    incident_service_factory,
    db_session,
    dispatcher_dependencies,
):
    service = incident_service_factory()

    notification_id, _ = await create_pending_notification(
        service,
        db_session,
        "dispatcher-failure-001",
        "dispatcher-failure-thread-001",
    )

    dispatcher_dependencies.side_effect = RuntimeError(
        "Telegram unavailable"
    )

    dispatcher = dispatcher_module.NotificationDispatcher()

    claimed_count = await dispatcher.dispatch_once()

    notification = await db_session.get(
        Notification,
        notification_id,
    )
    await db_session.refresh(notification)

    assert claimed_count == 1
    assert notification.status == "pending"
    assert notification.attempts == 1
    assert notification.locked_at is None
    assert notification.sent_at is None
    assert notification.last_error == (
        "RuntimeError: Telegram unavailable"
    )

    assert notification.next_attempt_at is not None
    assert notification.next_attempt_at >= (
        notification.created_at + timedelta(seconds=4)
    )


@pytest.mark.asyncio
async def test_third_delivery_failure_marks_notification_failed(
    incident_service_factory,
    db_session,
    dispatcher_dependencies,
):
    service = incident_service_factory()

    notification_id, _ = await create_pending_notification(
        service,
        db_session,
        "dispatcher-exhausted-001",
        "dispatcher-exhausted-thread-001",
    )

    notification = await db_session.get(
        Notification,
        notification_id,
    )
    notification.attempts = 2
    await db_session.flush()

    dispatcher_dependencies.side_effect = RuntimeError(
        "Telegram unavailable"
    )

    dispatcher = dispatcher_module.NotificationDispatcher()

    claimed_count = await dispatcher.dispatch_once()

    await db_session.refresh(notification)

    assert claimed_count == 1
    assert notification.status == "failed"
    assert notification.attempts == 3
    assert notification.locked_at is None
    assert notification.sent_at is None
    assert notification.last_error == (
        "RuntimeError: Telegram unavailable"
    )


class TelegramRetryAfterError(Exception):
    def __init__(self, seconds):
        super().__init__("Telegram rate limit")
        self.retry_after = seconds


@pytest.mark.asyncio
async def test_dispatch_respects_telegram_retry_after(
    incident_service_factory,
    db_session,
    dispatcher_dependencies,
):
    service = incident_service_factory()

    notification_id, _ = await create_pending_notification(
        service,
        db_session,
        "dispatcher-retry-after-001",
        "dispatcher-retry-after-thread-001",
    )

    dispatcher_dependencies.side_effect = TelegramRetryAfterError(60)

    dispatcher = dispatcher_module.NotificationDispatcher()

    await dispatcher.dispatch_once()

    notification = await db_session.get(
        Notification,
        notification_id,
    )
    await db_session.refresh(notification)

    assert notification.status == "pending"
    assert notification.attempts == 1
    assert notification.next_attempt_at >= (
        datetime.now(timezone.utc) + timedelta(seconds=55)
    )


@pytest.mark.asyncio
async def test_dispatch_recovers_stale_claim_and_delivers_notification(
    incident_service_factory,
    db_session,
    dispatcher_dependencies,
):
    service = incident_service_factory()

    notification_id, _ = await create_pending_notification(
        service,
        db_session,
        "dispatcher-stale-001",
        "dispatcher-stale-thread-001",
    )

    notification = await db_session.get(
        Notification,
        notification_id,
    )

    notification.status = "sending"
    notification.attempts = 1
    notification.locked_at = (
        datetime.now(timezone.utc) - timedelta(minutes=3)
    )
    await db_session.flush()

    dispatcher = dispatcher_module.NotificationDispatcher()

    claimed_count = await dispatcher.dispatch_once()

    await db_session.refresh(notification)

    assert claimed_count == 1
    assert notification.status == "sent"
    assert notification.attempts == 2
    assert notification.locked_at is None
    assert notification.sent_at is not None
    dispatcher_dependencies.assert_awaited_once()


@pytest.mark.asyncio
async def test_dispatch_does_not_claim_notification_already_being_sent(
    incident_service_factory,
    db_session,
    dispatcher_dependencies,
):
    service = incident_service_factory()

    notification_id, _ = await create_pending_notification(
        service,
        db_session,
        "dispatcher-concurrent-001",
        "dispatcher-concurrent-thread-001",
    )

    dispatcher = dispatcher_module.NotificationDispatcher()

    first_count = await dispatcher.dispatch_once()
    second_count = await dispatcher.dispatch_once()

    notification = await db_session.get(
        Notification,
        notification_id,
    )
    await db_session.refresh(notification)

    assert first_count == 1
    assert second_count == 0
    assert notification.status == "sent"
    assert notification.attempts == 1
    dispatcher_dependencies.assert_awaited_once()


@pytest.mark.asyncio
async def test_concurrent_claims_do_not_claim_same_notification(
    test_engine,
    monkeypatch,
):
    session_factory = async_sessionmaker(
        test_engine,
        expire_on_commit=False,
    )

    monkeypatch.setattr(
        incident_service_module,
        "AsyncSessionFactory",
        session_factory,
    )

    service = incident_service_module.IncidentService()

    test_id = uuid4().hex
    fingerprint = f"dispatcher-concurrent-claim-{test_id}"
    thread_id = f"dispatcher-concurrent-claim-thread-{test_id}"

    try:
        async with session_factory() as db_session:
            notification_id, _ = await create_pending_notification(
                service,
                db_session,
                fingerprint,
                thread_id,
            )

        async with session_factory() as session1:
            async with session1.begin():
                repository1 = NotificationRepository(session1)

                first_claim = await repository1.claim_pending_notifications(
                    limit=1
                )

                assert len(first_claim) == 1
                assert first_claim[0].id == notification_id

                # The first transaction still holds its row lock.
                async with session_factory() as session2:
                    async with session2.begin():
                        repository2 = NotificationRepository(session2)

                        second_claim = (
                            await repository2.claim_pending_notifications(
                                limit=1
                            )
                        )

                        assert second_claim == []

        async with session_factory() as session:
            notification = await session.get(
                Notification,
                notification_id,
            )

            assert notification.status == "sending"
            assert notification.attempts == 1

    finally:
        async with session_factory() as session:
            async with session.begin():
                investigation_result = await session.execute(
                    select(Investigation.id).where(
                        Investigation.thread_id == thread_id
                    )
                )
                investigation_id = (
                    investigation_result.scalar_one_or_none()
                )

                incident_result = await session.execute(
                    select(IncidentAlert.incident_id).where(
                        IncidentAlert.fingerprint == fingerprint
                    )
                )
                incident_id = incident_result.scalar_one_or_none()

                if investigation_id is not None:
                    await session.execute(
                        delete(Notification).where(
                            Notification.investigation_id == investigation_id
                        )
                    )
                    await session.execute(
                        delete(InvestigationIncident).where(
                            InvestigationIncident.investigation_id
                            == investigation_id
                        )
                    )
                    await session.execute(
                        delete(Investigation).where(
                            Investigation.id == investigation_id
                        )
                    )

                await session.execute(
                    delete(IncidentAlert).where(
                        IncidentAlert.fingerprint == fingerprint
                    )
                )

                if incident_id is not None:
                    await session.execute(
                        delete(Incident).where(
                            Incident.id == incident_id
                        )
                    )