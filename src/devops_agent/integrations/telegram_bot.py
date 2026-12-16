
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
MAX_FORMAT_SEGMENT_LENGTH = 400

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
    """Escape text and convert supported inline Markdown to Telegram HTML."""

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
    """Convert one Markdown report line into safe Telegram HTML."""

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


def _split_plain_text(text: str) -> list[str]:
    """
    Split unusually long plain text without breaking Markdown syntax.

    Long lines use plain escaped text as a safe fallback rather than
    risking broken bold, code, or link formatting.
    """

    words = text.split()
    if not words:
        return [""]

    segments: list[str] = []
    current = ""

    for word in words:
        candidate = f"{current} {word}".strip()

        if len(candidate) <= MAX_FORMAT_SEGMENT_LENGTH:
            current = candidate
            continue

        if current:
            segments.append(current)

        if len(word) > MAX_FORMAT_SEGMENT_LENGTH:
            for index in range(
                0,
                len(word),
                MAX_FORMAT_SEGMENT_LENGTH,
            ):
                segments.append(
                    word[index:index + MAX_FORMAT_SEGMENT_LENGTH]
                )
            current = ""
        else:
            current = word

    if current:
        segments.append(current)

    return segments


def _format_report(report: str) -> list[str]:
    """Convert Markdown into independently valid HTML fragments."""

    blocks: list[str] = []
    code_lines: list[str] = []
    in_code_block = False

    def flush_code_block() -> None:
        if not code_lines:
            return

        code = "\n".join(code_lines)

        for segment in _split_plain_text(code):
            blocks.append(
                f"<pre>{html.escape(segment, quote=False)}</pre>"
            )

        code_lines.clear()

    for line in report.splitlines():
        if line.strip().startswith("```"):
            if in_code_block:
                flush_code_block()
                in_code_block = False
            else:
                in_code_block = True

            continue

        if in_code_block:
            code_lines.append(line)
            continue

        if not line.strip():
            blocks.append("")
            continue

        if len(line) > MAX_FORMAT_SEGMENT_LENGTH:
            # Preserve safety and message boundaries for unusually long lines.
            for segment in _split_plain_text(line):
                blocks.append(html.escape(segment, quote=False))
            continue

        formatted = _format_line(line)
        if formatted:
            blocks.append(formatted)

    if in_code_block:
        flush_code_block()

    return blocks


def _build_messages(report: str) -> list[str]:
    """Build valid Telegram HTML messages within the configured limit."""

    if not isinstance(report, str) or not report.strip():
        report = "No report content was provided."

    timestamp = datetime.now().astimezone().strftime(
        "%Y-%m-%d %H:%M:%S %Z"
    )

    header = (
        "<b>DevOps Alert Assistant</b>\n"
        "<i>Automated, read-only infrastructure investigation</i>\n\n"
        "<b>Status:</b> Investigation completed\n"
        f"<b>Generated:</b> {html.escape(timestamp)}\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "<b>Incident Investigation Report</b>\n\n"
    )

    continuation_base = (
        "<b>DevOps Alert Assistant</b>\n"
        "<i>Incident Investigation Report — continued</i>\n\n"
    )

    blocks = _format_report(report)

    # Reserve enough space for the longest expected continuation header.
    continuation_reserve = len(
        f"{continuation_base}({999}/{999})\n\n"
    )
    content_budget = MAX_MESSAGE_LENGTH - max(
        len(header),
        continuation_reserve,
    )

    chunks: list[str] = []
    current_chunk = ""

    for block in blocks:
        separator = "\n" if current_chunk else ""
        candidate = current_chunk + separator + block

        if len(candidate) <= content_budget:
            current_chunk = candidate
            continue

        if current_chunk:
            chunks.append(current_chunk)

        current_chunk = block

        if len(current_chunk) > content_budget:
            raise ValueError(
                "A formatted report segment exceeds the Telegram message budget."
            )

    if current_chunk:
        chunks.append(current_chunk)

    if not chunks:
        chunks = ["No report content was provided."]

    total = len(chunks)
    messages: list[str] = []

    for index, chunk in enumerate(chunks, start=1):
        if index == 1:
            prefix = header
        else:
            prefix = (
                f"{continuation_base}"
                f"({index}/{total})\n\n"
            )

        message = f"{prefix}{chunk}"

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
