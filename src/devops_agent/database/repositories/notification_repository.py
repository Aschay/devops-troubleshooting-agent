
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from devops_agent.database.models import (
    IncidentAlert,
    Investigation,
    InvestigationIncident,
    Notification,
)


MAX_DELIVERY_ATTEMPTS = 3


class NotificationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_notification(
        self,
        investigation_id: UUID,
        notification_type: str = "investigation_report",
    ) -> Notification:
        statement = (
            insert(Notification)
            .values(
                investigation_id=investigation_id,
                notification_type=notification_type,
                status="pending",
                attempts=0,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    Notification.investigation_id,
                    Notification.notification_type,
                ]
            )
            .returning(Notification)
        )

        result = await self.session.execute(statement)
        notification = result.scalar_one_or_none()

        if notification is not None:
            return notification

        statement = select(Notification).where(
            Notification.investigation_id == investigation_id,
            Notification.notification_type == notification_type,
        )

        result = await self.session.execute(statement)
        return result.scalar_one()

    async def get_delivery_data(
        self,
        notification_id: UUID,
    ) -> tuple[str, list[dict]] | None:
        """Retrieve the report and original firing alerts for delivery."""

        notification = await self.session.get(
            Notification,
            notification_id,
        )

        if notification is None:
            return None

        investigation = await self.session.get(
            Investigation,
            notification.investigation_id,
        )

        if investigation is None or not investigation.report:
            raise ValueError(
                "Notification investigation or report is missing."
            )

        statement = (
            select(IncidentAlert.fingerprint)
            .join(
                InvestigationIncident,
                InvestigationIncident.incident_id == IncidentAlert.incident_id,
            )
            .where(
                InvestigationIncident.investigation_id == investigation.id,
            )
        )

        result = await self.session.execute(statement)
        fingerprints = set(result.scalars().all())

        payload = investigation.alertmanager_payload or {}
        original_alerts = payload.get("alerts", [])
        default_status = payload.get("status", "firing")

        if not isinstance(original_alerts, list):
            raise ValueError(
                "Stored Alertmanager payload contains invalid alerts."
            )

        alerts = [
            alert
            for alert in original_alerts
            if (
                isinstance(alert, dict)
                and alert.get("fingerprint") in fingerprints
                and alert.get("status", default_status) == "firing"
            )
        ]

        return investigation.report, alerts

    async def claim_pending_notifications(
        self,
        limit: int = 10,
    ) -> list[Notification]:
        if limit <= 0:
            return []

        now = datetime.now(timezone.utc)

        statement = (
            select(Notification)
            .where(
                Notification.status == "pending",
                Notification.attempts < MAX_DELIVERY_ATTEMPTS,
                Notification.next_attempt_at <= now,
            )
            .order_by(
                Notification.next_attempt_at,
                Notification.created_at,
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        )

        result = await self.session.execute(statement)
        notifications = list(result.scalars().all())

        for notification in notifications:
            notification.status = "sending"
            notification.attempts += 1
            notification.locked_at = now

        await self.session.flush()

        return notifications

    async def mark_sent(
        self,
        notification_id: UUID,
    ) -> bool:
        notification = await self.session.get(
            Notification,
            notification_id,
        )

        if notification is None or notification.status != "sending":
            return False

        notification.status = "sent"
        notification.sent_at = datetime.now(timezone.utc)
        notification.locked_at = None
        notification.last_error = None

        await self.session.flush()

        return True

    async def schedule_retry(
        self,
        notification_id: UUID,
        error: str,
        retry_delay: timedelta,
    ) -> str | None:
        notification = await self.session.get(
            Notification,
            notification_id,
        )

        if notification is None or notification.status != "sending":
            return None

        notification.last_error = error[:4000]
        notification.locked_at = None

        if notification.attempts >= MAX_DELIVERY_ATTEMPTS:
            notification.status = "failed"
        else:
            notification.status = "pending"
            notification.next_attempt_at = (
                datetime.now(timezone.utc) + retry_delay
            )

        await self.session.flush()

        return notification.status

    async def recover_stale_notifications(
        self,
        stale_after: timedelta,
    ) -> int:
        now = datetime.now(timezone.utc)
        stale_before = now - stale_after

        statement = (
            select(Notification)
            .where(
                Notification.status == "sending",
                Notification.locked_at <= stale_before,
            )
            .with_for_update(skip_locked=True)
        )

        result = await self.session.execute(statement)
        notifications = list(result.scalars().all())

        for notification in notifications:
            notification.locked_at = None

            if notification.attempts >= MAX_DELIVERY_ATTEMPTS:
                notification.status = "failed"
                notification.last_error = (
                    "Delivery interrupted and maximum attempts exhausted."
                )
            else:
                notification.status = "pending"
                notification.next_attempt_at = now
                notification.last_error = (
                    "Previous delivery attempt was interrupted."
                )

        await self.session.flush()

        return len(notifications)
