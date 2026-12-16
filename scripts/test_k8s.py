
from __future__ import annotations

import argparse
import asyncio
import json
import logging
from types import SimpleNamespace
from typing import Any

from langchain_core.messages import ToolMessage
from devops_agent.integrations.k8s_mcp_client import get_kubernetes_tools
from devops_agent.agent.tools.kubernetes_tools import (
    discover_resources,
    get_resource,
    list_resources,
    get_events,
    get_pod_logs,
    get_resource_relationships,
)
from devops_agent.agent.subagents.kubernetes_agent import (
    create_kubernetes_agent,
)
from devops_agent.services.investigation_sanitizer import (
    sanitize_investigation_output,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

logger = logging.getLogger("k8s_diagnostic")

NAMESPACE = "agent-test"

PODS = [
    {
        "name": "image-pull-test13",
        "image": "nginx:does-not-exist-agent-test13",
    },
    {
        "name": "image-pull-test320",
        "image": "nginx:does-not-exist-agent-test320",
    },
]


def serialize(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return serialize(content)


async def run_existing_tools() -> dict[str, Any]:
    """Exercise all existing Kubernetes tools directly, without an LLM."""

    results: dict[str, Any] = {}

    async def invoke(name: str, tool: Any, arguments: dict[str, Any]) -> None:
        logger.info("Testing tool=%s args=%s", name, serialize(arguments))

        try:
            result = await tool.ainvoke(arguments)
            results[name] = result

            logger.info(
                "%s completed: success=%s size=%d",
                name,
                result.get("success") if isinstance(result, dict) else "unknown",
                len(serialize(result)),
            )

        except Exception as exc:
            logger.exception("%s failed", name)
            results[name] = {
                "success": False,
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    await invoke("discover_resources", discover_resources, {})

    await invoke(
        "list_resources",
        list_resources,
        {
            "api_version": "v1",
            "kind": "Pod",
            "namespace": NAMESPACE,
            "limit": 100,
        },
    )

    for pod in PODS:
        name = pod["name"]

        await invoke(
            f"{name}.get_resource",
            get_resource,
            {
                "api_version": "v1",
                "kind": "Pod",
                "name": name,
                "namespace": NAMESPACE,
            },
        )

        await invoke(
            f"{name}.get_events",
            get_events,
            {
                "namespace": NAMESPACE,
                "involved_object_name": name,
                "limit": 100,
            },
        )

        await invoke(
            f"{name}.get_pod_logs",
            get_pod_logs,
            {
                "namespace": NAMESPACE,
                "pod_name": name,
                "container": "test",
                "tail_lines": 100,
                "previous": False,
            },
        )

        await invoke(
            f"{name}.get_resource_relationships",
            get_resource_relationships,
            {
                "api_version": "v1",
                "kind": "Pod",
                "name": name,
                "namespace": NAMESPACE,
            },
        )

    return results

async def run_existing_mpc_tools() -> dict[str, Any]:
    """Exercise Kubernetes MCP tools directly, without an LLM."""

    tools = await get_kubernetes_tools()
    results: dict[str, Any] = {}

    for tool in tools:
        logger.info(
            "Available Kubernetes MCP tool: %s",
            tool.name,
        )

    return results

async def run_existing_middleware(
    tool_results: dict[str, Any],
) -> dict[str, Any]:
    """Exercise existing middleware against actual Kubernetes tool results."""

    from devops_agent.agent.tools.tool_result_security import (
        SecretsRedactionMiddleware,
    )

    middleware = SecretsRedactionMiddleware()
    results: dict[str, Any] = {}

    for key, value in tool_results.items():
        tool_name = key.rsplit(".", 1)[-1]

        request = SimpleNamespace(
            tool_call={"name": tool_name}
        )

        original = ToolMessage(
            content=serialize(value),
            tool_call_id=f"diagnostic-{key}",
            name=tool_name,
        )

        async def handler(_request: Any) -> ToolMessage:
            return original

        try:
            processed = await middleware.awrap_tool_call(
                request,
                handler,
            )

            content = message_text(processed.content)

            results[key] = {
                "content": content,
                "original_size": len(original.content),
                "processed_size": len(content),
                "changed": content != original.content,
                "withheld": "[Tool result withheld" in content,
            }

            logger.info(
                "Middleware %s: changed=%s withheld=%s "
                "original_size=%d processed_size=%d",
                key,
                results[key]["changed"],
                results[key]["withheld"],
                results[key]["original_size"],
                results[key]["processed_size"],
            )

        except Exception as exc:
            logger.exception("Middleware test failed for %s", key)
            results[key] = {"error": str(exc)}

    return results

def test_secrets_scanner_directly() -> None:
    from llm_guard.input_scanners import Secrets

    scanner = Secrets(redact_mode="all")

    samples = {
        "password": "My password is SuperSecretTestPassword-2026!",
        "api_key": "api_key=sk_test_1234567890abcdef1234567890",
        "bearer": "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.DUMMY.TEST-TOKEN",
        "private_key": (
            "-----BEGIN PRIVATE KEY-----\n"
            "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n"
            "-----END PRIVATE KEY-----"
        ),
            
        "aws_access_key": "aws_access_key_id = AKIAIOSFODNN7EXAMPLE",

        "github_token": ("github_token =ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghij"),
        "openai_key": ("OPENAI_API_KEY=sk-proj-abcdefghijklmnopqrstuvwxyz1234567890"),
        
    }

    for name, text in samples.items():
        sanitized, is_valid, risk_score = scanner.scan(text)

        print(f"\n{name}")
        print(f"Valid: {is_valid}")
        print(f"Risk score: {risk_score}")
        print(f"Changed: {sanitized != text}")
        print(f"Output: {sanitized}")

async def run_sensitive_data_test() -> dict[str, Any]:
    """Test middleware against synthetic Kubernetes-sensitive data."""

    from devops_agent.agent.tools.tool_result_security import (
        SecretsRedactionMiddleware,
    )

    middleware = SecretsRedactionMiddleware()

    test_cases = {
        "kubernetes_secret": {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": "diagnostic-test-secret",
                "namespace": "agent-test",
            },
            "type": "Opaque",
            "data": {
                "username": "ZGlhZ25vc3RpYw==",
                "password": "SuperSecretTestPassword-2026!",
            },
        },
        "service_account_token": {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": "diagnostic-token",
                "namespace": "agent-test",
            },
            "type": "kubernetes.io/service-account-token",
            "data": {
                "token": "eyJhbGciOiJIUzI1NiJ9.DUMMY.TEST-TOKEN",
            },
        },
        "tls_secret": {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": "diagnostic-tls",
                "namespace": "agent-test",
            },
            "type": "kubernetes.io/tls",
            "data": {
                "tls.crt": (
                    "-----BEGIN CERTIFICATE-----\n"
                    "DUMMY-CERTIFICATE\n"
                    "-----END CERTIFICATE-----"
                ),
                "tls.key": (
                    "-----BEGIN PRIVATE KEY-----\n"
                    "DUMMY-PRIVATE-KEY\n"
                    "-----END PRIVATE KEY-----"
                ),
            },
        },
        "docker_registry": {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": "diagnostic-registry",
                "namespace": "agent-test",
            },
            "type": "kubernetes.io/dockerconfigjson",
            "data": {
                ".dockerconfigjson": json.dumps({
                    "auths": {
                        "registry.example.test": {
                            "username": "test-user",
                            "password": "RegistryTestPassword-2026!",
                            "auth": (
                                "dGVzdC11c2VyOlJlZ2lzdHJ5VGVzdFBhc3N3"
                                "b3JkLTIwMjYh"
                            ),
                        }
                    }
                })
            },
        },
        "pod_diagnostic_with_credential": {
            "success": True,
            "resource": {
                "apiVersion": "v1",
                "kind": "Pod",
                "metadata": {
                    "name": "image-pull-test13",
                    "namespace": "agent-test",
                },
                "status": {
                    "phase": "Pending",
                    "containerStatuses": [{
                        "name": "test",
                        "state": {
                            "waiting": {
                                "reason": "ImagePullBackOff",
                                "message": (
                                    "Failed to pull image. "
                                    "Registry password: "
                                    "PodDiagnosticPassword-2026!"
                                ),
                            }
                        },
                    }],
                },
            },
        },
    }

    sensitive_values = {
        "kubernetes_secret": [
            "SuperSecretTestPassword-2026!",
            "ZGlhZ25vc3RpYw==",
        ],
        "service_account_token": [
            "eyJhbGciOiJIUzI1NiJ9.DUMMY.TEST-TOKEN",
        ],
        "tls_secret": [
            "DUMMY-CERTIFICATE",
            "DUMMY-PRIVATE-KEY",
        ],
        "docker_registry": [
            "RegistryTestPassword-2026!",
            "dGVzdC11c2VyOlJlZ2lzdHJ5VGVzdFBhc3N3b3JkLTIwMjYh",
        ],
        "pod_diagnostic_with_credential": [
            "PodDiagnosticPassword-2026!",
        ],
    }

    results: dict[str, Any] = {}

    for name, payload in test_cases.items():
        original = serialize(payload)

        request = SimpleNamespace(
            tool_call={"name": "diagnostic_test"}
        )

        original_message = ToolMessage(
            content=original,
            tool_call_id=f"secret-test-{name}",
            name="diagnostic_test",
        )

        async def handler(_request: Any) -> ToolMessage:
            return original_message

        try:
            processed = await middleware.awrap_tool_call(
                request,
                handler,
            )

            sanitized = message_text(processed.content)

            remaining = [
                value
                for value in sensitive_values[name]
                if value in sanitized
            ]

            results[name] = {
                "changed": sanitized != original,
                "original_size": len(original),
                "sanitized_size": len(sanitized),
                "sensitive_values_remaining": remaining,
                "all_sensitive_values_removed": not remaining,
                "diagnostic_evidence_preserved": (
                    "ImagePullBackOff" in sanitized
                    and "image-pull-test13" in sanitized
                    if name == "pod_diagnostic_with_credential"
                    else None
                ),
                "output": sanitized,
            }

        except Exception as exc:
            logger.exception("Sensitive data test failed: %s", name)
            results[name] = {
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    return results



async def run_existing_specialist() -> dict[str, Any]:
    """Invoke the Kubernetes specialist and compare original/sanitized output."""

    task = """
namespace="agent-test"
2 alerts
2026-12-16T06:02:11.215Z
alertname="KubePodNotReady"
job="kube-state-metrics"
pod="image-pull-test13"
prometheus="monitoring/k8s"
severity="warning"
2026-12-16T06:02:11.215Z
alertname="KubePodNotReady"
job="kube-state-metrics"
pod="image-pull-test320"
prometheus="monitoring/k8s"
severity="warning"
"""

    print("\n========== KUBERNETES SPECIALIST TEST ==========", flush=True)
    print("\n[INPUT TASK]\n", task.strip(), flush=True)

    agent = await create_kubernetes_agent()

    response = await agent.ainvoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": task,
                }
            ]
        }
    )

    messages = response.get("messages", [])

    tool_calls = []
    tool_messages = []

    for message in messages:
        if getattr(message, "tool_calls", None):
            for call in message.tool_calls:
                entry = {
                    "name": call.get("name"),
                    "args": call.get("args"),
                }
                tool_calls.append(entry)

                print("\n[TOOL CALL]", flush=True)
                print(f"Name: {entry['name']}", flush=True)
                print(f"Arguments:\n{serialize(entry['args'])}", flush=True)

        if isinstance(message, ToolMessage):
            content = message_text(message.content)

            tool_messages.append({
                "name": message.name or "unknown",
                "content": content,
            })

            print("\n[TOOL RESULT]", flush=True)
            print(f"Name: {message.name}", flush=True)
            print(f"Content:\n{content}", flush=True)

    final_message = next(
        (
            message
            for message in reversed(messages)
            if getattr(message, "type", None) == "ai"
            and not getattr(message, "tool_calls", None)
            and message_text(message.content).strip()
        ),
        None,
    )

    report = (
        message_text(final_message.content).strip()
        if final_message
        else ""
    )

    print("\n========== ORIGINAL REPORT ==========", flush=True)
    print(report or "[NO FINAL REPORT]", flush=True)

    # Convert the actual tool messages into sanitizer evidence.
    evidence = {
        "tool_results": [
            {
                "tool": item["name"],
                "content": item["content"],
            }
            for item in tool_messages
        ]
    }

    # The agent's current response does not provide a separate
    # specialist_failures collection in this test.
    specialist_failures = {}

    print("\n========== SANITIZATION ==========", flush=True)

    try:
        sanitized_report, sanitized_evidence, sanitized_failures = (
            sanitize_investigation_output(
                report=report,
                evidence=evidence,
                specialist_failures=specialist_failures,
            )
        )

        print("\n========== SANITIZED REPORT ==========", flush=True)
        print(sanitized_report, flush=True)

        print("\n========== SANITIZED EVIDENCE ==========", flush=True)
        print(
            json.dumps(
                sanitized_evidence,
                indent=2,
                ensure_ascii=False,
                default=str,
            ),
            flush=True,
        )

        print("\n========== SANITIZED SPECIALIST FAILURES ==========", flush=True)
        print(
            json.dumps(
                sanitized_failures,
                indent=2,
                ensure_ascii=False,
                default=str,
            ),
            flush=True,
        )

        print("\n========== COMPARISON ==========", flush=True)
        print(
            f"Report changed: {report != sanitized_report}",
            flush=True,
        )
        print(
            f"Evidence changed: {evidence != sanitized_evidence}",
            flush=True,
        )
        print(
            f"Original report size: {len(report):,}",
            flush=True,
        )
        print(
            f"Sanitized report size: {len(sanitized_report):,}",
            flush=True,
        )

    except Exception as exc:
        logger.exception("Investigation output sanitization failed")
        print(
            f"\nSANITIZATION ERROR: {type(exc).__name__}: {exc}",
            flush=True,
        )

    print("\n========== EXECUTION SUMMARY ==========", flush=True)
    print(f"Messages: {len(messages)}", flush=True)
    print(f"Tool calls: {len(tool_calls)}", flush=True)
    print(f"Tool results: {len(tool_messages)}", flush=True)

    return {
        "task": task.strip(),
        "report": report,
        "tool_calls": tool_calls,
        "tool_messages": tool_messages,
        "message_count": len(messages),
    }

async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--stage",
        choices=["tools", "middleware", "sensitive", "agent"],
        default="tools",
    )
    args = parser.parse_args()

    if args.stage == "agent":
        try:
            await run_existing_specialist()
        except Exception as exc:
            logger.exception("Kubernetes specialist invocation failed")
            print(
                f"\nSPECIALIST ERROR: {type(exc).__name__}: {exc}",
                flush=True,
            )
        return

    output: dict[str, Any] = {
        "stage": args.stage,
    }

    if args.stage == "tools":
        output["tool_results"] = await run_existing_tools()

    elif args.stage == "middleware":
        tool_results = await run_existing_tools()
        output["tool_results"] = tool_results
        output["middleware_results"] = await run_existing_middleware(
            tool_results
        )

    elif args.stage == "sensitive":
        test_secrets_scanner_directly()
        output["sensitive_data_results"] = (
            await run_sensitive_data_test()
        )

    print("\n========== DIAGNOSTIC RESULTS ==========")
    print(json.dumps(output, indent=2, ensure_ascii=False, default=str))




if __name__ == "__main__":
    asyncio.run(main())
