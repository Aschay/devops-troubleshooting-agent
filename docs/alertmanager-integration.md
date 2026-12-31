# Alertmanager Integration

## 1. Scope

This document describes the Alertmanager webhook endpoint implemented by DevOps Assistant, the payload validation rules, fingerprint lifecycle behavior and the receiver configuration required to deliver notifications.

The endpoint accepts Alertmanager webhook notifications. It does not wait for an investigation or Telegram delivery to finish.

## 2. Endpoint

| Property | Value |
|---|---|
| Method | `POST` |
| Path | `/api/v1/alerts` |
| Authentication | Bearer token in `Authorization` header |
| Accepted response | `202 Accepted` |
| Handler | `src/devops_agent/api/alerts.py` |

Example URL for a local instance:

```text
http://localhost:8888/api/v1/alerts
```

### Authentication

Every request must include the token configured by `ALERTMANAGER_WEBHOOK_TOKEN`:

```text
Authorization: Bearer <token>
```

The handler requires the Bearer scheme, a non-empty token and a constant-time token comparison. Missing, malformed or incorrect credentials return `401 Unauthorized` with `WWW-Authenticate: Bearer`.

## 3. Request contract

The request body is validated by `AlertmanagerWebhook` in `src/devops_agent/api/alerts.py`.

### Top-level fields

| Field | Required | Accepted form / behavior |
|---|---:|---|
| `status` | Yes | `firing` or `resolved`. |
| `alerts` | No | Array of alert objects; defaults to an empty array. |
| `receiver` | No | String or `null`. |
| `groupKey` | No | String or `null`. |
| `commonLabels` | No | Object mapping strings to strings; defaults to `{}`. |
| `commonAnnotations` | No | Object mapping strings to strings; defaults to `{}`. |

The model permits extra top-level fields. When an investigation is created, the original JSON body is retained in its investigation record before the handler applies status normalization or filters the alerts. A webhook that produces no investigation does not create an investigation record for that payload.

### Per-alert validation

Each element of `alerts` must be an object and must satisfy these application checks:

| Field | Required | Validation |
|---|---:|---|
| `fingerprint` | Yes | Non-empty string; maximum length 255 characters. |
| `startsAt` | Yes | Valid ISO-style timestamp with an explicit timezone. Naive timestamps are rejected. |
| `status` | No | `firing` or `resolved`; defaults to the top-level `status`. |

Other Alertmanager alert properties, such as `labels`, `annotations`, `endsAt` and `generatorURL`, are retained as supplied but are not all individually constrained by this Pydantic model. Do not interpret that as semantic validation of every alert field.

The application normalizes the effective alert status by applying the top-level status when an individual alert omits `status`.

### Example request

```json
{
  "receiver": "DevOpsAgent",
  "status": "firing",
  "groupKey": "{}:{namespace=\"agent-test\"}",
  "commonLabels": {
    "namespace": "agent-test"
  },
  "commonAnnotations": {},
  "alerts": [
    {
      "status": "firing",
      "fingerprint": "example-fingerprint-001",
      "startsAt": "2026-12-25T10:00:00Z",
      "labels": {
        "alertname": "KubeContainerWaiting",
        "namespace": "agent-test",
        "pod": "example-pod",
        "container": "app",
        "severity": "warning",
        "reason": "ImagePullBackOff"
      },
      "annotations": {
        "summary": "Container is waiting"
      },
      "endsAt": "0001-01-01T00:00:00Z",
      "generatorURL": "http://prometheus.example/graph"
    }
  ]
}
```

The example uses illustrative infrastructure names and values. Replace them with values from the actual Alertmanager event.

## 4. Response behavior

The route is declared with `status_code=202`. Accepted requests return JSON describing whether an investigation was scheduled.

Typical response cases include:

**Investigation scheduled**

```json
{
  "status": "accepted",
  "message": "Grouped investigation queued.",
  "investigations_queued": 1,
  "incident_count": 1,
  "alert_count": 1,
  "group_key": "example-group-key",
  "thread_id": "investigation:<generated-uuid>"
}
```

**Events persisted, no investigation eligible**

```json
{
  "status": "accepted",
  "message": "Events persisted. No incidents require investigation.",
  "investigations_queued": 0
}
```

A request can also be accepted when an incident is already being investigated or is otherwise not eligible for a new investigation. In these cases `investigations_queued` is `0`.

### HTTP status summary

| Status | Meaning |
|---|---|
| `202 Accepted` | The webhook was accepted. It may or may not have scheduled an investigation. |
| `401 Unauthorized` | Bearer token is missing, malformed or incorrect. |
| `422 Unprocessable Entity` | The JSON body cannot be parsed into the webhook model or fails its validation rules. |
| `5xx` | An unexpected application or dependency failure occurred. Inspect application logs and database availability. |

`202` does not mean the investigation completed or Telegram delivered a report. Investigation execution continues after the response in FastAPI background work.

## 5. Fingerprint and incident lifecycle

The Alertmanager fingerprint is the identity key used by the incident service. The `incident_alerts` association stores the fingerprint, its current incident ID, persisted `starts_at` timestamp and last received time.

### New firing fingerprint

A previously unseen firing fingerprint creates a new open incident and an alert association. The fingerprint becomes eligible for investigation.

### Repeated firing fingerprint

A repeated firing event for a fingerprint already associated with an open incident updates its last-received timestamp. It does not create another incident. A repeated event does not automatically launch a second investigation for an incident that has already left the pending investigation state.

### Resolved fingerprint

A resolved event for a known fingerprint updates its last-received timestamp and changes its associated incident from open to resolved. A resolved event for an unknown fingerprint does not create an incident.

### Firing after resolution

If a fingerprint is associated with a resolved incident and later fires again, the service creates a new incident. It updates the fingerprint association to the new incident and updates the persisted start timestamp. The previous incident and its investigation record remain historical records.

This behavior is intentional: a firing → resolved → firing lifecycle is represented as a new incident for the later firing period.

## 6. Grouping behavior

Alertmanager may send multiple alerts in one webhook. The handler processes alert lifecycle events, claims the eligible incident IDs, and creates one investigation execution for the claimed incidents from that request. The investigation record stores:

- The original webhook payload.
- The incident associations.
- The fingerprints associated with the investigation at creation time.
- A unique LangGraph thread ID.

The coordinator may investigate related alerts in the same execution. Independent problems should remain separately identified in its report.

## 7. Alertmanager receiver configuration

The checked-in Kubernetes configuration uses an in-cluster Service URL and a mounted Secret file.

### In-cluster deployment

The application Service is:

```text
devops-agent.devops-agent.svc.cluster.local:8888
```

The Alertmanager webhook path is:

```text
/api/v1/alerts
```

The integration requires two additions to the existing Alertmanager configuration. These are fragments, not a complete replacement configuration.

**1. Add the following receiver to the existing `receivers` list:**

```yaml
- name: DevOpsAgent
  webhook_configs:
    - url: http://devops-agent.devops-agent.svc.cluster.local:8888/api/v1/alerts
      send_resolved: true
      http_config:
        authorization:
          type: Bearer
          credentials_file: /etc/alertmanager/secrets/devops-agent-webhook/token
```

**2. Add the following route to the existing `route.routes` list, after the existing `Watchdog` and `InfoInhibitor` routes:**

```yaml
- matchers:
    - severity = critical
  receiver: DevOpsAgent
```

Preserve the existing root route settings, inhibit rules, receivers (`Default`, `Watchdog`, `Critical` and `null`), and existing routes.

The referenced file is provided by the `devops-agent-webhook` Secret in the `monitoring` namespace. Its `token` key must match the application's `ALERTMANAGER_WEBHOOK_TOKEN`.

The checked-in Alertmanager configuration forwards critical alerts to the application. It does not forward every warning or info alert.

The actual receiver and routing configuration is in:

```text
k8s/kube-prometheus/manifests/alertmanager-secret.yaml
```

The Secret mount is configured in:

```text
k8s/kube-prometheus/manifests/alertmanager-alertmanager.yaml
```

### Local development

When running FastAPI directly on the host, the webhook URL can use:

```text
http://localhost:8888/api/v1/alerts
```

Do not use the localhost URL for the in-cluster Alertmanager receiver. Inside Kubernetes, `localhost` refers to the Alertmanager container itself.

### Network requirements

The in-cluster Alertmanager Pod must be able to reach the application Service on TCP port 8888. The application NetworkPolicy permits ingress from the configured Alertmanager Pods in the `monitoring` namespace.

## 8. Manual request verification

Create a JSON file containing a valid sample payload, then send it with a configured token:

```bash
curl -i -X POST "http://localhost:8888/api/v1/alerts" \
  -H "Authorization: Bearer ${ALERTMANAGER_WEBHOOK_TOKEN}" \
  -H "Content-Type: application/json" \
  --data-binary @alertmanager-payload.json
```

Verify that:

1. The HTTP response is `202 Accepted`.
2. The response body indicates whether an investigation was scheduled.
3. Application logs show webhook acceptance and the corresponding investigation thread when one was created.
4. The investigation result and notification state are checked separately; they are not implied by the HTTP response.

A manual test should use a test fingerprint and a non-production test alert. Reusing an existing fingerprint exercises its current lifecycle state and may not create a new investigation.

## 9. Source of truth

The request model, token verification, status normalization, incident event processing and response bodies are implemented in:

- `src/devops_agent/api/alerts.py`
- `src/devops_agent/database/services/incident_service.py`
- `src/devops_agent/database/repositories/incident_repository.py`

When the implementation changes, update this contract and its representative payloads together.
