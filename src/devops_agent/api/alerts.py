
import json
import logging
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field

from devops_agent.agent.coordinator_agent import specialist_execution_context
from devops_agent.database.services.incident_service import IncidentService
from devops_agent.integrations.telegram_bot import send_alert_report
from devops_agent.services.investigation_sanitizer import (
    sanitize_investigation_output,
    validate_and_sanitize_failure,
)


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
        "Investigate the following Prometheus Alertmanager notification.\n\n"
        "Investigation constraints:\n"
        "- Investigate all supplied alerts together as one notification batch.\n"
        "- Determine whether alerts are related or represent independent incidents.\n"
        "- Do not assume that all alerts share the same root cause.\n"
        "- First assess whether the alerts contain enough context for investigation.\n"
        "- Select only specialists relevant to the alert symptoms and available evidence.\n"
        "- Do not automatically invoke all specialists.\n"
        "- Avoid broad cluster-wide investigations.\n"
        "- Use focused queries and relevant time ranges.\n"
        "- Do not repeat equivalent tool calls.\n"
        "- If a specialist fails, treat its evidence as unavailable and continue "
        "with other relevant specialists.\n"
        "- Do not invoke a specialist again after it has failed.\n"
        "- Never interpret a specialist failure as a diagnostic finding.\n"
        "- Do not invent evidence to compensate for unavailable evidence.\n"
        "- Identify unavailable specialists in the final report.\n"
        "- If remaining evidence is insufficient, state that the root cause "
        "is undetermined.\n"
        "- Stop when sufficient evidence is collected or further investigation "
        "cannot be justified.\n"
        "- If context is insufficient, explain what information is missing.\n"
        "- Do not perform remediation.\n\n"
        f"Alert names: {', '.join(alert_names)}\n\n"
        "Alertmanager payload:\n"
        f"{json.dumps(payload, indent=2, default=str)}"
    )


def _extract_tool_evidence(response: dict[str, Any]) -> dict[str, Any]:
    """Extract specialist tool results from the coordinator response."""

    tool_results = []

    for message in response.get("messages", []):
        if getattr(message, "type", None) != "tool":
            continue

        tool_results.append(
            {
                "tool": getattr(message, "name", "unknown"),
                "content": getattr(message, "content", None),
            }
        )

    return json.loads(
        json.dumps(
            {"tool_results": tool_results},
            default=str,
        )
    )


async def _investigate_alerts(
    alerts: list[dict[str, Any]],
    webhook: AlertmanagerWebhook,
    coordinator,
    incident_ids: list[UUID],
    thread_id: str,
) -> None:
    logger.info(
        "Starting grouped investigation: alerts=%d incidents=%s thread=%s",
        len(alerts),
        incident_ids,
        thread_id,
    )

    specialist_state = None

    try:
        incident_message = _build_incident_message(alerts, webhook)

        with specialist_execution_context() as specialist_state:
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
        evidence = _extract_tool_evidence(response)

        specialist_failures = (
            specialist_state.specialist_failures
            if specialist_state is not None
            else {}
        )

        evidence["specialist_failures"] = specialist_failures

        # Validate and redact all successful investigation output.
        (
            sanitized_report,
            sanitized_evidence,
            sanitized_failures,
        ) = sanitize_investigation_output(
            report=final_message,
            evidence=evidence,
            specialist_failures=specialist_failures,
        )

        await incident_service.complete_investigation(
            incident_ids,
            thread_id,
            report=sanitized_report,
            evidence=sanitized_evidence,
            specialist_failures=sanitized_failures,
        )

        logger.info(
            "Grouped investigation completed and persisted: "
            "incidents=%s thread=%s specialist_failures=%s",
            incident_ids,
            thread_id,
            list(sanitized_failures),
        )

    except Exception as exc:
        # Avoid logging exception messages because they may contain secrets.
        logger.error(
            "Grouped investigation failed: incidents=%s thread=%s error_type=%s",
            incident_ids,
            thread_id,
            type(exc).__name__,
        )

        raw_failures = (
            specialist_state.specialist_failures
            if specialist_state is not None
            else {}
        )

        try:
            sanitized_error, sanitized_failures = (
                validate_and_sanitize_failure(
                    error=str(exc),
                    specialist_failures=raw_failures,
                )
            )
        except Exception as validation_exc:
            # Never persist unvalidated failure details.
            logger.error(
                "Investigation failure output validation failed: "
                "incidents=%s thread=%s error_type=%s",
                incident_ids,
                thread_id,
                type(validation_exc).__name__,
            )

            sanitized_error = (
                "Investigation failed; failure details could not be safely validated."
            )
            sanitized_failures = {}

        try:
            await incident_service.fail_investigation(
                incident_ids,
                thread_id,
                error=sanitized_error,
                specialist_failures=sanitized_failures,
            )
        except Exception as persistence_exc:
            logger.error(
                "Failed to persist investigation failure: "
                "incidents=%s thread=%s error_type=%s",
                incident_ids,
                thread_id,
                type(persistence_exc).__name__,
            )

        return

    try:
        await send_alert_report(sanitized_report)
    except Exception as exc:
        logger.error(
            "Failed to send investigation report to Telegram: error_type=%s",
            type(exc).__name__,
        )


@router.post("/alerts", status_code=202)
async def receive_alertmanager_webhook(
    webhook: AlertmanagerWebhook,
    background_tasks: BackgroundTasks,
    request: Request,
):
    # Do not log the complete webhook payload; it may contain sensitive values.
    logger.info(
        "Received Alertmanager webhook: status=%s alerts=%d",
        webhook.status,
        len(webhook.alerts),
    )

    alerts = [
        {
            **alert,
            "status": alert.get("status", webhook.status),
        }
        for alert in webhook.alerts
    ]

    incidents_to_investigate = (
        await incident_service.process_alert_events(alerts)
    )

    if not incidents_to_investigate:
        return {
            "status": "accepted",
            "message": "Events persisted. No incidents require investigation.",
            "investigations_queued": 0,
        }

    incident_ids = list(set(incidents_to_investigate.values()))
    thread_id = f"investigation:{uuid4()}"

    claimed_incident_ids = (
        await incident_service.claim_and_start_investigation(
            incident_ids,
            thread_id,
        )
    )

    if not claimed_incident_ids:
        return {
            "status": "accepted",
            "message": (
                "Events persisted. Incidents are already being investigated "
                "or do not require investigation."
            ),
            "investigations_queued": 0,
        }

    claimed_ids = set(claimed_incident_ids)

    fingerprints_to_investigate = {
        fingerprint
        for fingerprint, incident_id in incidents_to_investigate.items()
        if incident_id in claimed_ids
    }

    alerts_to_investigate = [
        alert
        for alert in alerts
        if (
            alert.get("status") == "firing"
            and alert.get("fingerprint") in fingerprints_to_investigate
        )
    ]

    if not alerts_to_investigate:
        await incident_service.fail_investigation(
            claimed_incident_ids,
            thread_id,
            error="No eligible firing alerts remained for investigation.",
        )

        return {
            "status": "accepted",
            "message": "No eligible firing alerts remained for investigation.",
            "investigations_queued": 0,
        }

    background_tasks.add_task(
        _investigate_alerts,
        alerts_to_investigate,
        webhook,
        request.app.state.coordinator,
        claimed_incident_ids,
        thread_id,
    )

    return {
        "status": "accepted",
        "message": "Grouped investigation queued.",
        "investigations_queued": 1,
        "incident_count": len(claimed_incident_ids),
        "alert_count": len(alerts_to_investigate),
        "group_key": webhook.group_key,
        "thread_id": thread_id,
    }
