
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from devops_agent.api.alerts import (
    AlertmanagerWebhook,
    verify_alertmanager_token,
)
from devops_agent.core.config import settings


# ------------------------------------------------------------------
# Alertmanager webhook payload validation
# ------------------------------------------------------------------


def test_valid_webhook_payload_is_accepted():
    payload = {
        "status": "firing",
        "receiver": "DevOpsAgent",
        "groupKey": "{}:{alertname='KubePodNotReady'}",
        "alerts": [
            {
                "status": "firing",
                "fingerprint": "test-fingerprint",
                "startsAt": "2026-12-16T10:00:00Z",
                "labels": {
                    "alertname": "KubePodNotReady",
                    "namespace": "agent-test",
                },
            }
        ],
    }

    webhook = AlertmanagerWebhook.model_validate(payload)

    assert webhook.status == "firing"
    assert webhook.receiver == "DevOpsAgent"
    assert webhook.group_key == payload["groupKey"]
    assert len(webhook.alerts) == 1


def test_missing_status_is_rejected():
    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate(
            {"alerts": []}
        )


def test_alerts_default_to_empty_list():
    webhook = AlertmanagerWebhook.model_validate(
        {"status": "firing"}
    )

    assert webhook.alerts == []


def test_common_labels_and_annotations_default_to_empty_dicts():
    webhook = AlertmanagerWebhook.model_validate(
        {"status": "firing"}
    )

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
    assert webhook.common_annotations == {
        "summary": "Pod unavailable"
    }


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


def test_non_dictionary_alert_entry_is_rejected():
    with pytest.raises(ValidationError):
        AlertmanagerWebhook.model_validate(
            {
                "status": "firing",
                "alerts": ["invalid-alert"],
            }
        )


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

    await verify_alertmanager_token(
        authorization="Bearer test-secret-token"
    )


@pytest.mark.asyncio
async def test_bearer_scheme_is_case_insensitive(monkeypatch):
    monkeypatch.setattr(
        settings,
        "alertmanager_webhook_token",
        "test-secret-token",
    )

    await verify_alertmanager_token(
        authorization="bearer test-secret-token"
    )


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
