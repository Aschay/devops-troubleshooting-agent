
import json
from types import SimpleNamespace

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
                SimpleNamespace(
                    content=f"{self.name} investigation result"
                )
            ]
        }


@pytest.fixture
def agents():
    return {
        "Prometheus": FakeAgent("Prometheus"),
        "Loki": FakeAgent("Loki"),
        "Kubernetes": FakeAgent("Kubernetes"),
    }


@pytest.fixture
def specialist_factories(monkeypatch, agents):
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

    return agents


@pytest.fixture
def coordinator_factory(monkeypatch):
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

    async def create_coordinator(checkpointer=None):
        return await coordinator_module.create_coordinator_agent(
            checkpointer=checkpointer
        )

    return create_coordinator


@pytest.fixture(autouse=True)
def reset_specialist_cache():
    coordinator_module._agents.clear()
    coordinator_module._agent_locks.clear()

    yield

    coordinator_module._agents.clear()
    coordinator_module._agent_locks.clear()


@pytest.mark.asyncio
async def test_coordinator_registers_all_three_specialist_tools(
    specialist_factories,
    coordinator_factory,
):
    coordinator = await coordinator_factory(checkpointer=None)

    specialist_tools = coordinator["tools"]

    assert len(specialist_tools) == 3
    assert {tool.name for tool in specialist_tools} == {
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
    specialist_factories,
    coordinator_factory,
    agents,
    tool_name,
    expected_specialist,
):
    coordinator = await coordinator_factory(checkpointer=None)

    selected_tool = next(
        specialist_tool
        for specialist_tool in coordinator["tools"]
        if specialist_tool.name == tool_name
    )

    runtime = SimpleNamespace(
        state={"alert_context": {}},
        tool_call_id="test-tool-call",
    )

    result = await selected_tool.coroutine(
        incident="Investigate test incident",
        alert_fingerprints=["test-fingerprint"],
        runtime=runtime,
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


@pytest.mark.asyncio
async def test_specialist_tool_descriptions_are_focused(
    specialist_factories,
    coordinator_factory,
):
    coordinator = await coordinator_factory(checkpointer=None)

    descriptions = {
        specialist_tool.name: specialist_tool.description
        for specialist_tool in coordinator["tools"]
    }

    assert "metrics" in descriptions["investigate_prometheus"].lower()
    assert "logs" in descriptions["investigate_loki"].lower()
    assert "kubernetes" in descriptions["investigate_kubernetes"].lower()


@pytest.mark.asyncio
async def test_specialist_tool_schemas_expose_required_arguments(
    specialist_factories,
    coordinator_factory,
):
    coordinator = await coordinator_factory(checkpointer=None)

    for specialist_tool in coordinator["tools"]:
        properties = specialist_tool.args

        assert "incident" in properties
        assert "alert_fingerprints" in properties
        assert "runtime" not in properties
