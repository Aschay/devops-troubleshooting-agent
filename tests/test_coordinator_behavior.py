
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import PrivateAttr
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.language_models.chat_models import BaseChatModel

from devops_agent.agent.coordinator_agent import (
    COORDINATOR_PROMPT,
    create_coordinator_agent,
)


class ScriptedChatModel(BaseChatModel):
    """A deterministic model that returns predefined specialist tool calls."""

    planned_tool_calls: list[dict]
    final_response: str

    _call_count: int = PrivateAttr(default=0)
    _received_messages: list = PrivateAttr(default_factory=list)

    def __init__(self, planned_tool_calls, final_response):
        super().__init__(
            planned_tool_calls=planned_tool_calls,
            final_response=final_response,
        )

    @property
    def _llm_type(self) -> str:
        return "scripted-test-model"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self._received_messages.append(messages)

        if self._call_count == 0:
            response = AIMessage(
                content="",
                tool_calls=self.planned_tool_calls,
            )
        else:
            response = AIMessage(content=self.final_response)

        self._call_count += 1

        return ChatResult(
            generations=[ChatGeneration(message=response)]
        )


def make_tool_call(name, arguments, call_id):
    return {
        "name": name,
        "args": arguments,
        "id": call_id,
        "type": "tool_call",
    }


async def create_test_coordinator(model, specialists):
    """Create a coordinator using mocked specialists and a scripted model."""

    with (
        patch(
            "devops_agent.agent.coordinator_agent.create_prometheus_agent",
            new_callable=AsyncMock,
            return_value=specialists["prometheus"],
        ),
        patch(
            "devops_agent.agent.coordinator_agent.create_loki_agent",
            new_callable=AsyncMock,
            return_value=specialists["loki"],
        ),
        patch(
            "devops_agent.agent.coordinator_agent.create_kubernetes_agent",
            new_callable=AsyncMock,
            return_value=specialists["kubernetes"],
        ),
        patch(
            "devops_agent.agent.coordinator_agent.ChatGroq",
            return_value=model,
        ),
    ):
        return await create_coordinator_agent()


def make_specialists():
    findings = {
        "prometheus": "CPU usage is above 90%.",
        "loki": "Application errors detected.",
        "kubernetes": "Pod is in CrashLoopBackOff.",
    }

    specialists = {}

    for name, finding in findings.items():
        specialist = MagicMock()
        specialist.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    MagicMock(content=finding)
                ]
            }
        )
        specialists[name] = specialist

    return specialists


def get_tool_messages(response):
    return [
        message
        for message in response["messages"]
        if isinstance(message, ToolMessage)
    ]


def test_selective_specialist_invocation():
    """Verify only the selected specialist is invoked."""

    async def run_test():
        specialists = make_specialists()

        model = ScriptedChatModel(
            planned_tool_calls=[
                make_tool_call(
                    "investigate_kubernetes",
                    {"incident": "Investigate the failing application Pod."},
                    "call_kubernetes",
                )
            ],
            final_response="The affected Pod is in CrashLoopBackOff.",
        )

        coordinator = await create_test_coordinator(model, specialists)

        response = await coordinator.ainvoke({
            "messages": [
                {
                    "role": "user",
                    "content": "Investigate the failing application Pod.",
                }
            ]
        })

        specialists["kubernetes"].ainvoke.assert_awaited_once()
        specialists["prometheus"].ainvoke.assert_not_awaited()
        specialists["loki"].ainvoke.assert_not_awaited()

        tool_messages = get_tool_messages(response)

        assert len(tool_messages) == 1
        assert "CrashLoopBackOff" in str(tool_messages[0].content)

    asyncio.run(run_test())


def test_multiple_specialist_investigation():
    """Verify multiple selected specialists are invoked."""

    async def run_test():
        specialists = make_specialists()

        model = ScriptedChatModel(
            planned_tool_calls=[
                make_tool_call(
                    "investigate_prometheus",
                    {"incident": "Investigate CPU usage for the affected service."},
                    "call_prometheus",
                ),
                make_tool_call(
                    "investigate_loki",
                    {"incident": "Investigate errors for the affected service."},
                    "call_loki",
                ),
            ],
            final_response=(
                "CPU usage is above 90%, and application errors "
                "were detected."
            ),
        )

        coordinator = await create_test_coordinator(model, specialists)

        response = await coordinator.ainvoke({
            "messages": [
                {
                    "role": "user",
                    "content": "Investigate the service incident.",
                }
            ]
        })

        specialists["prometheus"].ainvoke.assert_awaited_once()
        specialists["loki"].ainvoke.assert_awaited_once()
        specialists["kubernetes"].ainvoke.assert_not_awaited()

        tool_messages = get_tool_messages(response)

        assert len(tool_messages) == 2

        returned_findings = "\n".join(
            str(message.content) for message in tool_messages
        )

        assert "CPU usage is above 90%" in returned_findings
        assert "Application errors detected" in returned_findings

    asyncio.run(run_test())


def test_coordinator_receives_specialist_findings():
    """Verify specialist findings are passed back into the model conversation."""

    async def run_test():
        specialists = make_specialists()

        model = ScriptedChatModel(
            planned_tool_calls=[
                make_tool_call(
                    "investigate_prometheus",
                    {"incident": "Investigate the incident."},
                    "call_prometheus",
                ),
                make_tool_call(
                    "investigate_loki",
                    {"incident": "Investigate the incident."},
                    "call_loki",
                ),
            ],
            final_response=(
                "Metrics and logs indicate a possible application issue."
            ),
        )

        coordinator = await create_test_coordinator(model, specialists)

        await coordinator.ainvoke({
            "messages": [
                {
                    "role": "user",
                    "content": "Investigate the incident.",
                }
            ]
        })

        assert len(model._received_messages) >= 2

        second_model_input = model._received_messages[1]

        tool_results = [
            message
            for message in second_model_input
            if isinstance(message, ToolMessage)
        ]

        assert len(tool_results) == 2

        findings = "\n".join(
            str(message.content) for message in tool_results
        )

        assert "CPU usage is above 90%" in findings
        assert "Application errors detected" in findings

    asyncio.run(run_test())


def test_final_incident_report_is_returned():
    """Verify the coordinator returns its final report."""

    async def run_test():
        specialists = make_specialists()

        expected_report = """
Incident summary: Application unavailable.

Findings:
- CPU usage is above 90%.
- Application errors detected.

Root cause: Undetermined.
Confidence: Medium.

Evidence gaps:
- Pod events have not been investigated.
"""

        model = ScriptedChatModel(
            planned_tool_calls=[
                make_tool_call(
                    "investigate_prometheus",
                    {"incident": "Investigate the application."},
                    "call_prometheus",
                )
            ],
            final_response=expected_report,
        )

        coordinator = await create_test_coordinator(model, specialists)

        response = await coordinator.ainvoke({
            "messages": [
                {
                    "role": "user",
                    "content": "Investigate the application.",
                }
            ]
        })

        final_response = response["messages"][-1].content

        assert "Incident summary" in final_response
        assert "Root cause: Undetermined" in final_response
        assert "Confidence: Medium" in final_response
        assert "Evidence gaps" in final_response

    asyncio.run(run_test())


def test_coordinator_prompt_contains_investigation_requirements():
    """Verify important investigation requirements remain in the prompt."""

    required_instructions = [
        "Do not automatically invoke all specialists",
        "Distinguish observed facts from interpretations and hypotheses",
        "Confirmed",
        "High",
        "Medium",
        "Low",
        "If evidence is insufficient",
        "Avoid broad queries, duplicate tool calls",
        "Remain strictly read-only",
        "Evidence gaps",
    ]

    for instruction in required_instructions:
        assert instruction in COORDINATOR_PROMPT
