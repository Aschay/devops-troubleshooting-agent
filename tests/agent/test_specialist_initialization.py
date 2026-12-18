
import pytest
import asyncio

import pytest
from devops_agent.agent import coordinator_agent as coordinator_module


class FakeAgent:
    def __init__(self, name):
        self.name = name
        self.call_count = 0

    async def ainvoke(self, input_data):
        self.call_count += 1
        return {
            "messages": [
                type(
                    "Message",
                    (),
                    {"content": f"{self.name} investigation result"},
                )()
            ]
        }


@pytest.fixture(autouse=True)
def clear_specialist_cache():
    coordinator_module._agents.clear()
    coordinator_module._agent_locks.clear()
    yield
    coordinator_module._agents.clear()
    coordinator_module._agent_locks.clear()


@pytest.mark.asyncio
async def test_coordinator_starts_without_initializing_specialists(
    monkeypatch,
):
    initialization_calls = []

    async def factory():
        initialization_calls.append("called")
        return FakeAgent("Prometheus")

    monkeypatch.setattr(
        coordinator_module,
        "create_prometheus_agent",
        factory,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_loki_agent",
        factory,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_kubernetes_agent",
        factory,
    )

    captured = {}

    def fake_create_agent(**kwargs):
        captured.update(kwargs)
        return kwargs

    monkeypatch.setattr(
        coordinator_module,
        "create_agent",
        fake_create_agent,
    )
    monkeypatch.setattr(
        coordinator_module,
        "get_llm",
        lambda name: "fake-model",
    )

    coordinator = await coordinator_module.create_coordinator_agent(
        checkpointer=None
    )

    assert len(coordinator["tools"]) == 3
    assert captured["name"] == "coordinator_agent"
    assert initialization_calls == []
    assert coordinator_module._agents == {}


@pytest.mark.asyncio
async def test_specialist_agent_is_cached_after_initialization():
    expected_agent = FakeAgent("Prometheus")
    initialization_count = 0

    async def factory():
        nonlocal initialization_count
        initialization_count += 1
        return expected_agent

    first = await coordinator_module.get_agent(
        "Prometheus",
        factory,
    )
    second = await coordinator_module.get_agent(
        "Prometheus",
        factory,
    )

    assert first is expected_agent
    assert second is expected_agent
    assert initialization_count == 1


@pytest.mark.asyncio
async def test_failed_initialization_is_not_cached():
    initialization_count = 0
    expected_agent = FakeAgent("Loki")

    async def factory():
        nonlocal initialization_count
        initialization_count += 1

        if initialization_count == 1:
            raise RuntimeError("Loki initialization failed")

        return expected_agent

    with pytest.raises(RuntimeError, match="Loki initialization failed"):
        await coordinator_module.get_agent("Loki", factory)

    assert "Loki" not in coordinator_module._agents

    agent = await coordinator_module.get_agent("Loki", factory)

    assert agent is expected_agent
    assert initialization_count == 2


@pytest.mark.asyncio
async def test_failed_specialist_initialization_does_not_affect_other_specialists():
    prometheus_agent = FakeAgent("Prometheus")
    kubernetes_agent = FakeAgent("Kubernetes")

    async def create_loki():
        raise RuntimeError("Loki initialization failed")

    async def create_prometheus():
        return prometheus_agent

    async def create_kubernetes():
        return kubernetes_agent

    runtime = type(
        "Runtime",
        (),
        {
            "state": {
                "failed_specialists": [],
                "specialist_failures": [],
                "alert_context": {},
            },
            "tool_call_id": "test-tool-call",
        },
    )()

    loki_result = await coordinator_module._run_specialist(
        name="Loki",
        factory=create_loki,
        incident="Investigate application errors.",
        alert_fingerprints=[],
        runtime=runtime,
    )

    assert isinstance(loki_result, coordinator_module.Command)
    assert loki_result.update["failed_specialists"] == ["Loki"]

    prometheus_result = await coordinator_module._run_specialist(
        name="Prometheus",
        factory=create_prometheus,
        incident="Investigate CPU usage.",
        alert_fingerprints=[],
        runtime=runtime,
    )

    kubernetes_result = await coordinator_module._run_specialist(
        name="Kubernetes",
        factory=create_kubernetes,
        incident="Investigate pod state.",
        alert_fingerprints=[],
        runtime=runtime,
    )

    import json

    assert json.loads(prometheus_result)["status"] == "success"
    assert json.loads(kubernetes_result)["status"] == "success"

    assert prometheus_agent.call_count == 1
    assert kubernetes_agent.call_count == 1
    
@pytest.mark.asyncio
async def test_concurrent_initialization_creates_only_one_specialist():
    agent = FakeAgent("Prometheus")
    initialization_count = 0

    async def factory():
        nonlocal initialization_count
        initialization_count += 1

        # Allow both concurrent calls to reach the initialization lock.
        await asyncio.sleep(0)

        return agent

    first, second = await asyncio.gather(
        coordinator_module.get_agent("Prometheus", factory),
        coordinator_module.get_agent("Prometheus", factory),
    )

    assert first is agent
    assert second is agent
    assert initialization_count == 1
    assert coordinator_module._agents["Prometheus"] is agent