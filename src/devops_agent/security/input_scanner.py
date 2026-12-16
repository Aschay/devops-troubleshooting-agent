
"""LLM Guard input scanning."""

from __future__ import annotations

import json
import logging
from typing import Any

from llm_guard.input_scanners import Regex as InputRegex
from llm_guard.input_scanners import Secrets
from llm_guard.input_scanners.regex import MatchType

from devops_agent.security.patterns import (
    SECRET_PATTERNS,
    SENSITIVE_FIELD_NAMES,
)

logger = logging.getLogger(__name__)

REDACTED = "[REDACTED]"


class InputScanError(RuntimeError):
    """Raised when input security scanning fails."""


_SECRETS_SCANNER = Secrets(
    redact_mode="all",
)

_REGEX_SCANNER = InputRegex(
    patterns=SECRET_PATTERNS,
    is_blocked=True,
    match_type=MatchType.SEARCH,
    redact=True,
)


def _normalize_field_name(name: str) -> str:
    """Normalize field names for sensitive-field matching."""
    return name.strip().lower().replace("-", "_")


def _redact_json_value(value: Any) -> tuple[Any, bool]:
    """
    Recursively redact sensitive values in a JSON-compatible object.

    Kubernetes Secret data and stringData are entirely redacted.
    Sensitive dictionary fields retain their keys and structure.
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


def _redact_json_text(text: str, source: str) -> str:
    """
    Redact sensitive fields when the complete input is valid JSON.

    Non-JSON text is returned unchanged for the LLM Guard scanners.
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
            "Structural JSON redaction detected sensitive fields in %s",
            source,
        )

        return json.dumps(
            sanitized,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    except Exception as exc:
        logger.exception(
            "Structural JSON redaction failed for %s",
            source,
        )
        raise InputScanError(
            "Structural JSON redaction failed."
        ) from exc


def scan_input_text(text: str, source: str = "input") -> str:
    """
    Scan and redact secrets from input text.

    Processing order:
    1. Structurally redact sensitive fields in valid JSON.
    2. Run LLM Guard Secrets scanner.
    3. Run custom Regex scanner.

    Scanner exceptions fail closed.
    """
    if not isinstance(text, str):
        raise TypeError("Input to security scanner must be a string.")

    sanitized = _redact_json_text(text, source)

    scanners = (
        ("Secrets", _SECRETS_SCANNER),
        ("Regex", _REGEX_SCANNER),
    )

    for scanner_name, scanner in scanners:
        try:
            sanitized, is_valid, risk_score = scanner.scan(sanitized)
        except Exception as exc:
            logger.exception(
                "%s input scanning failed for %s",
                scanner_name,
                source,
            )
            raise InputScanError(
                f"{scanner_name} scanning failed."
            ) from exc

        if not isinstance(sanitized, str):
            raise InputScanError(
                f"{scanner_name} returned an invalid result."
            )

        if not is_valid:
            logger.warning(
                "%s detected sensitive content in %s "
                "(risk_score=%s)",
                scanner_name,
                source,
                risk_score,
            )

    return sanitized
