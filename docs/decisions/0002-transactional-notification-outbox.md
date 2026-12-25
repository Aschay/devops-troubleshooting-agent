# ADR-0002: Transactional notification outbox

- **Status:** Accepted (current architecture)
- **Date:** 2026-12-25

## Context

An investigation can complete successfully while Telegram is unavailable or the application process is interrupted. Sending a Telegram message directly inside the investigation-completion transaction would couple database consistency to an external network call and could hold a database transaction open during delivery.

The application needs a durable record of notification work that can be retried independently of the coordinator execution.

## Decision

Persist a notification record in PostgreSQL in the same database transaction that completes an investigation and updates the associated incident investigation statuses. Deliver the notification asynchronously through an in-process dispatcher.

The implementation:

- Creates a `pending` notification with a uniqueness constraint on `(investigation_id, notification_type)`.
- Claims due notifications using row locks with `SKIP LOCKED`.
- Commits the claim transaction before making the Telegram network request.
- Persists successful delivery as `sent`.
- Persists failures, attempt counts and next-attempt timestamps for retry.
- Recovers stale `sending` claims after the configured claim timeout.

## Consequences

### Positive

- A committed investigation completion has a durable corresponding notification record.
- Telegram outages do not roll back completed investigation data.
- Delivery retries survive application restarts because state is stored in PostgreSQL.
- The dispatcher can claim work without holding a transaction open during network delivery.

### Trade-offs and constraints

- Notification delivery is asynchronous and can lag behind investigation completion.
- The current dispatcher runs inside the application process.
- Retries are bounded; a notification can enter `failed` after the maximum number of attempts.
- The external send and the database update cannot be one atomic transaction. If Telegram accepts a message and the process stops before `sent` is committed, a later retry can send a duplicate. Exactly-once delivery is not guaranteed.
- The current dispatcher processes one notification per batch.

## Implementation policy

The current dispatcher polls every two seconds when idle, uses a one-notification batch, treats claims older than two minutes as stale, and allows three delivery attempts. Retry delays are five seconds after the first failed attempt and thirty seconds after the second, subject to Telegram retry-after information when supplied.

These values are implementation settings, not an externally configurable service-level policy.

## Implementation references

- `src/devops_agent/database/models/notification.py`
- `src/devops_agent/database/repositories/notification_repository.py`
- `src/devops_agent/services/notification_dispatcher.py`
- `src/devops_agent/database/services/incident_service.py`
