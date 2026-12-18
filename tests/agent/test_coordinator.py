
import json
from types import SimpleNamespace

import pytest
from langgraph.types import Command

from devops_agent.agent import coordinator_agent as coordinator_module


class FakeAgent:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.call_count = 0
        self.received_input = None

    async def ainvoke(self, input_data):
        self.call_count += 1
        self.received_input = input_data

        if self.error is not None:
            raise self.error

        return self.response


@pytest.fixture(autouse=True)
def clear_specialist_cache():
    coordinator_module._agents.clear()
    coordinator_module._agent_locks.clear()

    yield

    coordinator_module._agents.clear()
    coordinator_module._agent_locks.clear()


def make_runtime(
    *,
    failed_specialists=None,
    specialist_failures=None,
    alert_context=None,
):
    return SimpleNamespace(
        state={
            "failed_specialists": failed_specialists or [],
            "specialist_failures": specialist_failures or [],
            "alert_context": alert_context or {},
        },
        tool_call_id="test-tool-call",
    )


def get_failure_data(result):
    assert isinstance(result, Command)

    tool_message = result.update["messages"][0]
    return json.loads(tool_message.content)


def apply_command_update(runtime, result):
    """Simulate the graph applying a returned Command to its state."""

    runtime.state.update(result.update)


@pytest.mark.asyncio
async def test_run_specialist_returns_successful_evidence():
    agent = FakeAgent(
        response={
            "messages": [
                SimpleNamespace(content="Pod is in ImagePullBackOff")
            ]
        }
    )
    runtime = make_runtime(
        alert_context={
            "fingerprint-1": {
                "starts_at": "2026-12-18T08:00:00Z"
            }
        }
    )

    async def factory():
        return agent

    result = await coordinator_module._run_specialist(
        name="Kubernetes",
        factory=factory,
        incident="Investigate pod image-pull-test",
        alert_fingerprints=["fingerprint-1"],
        runtime=runtime,
    )

    data = json.loads(result)

    assert data["specialist"] == "Kubernetes"
    assert data["status"] == "success"
    assert data["evidence"] == "Pod is in ImagePullBackOff"
    assert data["error"] is None

    assert agent.call_count == 1
    assert "fingerprint-1" in agent.received_input["messages"][0]["content"]
    assert "2026-12-18T08:00:00Z" in (
        agent.received_input["messages"][0]["content"]
    )


@pytest.mark.asyncio
async def test_run_specialist_records_execution_failure():
    agent = FakeAgent(error=RuntimeError("MCP connection failed"))
    runtime = make_runtime()

    async def factory():
        return agent

    result = await coordinator_module._run_specialist(
        name="Kubernetes",
        factory=factory,
        incident="Investigate pod image-pull-test",
        alert_fingerprints=["fingerprint-1"],
        runtime=runtime,
    )

    data = get_failure_data(result)

    assert data["status"] == "failed"
    assert data["specialist"] == "Kubernetes"
    assert data["evidence"] is None
    assert data["error"]["type"] == "RuntimeError"

    update = result.update
    assert update["failed_specialists"] == ["Kubernetes"]
    assert update["specialist_failures"] == [
        {
            "specialist": "Kubernetes",
            "error_type": "RuntimeError",
            "message": (
                "Specialist execution failed. "
                "See application logs for details."
            ),
        }
    ]

    assert agent.call_count == 1


@pytest.mark.asyncio
async def test_failed_specialist_is_not_invoked_again():
    agent = FakeAgent(error=RuntimeError("MCP connection failed"))
    runtime = make_runtime()

    async def factory():
        return agent

    first_result = await coordinator_module._run_specialist(
        name="Kubernetes",
        factory=factory,
        incident="First investigation",
        alert_fingerprints=["fingerprint-1"],
        runtime=runtime,
    )

    apply_command_update(runtime, first_result)

    second_result = await coordinator_module._run_specialist(
        name="Kubernetes",
        factory=factory,
        incident="Second investigation",
        alert_fingerprints=["fingerprint-2"],
        runtime=runtime,
    )

    first_data = get_failure_data(first_result)
    second_data = json.loads(second_result)

    assert first_data["status"] == "failed"
    assert second_data["status"] == "skipped"
    assert second_data["error"]["type"] == "PreviouslyFailed"
    assert agent.call_count == 1


@pytest.mark.asyncio
async def test_run_specialist_handles_initialization_failure():
    async def factory():
        raise RuntimeError("Initialization failed")

    runtime = make_runtime()

    result = await coordinator_module._run_specialist(
        name="Prometheus",
        factory=factory,
        incident="Investigate CPU usage",
        alert_fingerprints=["fingerprint-1"],
        runtime=runtime,
    )

    data = get_failure_data(result)

    assert data["status"] == "failed"
    assert data["specialist"] == "Prometheus"
    assert data["error"]["type"] == "RuntimeError"
    assert result.update["failed_specialists"] == ["Prometheus"]


@pytest.mark.asyncio
async def test_specialist_failure_state_is_isolated_between_investigations():
    first_runtime = make_runtime(
        failed_specialists=["Kubernetes"],
        specialist_failures=[
            {
                "specialist": "Kubernetes",
                "error_type": "RuntimeError",
                "message": "Unavailable",
            }
        ],
    )
    second_runtime = make_runtime()

    assert first_runtime.state["failed_specialists"] == ["Kubernetes"]
    assert second_runtime.state["failed_specialists"] == []
    assert second_runtime.state["specialist_failures"] == []


def test_extract_agent_response_from_string_content():
    response = {
        "messages": [
            SimpleNamespace(content="Investigation complete")
        ]
    }

    assert (
        coordinator_module._extract_agent_response(response)
        == "Investigation complete"
    )


def test_extract_agent_response_from_text_blocks():
    response = {
        "messages": [
            SimpleNamespace(
                content=[
                    {"type": "text", "text": "First finding"},
                    {"type": "image", "data": "ignored"},
                    {"type": "text", "text": "Second finding"},
                ]
            )
        ]
    }

    assert coordinator_module._extract_agent_response(response) == (
        "First finding\nSecond finding"
    )


@pytest.mark.asyncio
async def test_other_specialists_remain_usable_after_execution_failure():
    prometheus = FakeAgent(error=RuntimeError("Prometheus unavailable"))
    loki = FakeAgent(
        response={
            "messages": [
                SimpleNamespace(content="Loki evidence found")
            ]
        }
    )
    kubernetes = FakeAgent(
        response={
            "messages": [
                SimpleNamespace(content="Kubernetes evidence found")
            ]
        }
    )

    runtime = make_runtime()

    async def prometheus_factory():
        return prometheus

    async def loki_factory():
        return loki

    async def kubernetes_factory():
        return kubernetes

    prometheus_result = await coordinator_module._run_specialist(
        name="Prometheus",
        factory=prometheus_factory,
        incident="Investigate the incident",
        alert_fingerprints=["fingerprint-1"],
        runtime=runtime,
    )

    apply_command_update(runtime, prometheus_result)

    loki_result = await coordinator_module._run_specialist(
        name="Loki",
        factory=loki_factory,
        incident="Investigate the incident",
        alert_fingerprints=["fingerprint-1"],
        runtime=runtime,
    )

    kubernetes_result = await coordinator_module._run_specialist(
        name="Kubernetes",
        factory=kubernetes_factory,
        incident="Investigate the incident",
        alert_fingerprints=["fingerprint-1"],
        runtime=runtime,
    )

    prometheus_retry_result = await coordinator_module._run_specialist(
        name="Prometheus",
        factory=prometheus_factory,
        incident="Investigate the incident",
        alert_fingerprints=["fingerprint-1"],
        runtime=runtime,
    )

    assert get_failure_data(prometheus_result)["status"] == "failed"
    assert json.loads(loki_result)["status"] == "success"
    assert json.loads(kubernetes_result)["status"] == "success"
    assert json.loads(prometheus_retry_result)["status"] == "skipped"

    assert runtime.state["failed_specialists"] == ["Prometheus"]

    assert prometheus.call_count == 1
    assert loki.call_count == 1
    assert kubernetes.call_count == 1
@pytest.mark.asyncio
async def test_successful_specialist_results_preserve_source_attribution():
    specialists = {
        "Prometheus": "CPU usage is above 90%",
        "Loki": "Application logs show connection timeouts",
        "Kubernetes": "Pod is in CrashLoopBackOff",
    }

    agents = {
        name: FakeAgent(
            response={
                "messages": [
                    SimpleNamespace(content=evidence)
                ]
            }
        )
        for name, evidence in specialists.items()
    }

    runtime = make_runtime()

    results = {}

    for name, evidence in specialists.items():

        async def factory(agent=agents[name]):
            return agent

        result = await coordinator_module._run_specialist(
            name=name,
            factory=factory,
            incident="Investigate the incident",
            alert_fingerprints=["fingerprint-1"],
            runtime=runtime,
        )

        results[name] = json.loads(result)

    for name, evidence in specialists.items():
        assert results[name]["specialist"] == name
        assert results[name]["status"] == "success"
        assert results[name]["evidence"] == evidence
        assert results[name]["error"] is None
        assert agents[name].call_count == 1