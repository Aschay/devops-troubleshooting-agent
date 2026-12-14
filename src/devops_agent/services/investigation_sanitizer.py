
"""Validate and redact investigation output before persistence."""

import re
import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


REDACTED = "[REDACTED]"

SENSITIVE_KEYS = {
    "password",
    "passwd",
    "pwd",
    "secret",
    "client_secret",
    "api_key",
    "apikey",
    "access_token",
    "refresh_token",
    "auth_token",
    "token",
    "authorization",
    "cookie",
    "set_cookie",
}

SECRET_ASSIGNMENT_RE = re.compile(
    r"""(?i)(?P<prefix>\b(?:password|passwd|pwd|client[_-]?secret|api[_-]?key|access[_-]?token|refresh[_-]?token)\b\s*[:=]\s*)(?P<value>"[^"]*"|'[^']*'|[^\s,;]+)"""
)
AUTH_HEADER_RE = re.compile(
    r"(?i)(\bauthorization\s*[:=]\s*)(?:bearer|basic)\s+[^\s,;]+"
)
BEARER_TOKEN_RE = re.compile(
    r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]+=*"
)
PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL,
)
KNOWN_TOKEN_RE = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|glpat-[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{10,})\b"
)
URL_CREDENTIALS_RE = re.compile(
    r"(?i)(://[^:/\s]+:)[^@/\s]+(@)"
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolResult(StrictModel):
    tool: str = Field(min_length=1, max_length=128)
    content: Any


class SpecialistFailure(StrictModel):
    error_type: str = Field(min_length=1, max_length=256)
    message: str = Field(max_length=4000)


class Evidence(StrictModel):
    tool_results: list[ToolResult] = Field(max_length=500)
    specialist_failures: dict[str, SpecialistFailure] = Field(
        default_factory=dict,
    )


class InvestigationOutput(StrictModel):
    report: str = Field(min_length=1, max_length=100_000)
    evidence: Evidence
    specialist_failures: dict[str, SpecialistFailure] = Field(
        default_factory=dict,
    )


def _normalize_text(value: str) -> str:
    """Normalize Unicode and remove control characters except whitespace."""

    normalized = unicodedata.normalize("NFC", value)

    return "".join(
        character
        for character in normalized
        if character in "\n\r\t"
        or unicodedata.category(character) != "Cc"
    )


def _normalize_value(value: Any) -> Any:
    if isinstance(value, str):
        return _normalize_text(value)

    if isinstance(value, list):
        return [_normalize_value(item) for item in value]

    if isinstance(value, dict):
        return {
            key: _normalize_value(item)
            for key, item in value.items()
        }

    return value


def _is_sensitive_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False

    normalized = key.strip().lower().replace("-", "_")

    return (
        normalized in SENSITIVE_KEYS
        or normalized.endswith("_password")
        or normalized.endswith("_secret")
        or normalized.endswith("_token")
        or normalized.endswith("_api_key")
    )


def _redact_text(value: str) -> str:
    value = PRIVATE_KEY_RE.sub(REDACTED, value)

    value = SECRET_ASSIGNMENT_RE.sub(
        lambda match: f"{match.group('prefix')}{REDACTED}",
        value,
    )

    value = AUTH_HEADER_RE.sub(
        lambda match: f"{match.group(1)}{REDACTED}",
        value,
    )

    value = BEARER_TOKEN_RE.sub(
        f"Bearer {REDACTED}",
        value,
    )

    value = KNOWN_TOKEN_RE.sub(REDACTED, value)

    value = URL_CREDENTIALS_RE.sub(
        lambda match: (
            f"{match.group(1)}{REDACTED}{match.group(2)}"
        ),
        value,
    )

    return value


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_text(value)

    if isinstance(value, list):
        return [_redact_value(item) for item in value]

    if isinstance(value, dict):
        return {
            key: (
                REDACTED
                if _is_sensitive_key(key)
                else _redact_value(item)
            )
            for key, item in value.items()
        }

    return value


def sanitize_investigation_output(
    report: str,
    evidence: dict[str, Any],
    specialist_failures: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Normalize, validate, and redact output before persistence."""

    # Validate input types before normalization.
    if not isinstance(report, str) or not report.strip():
        raise ValueError("Investigation report must be a non-empty string.")

    if not isinstance(evidence, dict):
        raise ValueError("Investigation evidence must be an object.")

    if specialist_failures is None:
        specialist_failures = {}
    elif not isinstance(specialist_failures, dict):
        raise ValueError("Specialist failures must be an object.")

    normalized_report = _normalize_text(report)
    normalized_evidence = _normalize_value(evidence)
    normalized_failures = _normalize_value(specialist_failures)

    evidence_failures = normalized_evidence.get(
        "specialist_failures",
        normalized_failures,
    )

    if evidence_failures != normalized_failures:
        raise ValueError(
            "Evidence and investigation specialist failures do not match."
        )

    normalized_evidence["specialist_failures"] = normalized_failures

    # Structural validation using the existing Pydantic models.
    output = InvestigationOutput.model_validate(
        {
            "report": normalized_report,
            "evidence": normalized_evidence,
            "specialist_failures": normalized_failures,
        }
    )

    # Redact only after successful validation.
    sanitized_report = _redact_text(output.report)

    sanitized_evidence = _redact_value(
        output.evidence.model_dump(mode="python")
    )

    sanitized_failures = _redact_value(
        output.specialist_failures
    )

    return (
        sanitized_report,
        sanitized_evidence,
        sanitized_failures,
    )


def validate_and_sanitize_failure(
    error: str,
    specialist_failures: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Validate and redact investigation failure data."""

    if not isinstance(error, str) or not error.strip():
        raise ValueError("Investigation error must be a non-empty string.")

    if specialist_failures is None:
        specialist_failures = {}
    elif not isinstance(specialist_failures, dict):
        raise ValueError("Specialist failures must be an object.")

    normalized_error = _normalize_text(error)
    normalized_failures = _normalize_value(specialist_failures)

    validated_failures = {}

    for name, failure in normalized_failures.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError(
                "Specialist failure names must be non-empty strings."
            )

        validated_failures[name] = (
            SpecialistFailure.model_validate(failure).model_dump()
        )

    return (
        _redact_text(normalized_error),
        _redact_value(validated_failures),
    )
