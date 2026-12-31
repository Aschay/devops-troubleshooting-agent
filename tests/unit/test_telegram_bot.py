from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.error import BadRequest

from devops_agent.integrations import telegram_bot as telegram_module


@pytest.fixture
def telegram_delivery(monkeypatch):
    bot = AsyncMock()

    monkeypatch.setattr(telegram_module, "telegram_bot", bot)
    monkeypatch.setattr(
        telegram_module,
        "settings",
        SimpleNamespace(telegram_allowed_user_id=12345),
    )

    return bot


def test_build_messages_includes_alert_metadata_and_removes_duplicate_alerts():
    report = (
        "# Incident Investigation\n"
        "The pod cannot pull its image.\n\n"
        "# Alerts\n"
        "Duplicate alert details from the coordinator.\n\n"
        "# Findings\n"
        "The image does not exist."
    )

    alerts = [
        {
            "fingerprint": "test-fingerprint-001",
            "status": "firing",
            "startsAt": "2026-12-18T10:00:00Z",
            "labels": {
                "alertname": "KubeContainerWaiting",
                "severity": "critical",
                "namespace": "agent-test",
                "pod": "image-pull-test",
            },
        }
    ]

    messages = telegram_module._build_messages(report, alerts)

    combined = "\n".join(messages)

    assert "KubeContainerWaiting" in combined
    assert "critical" in combined
    assert "agent-test" in combined
    assert "image-pull-test" in combined
    assert "test-fingerprint-001" in combined
    assert "The image does not exist." in combined
    assert "Duplicate alert details from the coordinator." not in combined


def test_build_messages_respects_telegram_utf16_length_limit():
    report = "Incident details. " * 5000

    messages = telegram_module._build_messages(report)

    assert len(messages) > 1
    assert all(
        telegram_module._telegram_length(message) <= telegram_module.MAX_MESSAGE_LENGTH
        for message in messages
    )


@pytest.mark.asyncio
async def test_send_alert_report_sends_html_message(telegram_delivery):
    await telegram_module.send_alert_report(
        report="# Investigation\n\n**Finding:** No issue detected."
    )

    telegram_delivery.send_message.assert_awaited_once()

    call = telegram_delivery.send_message.await_args

    assert call.kwargs["chat_id"] == 12345
    assert call.kwargs["parse_mode"] == telegram_module.ParseMode.HTML
    assert "<b>Investigation</b>" in call.kwargs["text"]
    assert call.kwargs["link_preview_options"].is_disabled is True


@pytest.mark.asyncio
async def test_send_alert_report_falls_back_to_plain_text_on_html_parse_error(
    telegram_delivery,
):
    telegram_delivery.send_message.side_effect = [
        BadRequest("Can't parse entities: malformed HTML"),
        None,
    ]

    await telegram_module.send_alert_report(
        report="# Investigation\n\n**Finding:** Check completed."
    )

    assert telegram_delivery.send_message.await_count == 2

    first_call, second_call = telegram_delivery.send_message.await_args_list

    assert first_call.kwargs["parse_mode"] == telegram_module.ParseMode.HTML
    assert "parse_mode" not in second_call.kwargs
    assert "<b>" not in second_call.kwargs["text"]
    assert first_call.kwargs["link_preview_options"].is_disabled is True
    assert second_call.kwargs["link_preview_options"].is_disabled is True


@pytest.mark.asyncio
async def test_send_alert_report_propagates_non_html_telegram_errors(
    telegram_delivery,
):
    telegram_delivery.send_message.side_effect = BadRequest("Chat not found")

    with pytest.raises(BadRequest, match="Chat not found"):
        await telegram_module.send_alert_report(report="Investigation completed.")

    telegram_delivery.send_message.assert_awaited_once()


@pytest.mark.parametrize(
    "report",
    [
        "&" * 5000,
        "<" * 5000,
        "| Value |\n| --- |\n| " + "&<>" * 2000 + " |",
        "```text\n" + "&<>" * 2000 + "\n```",
    ],
)
def test_build_messages_respects_limit_after_html_escaping(report):
    messages = telegram_module._build_messages(report)

    assert len(messages) > 1
    assert all(
        telegram_module._telegram_length(message) <= telegram_module.MAX_MESSAGE_LENGTH
        for message in messages
    )


def test_split_text_preserves_leading_indentation():
    text = "    " + ("indented configuration value " * 20)
    max_length = 32

    chunks = telegram_module._split_text(text, max_length)

    assert len(chunks) > 1
    assert chunks[0].startswith("    ")
    assert "".join(chunks) == text
    assert all(
        telegram_module._telegram_length(chunk) <= max_length for chunk in chunks
    )
