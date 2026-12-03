
import logging

from telegram import Bot

from devops_agent.core.config import settings

logger = logging.getLogger(__name__)

telegram_bot: Bot | None = None


async def start_telegram_bot() -> None:
    global telegram_bot

    if not settings.telegram_enabled:
        logger.info("Telegram integration is disabled")
        return

    if not settings.telegram_bot_token:
        raise ValueError("TELEGRAM_BOT_TOKEN is required")

    if settings.telegram_allowed_user_id is None:
        raise ValueError("TELEGRAM_ALLOWED_USER_ID is required")

    telegram_bot = Bot(token=settings.telegram_bot_token)

    await telegram_bot.initialize()

    bot_info = await telegram_bot.get_me()

    logger.info(
        "Telegram bot started successfully: @%s",
        bot_info.username,
    )


async def stop_telegram_bot() -> None:
    global telegram_bot

    if telegram_bot is None:
        return

    await telegram_bot.shutdown()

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
        for start in range(0, len(report), 4000):
            await telegram_bot.send_message(
                chat_id=chat_id,
                text=report[start:start + 4000],
            )

        logger.info("Alert investigation report sent to Telegram")

    except Exception:
        logger.exception(
            "Failed to send alert investigation report to Telegram"
        )
