
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from devops_agent.agent.coordinator_agent import (
    _extract_agent_response,
    create_coordinator_agent,
)


def test_create_coordinator_agent():
    """Verify coordinator creation with all three specialist tools."""

    async def run_test():
        with (
            patch(
                "devops_agent.agent.coordinator_agent.create_prometheus_agent",
                new_callable=AsyncMock,
                return_value=MagicMock(),
            ),
            patch(
                "devops_agent.agent.coordinator_agent.create_loki_agent",
                new_callable=AsyncMock,
                return_value=MagicMock(),
            ),
            patch(
                "devops_agent.agent.coordinator_agent.create_kubernetes_agent",
                new_callable=AsyncMock,
                return_value=MagicMock(),
            ),
            patch(
                "devops_agent.agent.coordinator_agent.ChatGroq",
                return_value=MagicMock(),
            ),
            patch(
                "devops_agent.agent.coordinator_agent.create_agent",
                return_value=MagicMock(),
            ) as create_agent_mock,
        ):
            result = await create_coordinator_agent()

        assert result is create_agent_mock.return_value

        create_agent_mock.assert_called_once()

        kwargs = create_agent_mock.call_args.kwargs

        assert kwargs["name"] == "coordinator_agent"
        assert kwargs["system_prompt"]
        assert len(kwargs["tools"]) == 3

    asyncio.run(run_test())


def test_specialist_delegation():
    """Verify delegation tools call specialists and return their findings."""

    async def run_test():
        specialists = {
            "prometheus": MagicMock(),
            "loki": MagicMock(),
            "kubernetes": MagicMock(),
        }

        expected_findings = {
            "prometheus": "CPU usage is above 90%.",
            "loki": "Application errors detected.",
            "kubernetes": "Pod is in CrashLoopBackOff.",
        }

        for name, specialist in specialists.items():
            specialist.ainvoke = AsyncMock(
                return_value={
                    "messages": [
                        MagicMock(content=expected_findings[name])
                    ]
                }
            )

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
                return_value=MagicMock(),
            ),
            patch(
                "devops_agent.agent.coordinator_agent.create_agent",
                return_value=MagicMock(),
            ) as create_agent_mock,
        ):
            await create_coordinator_agent()

        tools = create_agent_mock.call_args.kwargs["tools"]

        for tool, (name, specialist) in zip(
            tools, specialists.items()
        ):
            result = await tool.ainvoke({
                "incident": "Investigate the application incident."
            })

            assert result == expected_findings[name]

            specialist.ainvoke.assert_awaited_once_with({
                "messages": [{
                    "role": "user",
                    "content": "Investigate the application incident.",
                }]
            })

    asyncio.run(run_test())


def test_extract_agent_response():
    """Verify extraction of plain-text and structured responses."""

    plain_response = {
        "messages": [
            MagicMock(content="Pod is failing.")
        ]
    }

    structured_response = {
        "messages": [
            MagicMock(content=[
                {"type": "text", "text": "Pod is failing."},
                {"type": "image", "data": "ignored"},
                {"type": "text", "text": "ImagePullBackOff detected."},
            ])
        ]
    }

    assert _extract_agent_response(plain_response) == "Pod is failing."

    assert _extract_agent_response(structured_response) == (
        "Pod is failing.\nImagePullBackOff detected."
    )
