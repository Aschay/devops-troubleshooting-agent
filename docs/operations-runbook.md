# Operations Runbook

## 1. Purpose and operating model

This runbook covers repeatable operating procedures for DevOps Assistant. It assumes the current single-process runtime: FastAPI handles webhooks, investigation tasks execute through `BackgroundTasks`, startup recovery runs during application lifespan initialization, and one in-process task dispatches Telegram notifications.

The runbook does not describe a multi-replica deployment. Distributed investigation ownership is not implemented.

## 2. Prerequisites

Before starting the application, verify that:

- PostgreSQL is reachable and the configured application database exists.
- The application environment contains the required database URL, Alertmanager token, Grafana MCP token and datasource UIDs.
- The configured LLM provider credentials are valid for the selected models.
- Grafana MCP and Kubernetes MCP are reachable from the application.
- Telegram credentials and an allowed user ID are configured when Telegram notifications are enabled.
- The application database schema has been migrated to the current Alembic head.

See [Configuration](configuration.md) for settings and [Security model](security-model.md) for credential handling.

## 3. Start the application

From the project root, start the application for local development:

```bash
uv run uvicorn devops_agent.main:app --host 0.0.0.0 --port 8888 --reload
```

`--reload` enables automatic code reloading and is intended for development, not as a production process-management configuration.

The application lifespan performs these operations before it begins serving requests:

1. Opens the PostgreSQL-backed LangGraph checkpointer and runs `checkpointer.setup()`.
2. Creates the coordinator agent.
3. Starts the Telegram bot integration.
4. Starts the notification dispatcher task.
5. Discovers and attempts recovery of unfinished investigations.
6. Yields from the lifespan; the application can then serve requests.

Specialists are initialized lazily when first invoked. MCP connectivity may therefore first become visible when a corresponding specialist is needed, rather than when the coordinator is created.

Startup recovery runs before the lifespan yields. A backlog of unfinished investigations or a slow dependency can delay the application from accepting requests. Do not interpret a process that has started but has not completed lifespan initialization as ready to accept webhooks.

The application also exposes `GET /health`, which returns `{"status":"healthy"}`. This is a basic liveness endpoint; it does not verify PostgreSQL, MCP, LLM provider or Telegram availability and must not be treated as a readiness check.

## 4. Stop the application

Stop the Uvicorn process using the normal process-management or terminal interrupt procedure for the environment.

During lifespan shutdown, the application:

- Signals the notification dispatcher to stop and awaits its task.
- Closes the application database resources.
- Stops the Telegram bot integration.
- Exits the checkpointer context.

Avoid force-killing the process unless graceful shutdown is not possible. An interruption may leave an investigation or notification claim for the next startup recovery cycle.

## 5. Database migrations

Apply application schema changes from the project root:

```bash
uv run alembic upgrade head
```

This command applies the application's Alembic-managed tables. LangGraph checkpoint tables are initialized separately by `AsyncPostgresSaver.setup()` during application startup.

Before running migrations:

1. Confirm `POSTGRES_DATABASE_URL` points to the intended database.
2. Confirm a current backup or the environment's approved recovery point exists.
3. Review the migration revision and its downgrade behavior.
4. Apply the migration and verify Alembic reports the expected revision.

Do not point migration or test commands at the wrong database. Database-backed tests use `dev_test_db`; see [Contributing](../CONTRIBUTING.md).

## 6. Investigation lifecycle and startup recovery

An investigation is persisted with status `running` and a unique LangGraph thread ID. The original webhook payload and fingerprint list are stored with it.

At startup, the application discovers `running` investigations and checks the associated checkpoint:

- **No checkpoint:** The application reconstructs the input from the persisted webhook payload and fingerprints, retrieves persisted alert timing context, and invokes the coordinator again.
- **Checkpoint with pending graph nodes:** The application resumes the existing graph using the same thread ID and stored state.
- **Checkpoint with completed graph state:** The application uses the completed state and finalizes it without rerunning completed specialist work.

Recovery is bounded to two persisted attempts. A failure during a reserved recovery attempt leaves the investigation running when attempts remain, so a later startup can retry it. If the stored payload cannot be reconstructed or validated, recovery records the investigation as failed before reserving another attempt. Once the persisted attempt limit is exhausted, the investigation is marked failed.

### Recovery operational checklist

If startup takes longer than expected:

1. Check application logs for `Startup recovery` messages.
2. Identify the investigation thread ID and error type from the logs.
3. Verify PostgreSQL connectivity and availability of the LangGraph checkpoint tables.
4. Verify the original investigation record and stored webhook payload are present.
5. Verify required MCP endpoints and model providers are reachable if the investigation must resume specialist work.
6. Allow the bounded recovery policy to run; do not manually edit investigation or checkpoint state as a first response.

There is no documented operator HTTP endpoint for manually replaying an individual investigation. Do not invent or call one.

## 7. Notification delivery

The dispatcher runs continuously in the application process. Its current implementation uses:

| Setting | Current value |
|---|---:|
| Normal polling interval after an error | 1 second |
| Idle polling interval | 2 seconds |
| Batch size | 1 notification |
| Stale `sending` claim timeout | 2 minutes |
| Maximum delivery attempts | 3 |
| Retry delay after attempt 1 | 5 seconds |
| Retry delay after attempt 2 | 30 seconds |

The dispatcher skips delivery while `TELEGRAM_ENABLED` is false. Pending notification records remain in PostgreSQL; enabling Telegram later allows the dispatcher to resume processing them.

For each delivery cycle, the dispatcher recovers stale claims, claims due pending notifications using PostgreSQL row locking with `SKIP LOCKED`, commits the claim, loads the report and original firing alerts, and sends the Telegram message. It then marks the record `sent`, or schedules a retry. Telegram retry-after information is respected when provided.

A notification that reaches the maximum number of attempts is marked `failed`. A stale `sending` claim is returned to `pending` when attempts remain; if the attempt limit is already exhausted, it is marked failed.

### Notification troubleshooting

**No Telegram message arrives**

1. Confirm `TELEGRAM_ENABLED=true`.
2. Confirm the bot token and allowed user ID are correct.
3. Confirm the Telegram bot can contact the configured recipient.
4. Check application logs for notification retrieval or Telegram delivery errors.
5. Inspect the notification state in PostgreSQL using the environment's approved read-only database access.
6. Check `attempts`, `next_attempt_at`, `locked_at` and `last_error` for the affected record.

**Notification remains pending**

Confirm that Telegram is enabled and that `next_attempt_at` is due. When Telegram is disabled, the dispatcher intentionally does not claim pending records.

**Notification remains sending**

The dispatcher reclaims claims whose `locked_at` is older than two minutes. Check whether the process is alive and whether Telegram accepted a message immediately before a process interruption. A retry can duplicate a message if delivery succeeded but the `sent` state was not committed.

**Notification is failed**

Inspect `last_error` and the attempt count. The current implementation does not expose a manual retry endpoint. Do not reset database state without an explicit operator procedure and an understanding of the possible duplicate-delivery window.

## 8. Common troubleshooting paths

### Webhook returns `401`

- Verify the `Authorization: Bearer ...` header is present.
- Verify Alertmanager's configured credential matches `ALERTMANAGER_WEBHOOK_TOKEN`.
- Ensure the secret file is mounted and readable by Alertmanager.

### Webhook returns `422`

- Check that the top-level `status` is `firing` or `resolved`.
- Check that `alerts` is an array of objects.
- Check that every alert has a non-empty fingerprint no longer than 255 characters.
- Check that every alert has a valid timezone-aware `startsAt` timestamp.
- If an alert omits `status`, the top-level status is used.

### Webhook returns `202` but no investigation is scheduled

This is an accepted outcome. The response can indicate that events were persisted but no new incidents require investigation, or that incidents were already claimed or were not eligible. Review the response body and the fingerprint's current lifecycle state. Repeated firing notifications for an already-investigated open incident do not automatically create another investigation.

### A specialist does not run

The coordinator makes an LLM-driven selection; it is not a deterministic per-alert dispatch table. Review the coordinator report and logs. If a specialist was selected but initialization or execution failed, its result should be represented as unavailable evidence. Verify that the corresponding MCP server returned at least one tool from the application's allowlist.

### A completed report is not delivered

Investigation completion and notification delivery are separate states. Verify that a notification record was created, then follow the notification troubleshooting procedure above.

### Application does not serve after restart

Startup recovery runs before serving. Inspect recovery logs and dependencies before repeatedly restarting the process. A recovery attempt is bounded, and the investigation may remain running for a subsequent startup if the attempt limit has not been exhausted.

## 9. Operational limitations

- Investigation work is scheduled in-process with FastAPI `BackgroundTasks`; it is not handed to an external queue or worker.
- Startup recovery runs before the app accepts requests.
- The notification dispatcher is an in-process task.
- The current design has no distributed investigation lease, ownership heartbeat or fencing mechanism.
- PostgreSQL `SKIP LOCKED` is used for notification claims, but that alone does not make multi-replica investigation recovery safe.
- Telegram delivery cannot be guaranteed exactly once.

Treat these as deployment constraints. Do not add replicas as a scaling shortcut without first designing and testing distributed investigation ownership.

## 10. Kubernetes deployment operations

The application runs in the `devops-agent` namespace.

### Check deployment and Pod status

```bash
kubectl get deployment devops-agent -n devops-agent
kubectl get pods -n devops-agent -o wide
kubectl rollout status deployment/devops-agent -n devops-agent
```

### View application logs

```bash
kubectl logs -n devops-agent deployment/devops-agent -c devops-agent --since=1h
```

To follow logs continuously:

```bash
kubectl logs -n devops-agent deployment/devops-agent -c devops-agent --follow
```

### Inspect database migration logs

The Deployment runs migrations in the `migrate` init container before starting the application.

```bash
kubectl logs -n devops-agent deployment/devops-agent -c migrate
```

If the migration fails, inspect the Pod events and the init container logs before restarting the Deployment.

### Verify application images

```bash
kubectl describe deployment devops-agent -n devops-agent
```

Check that both the `migrate` init container and `devops-agent` application container use the expected image version.

The current manifest uses `devops-agent:0.1.0` for both.

### Restart after configuration changes

The application receives configuration through environment variables imported from its ConfigMap and Secret. Changes are not automatically applied to existing containers.

After updating and applying either resource, restart the Deployment:

```bash
kubectl rollout restart deployment/devops-agent -n devops-agent
kubectl rollout status deployment/devops-agent -n devops-agent
```

### Check application configuration

Check individual non-secret settings without printing the entire environment:

```bash
kubectl exec -n devops-agent deployment/devops-agent -c devops-agent -- printenv SECURITY_SCANNING_ENABLED
kubectl exec -n devops-agent deployment/devops-agent -c devops-agent -- printenv LANGSMITH_TRACING
```

Do not use `printenv` without specifying a variable, or display Secret contents, because the environment also contains credentials.