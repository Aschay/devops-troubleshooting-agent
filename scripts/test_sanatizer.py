import json
from unittest.mock import patch

from devops_agent.services import investigation_sanitizer as sanitizer


def run_test(name, fn):
    try:
        fn()
        print(f"PASS: {name}")
    except Exception as exc:
        print(f"FAIL: {name}: {type(exc).__name__}: {exc}")
        raise


def test_clean_report():
    report = "Investigation completed. No credentials were found."
    result, _, _ = sanitizer.sanitize_investigation_output(
        report=report,
        evidence={"tool_results": []},
    )
    assert result == report


def test_bearer_token():
    report = "Authorization: Bearer abcdef1234567890"
    result, _, _ = sanitizer.sanitize_investigation_output(
        report=report,
        evidence={"tool_results": []},
    )
    assert "abcdef1234567890" not in result
    assert "[REDACTED]" in result


def test_kubernetes_jwt():
    token = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJzZXJ2aWNlYWNjb3VudCJ9.signature123"
    report = f"ServiceAccount token: {token}"

    result, _, _ = sanitizer.sanitize_investigation_output(
        report=report,
        evidence={"tool_results": []},
    )
    assert token not in result
    assert "[REDACTED]" in result


def test_serialized_mcp_result():
    secret = "k8s-test-secret-123456"
    content = json.dumps({
        "content": [{
            "type": "text",
            "text": f"token: {secret}"
        }]
    })

    _, evidence, _ = sanitizer.sanitize_investigation_output(
        report="Investigation completed.",
        evidence={
            "tool_results": [
                {"tool": "pods_get", "content": content}
            ]
        },
    )

    sanitized = evidence["tool_results"][0]["content"]
    assert secret not in sanitized
    assert "[REDACTED]" in sanitized


def test_specialist_failure():
    secret = "failure-token-123456"
    failures = {
        "kubernetes": {
            "error_type": "MCPError",
            "message": f"Request failed with Bearer {secret}",
        }
    }

    _, _, sanitized = sanitizer.sanitize_investigation_output(
        report="Investigation completed.",
        evidence={
            "tool_results": [],
            "specialist_failures": failures,
        },
        specialist_failures=failures,
    )

    message = sanitized["kubernetes"]["message"]
    assert secret not in message
    assert "[REDACTED]" in message


def test_invalid_structure():
    try:
        sanitizer.sanitize_investigation_output(
            report="Valid report",
            evidence={"unexpected_field": []},
        )
    except Exception:
        return
    raise AssertionError("Invalid evidence structure was accepted")


def test_scanner_failure_fails_closed():
    with patch.object(
        sanitizer,
        "scan_output",
        side_effect=RuntimeError("simulated scanner failure"),
    ):
        try:
            sanitizer.sanitize_investigation_output(
                report="Valid report",
                evidence={"tool_results": []},
            )
        except sanitizer.InvestigationSanitizationError:
            return

    raise AssertionError("Scanner failure was not rejected")


run_test("clean report unchanged", test_clean_report)
run_test("Bearer token redaction", test_bearer_token)
run_test("Kubernetes JWT redaction", test_kubernetes_jwt)
run_test("serialized MCP result redaction", test_serialized_mcp_result)
run_test("specialist failure redaction", test_specialist_failure)
run_test("Pydantic rejects invalid structure", test_invalid_structure)
run_test("scanner failure fails closed", test_scanner_failure_fails_closed)

print("\nAll sanitizer tests passed.")