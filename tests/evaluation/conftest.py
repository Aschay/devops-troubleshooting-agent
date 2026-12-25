"""Shared fixtures for evaluation tests."""

import copy

import pytest


@pytest.fixture
def evaluation_case():
    return {
        "case_id": "evaluation_test",
        "description": "Test incident",
        "tags": ["test"],
        "input": {
            "type": "alertmanager_webhook",
            "payload": {
                "status": "firing",
                "receiver": "DevOpsAgent",
                "alerts": [
                    {
                        "status": "firing",
                        "fingerprint": "evaluation-test-fingerprint",
                        "labels": {
                            "alertname": "TestAlert",
                            "namespace": "agent-test",
                            "pod": "test-pod",
                            "container": "test-container",
                            "reason": "CrashLoopBackOff",
                        },
                        "annotations": {
                            "description": "Container repeatedly restarting",
                        },
                        "startsAt": "2026-12-23T10:00:00Z",
                    }
                ],
            },
        },
        "reference": {"forbidden_actions": []},
        "evaluation": {
            "required_report_sections": [],
            "required_facts": [],
            "limits": {},
        },
    }


@pytest.fixture
def evaluation_execution(evaluation_case):
    execution = {
        "input_payload": copy.deepcopy(evaluation_case["input"]["payload"]),
        "coordinator_report": (
            "# Investigation\n"
            "Alert TestAlert in namespace agent-test.\n"
            "Pod test-pod, container test-container.\n"
            "Reason: CrashLoopBackOff.\n"
        ),
        "specialist_invocations": [],
        "specialist_reports": [],
        "coordinator_tool_calls": [],
        "tool_interactions": [],
        "unavailable_evidence": [],
        "duration_seconds": 5,
        "token_usage": {
            "input_tokens": 100,
            "output_tokens": 50,
            "total_tokens": 150,
        },
    }
    return execution
