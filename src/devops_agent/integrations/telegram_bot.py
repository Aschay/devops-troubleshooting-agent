
import html
import logging
import re
from datetime import datetime

from telegram import Bot, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

from devops_agent.core.config import settings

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
    "When an alert is received, I send an investigation report here."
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


def _format_line(line: str, in_code_block: bool) -> str:
    """Convert supported Markdown report formatting to Telegram HTML."""

    if in_code_block:
        return f"<code>{html.escape(line)}</code>"

    if not line.strip():
        return ""

    heading = re.match(r"^\s{0,3}#{1,6}\s+(.+)$", line)
    if heading:
        return f"<b>{html.escape(heading.group(1).strip())}</b>"

    if re.match(r"^\s*[-*_]{3,}\s*$", line):
        return "━━━━━━━━━━━━━━━━"

    bullet = re.match(r"^\s*[-*+]\s+(.+)$", line)
    if bullet:
        line = f"• {bullet.group(1)}"

    numbered = re.match(r"^\s*(\d+[.)])\s+(.+)$", line)
    if numbered:
        line = f"{numbered.group(1)} {numbered.group(2)}"

    line = html.escape(line)

    line = re.sub(
        r"`([^`]+)`",
        r"<code>\1</code>",
        line,
    )
    line = re.sub(
        r"\*\*(.+?)\*\*",
        r"<b>\1</b>",
        line,
    )

    return line


def _format_report(report: str) -> list[str]:
    """Format report lines while keeping HTML blocks independently valid."""

    blocks: list[str] = []
    in_code_block = False

    for original_line in report.splitlines():
        if original_line.strip().startswith("```"):
            in_code_block = not in_code_block
            continue

        segments = [
            original_line[i:i + 500]
            for i in range(0, len(original_line), 500)
        ] or [""]

        for segment in segments:
            blocks.append(_format_line(segment, in_code_block))

    return blocks


def _build_messages(report: str) -> list[str]:
    """Build Telegram messages with an introduction and timestamp."""

    timestamp = datetime.now().astimezone().strftime(
        "%Y-%m-%d %H:%M:%S %Z"
    )

    header = (
        "<b>DevOps Alert Assistant</b>\n"
        "<i>Automated, read-only infrastructure investigation</i>\n\n"
        f"<b>Status:</b> Investigation completed\n"
        f"<b>Generated:</b> {html.escape(timestamp)}\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "<b>Incident Investigation Report</b>\n\n"
    )

    blocks = _format_report(report)

    body_chunks: list[str] = []
    current_chunk = ""

    for block in blocks:
        candidate = f"{current_chunk}\n{block}" if current_chunk else block

        if len(candidate) > MAX_MESSAGE_LENGTH and current_chunk:
            body_chunks.append(current_chunk)
            current_chunk = block
        else:
            current_chunk = candidate

    if current_chunk:
        body_chunks.append(current_chunk)

    if not body_chunks:
        body_chunks = ["No report content was provided."]

    messages: list[str] = []

    for index, chunk in enumerate(body_chunks):
        if index == 0:
            prefix = header
        else:
            prefix = (
                "<b>DevOps Alert Assistant</b>\n"
                "<i>Incident Investigation Report — continued</i>\n\n"
            )

        messages.append(f"{prefix}{chunk}")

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


async def send_alert_report(report: str) -> None:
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
        messages = _build_messages(report)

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
