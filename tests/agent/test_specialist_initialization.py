
import json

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


@pytest.mark.asyncio
async def test_coordinator_starts_when_one_specialist_fails_initialization(
    monkeypatch,
):
    agents = {
        "Prometheus": FakeAgent("Prometheus"),
        "Kubernetes": FakeAgent("Kubernetes"),
    }

    async def create_prometheus():
        return agents["Prometheus"]

    async def create_loki():
        raise RuntimeError("Loki initialization failed")

    async def create_kubernetes():
        return agents["Kubernetes"]

    monkeypatch.setattr(
        coordinator_module,
        "create_prometheus_agent",
        create_prometheus,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_loki_agent",
        create_loki,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_kubernetes_agent",
        create_kubernetes,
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


@pytest.mark.asyncio
async def test_failed_specialist_returns_initialization_failure(
    monkeypatch,
):
    async def create_prometheus():
        return FakeAgent("Prometheus")

    async def create_loki():
        raise RuntimeError("Loki initialization failed")

    async def create_kubernetes():
        return FakeAgent("Kubernetes")

    monkeypatch.setattr(
        coordinator_module,
        "create_prometheus_agent",
        create_prometheus,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_loki_agent",
        create_loki,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_kubernetes_agent",
        create_kubernetes,
    )

    def fake_create_agent(**kwargs):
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

    loki_tool = next(
        tool for tool in coordinator["tools"]
        if tool.name == "investigate_loki"
    )

    with coordinator_module.specialist_execution_context() as state:
        result = await loki_tool.ainvoke(
            {"incident": "Investigate application errors"}
        )

    data = json.loads(result)

    assert data["specialist"] == "Loki"
    assert data["status"] == "failed"
    assert data["error"]["type"] == "RuntimeError"
    assert "Loki" in state.failed_specialists


@pytest.mark.asyncio
async def test_other_specialists_remain_usable_after_initialization_failure(
    monkeypatch,
):
    agents = {
        "Prometheus": FakeAgent("Prometheus"),
        "Kubernetes": FakeAgent("Kubernetes"),
    }

    async def create_prometheus():
        return agents["Prometheus"]

    async def create_loki():
        raise RuntimeError("Loki initialization failed")

    async def create_kubernetes():
        return agents["Kubernetes"]

    monkeypatch.setattr(
        coordinator_module,
        "create_prometheus_agent",
        create_prometheus,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_loki_agent",
        create_loki,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_kubernetes_agent",
        create_kubernetes,
    )

    monkeypatch.setattr(
        coordinator_module,
        "create_agent",
        lambda **kwargs: kwargs,
    )
    monkeypatch.setattr(
        coordinator_module,
        "get_llm",
        lambda name: "fake-model",
    )

    coordinator = await coordinator_module.create_coordinator_agent(
        checkpointer=None
    )

    prometheus_tool = next(
        tool for tool in coordinator["tools"]
        if tool.name == "investigate_prometheus"
    )
    kubernetes_tool = next(
        tool for tool in coordinator["tools"]
        if tool.name == "investigate_kubernetes"
    )

    with coordinator_module.specialist_execution_context():
        prometheus_result = json.loads(
            await prometheus_tool.ainvoke(
                {"incident": "Investigate CPU usage"}
            )
        )
        kubernetes_result = json.loads(
            await kubernetes_tool.ainvoke(
                {"incident": "Investigate pod state"}
            )
        )

    assert prometheus_result["status"] == "success"
    assert kubernetes_result["status"] == "success"

    assert agents["Prometheus"].call_count == 1
    assert agents["Kubernetes"].call_count == 1
