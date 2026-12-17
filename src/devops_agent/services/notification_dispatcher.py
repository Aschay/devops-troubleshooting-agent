
import asyncio
import logging
from datetime import timedelta
from typing import Any
from uuid import UUID

from devops_agent.core.config import settings
from devops_agent.database.engine import AsyncSessionFactory
from devops_agent.database.repositories.notification_repository import (
    NotificationRepository,
)
from devops_agent.integrations.telegram_bot import send_alert_report


logger = logging.getLogger(__name__)

POLL_INTERVAL = 1
IDLE_POLL_INTERVAL = 2
BATCH_SIZE = 1
STALE_CLAIM_TIMEOUT = timedelta(minutes=2)

RETRY_DELAYS = {
    1: timedelta(seconds=5),
    2: timedelta(seconds=30),
}


class NotificationDispatcher:
    def __init__(self) -> None:
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        """Continuously claim and deliver pending notifications."""

        logger.info("Notification dispatcher started.")

        while not self._stop_event.is_set():
            if not settings.telegram_enabled:
                await self._sleep(IDLE_POLL_INTERVAL)
                continue

            try:
                claimed_count = await self.dispatch_once()

                if claimed_count == 0:
                    await self._sleep(IDLE_POLL_INTERVAL)

            except asyncio.CancelledError:
                raise

            except Exception:
                logger.exception(
                    "Notification dispatcher iteration failed."
                )
                await self._sleep(POLL_INTERVAL)

        logger.info("Notification dispatcher stopped.")

    async def stop(self) -> None:
        self._stop_event.set()

    async def _sleep(self, seconds: int) -> None:
        try:
            await asyncio.wait_for(
                self._stop_event.wait(),
                timeout=seconds,
            )
        except TimeoutError:
            pass

    async def dispatch_once(self) -> int:
        """
        Recover stale claims and atomically claim pending notifications.

        The claim transaction commits before any Telegram network request.
        """

        async with AsyncSessionFactory() as session:
            async with session.begin():
                repository = NotificationRepository(session)

                recovered_count = (
                    await repository.recover_stale_notifications(
                        STALE_CLAIM_TIMEOUT,
                    )
                )

                if recovered_count:
                    logger.warning(
                        "Recovered %d stale notification claim(s).",
                        recovered_count,
                    )

                notifications = (
                    await repository.claim_pending_notifications(
                        limit=BATCH_SIZE,
                    )
                )

                claimed = [
                    (notification.id, notification.attempts)
                    for notification in notifications
                ]

        for notification_id, attempt in claimed:
            await self._deliver(
                notification_id,
                attempt,
            )

        return len(claimed)

    async def _deliver(
        self,
        notification_id: UUID,
        attempt: int,
    ) -> None:
        """Deliver one claimed notification and persist its outcome."""

        try:
            async with AsyncSessionFactory() as session:
                async with session.begin():
                    repository = NotificationRepository(session)
                    delivery_data = await repository.get_delivery_data(
                        notification_id,
                    )

            if delivery_data is None:
                raise ValueError(
                    "Notification or its investigation could not be found."
                )

            report, alerts = delivery_data

        except Exception as exc:
            logger.exception(
                "Could not retrieve notification data: "
                "notification_id=%s attempt=%d",
                notification_id,
                attempt,
            )
            await self._schedule_failure(
                notification_id,
                attempt,
                exc,
            )
            return

        try:
            await send_alert_report(
                report=report,
                alerts=alerts,
            )

        except Exception as exc:
            logger.exception(
                "Telegram notification delivery failed: "
                "notification_id=%s attempt=%d",
                notification_id,
                attempt,
            )
            await self._schedule_failure(
                notification_id,
                attempt,
                exc,
            )
            return

        async with AsyncSessionFactory() as session:
            async with session.begin():
                repository = NotificationRepository(session)
                marked = await repository.mark_sent(notification_id)

                if not marked:
                    logger.error(
                        "Could not mark delivered notification as sent: "
                        "notification_id=%s",
                        notification_id,
                    )
                    return

        logger.info(
            "Notification delivered: notification_id=%s attempt=%d",
            notification_id,
            attempt,
        )

    async def _schedule_failure(
        self,
        notification_id: UUID,
        attempt: int,
        exc: Exception,
    ) -> None:
        retry_delay = self._get_retry_delay(
            attempt,
            exc,
        )

        async with AsyncSessionFactory() as session:
            async with session.begin():
                repository = NotificationRepository(session)

                status = await repository.schedule_retry(
                    notification_id=notification_id,
                    error=f"{type(exc).__name__}: {exc}",
                    retry_delay=retry_delay,
                )

        logger.warning(
            "Notification delivery outcome recorded: "
            "notification_id=%s attempt=%d status=%s retry_delay=%s",
            notification_id,
            attempt,
            status,
            retry_delay,
        )

    @staticmethod
    def _get_retry_delay(
        attempt: int,
        exc: Exception,
    ) -> timedelta:
        """Apply normal backoff while respecting Telegram RetryAfter."""

        normal_delay = RETRY_DELAYS.get(
            attempt,
            timedelta(0),
        )

        retry_after: Any = getattr(exc, "retry_after", None)

        if isinstance(retry_after, timedelta):
            telegram_delay = retry_after
        elif isinstance(retry_after, (int, float)):
            telegram_delay = timedelta(seconds=retry_after)
        else:
            telegram_delay = timedelta(0)

        return max(normal_delay, telegram_delay)
