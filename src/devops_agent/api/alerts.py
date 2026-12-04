
import json
import logging
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field

from devops_agent.database.services.incident_service import IncidentService
from devops_agent.integrations.telegram_bot import send_alert_report


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["Alertmanager"])

incident_service = IncidentService()


class AlertmanagerWebhook(BaseModel):
    status: str
    alerts: list[dict[str, Any]] = Field(default_factory=list)
    receiver: str | None = None
    group_key: str | None = Field(default=None, alias="groupKey")
    common_labels: dict[str, str] = Field(default_factory=dict, alias="commonLabels")
    common_annotations: dict[str, str] = Field(
        default_factory=dict,
        alias="commonAnnotations",
    )

    model_config = {"populate_by_name": True, "extra": "allow"}


def _build_incident_message(
    alerts: list[dict[str, Any]],
    webhook: AlertmanagerWebhook,
) -> str:
    alert_names = [
        alert.get("labels", {}).get("alertname", "UnknownAlert")
        for alert in alerts
    ]

    payload = {
        "receiver": webhook.receiver,
        "groupKey": webhook.group_key,
        "commonLabels": webhook.common_labels,
        "commonAnnotations": webhook.common_annotations,
        "alerts": alerts,
    }

    return (
        "Investigate the following Prometheus Alertmanager alert group.\n\n"
        "Investigation constraints:\n"
        "- Investigate the supplied alerts together as one group.\n"
        "- Determine whether alerts are related or represent independent problems.\n"
        "- First assess whether the alerts contain enough context for investigation.\n"
        "- Select only specialists relevant to the alert symptoms and available evidence.\n"
        "- Do not automatically invoke all specialists.\n"
        "- Avoid broad cluster-wide investigations.\n"
        "- Use focused queries and relevant time ranges.\n"
        "- Do not repeat equivalent tool calls.\n"
        "- Stop when sufficient evidence is collected or further investigation "
        "cannot be justified.\n"
        "- If context is insufficient, explain what information is missing.\n"
        "- Do not perform remediation.\n\n"
        f"Alert names: {', '.join(alert_names)}\n\n"
        "Alertmanager payload:\n"
        f"{json.dumps(payload, indent=2, default=str)}"
    )


async def _investigate_alerts(
    alerts: list[dict[str, Any]],
    webhook: AlertmanagerWebhook,
    coordinator,
    incident_ids: list[UUID],
) -> None:
    try:
        incident_message = _build_incident_message(alerts, webhook)

        # Use a fresh LangGraph thread for each investigation batch.
        thread_id = f"investigation:{uuid4()}"

        logger.info(
            "Starting grouped investigation for %d alerts and incidents %s",
            len(alerts),
            incident_ids,
        )

        response = await coordinator.ainvoke(
            {
                "messages": [
                    {"role": "user", "content": incident_message}
                ]
            },
            config={
                "configurable": {
                    "thread_id": thread_id,
                }
            },
        )

        final_message = response["messages"][-1].content

        logger.info(
            "Grouped investigation completed for incidents %s: %s",
            incident_ids,
            final_message,
        )

        await send_alert_report(final_message)

    except Exception:
        logger.exception(
            "Grouped investigation failed for incidents %s",
            incident_ids,
        )


@router.post("/alerts", status_code=202)
async def receive_alertmanager_webhook(
    webhook: AlertmanagerWebhook,
    background_tasks: BackgroundTasks,
    request: Request,
):
    # Normalize individual alert statuses.
    alerts = [
        {
            **alert,
            "status": alert.get("status", webhook.status),
        }
        for alert in webhook.alerts
    ]

    # Persist and deduplicate individual alert events.
    incidents_to_investigate = (
        await incident_service.process_alert_events(alerts)
    )

    if not incidents_to_investigate:
        return {
            "status": "accepted",
            "message": "Events persisted. No new incidents require investigation.",
            "investigations_queued": 0,
        }

    # Collect newly created incidents from this notification.
    fingerprints = set(incidents_to_investigate)

    alerts_to_investigate = [
        alert
        for alert in alerts
        if alert.get("fingerprint") in fingerprints
    ]

    if not alerts_to_investigate:
        return {
            "status": "accepted",
            "message": "Events persisted. No alerts require investigation.",
            "investigations_queued": 0,
        }

    incident_ids = list(incidents_to_investigate.values())

    # Queue one investigation for the entire Alertmanager notification.
    background_tasks.add_task(
        _investigate_alerts,
        alerts_to_investigate,
        webhook,
        request.app.state.coordinator,
        incident_ids,
    )

    return {
        "status": "accepted",
        "message": "Incidents created and grouped investigation queued.",
        "investigations_queued": 1,
        "incident_count": len(incident_ids),
        "group_key": webhook.group_key,
    }
