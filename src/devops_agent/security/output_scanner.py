
"""LLM Guard output scanning."""

from __future__ import annotations

import json
import logging
from typing import Any

from llm_guard import scan_output
from llm_guard.input_scanners.regex import MatchType
from llm_guard.output_scanners import Regex as OutputRegex
from llm_guard.output_scanners import Sensitive

from devops_agent.security.patterns import (
    SECRET_PATTERNS,
    SENSITIVE_FIELD_NAMES,
)

logger = logging.getLogger(__name__)

REDACTED = "[REDACTED]"


class OutputScanError(RuntimeError):
    """Raised when output security scanning fails."""


# PII entities selected to avoid redacting operational identifiers.
PII_ENTITY_TYPES = [
    "PERSON",
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "CREDIT_CARD",
    "US_SSN",
    "IBAN_CODE",
    "US_BANK_NUMBER",
]


_SENSITIVE_SCANNER = Sensitive(
    entity_types=PII_ENTITY_TYPES,
    redact=True,
)

_REGEX_SCANNER = OutputRegex(
    patterns=SECRET_PATTERNS,
    is_blocked=True,
    match_type=MatchType.SEARCH,
    redact=True,
)

_OUTPUT_SCANNERS = [
    _SENSITIVE_SCANNER,
    _REGEX_SCANNER,
]


def _normalize_field_name(name: str) -> str:
    """Normalize field names for sensitive-field matching."""
    return name.strip().lower().replace("-", "_")


def _redact_json_value(value: Any) -> tuple[Any, bool]:
    """
    Recursively redact sensitive values in JSON-compatible objects.

    Kubernetes Secret data and stringData are entirely redacted.
    Other sensitive fields retain their keys and structure.
    """
    changed = False

    if isinstance(value, dict):
        is_kubernetes_secret = (
            str(value.get("kind", "")).lower() == "secret"
            and str(value.get("apiVersion", "")).strip() != ""
        )

        sanitized: dict[str, Any] = {}

        for key, item in value.items():
            normalized_key = _normalize_field_name(str(key))

            if is_kubernetes_secret and normalized_key in {
                "data",
                "stringdata",
            }:
                sanitized[key] = REDACTED
                changed = True
                continue

            if normalized_key in SENSITIVE_FIELD_NAMES or (
                normalized_key.replace("_", "") in {
                    "clientkeydata",
                    "clientcertificatedata",
                    "secretaccesskey",
                }
            ):
                sanitized[key] = REDACTED
                changed = True
                continue

            sanitized_item, item_changed = _redact_json_value(item)
            sanitized[key] = sanitized_item
            changed = changed or item_changed

        return sanitized, changed

    if isinstance(value, list):
        sanitized_list = []

        for item in value:
            sanitized_item, item_changed = _redact_json_value(item)
            sanitized_list.append(sanitized_item)
            changed = changed or item_changed

        return sanitized_list, changed

    return value, False


def _redact_json_text(text: str) -> str:
    """
    Structurally redact sensitive fields when the complete output is JSON.

    Non-JSON text is returned unchanged for LLM Guard scanning.
    """
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text

    try:
        sanitized, changed = _redact_json_value(parsed)

        if not changed:
            return text

        logger.warning(
            "Structural JSON redaction detected sensitive output."
        )

        return json.dumps(
            sanitized,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    except Exception as exc:
        logger.exception("Structural JSON redaction failed.")
        raise OutputScanError(
            "Structural JSON redaction failed."
        ) from exc


def scan_output_text(
    text: str,
    prompt: str = "Sanitize DevOps investigation output.",
) -> str:
    """
    Scan and redact PII and credentials from output.

    Processing order:
    1. Structurally redact sensitive fields in valid JSON.
    2. Run LLM Guard Sensitive scanner.
    3. Run custom credential Regex scanner.

    Detected content is redacted rather than rejected.
    Scanner exceptions fail closed.
    """
    if not isinstance(text, str):
        raise TypeError("Output to security scanner must be a string.")

    sanitized = _redact_json_text(text)

    try:
        sanitized, results_valid, results_score = scan_output(
            _OUTPUT_SCANNERS,
            prompt,
            sanitized,
        )
    except Exception as exc:
        logger.exception("Output security scanning failed.")
        raise OutputScanError(
            "LLM Guard output scanning failed."
        ) from exc

    if not isinstance(sanitized, str):
        raise OutputScanError(
            "LLM Guard returned an invalid sanitized output."
        )

    # Invalid scanner results can mean sensitive content was found
    # and successfully redacted. Keep the sanitized result.
    if isinstance(results_valid, dict):
        for scanner_name, is_valid in results_valid.items():
            if not is_valid:
                logger.warning(
                    "%s detected sensitive output (score=%s)",
                    scanner_name,
                    results_score.get(scanner_name),
                )

    return sanitized
