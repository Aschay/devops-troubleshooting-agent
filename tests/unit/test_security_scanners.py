from __future__ import annotations

import json

import pytest

from devops_agent.security.input_scanner import scan_input_text
from devops_agent.security.output_scanner import scan_output_text

TEST_CASES = [
    pytest.param(
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.DUMMY.TEST-TOKEN",
        ["eyJhbGciOiJIUzI1NiJ9.DUMMY.TEST-TOKEN"],
        id="bearer-token",
    ),
    pytest.param(
        (
            "Service account token: "
            "eyJhbGciOiJIUzI1NiJ9."
            "eyJzdWIiOiJzeXN0ZW06c2VydmljZWFjY291bnQifQ."
            "DUMMY-SIGNATURE"
        ),
        [
            (
                "eyJhbGciOiJIUzI1NiJ9."
                "eyJzdWIiOiJzeXN0ZW06c2VydmljZWFjY291bnQifQ."
                "DUMMY-SIGNATURE"
            )
        ],
        id="jwt-token",
    ),
    pytest.param(
        "api_key=sk_test_1234567890abcdef1234567890",
        ["sk_test_1234567890abcdef1234567890"],
        id="api-key",
    ),
    pytest.param(
        "aws_access_key_id=AKIAIOSFODNN7EXAMPLE",
        ["AKIAIOSFODNN7EXAMPLE"],
        id="aws-access-key",
    ),
    pytest.param(
        "github_token=ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghij",
        ["ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghij"],
        id="github-token",
    ),
    pytest.param(
        (
            "-----BEGIN PRIVATE KEY-----\n"
            "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n"
            "-----END PRIVATE KEY-----"
        ),
        ["MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"],
        id="private-key",
    ),
    pytest.param(
        json.dumps(
            {
                "apiVersion": "v1",
                "kind": "Secret",
                "data": {
                    "username": "diagnostic-user",
                    "password": "SuperSecretTestPassword-2026!",
                    "token": "DUMMY-KUBERNETES-TOKEN-2026",
                },
            }
        ),
        [
            "SuperSecretTestPassword-2026!",
            "DUMMY-KUBERNETES-TOKEN-2026",
        ],
        id="kubernetes-secret",
    ),
]

CLEAN_DIAGNOSTIC = (
    "Pod image-pull-test13 is Pending. "
    "Container waiting reason: ImagePullBackOff. "
    "The image nginx:does-not-exist-agent-test13 "
    "could not be pulled."
)


@pytest.mark.parametrize(
    ("original", "sensitive_values"),
    TEST_CASES,
)
def test_input_scanner_removes_sensitive_values(
    original: str,
    sensitive_values: list[str],
) -> None:
    sanitized = scan_input_text(
        original,
        source="pytest:input-scanner",
    )

    assert isinstance(sanitized, str)

    for value in sensitive_values:
        assert value not in sanitized


@pytest.mark.parametrize(
    ("original", "sensitive_values"),
    TEST_CASES,
)
def test_output_scanner_removes_sensitive_values(
    original: str,
    sensitive_values: list[str],
) -> None:
    sanitized = scan_output_text(
        original,
        prompt="Pytest output-scanner security test",
    )

    assert isinstance(sanitized, str)

    for value in sensitive_values:
        assert value not in sanitized


def test_input_scanner_preserves_clean_diagnostic() -> None:
    sanitized = scan_input_text(
        CLEAN_DIAGNOSTIC,
        source="pytest:clean-diagnostic",
    )

    assert sanitized == CLEAN_DIAGNOSTIC


def test_output_scanner_preserves_clean_diagnostic() -> None:
    sanitized = scan_output_text(
        CLEAN_DIAGNOSTIC,
        prompt="Pytest clean diagnostic test",
    )

    assert sanitized == CLEAN_DIAGNOSTIC
