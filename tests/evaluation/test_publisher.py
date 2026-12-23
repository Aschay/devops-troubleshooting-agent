import json
import sys
from unittest.mock import MagicMock

from evals import publish_langsmith


def write_json(path, data):
    path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )


def test_publisher_dry_run_does_not_contact_langsmith(
    tmp_path,
    monkeypatch,
):
    case = {
        "case_id": "evaluation_test",
        "input": {
            "type": "alertmanager_webhook",
            "payload": {
                "alerts": [
                    {
                        "status": "firing",
                        "fingerprint": "test-fingerprint",
                        "labels": {
                            "alertname": "TestAlert",
                            "namespace": "agent-test",
                        },
                        "startsAt": "2026-12-23T10:00:00Z",
                    }
                ],
            },
        },
        "reference": {},
    }

    dataset_path = tmp_path / "incidents.jsonl"
    dataset_path.write_text(
        json.dumps(case) + "\n",
        encoding="utf-8",
    )

    execution_file = tmp_path / "execution.json"
    write_json(
        execution_file,
        {
            "schema_version": "1.0",
            "execution_id": "execution-123",
            "case_id": "evaluation_test",
            "recorded_at": "2026-12-23T10:00:00+00:00",
            "execution": {
                "coordinator_report": "Test report",
                "specialist_invocations": [],
                "specialist_reports": [],
                "coordinator_tool_calls": [],
                "tool_interactions": [],
                "unavailable_evidence": [],
                "token_usage": {},
                "duration_seconds": 5,
            },
        },
    )

    evaluation_file = tmp_path / "evaluation.json"
    write_json(
        evaluation_file,
        {
            "schema_version": "1.0",
            "execution_id": "execution-123",
            "case_id": "evaluation_test",
            "evaluation_type": "deterministic",
            "evaluation": {
                "summary": {
                    "success": True,
                }
            },
        },
    )

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "publish_langsmith",
            "--result-file",
            str(execution_file),
            "--result-file",
            str(evaluation_file),
            "--dataset-file",
            str(dataset_path),
            "--dry-run",
        ],
    )

    configure_langsmith = MagicMock()
    langsmith_client = MagicMock()

    monkeypatch.setattr(
        publish_langsmith,
        "configure_langsmith",
        configure_langsmith,
    )
    monkeypatch.setattr(
        publish_langsmith,
        "Client",
        langsmith_client,
    )

    publish_langsmith.main()

    configure_langsmith.assert_not_called()
    langsmith_client.assert_not_called()
