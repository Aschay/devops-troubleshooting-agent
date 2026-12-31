import html
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from telegram import Bot, LinkPreviewOptions, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    filters,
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
    "<b>DevOps Assistant</b>\n"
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


def _telegram_length(text: str) -> int:
    """Return the message length measured in UTF-16 code units."""

    return len(text.encode("utf-16-le")) // 2


def _split_text(
    text: str,
    max_length: int,
    measure: Callable[[str], int] = _telegram_length,
) -> list[str]:
    """Split text without exceeding a supplied measurement limit."""

    if max_length <= 0:
        raise ValueError("max_length must be positive")

    if not text:
        return [""]

    chunks: list[str] = []
    current = ""

    for part in re.findall(r"\s*\S+\s*|\s+", text):
        if measure(part) > max_length:
            if current:
                chunks.append(current)
                current = ""

            piece = ""

            for char in part:
                if measure(piece + char) > max_length:
                    if piece:
                        chunks.append(piece)
                    piece = char
                else:
                    piece += char

            if piece:
                current = piece

            continue

        if measure(current + part) <= max_length:
            current += part
        else:
            if current:
                chunks.append(current)
            current = part

    if current:
        chunks.append(current)

    return chunks


def _format_inline(text: str) -> str:
    """Decode entities, escape text, and convert supported Markdown."""

    code_spans: list[str] = []

    def protect_code(match: re.Match[str]) -> str:
        code_spans.append(match.group(1))
        return f"\x00CODE{len(code_spans) - 1}\x00"

    # Protect inline code so its contents are not modified.
    protected = re.sub(
        r"`([^`\n]+)`",
        protect_code,
        text,
    )

    # Decode encoded entities in normal text before escaping it.
    decoded = html.unescape(protected)
    escaped = html.escape(decoded, quote=False)

    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda match: (
            f'<a href="{match.group(2).replace(chr(34), "&quot;")}">'
            f"{match.group(1)}</a>"
        ),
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

    # Restore inline code with its contents escaped independently.
    for index, code in enumerate(code_spans):
        placeholder = f"\x00CODE{index}\x00"
        escaped = escaped.replace(
            placeholder,
            f"<code>{html.escape(code, quote=False)}</code>",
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

    # Preserve leading indentation when converting Markdown bullets.
    bullet = re.match(r"^(\s*)[-*+]\s+(.+)$", line)
    if bullet:
        indent = bullet.group(1)
        line = f"{indent}• {bullet.group(2)}"

    numbered = re.match(r"^\s*(\d+[.)])\s+(.+)$", line)
    if numbered:
        line = f"{numbered.group(1)} {numbered.group(2)}"

    return _format_inline(line)


def _format_line_bounded(line: str, max_length: int) -> list[str]:
    """Format a line and preserve inline Markdown when splitting it."""

    formatted = _format_line(line)

    if _telegram_length(formatted) <= max_length:
        return [formatted]

    logger.warning("Report line exceeds the Telegram chunk limit; splitting it")

    return [
        _format_inline(part)
        for part in _split_text(
            line,
            max_length,
            measure=lambda value: _telegram_length(_format_inline(value)),
        )
    ]


def _build_alert_metadata(
    alerts: list[dict[str, Any]] | None,
) -> list[str]:
    """Build numbered per-alert metadata using the original Alertmanager payload."""

    if not alerts:
        return []

    lines = ["**Alertmanager Details**"]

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

        alert_name = labels.get("alertname")
        if alert_name:
            lines.append(f"{index}. **Alertname:** {alert_name}")

        severity = labels.get("severity")
        if severity:
            lines.append(f"   • **Severity:** {severity}")

        resource = next(
            ((key, labels[key]) for key in resource_keys if labels.get(key)),
            None,
        )

        if resource:
            resource_key, resource_value = resource
            lines.append(f"   • **Resource:** {resource_key} `{resource_value}`")

        namespace = labels.get("namespace")
        if namespace:
            lines.append(f"   • **Namespace:** `{namespace}`")

        fingerprint = alert.get("fingerprint")
        if fingerprint:
            lines.append(f"   • **Fingerprint:** `{fingerprint}`")

        started_at = parse_alert_starts_at(alert.get("startsAt"))

        if started_at is not None:
            started_at_utc = started_at.astimezone(UTC)
            lines.append(
                "   • **Started at:** "
                f"{started_at_utc.strftime('%Y-%m-%d %H:%M:%S UTC')}"
            )

        lines.append("")

    return lines


def _get_heading(line: str) -> tuple[int, str] | None:
    """Return the heading level and normalized text."""

    stripped = line.strip()

    markdown_heading = re.match(
        r"^(#{1,6})\s+(.+?)\s*#*\s*$",
        stripped,
    )
    if markdown_heading:
        return (
            len(markdown_heading.group(1)),
            markdown_heading.group(2).strip(),
        )

    bold_heading = re.match(r"^\*\*(.+?)\*\*\s*$", stripped)
    if bold_heading:
        return 2, bold_heading.group(1).strip()

    return None


def _remove_duplicate_alerts_section(report: str) -> str:
    """Remove the coordinator Alerts section.

    Alert details are already generated from the original Alertmanager
    payload, so retaining this section duplicates them.
    """

    result: list[str] = []
    skipping = False
    section_level = 0

    for line in report.splitlines():
        heading = _get_heading(line)

        if skipping:
            if heading and heading[0] <= section_level:
                skipping = False
            else:
                continue

        if heading and heading[1].strip().casefold() == "alerts":
            skipping = True
            section_level = heading[0]
            continue

        result.append(line)

    return "\n".join(result).strip()


def _split_markdown_table_row(line: str) -> list[str]:
    """Split a Markdown table row into cells."""

    stripped = line.strip()

    stripped = stripped.removeprefix("|")

    stripped = stripped.removesuffix("|")

    return [cell.strip() for cell in stripped.split("|")]


def _is_markdown_table_separator(line: str) -> bool:
    """Identify a Markdown table separator row."""

    cells = _split_markdown_table_row(line)

    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def _format_markdown_table(
    lines: list[str],
    max_length: int,
) -> list[str]:
    """Convert Markdown table rows into bounded Telegram entries."""

    if len(lines) < 2:
        return []

    headers = _split_markdown_table_row(lines[0])
    formatted: list[str] = []

    for line in lines[1:]:
        values = _split_markdown_table_row(line)

        if not any(values):
            continue

        # Display the first column as the entry's bullet.
        formatted.extend(_format_line_bounded(f"• {values[0]}", max_length))

        # Display remaining columns as readable key-value lines.
        for header, value in zip(headers[1:], values[1:]):
            if value:
                formatted.extend(
                    _format_line_bounded(
                        f"  {header}: {value}",
                        max_length,
                    )
                )

    return formatted


def _format_code_block(code: str, max_length: int) -> list[str]:
    """Split code into bounded Telegram pre blocks, preserving complete lines."""

    wrapper_length = _telegram_length("<pre></pre>")
    content_limit = max_length - wrapper_length

    if content_limit <= 0:
        raise ValueError("Telegram message limit is too small for a code block")

    fragments: list[str] = []
    current = ""
    current_length = 0

    def split_long_line(line: str) -> list[str]:
        """Split an individual oversized line without breaking HTML entities."""
        parts: list[str] = []
        part = ""
        part_length = 0

        for char in line:
            escaped_char = html.escape(char, quote=False)
            char_length = _telegram_length(escaped_char)

            if char_length > content_limit:
                raise ValueError(
                    "Telegram message limit is too small for one escaped character"
                )

            if part and part_length + char_length > content_limit:
                parts.append(part)
                part = ""
                part_length = 0

            part += char
            part_length += char_length

        if part:
            parts.append(part)

        return parts

    for line in code.splitlines(keepends=True):
        line_length = _telegram_length(html.escape(line, quote=False))

        # Only split inside a line when that line cannot fit by itself.
        if line_length > content_limit:
            if current:
                fragments.append(current)
                current = ""
                current_length = 0

            fragments.extend(split_long_line(line))
            continue

        # Otherwise, move the entire line to the next block.
        if current and current_length + line_length > content_limit:
            fragments.append(current)
            current = line
            current_length = line_length
        else:
            current += line
            current_length += line_length

    if current or not fragments:
        fragments.append(current)

    return [
        f"<pre>{html.escape(fragment, quote=False)}</pre>" for fragment in fragments
    ]


def _format_report(report: str, max_block_length: int) -> list[str]:
    """Convert report Markdown into bounded Telegram HTML fragments."""

    report = _remove_duplicate_alerts_section(report)

    lines = report.splitlines(keepends=True)
    blocks: list[str] = []
    code_lines: list[str] = []
    in_code_block = False
    index = 0

    def append_code_block() -> None:
        code = "".join(code_lines)
        blocks.extend(_format_code_block(code, max_block_length))
        code_lines.clear()

    while index < len(lines):
        raw_line = lines[index]
        line = raw_line.rstrip("\r\n")

        if line.strip().startswith("```"):
            if in_code_block:
                append_code_block()
                in_code_block = False
            else:
                in_code_block = True

            index += 1
            continue

        if in_code_block:
            # Keep the original line ending and whitespace inside code.
            code_lines.append(raw_line)
            index += 1
            continue

        if (
            "|" in line
            and index + 1 < len(lines)
            and _is_markdown_table_separator(lines[index + 1].rstrip("\r\n"))
        ):
            table_lines = [line]
            index += 2

            while index < len(lines):
                table_line = lines[index].rstrip("\r\n")

                if "|" not in table_line:
                    break

                table_lines.append(table_line)
                index += 1

            blocks.extend(_format_markdown_table(table_lines, max_block_length))
            continue

        if not line.strip():
            blocks.append("")
            index += 1
            continue

        blocks.extend(_format_line_bounded(line, max_block_length))

        index += 1

    if in_code_block:
        append_code_block()

    return blocks


def _build_messages(
    report: str,
    alerts: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Build Telegram HTML messages within the configured size limit."""

    if not isinstance(report, str) or not report.strip():
        report = "No report content was provided."

    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    header = (
        "<b>DevOps Assistant</b>\n"
        "<i>Automated, read-only infrastructure investigation</i>\n\n"
        "<b>Status:</b> Investigation completed\n"
        f"<b>Generated:</b> {html.escape(generated_at)}\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "<b>Incident Investigation Report</b>\n\n"
    )

    continuation_header = (
        "<b>DevOps Assistant</b>\n<i>Incident Investigation Report — continued</i>\n\n"
    )

    prefix_length = max(
        _telegram_length(header),
        _telegram_length(continuation_header) + 32,
    )

    content_budget = MAX_MESSAGE_LENGTH - prefix_length

    if content_budget <= 0:
        raise ValueError("Telegram message limit is too small for the header")

    metadata_blocks: list[str] = []

    for line in _build_alert_metadata(alerts):
        metadata_blocks.extend(_format_line_bounded(line, content_budget))

    report_blocks = _format_report(report, content_budget)
    blocks = metadata_blocks + report_blocks

    chunks: list[str] = []
    current = ""

    for block in blocks:
        candidate = f"{current}\n{block}" if current else block

        if _telegram_length(candidate) <= content_budget:
            current = candidate
            continue

        if current:
            chunks.append(current)

        current = block

        if _telegram_length(current) > content_budget:
            raise ValueError(
                "A report segment still exceeds the Telegram message limit"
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
            prefix = f"{continuation_header}({index}/{total})\n\n"

        message = prefix + chunk

        if _telegram_length(message) > MAX_MESSAGE_LENGTH:
            raise ValueError("Formatted Telegram message exceeds the configured limit")

        messages.append(message)

    return messages


def _html_to_plain_text(message: str) -> str:
    """Convert generated Telegram HTML into a plain-text fallback."""

    plain_text = re.sub(r"<[^>]+>", "", message)
    return html.unescape(plain_text)


def _is_html_parse_error(error: BadRequest) -> bool:
    """Check whether Telegram rejected the message because of HTML parsing."""

    message = str(error).casefold()

    parse_error_indicators = (
        "can't parse entities",
        "cannot parse entities",
        "can't find end of the entity",
        "unsupported start tag",
        "unsupported end tag",
        "mismatched tag",
        "unexpected end tag",
    )

    return any(indicator in message for indicator in parse_error_indicators)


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
        Application.builder().token(settings.telegram_bot_token).build()
    )

    only_me = filters.User(user_id=settings.telegram_allowed_user_id)

    telegram_application.add_handler(
        CommandHandler("start", start_command, filters=only_me)
    )
    telegram_application.add_handler(
        CommandHandler("help", help_command, filters=only_me)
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
        raise RuntimeError("Telegram bot is not running.")

    chat_id = settings.telegram_allowed_user_id

    if chat_id is None:
        raise RuntimeError("Telegram chat ID is not configured.")

    messages = _build_messages(
        report,
        alerts=alerts,
    )

    for index, message in enumerate(messages, start=1):
        try:
            await telegram_bot.send_message(
                chat_id=chat_id,
                text=message,
                parse_mode=ParseMode.HTML,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )

        except BadRequest as error:
            if not _is_html_parse_error(error):
                raise

            logger.warning(
                "Telegram rejected HTML in report chunk %d/%d; "
                "retrying this chunk as plain text",
                index,
                len(messages),
            )

            await telegram_bot.send_message(
                chat_id=chat_id,
                text=_html_to_plain_text(message),
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )

    logger.info(
        "Alert investigation report sent to Telegram (%d message(s))",
        len(messages),
    )