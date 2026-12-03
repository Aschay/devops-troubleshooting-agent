
import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks
from pydantic import BaseModel, Field

from devops_agent.agent.coordinator_agent import create_coordinator_agent

from devops_agent.integrations.telegram_bot import send_alert_report


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["Alertmanager"])

_coordinator_agent = None
_coordinator_lock = asyncio.Lock()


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


async def _get_coordinator():
    """Create the coordinator once and reuse it."""
    global _coordinator_agent

    if _coordinator_agent is None:
        async with _coordinator_lock:
            if _coordinator_agent is None:
                _coordinator_agent = await create_coordinator_agent()

    return _coordinator_agent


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
        "- First assess whether the alert contains enough context for investigation.\n"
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
) -> None:
    try:
        coordinator = await _get_coordinator()
        incident_message = _build_incident_message(alerts, webhook)

        response = await coordinator.ainvoke(
            {
                "messages": [
                    {"role": "user", "content": incident_message}
                ]
            }
        )

        final_message = response["messages"][-1].content
        logger.info("Alert investigation completed: %s", final_message)
        await send_alert_report(final_message)

    except Exception:
        logger.exception(
            "Alert investigation failed for group %s",
            webhook.group_key,
        )


@router.post("/alerts", status_code=202)
async def receive_alertmanager_webhook(
    webhook: AlertmanagerWebhook,
    background_tasks: BackgroundTasks,
):
    firing_alerts = [
        alert
        for alert in webhook.alerts
        if alert.get("status", webhook.status) == "firing"
    ]

    if not firing_alerts:
        return {
            "status": "accepted",
            "message": "No firing alerts to investigate.",
            "firing_alerts": 0,
        }

    background_tasks.add_task(
        _investigate_alerts,
        firing_alerts,
        webhook,
    )

    return {
        "status": "accepted",
        "message": "Alert investigation queued.",
        "firing_alerts": len(firing_alerts),
        "group_key": webhook.group_key,
    }
