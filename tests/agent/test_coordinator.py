
import json

import pytest

from devops_agent.agent.coordinator_agent import (
    _extract_agent_response,
    _run_specialist,
    specialist_execution_context,
)


class FakeAgent:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.call_count = 0

    async def ainvoke(self, input_data):
        self.call_count += 1

        if self.error is not None:
            raise self.error

        return self.response


@pytest.mark.asyncio
async def test_run_specialist_returns_successful_evidence():
    agent = FakeAgent(
        response={
            "messages": [
                type(
                    "Message",
                    (),
                    {"content": "Pod is in ImagePullBackOff"},
                )()
            ]
        }
    )

    with specialist_execution_context():
        result = await _run_specialist(
            name="Kubernetes",
            agent=agent,
            incident="Investigate pod image-pull-test",
        )

    data = json.loads(result)

    assert data["specialist"] == "Kubernetes"
    assert data["status"] == "success"
    assert data["evidence"] == "Pod is in ImagePullBackOff"
    assert data["error"] is None
    assert agent.call_count == 1


@pytest.mark.asyncio
async def test_run_specialist_records_execution_failure():
    agent = FakeAgent(error=RuntimeError("MCP connection failed"))

    with specialist_execution_context() as state:
        result = await _run_specialist(
            name="Kubernetes",
            agent=agent,
            incident="Investigate pod image-pull-test",
        )

        data = json.loads(result)

        assert data["status"] == "failed"
        assert data["specialist"] == "Kubernetes"
        assert data["evidence"] is None
        assert data["error"]["type"] == "RuntimeError"

        assert "Kubernetes" in state.failed_specialists
        assert state.specialist_failures["Kubernetes"]["error_type"] == (
            "RuntimeError"
        )

    assert agent.call_count == 1


@pytest.mark.asyncio
async def test_failed_specialist_is_not_invoked_again():
    agent = FakeAgent(error=RuntimeError("MCP connection failed"))

    with specialist_execution_context():
        first_result = await _run_specialist(
            name="Kubernetes",
            agent=agent,
            incident="First investigation",
        )

        second_result = await _run_specialist(
            name="Kubernetes",
            agent=agent,
            incident="Second investigation",
        )

    first_data = json.loads(first_result)
    second_data = json.loads(second_result)

    assert first_data["status"] == "failed"
    assert second_data["status"] == "skipped"
    assert second_data["error"]["type"] == "PreviouslyFailed"
    assert agent.call_count == 1


@pytest.mark.asyncio
async def test_run_specialist_handles_initialization_failure():
    agent = FakeAgent()

    with specialist_execution_context() as state:
        result = await _run_specialist(
            name="Prometheus",
            agent=None,
            incident="Investigate CPU usage",
            initialization_error=RuntimeError("Initialization failed"),
        )

    data = json.loads(result)

    assert data["status"] == "failed"
    assert data["specialist"] == "Prometheus"
    assert data["error"]["type"] == "RuntimeError"
    assert "Prometheus" in state.failed_specialists
    assert agent.call_count == 0


@pytest.mark.asyncio
async def test_run_specialist_handles_unavailable_agent():
    with specialist_execution_context() as state:
        result = await _run_specialist(
            name="Loki",
            agent=None,
            incident="Investigate application logs",
        )

    data = json.loads(result)

    assert data["status"] == "failed"
    assert data["specialist"] == "Loki"
    assert data["error"]["type"] == "AgentUnavailable"
    assert "Loki" in state.failed_specialists


@pytest.mark.asyncio
async def test_specialist_failure_state_is_isolated_between_investigations():
    with specialist_execution_context() as first_state:
        first_state.failed_specialists.add("Kubernetes")

    with specialist_execution_context() as second_state:
        assert second_state.failed_specialists == set()
        assert second_state.specialist_failures == {}


def test_extract_agent_response_from_string_content():
    response = {
        "messages": [
            type("Message", (), {"content": "Investigation complete"})()
        ]
    }

    assert _extract_agent_response(response) == "Investigation complete"


def test_extract_agent_response_from_text_blocks():
    response = {
        "messages": [
            type(
                "Message",
                (),
                {
                    "content": [
                        {"type": "text", "text": "First finding"},
                        {"type": "image", "data": "ignored"},
                        {"type": "text", "text": "Second finding"},
                    ]
                },
            )()
        ]
    }

    assert _extract_agent_response(response) == (
        "First finding\nSecond finding"
    )

@pytest.mark.asyncio
async def test_other_specialists_remain_usable_after_execution_failure():
    prometheus = FakeAgent(error=RuntimeError("Prometheus unavailable"))
    loki = FakeAgent(
        response={
            "messages": [
                type("Message", (), {"content": "Loki evidence found"})()
            ]
        }
    )
    kubernetes = FakeAgent(
        response={
            "messages": [
                type("Message", (), {"content": "Kubernetes evidence found"})()
            ]
        }
    )

    with specialist_execution_context() as state:
        prometheus_result = await _run_specialist(
            name="Prometheus",
            agent=prometheus,
            incident="Investigate the incident",
        )

        loki_result = await _run_specialist(
            name="Loki",
            agent=loki,
            incident="Investigate the incident",
        )

        kubernetes_result = await _run_specialist(
            name="Kubernetes",
            agent=kubernetes,
            incident="Investigate the incident",
        )

        prometheus_retry_result = await _run_specialist(
            name="Prometheus",
            agent=prometheus,
            incident="Investigate the incident",
        )

    assert json.loads(prometheus_result)["status"] == "failed"
    assert json.loads(loki_result)["status"] == "success"
    assert json.loads(kubernetes_result)["status"] == "success"
    assert json.loads(prometheus_retry_result)["status"] == "skipped"

    assert state.failed_specialists == {"Prometheus"}

    assert prometheus.call_count == 1
    assert loki.call_count == 1
    assert kubernetes.call_count == 1
