from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from devops_agent.database.services import incident_service as service_module
from devops_agent.database.services.incident_service import (
    IncidentService,
    parse_alert_starts_at,
)


class AsyncContextManager:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False


@pytest.fixture
def service():
    return IncidentService()


@pytest.fixture
def mock_database(monkeypatch):
    session = MagicMock()
    session.begin.return_value = AsyncContextManager(None)

    monkeypatch.setattr(
        service_module,
        "AsyncSessionFactory",
        lambda: AsyncContextManager(session),
    )

    return session


@pytest.fixture
def mock_repository(monkeypatch):
    repository = MagicMock()

    repository.lock_fingerprint = AsyncMock()
    repository.get_alert_association = AsyncMock()
    repository.get_incident = AsyncMock()
    repository.create_incident = AsyncMock()
    repository.create_alert_association = MagicMock()
    repository.update_alert_association = MagicMock()
    repository.update_incident_status = MagicMock()

    monkeypatch.setattr(
        service_module,
        "IncidentRepository",
        lambda session: repository,
    )

    return repository


# ------------------------------------------------------------------
# Timestamp parsing
# ------------------------------------------------------------------


def test_parse_valid_timestamp():
    result = parse_alert_starts_at("2026-12-16T10:00:00Z")

    assert result == datetime(2026, 12, 16, 10, 0, tzinfo=UTC)


def test_parse_timestamp_with_offset():
    result = parse_alert_starts_at("2026-12-16T11:00:00+01:00")

    assert result == datetime(2026, 12, 16, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "invalid-timestamp",
        "2026-12-16T10:00:00",
        123,
    ],
)
def test_parse_invalid_timestamp_returns_none(value):
    assert parse_alert_starts_at(value) is None


# ------------------------------------------------------------------
# Service input validation
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    "alert",
    [
        {
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        },
        {
            "fingerprint": "",
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        },
        {
            "fingerprint": "f" * 256,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        },
        {
            "fingerprint": "invalid-status",
            "status": "pending",
            "startsAt": "2026-12-16T10:00:00Z",
        },
        {
            "fingerprint": "invalid-starts-at",
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00",
        },
    ],
)
@pytest.mark.asyncio
async def test_invalid_alert_event_is_rejected_before_database_access(
    service,
    monkeypatch,
    alert,
):
    def unexpected_database_access():
        pytest.fail("Database must not be accessed for invalid alert input.")

    monkeypatch.setattr(
        service_module,
        "AsyncSessionFactory",
        unexpected_database_access,
    )

    with pytest.raises(ValueError):
        await service.process_alert_events([alert])


# ------------------------------------------------------------------
# Alert lifecycle
# ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_new_firing_alert_creates_incident(
    service,
    mock_database,
    mock_repository,
):
    incident_id = uuid4()
    fingerprint = "test-fingerprint"

    mock_repository.get_alert_association.return_value = None
    mock_repository.create_incident.return_value = SimpleNamespace(id=incident_id)

    alerts = [
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)

    assert result == {fingerprint: incident_id}

    mock_repository.lock_fingerprint.assert_awaited_once_with(fingerprint)
    mock_repository.create_incident.assert_awaited_once()
    mock_repository.create_alert_association.assert_called_once()

    association_kwargs = mock_repository.create_alert_association.call_args.kwargs

    assert association_kwargs["fingerprint"] == fingerprint
    assert association_kwargs["incident_id"] == incident_id
    assert association_kwargs["starts_at"] == datetime(
        2026, 12, 16, 10, 0, tzinfo=UTC
    )


@pytest.mark.asyncio
async def test_existing_firing_alert_reuses_pending_incident(
    service,
    mock_database,
    mock_repository,
):
    incident_id = uuid4()
    fingerprint = "existing-fingerprint"

    association = SimpleNamespace(incident_id=incident_id)
    incident = SimpleNamespace(
        id=incident_id,
        status="open",
        investigation_status="pending",
    )

    mock_repository.get_alert_association.return_value = association
    mock_repository.get_incident.return_value = incident

    alerts = [
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)

    assert result == {fingerprint: incident_id}

    mock_repository.create_incident.assert_not_awaited()
    mock_repository.update_alert_association.assert_called_once()


@pytest.mark.asyncio
async def test_existing_completed_incident_is_not_reinvestigated(
    service,
    mock_database,
    mock_repository,
):
    incident_id = uuid4()
    fingerprint = "completed-fingerprint"

    association = SimpleNamespace(incident_id=incident_id)
    incident = SimpleNamespace(
        id=incident_id,
        status="open",
        investigation_status="completed",
    )

    mock_repository.get_alert_association.return_value = association
    mock_repository.get_incident.return_value = incident

    alerts = [
        {
            "fingerprint": fingerprint,
            "status": "firing",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)

    assert result == {}

    mock_repository.create_incident.assert_not_awaited()
    mock_repository.update_alert_association.assert_called_once()


@pytest.mark.asyncio
async def test_resolved_alert_marks_incident_resolved(
    service,
    mock_database,
    mock_repository,
):
    incident_id = uuid4()
    fingerprint = "resolved-fingerprint"

    association = SimpleNamespace(incident_id=incident_id)
    incident = SimpleNamespace(
        id=incident_id,
        status="open",
        investigation_status="completed",
    )

    mock_repository.get_alert_association.return_value = association
    mock_repository.get_incident.return_value = incident

    alerts = [
        {
            "fingerprint": fingerprint,
            "status": "resolved",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)

    assert result == {}

    mock_repository.update_alert_association.assert_called_once()
    mock_repository.update_incident_status.assert_called_once_with(
        incident,
        "resolved",
    )


@pytest.mark.asyncio
async def test_unknown_resolved_alert_is_ignored(
    service,
    mock_database,
    mock_repository,
):
    mock_repository.get_alert_association.return_value = None

    alerts = [
        {
            "fingerprint": "unknown-fingerprint",
            "status": "resolved",
            "startsAt": "2026-12-16T10:00:00Z",
        }
    ]

    result = await service.process_alert_events(alerts)

    assert result == {}

    mock_repository.create_incident.assert_not_awaited()
    mock_repository.update_incident_status.assert_not_called()


@pytest.mark.asyncio
async def test_resolved_takes_precedence_over_firing_in_same_batch(
    service,
    mock_database,
    mock_repository,
):
    fingerprint = "duplicate-fingerprint"
    mock_repository.get_alert_association.return_value = None

    alerts = [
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

    result = await service.process_alert_events(alerts)

    assert result == {}

    mock_repository.create_incident.assert_not_awaited()
    mock_repository.create_alert_association.assert_not_called()


@pytest.mark.asyncio
async def test_firing_after_resolution_creates_new_incident(
    service,
    mock_database,
    mock_repository,
):
    fingerprint = "resolved-then-firing"
    original_incident_id = uuid4()
    new_incident_id = uuid4()

    association = SimpleNamespace(incident_id=original_incident_id)

    resolved_incident = SimpleNamespace(
        id=original_incident_id,
        status="resolved",
        investigation_status="completed",
    )

    new_incident = SimpleNamespace(
        id=new_incident_id,
        status="open",
        investigation_status="pending",
    )

    new_starts_at = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)

    mock_repository.get_alert_association.return_value = association
    mock_repository.get_incident.return_value = resolved_incident
    mock_repository.create_incident.return_value = new_incident

    result = await service.process_alert_events(
        [
            {
                "fingerprint": fingerprint,
                "status": "firing",
                "startsAt": "2026-12-18T10:00:00Z",
            }
        ]
    )

    assert result == {fingerprint: new_incident_id}

    mock_repository.create_incident.assert_awaited_once()

    mock_repository.update_alert_association.assert_called_once()
    update_kwargs = mock_repository.update_alert_association.call_args.kwargs

    assert update_kwargs["incident_id"] == new_incident_id
    assert update_kwargs["starts_at"] == new_starts_at