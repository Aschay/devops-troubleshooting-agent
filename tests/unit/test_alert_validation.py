import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from devops_agent.api.alerts import (
    AlertmanagerWebhook,
    verify_alertmanager_token,
)
from devops_agent.core.config import settings


def _valid_alert(**overrides):
    alert = {
        "status": "firing",
        "fingerprint": "test-fingerprint",
        "startsAt": "2026-12-16T10:00:00Z",
        "labels": {
            "alertname": "KubePodNotReady",
            "namespace": "agent-test",
        },
    }
    alert.update(overrides)
    return alert


def test_valid_webhook_payload_is_accepted():
    payload = {
        "status": "firing",
        "receiver": "DevOpsAgent",
        "groupKey": "{}:{alertname='KubePodNotReady'}",
        "alerts": [_valid_alert()],
    }

    webhook = AlertmanagerWebhook.model_validate(payload)

    assert webhook.status == "firing"
    assert webhook.receiver == "DevOpsAgent"
    assert webhook.group_key == payload["groupKey"]
    assert len(webhook.alerts) == 1


@pytest.mark.parametrize(
    "status",
    [
        None,
        "",
        "pending",
        "unknown",
        1,
    ],
)
def test_invalid_top_level_status_is_rejected(status):
    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate(
            {
                "status": status,
                "alerts": [],
            }
        )


def test_missing_status_is_rejected():
    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate({"alerts": []})


def test_alerts_default_to_empty_list():
    webhook = AlertmanagerWebhook.model_validate({"status": "firing"})

    assert webhook.alerts == []


def test_empty_alerts_list_is_accepted():
    webhook = AlertmanagerWebhook.model_validate(
        {
            "status": "resolved",
            "alerts": [],
        }
    )

    assert webhook.alerts == []


def test_common_labels_and_annotations_default_to_empty_dicts():
    webhook = AlertmanagerWebhook.model_validate({"status": "firing"})

    assert webhook.common_labels == {}
    assert webhook.common_annotations == {}


def test_alertmanager_field_aliases_are_supported():
    webhook = AlertmanagerWebhook.model_validate(
        {
            "status": "firing",
            "groupKey": "group-1",
            "commonLabels": {"severity": "critical"},
            "commonAnnotations": {"summary": "Pod unavailable"},
        }
    )

    assert webhook.group_key == "group-1"
    assert webhook.common_labels == {"severity": "critical"}
    assert webhook.common_annotations == {"summary": "Pod unavailable"}


def test_python_field_names_are_also_supported():
    webhook = AlertmanagerWebhook.model_validate(
        {
            "status": "firing",
            "group_key": "group-1",
            "common_labels": {"severity": "warning"},
            "common_annotations": {"summary": "Test"},
        }
    )

    assert webhook.group_key == "group-1"
    assert webhook.common_labels == {"severity": "warning"}
    assert webhook.common_annotations == {"summary": "Test"}


def test_unknown_webhook_fields_are_preserved():
    webhook = AlertmanagerWebhook.model_validate(
        {
            "status": "firing",
            "custom_field": "custom-value",
        }
    )

    assert webhook.model_extra["custom_field"] == "custom-value"


def test_unknown_alert_fields_are_preserved():
    webhook = AlertmanagerWebhook.model_validate(
        {
            "status": "firing",
            "alerts": [
                _valid_alert(customAlertField="custom-value"),
            ],
        }
    )

    assert webhook.alerts[0]["customAlertField"] == "custom-value"


def test_non_dictionary_alert_entry_is_rejected():
    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate(
            {
                "status": "firing",
                "alerts": ["invalid-alert"],
            }
        )


@pytest.mark.parametrize(
    "fingerprint",
    [
        None,
        "",
        " ",
        "f" * 256,
        123,
    ],
)
def test_invalid_fingerprint_is_rejected(fingerprint):
    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate(
            {
                "status": "firing",
                "alerts": [
                    _valid_alert(fingerprint=fingerprint),
                ],
            }
        )


def test_missing_fingerprint_is_rejected():
    alert = _valid_alert()
    del alert["fingerprint"]

    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate(
            {
                "status": "firing",
                "alerts": [alert],
            }
        )


def test_maximum_length_fingerprint_is_accepted():
    fingerprint = "f" * 255

    webhook = AlertmanagerWebhook.model_validate(
        {
            "status": "firing",
            "alerts": [
                _valid_alert(fingerprint=fingerprint),
            ],
        }
    )

    assert webhook.alerts[0]["fingerprint"] == fingerprint


@pytest.mark.parametrize(
    "status",
    [
        None,
        "",
        "pending",
        "unknown",
        1,
    ],
)
def test_invalid_per_alert_status_is_rejected(status):
    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate(
            {
                "status": "firing",
                "alerts": [
                    _valid_alert(status=status),
                ],
            }
        )


def test_missing_per_alert_status_uses_webhook_status():
    webhook = AlertmanagerWebhook.model_validate(
        {
            "status": "resolved",
            "alerts": [
                _valid_alert_without_status(),
            ],
        }
    )

    # Validation must not mutate the original alert dictionary.
    assert "status" not in webhook.alerts[0]


def _valid_alert_without_status():
    alert = _valid_alert()
    del alert["status"]
    return alert


@pytest.mark.parametrize(
    "starts_at",
    [
        None,
        "",
        "invalid-timestamp",
        "2026-12-16T10:00:00",
        123,
    ],
)
def test_invalid_starts_at_is_rejected(starts_at):
    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate(
            {
                "status": "firing",
                "alerts": [
                    _valid_alert(startsAt=starts_at),
                ],
            }
        )


def test_missing_starts_at_is_rejected():
    alert = _valid_alert()
    del alert["startsAt"]

    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate(
            {
                "status": "firing",
                "alerts": [alert],
            }
        )


def test_timezone_aware_timestamp_with_offset_is_accepted():
    webhook = AlertmanagerWebhook.model_validate(
        {
            "status": "firing",
            "alerts": [
                _valid_alert(startsAt="2026-12-16T11:00:00+01:00"),
            ],
        }
    )

    assert len(webhook.alerts) == 1


# ------------------------------------------------------------------
# Alertmanager Bearer authentication
# ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_valid_bearer_token_is_accepted(monkeypatch):
    monkeypatch.setattr(
        settings,
        "alertmanager_webhook_token",
        "test-secret-token",
    )

    await verify_alertmanager_token(authorization="Bearer test-secret-token")


@pytest.mark.asyncio
async def test_bearer_scheme_is_case_insensitive(monkeypatch):
    monkeypatch.setattr(
        settings,
        "alertmanager_webhook_token",
        "test-secret-token",
    )

    await verify_alertmanager_token(authorization="bearer test-secret-token")


@pytest.mark.parametrize(
    "authorization",
    [
        None,
        "",
        "test-secret-token",
        "Basic test-secret-token",
        "Bearer",
        "Bearer wrong-token",
    ],
)
@pytest.mark.asyncio
async def test_invalid_authorization_is_rejected(
    monkeypatch,
    authorization,
):
    monkeypatch.setattr(
        settings,
        "alertmanager_webhook_token",
        "test-secret-token",
    )

    with pytest.raises(HTTPException) as exc_info:
        await verify_alertmanager_token(authorization=authorization)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Unauthorized"
    assert exc_info.value.headers["WWW-Authenticate"] == "Bearer"
