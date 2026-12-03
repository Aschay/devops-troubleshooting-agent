
import json
import os
import urllib.request
from datetime import datetime, timezone

import pytest


API_URL = os.getenv(
    "DEVOPS_AGENT_ALERT_URL",
    "http://127.0.0.1:8888/api/v1/alerts",
)

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INTEGRATION") != "1",
    reason="Set RUN_LIVE_INTEGRATION=1 to run the live integration test.",
)


def test_image_pull_backoff_live_integration():
    """Send one ImagePullBackOff alert through the running FastAPI service."""

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    payload = {
        "receiver": "DevOpsAgent",
        "status": "firing",
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "KubeContainerWaiting",
                    "severity": "critical",
                    "namespace": "agent-test",
                    "pod": "image-pull-test",
                    "container": "image-pull-test",
                    "reason": "ImagePullBackOff",
                },
                "annotations": {
                    "summary": "Container is unable to pull its image",
                    "description": (
                        "The container image pull failed and the Pod "
                        "is experiencing ImagePullBackOff."
                    ),
                },
                "startsAt": now,
                "endsAt": "0001-01-01T00:00:00Z",
                "generatorURL": "http://localhost:9090/graph",
                "fingerprint": "devops-agent-live-image-pull-test",
            }
        ],
        "groupLabels": {
            "alertname": "KubeContainerWaiting",
            "severity": "critical",
        },
        "commonLabels": {
            "alertname": "KubeContainerWaiting",
            "severity": "critical",
            "namespace": "agent-test",
            "pod": "image-pull-test",
            "reason": "ImagePullBackOff",
        },
        "commonAnnotations": {
            "summary": "Container is unable to pull its image",
        },
        "externalURL": "http://localhost:9093",
        "version": "4",
        "groupKey": "{}:{alertname=\"KubeContainerWaiting\"}",
        "truncatedAlerts": 0,
    }

    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        response_body = response.read().decode("utf-8")

        assert response.status == 202, (
            f"Expected HTTP 202, received {response.status}: "
            f"{response_body}"
        )

        print(f"Alert accepted by FastAPI: {response_body}")
