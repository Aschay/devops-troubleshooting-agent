from types import SimpleNamespace
from unittest.mock import AsyncMock
from contextlib import asynccontextmanager
import importlib

import pytest
from sqlalchemy import select

from devops_agent.api.alerts import recover_running_investigations
from devops_agent.database.models import Incident, Investigation, Notification

main_module = importlib.import_module("devops_agent.main")


@pytest.mark.asyncio
async def test_failed_startup_recovery_leaves_investigation_running(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()
    fingerprint = "startup-recovery-001"
    thread_id = "startup-recovery-thread-001"

    alerts = [{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-16T10:00:00Z",
    }]

    result = await service.process_alert_events(alerts)
    incident_id = result[fingerprint]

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

    checkpointer = SimpleNamespace(
        aget_tuple=AsyncMock(return_value=None),
    )

    coordinator = SimpleNamespace(
        ainvoke=AsyncMock(
            side_effect=RuntimeError("Simulated coordinator failure")
        ),
    )

    recovered_count = await recover_running_investigations(
        coordinator,
        checkpointer,
    )

    assert recovered_count == 0
    checkpointer.aget_tuple.assert_awaited_once()
    coordinator.ainvoke.assert_awaited_once()

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()
    await db_session.refresh(investigation)

    assert investigation.status == "running"
    assert investigation.recovery_attempts == 1
    assert investigation.completed_at is None
    assert investigation.error is None

    incident = await db_session.get(Incident, incident_id)

    assert incident is not None
    assert incident.status == "open"
    assert incident.investigation_status == "running"
    assert incident.investigation_thread_id == thread_id


@pytest.mark.asyncio
async def test_completed_checkpoint_is_finalized_without_rerunning_coordinator(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()
    fingerprint = "startup-recovery-completed-001"
    thread_id = "startup-recovery-completed-thread-001"

    alerts = [{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-18T08:00:00Z",
    }]

    result = await service.process_alert_events(alerts)
    incident_id = result[fingerprint]

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        {"status": "firing", "alerts": alerts},
        incidents_to_investigate=result,
    )

    completed_state = {
        "messages": [
            SimpleNamespace(
                content="# Incident Investigation\n\nRoot cause identified."
            )
        ]
    }

    checkpointer = SimpleNamespace(
        aget_tuple=AsyncMock(return_value=object()),
    )

    coordinator = SimpleNamespace(
        aget_state=AsyncMock(
            return_value=SimpleNamespace(
                values=completed_state,
                next=(),
            )
        ),
        ainvoke=AsyncMock(),
    )

    recovered_count = await recover_running_investigations(
        coordinator,
        checkpointer,
    )

    assert recovered_count == 1

    checkpointer.aget_tuple.assert_awaited_once()
    coordinator.aget_state.assert_awaited_once()
    coordinator.ainvoke.assert_not_awaited()

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()

    assert investigation.status == "completed"
    assert investigation.completed_at is not None
    assert investigation.report is not None

    incident = await db_session.get(Incident, incident_id)

    assert incident.status == "open"
    assert incident.investigation_status == "completed"

    notification_result = await db_session.execute(
        select(Notification).where(
            Notification.investigation_id == investigation.id
        )
    )
    notifications = notification_result.scalars().all()

    assert len(notifications) == 1
    assert notifications[0].status == "pending"
    assert notifications[0].attempts == 0


@pytest.mark.asyncio
async def test_unfinished_checkpoint_resumes_and_finalizes_investigation(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()
    fingerprint = "startup-recovery-unfinished-001"
    thread_id = "startup-recovery-unfinished-thread-001"

    alerts = [{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-18T08:00:00Z",
    }]

    result = await service.process_alert_events(alerts)
    incident_id = result[fingerprint]

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        {"status": "firing", "alerts": alerts},
        incidents_to_investigate=result,
    )

    completed_state = {
        "messages": [
            SimpleNamespace(
                content=(
                    "# Incident Investigation\n\n"
                    "Investigation resumed and completed."
                )
            )
        ]
    }

    unfinished_snapshot = SimpleNamespace(
        values={"messages": []},
        next=("prometheus",),
    )

    completed_snapshot = SimpleNamespace(
        values=completed_state,
        next=(),
    )

    checkpointer = SimpleNamespace(
        aget_tuple=AsyncMock(return_value=object()),
    )

    coordinator = SimpleNamespace(
        aget_state=AsyncMock(
            side_effect=[unfinished_snapshot, completed_snapshot]
        ),
        aupdate_state=AsyncMock(),
        ainvoke=AsyncMock(),
    )

    recovered_count = await recover_running_investigations(
        coordinator,
        checkpointer,
    )

    assert recovered_count == 1

    checkpointer.aget_tuple.assert_awaited_once()
    assert coordinator.aget_state.await_count == 2
    #coordinator.aupdate_state.assert_awaited_once()
    coordinator.aupdate_state.assert_not_awaited()
    coordinator.ainvoke.assert_awaited_once()

    invoke_args = coordinator.ainvoke.await_args
    assert invoke_args.args[0] is None
    assert (
        invoke_args.kwargs["config"]["configurable"]["thread_id"]
        == thread_id
    )

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()
    await db_session.refresh(investigation)

    assert investigation.status == "completed"
    assert investigation.completed_at is not None
    assert investigation.report is not None

    incident = await db_session.get(Incident, incident_id)

    assert incident.status == "open"
    assert incident.investigation_status == "completed"

    notification_result = await db_session.execute(
        select(Notification).where(
            Notification.investigation_id == investigation.id
        )
    )
    notifications = notification_result.scalars().all()

    assert len(notifications) == 1
    assert notifications[0].status == "pending"
    assert notifications[0].attempts == 0


@pytest.mark.asyncio
async def test_missing_recovery_payload_marks_investigation_failed(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()
    fingerprint = "startup-recovery-invalid-payload-001"
    thread_id = "startup-recovery-invalid-payload-thread-001"

    alerts = [{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-18T08:00:00Z",
    }]

    result = await service.process_alert_events(alerts)
    incident_id = result[fingerprint]

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        None,
        incidents_to_investigate=result,
    )

    checkpointer = SimpleNamespace(
        aget_tuple=AsyncMock(return_value=None),
    )

    coordinator = SimpleNamespace(
        ainvoke=AsyncMock(),
    )

    recovered_count = await recover_running_investigations(
        coordinator,
        checkpointer,
    )

    assert recovered_count == 0

    checkpointer.aget_tuple.assert_awaited_once()
    coordinator.ainvoke.assert_not_awaited()

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()
    await db_session.refresh(investigation)

    assert investigation.status == "failed"
    assert investigation.error is not None
    assert investigation.recovery_attempts == 0

    incident = await db_session.get(Incident, incident_id)

    assert incident.status == "open"
    assert incident.investigation_status == "failed"

    notification_result = await db_session.execute(
        select(Notification).where(
            Notification.investigation_id == investigation.id
        )
    )
    assert notification_result.scalars().all() == []


@pytest.mark.asyncio
async def test_recovery_attempt_limit_marks_investigation_and_incident_failed(
    incident_service_factory,
    db_session,
):
    service = incident_service_factory()
    fingerprint = "startup-recovery-limit-001"
    thread_id = "startup-recovery-limit-thread-001"

    alerts = [{
        "fingerprint": fingerprint,
        "status": "firing",
        "startsAt": "2026-12-18T08:00:00Z",
    }]

    result = await service.process_alert_events(alerts)
    incident_id = result[fingerprint]

    await service.claim_and_start_investigation(
        [incident_id],
        thread_id,
        {"status": "firing", "alerts": alerts},
        incidents_to_investigate=result,
    )

    checkpointer = SimpleNamespace(
        aget_tuple=AsyncMock(return_value=None),
    )

    coordinator = SimpleNamespace(
        ainvoke=AsyncMock(
            side_effect=RuntimeError("Simulated coordinator failure")
        ),
    )

    # First and second recovery attempts fail.
    for expected_attempt in (1, 2):
        recovered_count = await recover_running_investigations(
            coordinator,
            checkpointer,
        )

        assert recovered_count == 0

        investigation_result = await db_session.execute(
            select(Investigation).where(
                Investigation.thread_id == thread_id
            )
        )
        investigation = investigation_result.scalar_one()
        await db_session.refresh(investigation)

        assert investigation.status == "running"
        assert investigation.recovery_attempts == expected_attempt

    # Third recovery detects the exhausted limit and marks both failed.
    recovered_count = await recover_running_investigations(
        coordinator,
        checkpointer,
    )

    assert recovered_count == 0
    assert coordinator.ainvoke.await_count == 2

    investigation_result = await db_session.execute(
        select(Investigation).where(
            Investigation.thread_id == thread_id
        )
    )
    investigation = investigation_result.scalar_one()
    await db_session.refresh(investigation)

    assert investigation.status == "failed"
    assert investigation.recovery_attempts == 2
    assert investigation.error == "Maximum recovery attempts exhausted."
    assert investigation.completed_at is not None

    incident = await db_session.get(Incident, incident_id)

    assert incident.status == "open"
    assert incident.investigation_status == "failed"


@pytest.mark.asyncio
async def test_application_lifespan_starts_and_stops_services(monkeypatch):
    events = []

    @asynccontextmanager
    async def fake_checkpointer():
        events.append("checkpointer_open")
        try:
            yield object()
        finally:
            events.append("checkpointer_close")

    async def fake_create_coordinator(checkpointer):
        events.append("coordinator_create")
        return object()

    async def fake_start_telegram():
        events.append("telegram_start")

    async def fake_stop_telegram():
        events.append("telegram_stop")

    async def fake_recovery(coordinator, checkpointer):
        events.append("recovery")
        assert coordinator is app.state.coordinator
        return 0

    class FakeDispatcher:
        async def run(self):
            events.append("dispatcher_run")

        async def stop(self):
            events.append("dispatcher_stop")

    app = main_module.app

    monkeypatch.setattr(
        main_module,
        "create_checkpointer",
        fake_checkpointer,
    )
    monkeypatch.setattr(
        main_module,
        "create_coordinator_agent",
        fake_create_coordinator,
    )
    monkeypatch.setattr(
        main_module,
        "start_telegram_bot",
        fake_start_telegram,
    )
    monkeypatch.setattr(
        main_module,
        "stop_telegram_bot",
        fake_stop_telegram,
    )
    monkeypatch.setattr(
        main_module,
        "recover_running_investigations",
        fake_recovery,
    )
    monkeypatch.setattr(
        main_module,
        "NotificationDispatcher",
        FakeDispatcher,
    )

    async with app.router.lifespan_context(app):
        assert app.state.coordinator is not None
        assert "telegram_start" in events
        assert "recovery" in events

    assert events.index("checkpointer_open") < events.index(
        "coordinator_create"
    )
    assert events.index("coordinator_create") < events.index(
        "telegram_start"
    )
    assert events.index("telegram_start") < events.index("recovery")

    assert "dispatcher_run" in events
    assert "dispatcher_stop" in events
    assert "telegram_stop" in events
    assert "checkpointer_close" in events

    assert events.index("dispatcher_stop") < events.index(
        "telegram_stop"
    )
    assert events.index("telegram_stop") < events.index(
        "checkpointer_close"
    )


@pytest.mark.asyncio
async def test_application_lifespan_cleans_up_when_startup_recovery_fails(
    monkeypatch,
):
    import asyncio

    events = []

    @asynccontextmanager
    async def fake_checkpointer():
        events.append("checkpointer_open")
        try:
            yield object()
        finally:
            events.append("checkpointer_close")

    async def fake_create_coordinator(checkpointer):
        events.append("coordinator_create")
        return object()

    async def fake_start_telegram():
        events.append("telegram_start")

    async def fake_stop_telegram():
        events.append("telegram_stop")

    async def fake_recovery(coordinator, checkpointer):
        events.append("recovery")
        await asyncio.sleep(0)
        raise RuntimeError("Simulated startup recovery failure")

    class FakeDispatcher:
        async def run(self):
            events.append("dispatcher_run")

        async def stop(self):
            events.append("dispatcher_stop")

    app = main_module.app

    monkeypatch.setattr(
        main_module, "create_checkpointer", fake_checkpointer
    )
    monkeypatch.setattr(
        main_module, "create_coordinator_agent", fake_create_coordinator
    )
    monkeypatch.setattr(
        main_module, "start_telegram_bot", fake_start_telegram
    )
    monkeypatch.setattr(
        main_module, "stop_telegram_bot", fake_stop_telegram
    )
    monkeypatch.setattr(
        main_module, "recover_running_investigations", fake_recovery
    )
    monkeypatch.setattr(
        main_module, "NotificationDispatcher", FakeDispatcher
    )

    with pytest.raises(
        RuntimeError,
        match="Simulated startup recovery failure",
    ):
        async with app.router.lifespan_context(app):
            pytest.fail("Lifespan should not reach yield")

    assert "dispatcher_run" in events
    assert "dispatcher_stop" in events
    assert "telegram_stop" in events
    assert "checkpointer_close" in events

    assert events.index("dispatcher_stop") < events.index("telegram_stop")
    assert events.index("telegram_stop") < events.index("checkpointer_close")