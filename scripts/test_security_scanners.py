
from __future__ import annotations

import argparse
import json
import logging
from typing import Any, Callable

from devops_agent.security.input_scanner import scan_input_text
from devops_agent.security.output_scanner import scan_output_text


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

logger = logging.getLogger("security_scanner_test")


TEST_CASES: dict[str, dict[str, Any]] = {
    "bearer_token": {
        "text": (
            "Authorization: Bearer "
            "eyJhbGciOiJIUzI1NiJ9.DUMMY.TEST-TOKEN"
        ),
        "sensitive": [
            "eyJhbGciOiJIUzI1NiJ9.DUMMY.TEST-TOKEN",
        ],
    },
    "jwt_token": {
        "text": (
            "Service account token: "
            "eyJhbGciOiJIUzI1NiJ9."
            "eyJzdWIiOiJzeXN0ZW06c2VydmljZWFjY291bnQifQ."
            "DUMMY-SIGNATURE"
        ),
        "sensitive": [
            "eyJhbGciOiJIUzI1NiJ9."
            "eyJzdWIiOiJzeXN0ZW06c2VydmljZWFjY291bnQifQ."
            "DUMMY-SIGNATURE",
        ],
    },
    "api_key": {
        "text": "api_key=sk_test_1234567890abcdef1234567890",
        "sensitive": [
            "sk_test_1234567890abcdef1234567890",
        ],
    },
    "aws_access_key": {
        "text": "aws_access_key_id=AKIAIOSFODNN7EXAMPLE",
        "sensitive": [
            "AKIAIOSFODNN7EXAMPLE",
        ],
    },
    "github_token": {
        "text": (
            "github_token="
            "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghij"
        ),
        "sensitive": [
            "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghij",
        ],
    },
    "private_key": {
        "text": (
            "-----BEGIN PRIVATE KEY-----\n"
            "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n"
            "-----END PRIVATE KEY-----"
        ),
        "sensitive": [
            "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC",
        ],
    },
    "kubernetes_secret": {
        "text": json.dumps({
            "apiVersion": "v1",
            "kind": "Secret",
            "data": {
                "username": "diagnostic-user",
                "password": "SuperSecretTestPassword-2026!",
                "token": "DUMMY-KUBERNETES-TOKEN-2026",
            },
        }),
        "sensitive": [
            "SuperSecretTestPassword-2026!",
            "DUMMY-KUBERNETES-TOKEN-2026",
        ],
    },
    "clean_diagnostic": {
        "text": (
            "Pod image-pull-test13 is Pending. "
            "Container waiting reason: ImagePullBackOff. "
            "The image nginx:does-not-exist-agent-test13 "
            "could not be pulled."
        ),
        "sensitive": [],
    },
}


def run_stage(
    stage_name: str,
    scanner: Callable[..., str],
) -> dict[str, Any]:
    print(f"\n========== {stage_name.upper()} SCANNER TEST ==========")

    results: dict[str, Any] = {}

    for name, case in TEST_CASES.items():
        original = case["text"]
        sensitive_values = case["sensitive"]

        print(f"\n--- {name} ---")

        try:
            if stage_name == "input":
                sanitized = scanner(
                    original,
                    source=f"test:{stage_name}:{name}",
                )
            else:
                sanitized = scanner(
                    original,
                    prompt=f"Security test: {name}",
                )

            if not isinstance(sanitized, str):
                raise TypeError(
                    f"Expected str, received {type(sanitized).__name__}"
                )

            remaining = [
                value
                for value in sensitive_values
                if value in sanitized
            ]

            detected = sanitized != original

            if sensitive_values:
                passed = not remaining
            else:
                passed = sanitized == original

            result = {
                "passed": passed,
                "detected": detected,
                "changed": detected,
                "sensitive_values_remaining": remaining,
                "original_size": len(original),
                "sanitized_size": len(sanitized),
                "output": sanitized,
            }

            results[name] = result

            print(f"Detected: {detected}")
            print(f"Passed: {passed}")
            print(f"Sensitive values remaining: {remaining}")
            print(f"Output: {sanitized}")

        except Exception as exc:
            logger.exception(
                "%s scanner failed for test case %s",
                stage_name,
                name,
            )

            results[name] = {
                "passed": False,
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

            print(f"ERROR: {type(exc).__name__}: {exc}")

    passed_count = sum(
        result.get("passed", False)
        for result in results.values()
    )

    print(f"\n{stage_name.upper()} SUMMARY")
    print(f"Passed: {passed_count}/{len(results)}")
    print(f"Failed: {len(results) - passed_count}/{len(results)}")

    return results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Test LLM Guard input and output security scanners."
    )

    parser.add_argument(
        "--stage",
        choices=["input", "output", "all"],
        default="all",
    )

    args = parser.parse_args()

    results: dict[str, Any] = {}

    if args.stage in ("input", "all"):
        results["input"] = run_stage(
            "input",
            scan_input_text,
        )

    if args.stage in ("output", "all"):
        results["output"] = run_stage(
            "output",
            scan_output_text,
        )

    print("\n========== FINAL RESULTS ==========")
    print(
        json.dumps(
            results,
            indent=2,
            ensure_ascii=False,
        )
    )

    failed = any(
        not result.get("passed", False)
        for stage_results in results.values()
        for result in stage_results.values()
    )

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
