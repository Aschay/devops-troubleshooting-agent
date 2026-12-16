
import unicodedata
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from devops_agent.services import investigation_sanitizer as sanitizer


@pytest.fixture
def valid_evidence():
    return {
        "tool_results": [
            {
                "tool": "kubernetes",
                "content": {
                    "namespace": "agent-test",
                    "pod": "test-pod",
                    "status": "Running",
                },
            }
        ],
        "specialist_failures": {},
    }


# ------------------------------------------------------------------
# Investigation output validation
# ------------------------------------------------------------------


def test_valid_investigation_output_is_accepted(valid_evidence):
    report = "The pod is running normally."

    result = sanitizer.sanitize_investigation_output(
        report=report,
        evidence=valid_evidence,
    )

    sanitized_report, sanitized_evidence, failures = result

    assert sanitized_report == report
    assert sanitized_evidence["tool_results"] == valid_evidence["tool_results"]
    assert sanitized_evidence["specialist_failures"] == {}
    assert failures == {}


def test_report_must_be_a_string(valid_evidence):
    with pytest.raises(ValueError, match="must be a string"):
        sanitizer.sanitize_investigation_output(
            report=123,
            evidence=valid_evidence,
        )


def test_evidence_must_be_a_dictionary():
    with pytest.raises(ValueError, match="must be a dictionary"):
        sanitizer.sanitize_investigation_output(
            report="Investigation report",
            evidence=[],
        )


def test_empty_report_is_rejected(valid_evidence):
    with pytest.raises(ValidationError):
        sanitizer.sanitize_investigation_output(
            report="",
            evidence=valid_evidence,
        )


def test_unknown_evidence_fields_are_rejected():
    evidence = {
        "tool_results": [],
        "specialist_failures": {},
        "unexpected_field": "unexpected",
    }

    with pytest.raises(ValidationError):
        sanitizer.sanitize_investigation_output(
            report="Investigation report",
            evidence=evidence,
        )


def test_specialist_failures_must_match_evidence():
    evidence = {
        "tool_results": [],
        "specialist_failures": {},
    }

    failures = {
        "kubernetes": {
            "error_type": "ConnectionError",
            "message": "Kubernetes MCP unavailable",
        }
    }

    with pytest.raises(ValueError, match="do not match"):
        sanitizer.sanitize_investigation_output(
            report="Investigation report",
            evidence=evidence,
            specialist_failures=failures,
        )


# ------------------------------------------------------------------
# Text normalization
# ------------------------------------------------------------------


def test_unicode_is_normalized(valid_evidence):
    report = "Cafe\u0301"

    sanitized_report, _, _ = sanitizer.sanitize_investigation_output(
        report=report,
        evidence=valid_evidence,
    )

    assert sanitized_report == unicodedata.normalize("NFC", report)


def test_unwanted_control_characters_are_removed(valid_evidence):
    report = "Pod status:\x00 Running"

    sanitized_report, _, _ = sanitizer.sanitize_investigation_output(
        report=report,
        evidence=valid_evidence,
    )

    assert sanitized_report == "Pod status: Running"
    assert "\x00" not in sanitized_report


def test_allowed_whitespace_is_preserved(valid_evidence):
    report = "Line 1\nLine 2\tValue\r\n"

    sanitized_report, _, _ = sanitizer.sanitize_investigation_output(
        report=report,
        evidence=valid_evidence,
    )

    assert sanitized_report == report


# ------------------------------------------------------------------
# Structured secret redaction
# ------------------------------------------------------------------


def test_sensitive_fields_are_redacted_recursively(
    valid_evidence,
    monkeypatch,
):
    monkeypatch.setattr(
        sanitizer.settings,
        "security_scanning_enabled",
        True,
    )

    # Isolate structural redaction from the external text scanner.
    monkeypatch.setattr(sanitizer, "_scan_text", lambda value: value)

    valid_evidence["tool_results"][0]["content"] = {
        "namespace": "agent-test",
        "token": "secret-token",
        "metadata": {
            "password": "secret-password",
            "api_key": "secret-api-key",
        },
        "environment": [
            {"access_key": "secret-access-key"},
            {"status": "Running"},
        ],
    }

    _, sanitized_evidence, _ = sanitizer.sanitize_investigation_output(
        report="Investigation report",
        evidence=valid_evidence,
    )

    content = sanitized_evidence["tool_results"][0]["content"]

    assert content["namespace"] == "agent-test"
    assert content["token"] == sanitizer.REDACTED
    assert content["metadata"]["password"] == sanitizer.REDACTED
    assert content["metadata"]["api_key"] == sanitizer.REDACTED
    assert content["environment"][0]["access_key"] == sanitizer.REDACTED
    assert content["environment"][1]["status"] == "Running"


def test_sensitive_fields_are_not_redacted_when_scanning_disabled(
    valid_evidence,
    monkeypatch,
):
    monkeypatch.setattr(
        sanitizer.settings,
        "security_scanning_enabled",
        False,
    )

    valid_evidence["tool_results"][0]["content"]["token"] = "test-token"

    _, sanitized_evidence, _ = sanitizer.sanitize_investigation_output(
        report="Investigation report",
        evidence=valid_evidence,
    )

    content = sanitized_evidence["tool_results"][0]["content"]

    assert content["token"] == "test-token"


# ------------------------------------------------------------------
# Standalone failure validation
# ------------------------------------------------------------------


def test_valid_failure_is_accepted():
    error = "Kubernetes MCP connection failed."

    failures = {
        "kubernetes": {
            "error_type": "ConnectionError",
            "message": error,
        }
    }

    sanitized_error, sanitized_failures = (
        sanitizer.validate_and_sanitize_failure(
            error=error,
            specialist_failures=failures,
        )
    )

    assert sanitized_error == error
    assert sanitized_failures["kubernetes"]["error_type"] == "ConnectionError"
    assert sanitized_failures["kubernetes"]["message"] == error


@pytest.mark.parametrize("error", ["", "   ", None, 123])
def test_invalid_failure_error_is_rejected(error):
    with pytest.raises(ValueError, match="non-empty string"):
        sanitizer.validate_and_sanitize_failure(error=error)


def test_invalid_specialist_failure_structure_is_rejected():
    failures = {
        "kubernetes": {
            "error_type": "",
            "message": "Connection failed",
        }
    }

    with pytest.raises(ValidationError):
        sanitizer.validate_and_sanitize_failure(
            error="Investigation failed",
            specialist_failures=failures,
        )


def test_failure_message_is_scanned_when_enabled(monkeypatch):
    monkeypatch.setattr(
        sanitizer.settings,
        "security_scanning_enabled",
        True,
    )

    with patch.object(
        sanitizer,
        "_scan_text",
        side_effect=lambda value: value.replace("secret-value", "[REDACTED]"),
    ):
        error, failures = sanitizer.validate_and_sanitize_failure(
            error="Investigation failed",
            specialist_failures={
                "kubernetes": {
                    "error_type": "ConnectionError",
                    "message": "Token: secret-value",
                }
            },
        )

    assert error == "Investigation failed"
    assert failures["kubernetes"]["message"] == "Token: [REDACTED]"
