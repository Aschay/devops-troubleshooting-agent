# Milestone: Durable Telegram Notifications

**Status:** Completed  
**Scope:** Reliable, database-backed Telegram notification delivery.

## 1. Objective

Implement durable Telegram notifications so that completed investigations are reliably queued for delivery and notification failures do not trigger new investigations or interfere with the investigation lifecycle.

The implementation uses a database-backed transactional outbox pattern. Notification creation is committed together with investigation completion, while a separate background dispatcher handles Telegram delivery.

## 2. Architecture

The notification lifecycle is independent of the investigation lifecycle.

The flow is:

1. An investigation completes.
2. The investigation result and linked incident statuses are updated.
3. A notification record is inserted in the same database transaction.
4. The background dispatcher claims pending notifications.
5. The dispatcher retrieves the investigation report and associated alerts.
6. The dispatcher sends the report through Telegram.
7. The notification is marked as sent or scheduled for another delivery attempt.

This prevents Telegram delivery failures from causing investigation reruns.

## 3. Implementation Steps

### Step 1 — Database Model and Migration

Added a dedicated `notifications` table.

The model includes:

- `id`
- `investigation_id`
- `notification_type`
- `status`
- `attempts`
- `next_attempt_at`
- `locked_at`
- `sent_at`
- `last_error`
- `created_at`

Constraints and indexes:

- Foreign key referencing investigations.
- Unique constraint on `(investigation_id, notification_type)` to prevent duplicate notification records.
- Index supporting pending notification lookup by status and next delivery time.

Migration: `a6c41d8e92b7_create_notifications_table`.

### Step 2 — Notification Repository

Implemented database operations for notification management:

- Create notifications idempotently.
- Retrieve investigation delivery data.
- Claim pending notifications.
- Mark notifications as sent.
- Schedule retries.
- Recover stale notification claims.

Notification claiming uses PostgreSQL `FOR UPDATE SKIP LOCKED` to support safe concurrent workers.

### Step 3 — Transactional Notification Creation

Integrated notification creation into `IncidentService.complete_investigation()`.

The following operations execute in one database transaction:

- Conditional investigation completion.
- Investigation report persistence.
- Linked incident status updates.
- Notification creation.

If notification insertion fails, the transaction rolls back, preventing partially completed state.

The same completion service is used by normal investigation completion and startup recovery finalization.

Direct Telegram sending was removed from investigation finalization.

### Step 4 — Background Notification Dispatcher

Implemented a background dispatcher responsible for delivery.

Features:

- Periodic polling for pending notifications.
- Batch processing.
- Atomic notification claiming.
- Investigation report and alert retrieval.
- Telegram delivery.
- Delivery status updates.
- Retry scheduling.
- Stale `sending` claim recovery.

Retry policy:

| Attempt | Retry delay |
|---|---:|
| First failure | 5 seconds |
| Second failure | 30 seconds |
| Third failure | No further retry; mark failed |

Telegram `RetryAfter` responses are respected, subject to the maximum attempt limit.

A notification is marked `failed` after exhausting its three delivery attempts.

### Step 5 — Application Lifecycle Integration

Integrated the dispatcher into the FastAPI application lifespan.

Startup:

1. Initialize the database checkpointer.
2. Create the coordinator.
3. Start the Telegram bot.
4. Start the notification dispatcher.
5. Recover running investigations.

Shutdown:

1. Stop the notification dispatcher.
2. Wait for the dispatcher task to exit.
3. Stop the Telegram bot.
4. Exit the checkpointer context.

When Telegram notifications are disabled, the dispatcher does not claim notifications.

### Step 6 — Testing and Verification

Verified the implementation against the following scenarios:

- Database migration and schema.
- Idempotent notification creation.
- Pending notification claiming.
- Successful delivery state transition.
- Retry scheduling.
- Maximum delivery attempts.
- Stale claim recovery with attempts remaining.
- Stale claim recovery after maximum attempts.
- Investigation delivery-data retrieval.
- Successful transactional investigation completion.
- Transaction rollback when notification insertion fails.
- Successful dispatcher delivery using a mocked Telegram sender.
- Dispatcher failure handling and retry scheduling.
- End-to-end dispatcher transition to `failed` after three delivery failures.
- Application startup and shutdown ordering.
- Telegram-disabled dispatcher behavior.

**Result:** All verification scenarios passed. Telegram delivery tests used a mocked sender to avoid real network delivery during testing.

## 4. Notification State Lifecycle

The notification status transitions are:

- `pending` → `sending` when claimed.
- `sending` → `sent` after successful delivery.
- `sending` → `pending` when a retry is scheduled.
- `sending` → `failed` when the maximum number of attempts is exhausted.
- Stale `sending` notifications are recovered and returned to `pending`, or marked `failed` if no attempts remain.

## 5. Delivery Guarantees and Limitations

The implementation provides **at-least-once delivery**, not exactly-once delivery.

A duplicate Telegram message is possible if Telegram accepts a message but the application crashes before recording the notification as `sent`.

The database prevents duplicate notification records for the same investigation and notification type, but it cannot guarantee exactly-once delivery across the database and Telegram API.

Notification delivery failures do not rerun investigations.

## 6. Final Result

The notification milestone is complete.

The application now has a persistent notification queue, transactional notification creation, background Telegram delivery, bounded retries, stale-claim recovery, and lifecycle-managed dispatcher execution.

All agreed implementation and verification steps have been completed.