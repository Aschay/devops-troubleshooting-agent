
import json

import pytest

from devops_agent.agent import coordinator_agent as coordinator_module


class FakeAgent:
    def __init__(self, name):
        self.name = name
        self.received_input = None
        self.call_count = 0

    async def ainvoke(self, input_data):
        self.call_count += 1
        self.received_input = input_data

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
async def test_coordinator_registers_all_three_specialist_tools(monkeypatch):
    agents = {
        "prometheus": FakeAgent("Prometheus"),
        "loki": FakeAgent("Loki"),
        "kubernetes": FakeAgent("Kubernetes"),
    }

    async def create_prometheus():
        return agents["prometheus"]

    async def create_loki():
        return agents["loki"]

    async def create_kubernetes():
        return agents["kubernetes"]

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
        lambda name: f"fake-{name}-model",
    )

    coordinator = await coordinator_module.create_coordinator_agent(
        checkpointer=None
    )

    tools = coordinator["tools"]

    assert len(tools) == 3
    assert {tool.name for tool in tools} == {
        "investigate_prometheus",
        "investigate_loki",
        "investigate_kubernetes",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool_name", "expected_specialist"),
    [
        ("investigate_prometheus", "Prometheus"),
        ("investigate_loki", "Loki"),
        ("investigate_kubernetes", "Kubernetes"),
    ],
)
async def test_specialist_tool_routes_to_correct_agent(
    monkeypatch,
    tool_name,
    expected_specialist,
):
    agents = {
        "Prometheus": FakeAgent("Prometheus"),
        "Loki": FakeAgent("Loki"),
        "Kubernetes": FakeAgent("Kubernetes"),
    }

    async def create_prometheus():
        return agents["Prometheus"]

    async def create_loki():
        return agents["Loki"]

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

    selected_tool = next(
        tool for tool in coordinator["tools"]
        if tool.name == tool_name
    )

    with coordinator_module.specialist_execution_context():
        result = await selected_tool.ainvoke(
            {"incident": "Investigate test incident"}
        )

    data = json.loads(result)

    assert data["specialist"] == expected_specialist
    assert data["status"] == "success"
    assert data["evidence"] == (
        f"{expected_specialist} investigation result"
    )

    assert agents[expected_specialist].call_count == 1

    for name, agent in agents.items():
        if name != expected_specialist:
            assert agent.call_count == 0


def test_specialist_tool_descriptions_are_focused(monkeypatch):
    captured = {}

    async def create_agent_stub(**kwargs):
        return kwargs

    def fake_create_agent(**kwargs):
        captured.update(kwargs)
        return kwargs

    async def unused_factory():
        return FakeAgent("unused")

    monkeypatch.setattr(
        coordinator_module,
        "create_prometheus_agent",
        unused_factory,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_loki_agent",
        unused_factory,
    )
    monkeypatch.setattr(
        coordinator_module,
        "create_kubernetes_agent",
        unused_factory,
    )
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

    import asyncio

    coordinator = asyncio.run(
        coordinator_module.create_coordinator_agent(
            checkpointer=None
        )
    )

    descriptions = {
        tool.name: tool.description
        for tool in coordinator["tools"]
    }

    assert "metrics" in descriptions["investigate_prometheus"].lower()
    assert "logs" in descriptions["investigate_loki"].lower()
    assert "kubernetes" in descriptions["investigate_kubernetes"].lower()
