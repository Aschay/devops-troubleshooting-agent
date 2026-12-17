
import html
import logging
import re
from datetime import datetime, timezone
from typing import Any

from telegram import Bot, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

from devops_agent.core.config import settings
from devops_agent.database.services.incident_service import (
    parse_alert_starts_at,
)

logger = logging.getLogger(__name__)

telegram_application: Application | None = None
telegram_bot: Bot | None = None

MAX_MESSAGE_LENGTH = 3500


BOT_INTRODUCTION = (
    "<b>DevOps Alert Assistant</b>\n"
    "<i>Automated infrastructure alert investigation</i>\n\n"
    "I investigate infrastructure alerts by coordinating specialized "
    "agents that collect evidence from:\n"
    "• <b>Prometheus</b> — metrics and monitoring data\n"
    "• <b>Loki</b> — logs\n"
    "• <b>Kubernetes</b> — cluster resources and events\n\n"
    "<b>Operating principles</b>\n"
    "• Read-only investigation\n"
    "• Evidence-based findings\n"
    "• No automatic remediation or infrastructure changes\n\n"
    "When a new incident requires investigation, I send the investigation report here."
)

BOT_HELP = (
    "<b>How this bot works</b>\n\n"
    "This bot receives investigation notifications from the DevOps "
    "troubleshooting agent.\n\n"
    "<b>Commands</b>\n"
    "/start — Introduction to the bot\n"
    "/help — Display this help message\n\n"
    "<b>Notifications</b>\n"
    "Reports are generated after an alert investigation completes.\n\n"
    "<b>Investigation scope</b>\n"
    "The system collects information from Prometheus, Loki, and "
    "Kubernetes. It operates in read-only mode and does not execute "
    "remediation actions."
)


async def start_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if update.effective_message is None:
        return

    await update.effective_message.reply_text(
        BOT_INTRODUCTION,
        parse_mode=ParseMode.HTML,
    )


async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if update.effective_message is None:
        return

    await update.effective_message.reply_text(
        BOT_HELP,
        parse_mode=ParseMode.HTML,
    )


def _format_inline(text: str) -> str:
    """Escape text and convert supported Markdown to Telegram HTML."""

    escaped = html.escape(text, quote=False)

    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda match: (
            f'<a href="{html.escape(match.group(2), quote=True)}">'
            f"{match.group(1)}</a>"
        ),
        escaped,
    )

    escaped = re.sub(
        r"`([^`]+)`",
        r"<code>\1</code>",
        escaped,
    )

    escaped = re.sub(
        r"\*\*(.+?)\*\*",
        r"<b>\1</b>",
        escaped,
    )

    escaped = re.sub(
        r"(?<!\*)\*([^*\n]+)\*(?!\*)",
        r"<i>\1</i>",
        escaped,
    )

    return escaped


def _format_line(line: str) -> str:
    if not line.strip():
        return ""

    heading = re.match(r"^\s{0,3}#{1,6}\s+(.+)$", line)
    if heading:
        return f"<b>{_format_inline(heading.group(1).strip())}</b>"

    if re.match(r"^\s*[-*_]{3,}\s*$", line):
        return "━━━━━━━━━━━━━━━━"

    bullet = re.match(r"^\s*[-*+]\s+(.+)$", line)
    if bullet:
        line = f"• {bullet.group(1)}"

    numbered = re.match(r"^\s*(\d+[.)])\s+(.+)$", line)
    if numbered:
        line = f"{numbered.group(1)} {numbered.group(2)}"

    return _format_inline(line)


def _build_alert_metadata(
    alerts: list[dict[str, Any]] | None,
) -> list[str]:
    """Build per-alert metadata using the original Alertmanager payload."""

    if not alerts:
        return []

    lines = ["**Alertmanager Alert Details**"]

    resource_keys = (
        "pod",
        "deployment",
        "statefulset",
        "daemonset",
        "node",
        "service",
        "job",
        "container",
    )

    for index, alert in enumerate(alerts, start=1):
        labels = alert.get("labels") or {}

        if not isinstance(labels, dict):
            labels = {}

        lines.append(f"**Alert {index}**")

        alert_name = labels.get("alertname")
        if alert_name:
            lines.append(f"• **Alertname:** {alert_name}")

        severity = labels.get("severity")
        if severity:
            lines.append(f"• **Severity:** {severity}")

        resource = next(
            (
                (key, labels[key])
                for key in resource_keys
                if labels.get(key)
            ),
            None,
        )

        if resource:
            resource_key, resource_value = resource
            lines.append(
                f"• **Resource:** {resource_key} `{resource_value}`"
            )

        namespace = labels.get("namespace")
        if namespace:
            lines.append(f"• **Namespace:** `{namespace}`")

        fingerprint = alert.get("fingerprint")
        if fingerprint:
            lines.append(f"• **Fingerprint:** `{fingerprint}`")

        started_at = parse_alert_starts_at(alert.get("startsAt"))

        if started_at is not None:
            started_at_utc = started_at.astimezone(timezone.utc)
            lines.append(
                "• **Started at:** "
                f"{started_at_utc.strftime('%Y-%m-%d %H:%M:%S UTC')}"
            )

        lines.append("")

    return lines


def _is_duplicate_report_heading(line: str) -> bool:
    """Identify the redundant investigation heading."""

    normalized = line.strip().casefold()

    return normalized in {
        "**incident investigation**",
        "incident investigation",
        "# incident investigation",
        "## incident investigation",
        "### incident investigation",
    }


def _format_report(report: str) -> list[str]:
    """Convert report Markdown into Telegram HTML fragments."""

    blocks: list[str] = []
    code_lines: list[str] = []
    in_code_block = False

    for line in report.splitlines():
        if line.strip().startswith("```"):
            if in_code_block:
                code = "\n".join(code_lines)
                blocks.append(
                    f"<pre>{html.escape(code, quote=False)}</pre>"
                )
                code_lines.clear()
                in_code_block = False
            else:
                in_code_block = True

            continue

        if in_code_block:
            code_lines.append(line)
            continue

        if _is_duplicate_report_heading(line):
            continue

        if not line.strip():
            blocks.append("")
            continue

        blocks.append(_format_line(line))

    if in_code_block and code_lines:
        code = "\n".join(code_lines)
        blocks.append(
            f"<pre>{html.escape(code, quote=False)}</pre>"
        )

    return blocks


def _build_messages(
    report: str,
    alerts: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Build Telegram HTML messages within the configured size limit."""

    if not isinstance(report, str) or not report.strip():
        report = "No report content was provided."

    generated_at = datetime.now(timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )

    header = (
        "<b>DevOps Alert Assistant</b>\n"
        "<i>Automated, read-only infrastructure investigation</i>\n\n"
        "<b>Status:</b> Investigation completed\n"
        f"<b>Generated:</b> {html.escape(generated_at)}\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "<b>Incident Investigation Report</b>\n\n"
    )

    continuation_header = (
        "<b>DevOps Alert Assistant</b>\n"
        "<i>Incident Investigation Report — continued</i>\n\n"
    )

    metadata_blocks = [
        _format_line(line)
        for line in _build_alert_metadata(alerts)
    ]

    report_blocks = _format_report(report)

    blocks = metadata_blocks + report_blocks

    content_budget = MAX_MESSAGE_LENGTH - max(
        len(header),
        len(continuation_header) + 20,
    )

    chunks: list[str] = []
    current = ""

    for block in blocks:
        candidate = f"{current}\n{block}" if current else block

        if len(candidate) <= content_budget:
            current = candidate
            continue

        if current:
            chunks.append(current)

        current = block

        if len(current) > content_budget:
            raise ValueError(
                "A formatted report segment exceeds the Telegram message limit."
            )

    if current:
        chunks.append(current)

    if not chunks:
        chunks = ["No report content was provided."]

    messages: list[str] = []
    total = len(chunks)

    for index, chunk in enumerate(chunks, start=1):
        if index == 1:
            prefix = header
        else:
            prefix = (
                f"{continuation_header}"
                f"({index}/{total})\n\n"
            )

        message = prefix + chunk

        if len(message) > MAX_MESSAGE_LENGTH:
            raise ValueError(
                "Formatted Telegram message exceeds the configured limit."
            )

        messages.append(message)

    return messages


async def start_telegram_bot() -> None:
    global telegram_application, telegram_bot

    if not settings.telegram_enabled:
        logger.info("Telegram integration is disabled")
        return

    if not settings.telegram_bot_token:
        raise ValueError("TELEGRAM_BOT_TOKEN is required")

    if settings.telegram_allowed_user_id is None:
        raise ValueError("TELEGRAM_ALLOWED_USER_ID is required")

    telegram_application = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .build()
    )

    telegram_application.add_handler(
        CommandHandler("start", start_command)
    )
    telegram_application.add_handler(
        CommandHandler("help", help_command)
    )

    await telegram_application.initialize()
    await telegram_application.start()

    if telegram_application.updater is None:
        raise RuntimeError("Telegram application updater is unavailable")

    await telegram_application.updater.start_polling()

    telegram_bot = telegram_application.bot

    bot_info = await telegram_bot.get_me()

    logger.info(
        "Telegram bot started successfully: @%s",
        bot_info.username,
    )


async def stop_telegram_bot() -> None:
    global telegram_application, telegram_bot

    if telegram_application is None:
        return

    if telegram_application.updater is not None:
        await telegram_application.updater.stop()

    await telegram_application.stop()
    await telegram_application.shutdown()

    telegram_application = None
    telegram_bot = None

    logger.info("Telegram bot stopped")


async def send_alert_report(
    report: str,
    alerts: list[dict[str, Any]] | None = None,
) -> None:
    if telegram_bot is None:
        logger.warning(
            "Telegram notification skipped: bot is not running"
        )
        return

    chat_id = settings.telegram_allowed_user_id

    if chat_id is None:
        logger.warning(
            "Telegram notification skipped: chat ID is not configured"
        )
        return

    try:
        messages = _build_messages(
            report,
            alerts=alerts,
        )

        for message in messages:
            await telegram_bot.send_message(
                chat_id=chat_id,
                text=message,
                parse_mode=ParseMode.HTML,
            )

        logger.info(
            "Alert investigation report sent to Telegram (%d message(s))",
            len(messages),
        )

    except Exception:
        logger.exception(
            "Failed to send alert investigation report to Telegram"
        )
