
"""Validate and sanitize investigation output before persistence."""

from __future__ import annotations

import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from devops_agent.core.config import settings
from devops_agent.security.patterns import SENSITIVE_FIELD_NAMES


REDACTED = "[REDACTED]"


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
        default_factory=dict
    )


class InvestigationOutput(StrictModel):
    report: str = Field(min_length=1, max_length=100_000)
    evidence: Evidence
    specialist_failures: dict[str, SpecialistFailure] = Field(
        default_factory=dict
    )


class InvestigationSanitizationError(RuntimeError):
    """Raised when investigation output cannot be safely sanitized."""


def _normalize_text(value: str) -> str:
    """Normalize Unicode and remove unwanted control characters."""
    value = unicodedata.normalize("NFC", value)

    return "".join(
        char
        for char in value
        if char in "\n\r\t"
        or not unicodedata.category(char).startswith("C")
    )


def _normalize_value(value: Any) -> Any:
    """Recursively normalize strings without changing the data structure."""
    if isinstance(value, str):
        return _normalize_text(value)

    if isinstance(value, list):
        return [_normalize_value(item) for item in value]

    if isinstance(value, tuple):
        return tuple(_normalize_value(item) for item in value)

    if isinstance(value, dict):
        return {
            _normalize_value(key): _normalize_value(item)
            for key, item in value.items()
        }

    return value


def _is_sensitive_field(key: Any) -> bool:
    """Identify dictionary fields whose values must be redacted."""
    if not isinstance(key, str):
        return False

    normalized = key.lower().replace("-", "_")

    return (
        normalized in SENSITIVE_FIELD_NAMES
        or normalized.endswith(
            (
                "_token",
                "_secret",
                "_password",
                "_private_key",
                "_access_key",
            )
        )
    )


def _scan_text(value: str) -> str:
    """Scan text only when security scanning is enabled."""
    if not settings.security_scanning_enabled:
        return value

    # Lazy import: avoid loading LLM Guard when scanning is disabled.
    from devops_agent.security.output_scanner import scan_output_text

    return scan_output_text(value)


def _scan_value(value: Any) -> Any:
    """
    Recursively scan structured evidence.

    When scanning is enabled, sensitive dictionary fields are redacted
    and all other string values are passed through output scanning.
    """
    if isinstance(value, str):
        return _scan_text(value)

    if isinstance(value, list):
        return [_scan_value(item) for item in value]

    if isinstance(value, tuple):
        return tuple(_scan_value(item) for item in value)

    if isinstance(value, dict):
        sanitized = {}

        for key, item in value.items():
            if (
                settings.security_scanning_enabled
                and _is_sensitive_field(key)
            ):
                sanitized[key] = REDACTED
            else:
                sanitized[key] = _scan_value(item)

        return sanitized

    return value


def _sanitize_failures(
    failures: dict[str, SpecialistFailure],
) -> dict[str, dict[str, str]]:
    """Sanitize specialist failure messages while preserving attribution."""
    return {
        name: {
            "error_type": failure.error_type,
            "message": _scan_text(failure.message),
        }
        for name, failure in failures.items()
    }


def sanitize_investigation_output(
    report: str,
    evidence: dict[str, Any],
    specialist_failures: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """
    Validate and sanitize an investigation report, evidence,
    and specialist failures.

    Returns:
        sanitized_report,
        sanitized_evidence,
        sanitized_specialist_failures
    """
    if not isinstance(report, str):
        raise ValueError("Investigation report must be a string.")

    if not isinstance(evidence, dict):
        raise ValueError("Investigation evidence must be a dictionary.")

    if specialist_failures is None:
        specialist_failures = {}

    if not isinstance(specialist_failures, dict):
        raise ValueError("Specialist failures must be a dictionary.")

    normalized_report = _normalize_text(report)
    normalized_evidence = _normalize_value(evidence)
    normalized_failures = _normalize_value(specialist_failures)

    # Validate structure and consistency before scanning.
    validated = InvestigationOutput.model_validate(
        {
            "report": normalized_report,
            "evidence": normalized_evidence,
            "specialist_failures": normalized_failures,
        }
    )

    evidence_failures = {
        name: failure.model_dump()
        for name, failure in validated.evidence.specialist_failures.items()
    }

    output_failures = {
        name: failure.model_dump()
        for name, failure in validated.specialist_failures.items()
    }

    if evidence_failures != output_failures:
        raise ValueError(
            "Evidence specialist failures do not match investigation failures."
        )

    # Scan the report when security scanning is enabled.
    sanitized_report = _scan_text(validated.report)

    # Scan evidence, including serialized MCP tool results.
    sanitized_tool_results = [
        {
            "tool": item.tool,
            "content": _scan_value(item.content),
        }
        for item in validated.evidence.tool_results
    ]

    # Scan specialist failure messages once and reuse the results.
    sanitized_failures = _sanitize_failures(
        validated.specialist_failures
    )

    sanitized_evidence = {
        "tool_results": sanitized_tool_results,
        "specialist_failures": sanitized_failures,
    }

    # Always validate the resulting structure, even when scanning is off.
    sanitized_validated = InvestigationOutput.model_validate(
        {
            "report": sanitized_report,
            "evidence": sanitized_evidence,
            "specialist_failures": sanitized_failures,
        }
    )

    return (
        sanitized_validated.report,
        sanitized_validated.evidence.model_dump(),
        {
            name: failure.model_dump()
            for name, failure in sanitized_validated.specialist_failures.items()
        },
    )


def validate_and_sanitize_failure(
    error: str,
    specialist_failures: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Validate and sanitize a standalone investigation failure."""
    if not isinstance(error, str) or not error.strip():
        raise ValueError("Investigation error must be a non-empty string.")

    if specialist_failures is None:
        specialist_failures = {}

    if not isinstance(specialist_failures, dict):
        raise ValueError("Specialist failures must be a dictionary.")

    normalized_error = _normalize_text(error)
    normalized_failures = _normalize_value(specialist_failures)

    validated_failures = {
        name: SpecialistFailure.model_validate(failure)
        for name, failure in normalized_failures.items()
    }

    sanitized_error = _scan_text(normalized_error)
    sanitized_failures = _sanitize_failures(validated_failures)

    final_failures = {
        name: SpecialistFailure.model_validate(failure).model_dump()
        for name, failure in sanitized_failures.items()
    }

    return sanitized_error, final_failures
