# Investigation Recovery

## Overview

This milestone implements bounded recovery for investigations interrupted by an application restart or an unexpected execution failure.

The application uses LangGraph with a PostgreSQL checkpointer. Each investigation is associated with a persistent LangGraph `thread_id`, allowing the application to inspect and resume its execution after restarting.

The recovery mechanism supports three scenarios:

1. An investigation has no LangGraph checkpoint: reconstruct its original input from the persisted Alertmanager payload.
2. An investigation has an unfinished checkpoint: resume the graph from its saved state.
3. An investigation has a completed checkpoint: finalize the persisted result without executing specialists again.

Recovery is bounded to prevent an investigation from being retried indefinitely.

## Architecture

The recovery flow reuses the existing components:

- FastAPI: application lifecycle and Alertmanager webhook.
- LangGraph: coordinator execution and checkpoint state.
- PostgreSQL: investigation records and LangGraph checkpoints.
- IncidentService: investigation lifecycle and recovery-attempt management.
- InvestigationRepository: database operations for investigations.
- IncidentRepository: linked incident state management.

No separate worker, queue, or orchestration service is introduced.

## Database models

### 1. Investigation

**Location:** `src/devops_agent/database/models/investigation.py`

The `investigations` table represents the lifecycle of an investigation.

Relevant fields:

| Field | Purpose |
|---|---|
| `id` | Investigation primary key |
| `thread_id` | Unique LangGraph thread identifier |
| `status` | running, completed, or failed |
| `alertmanager_payload` | Original Alertmanager webhook payload used to reconstruct execution |
| `recovery_attempts` | Number of startup recovery attempts |
| `report` | Final sanitized investigation report |
| `evidence` | Persisted specialist evidence |
| `specialist_failures` | Specialist execution failures |
| `error` | Investigation-level failure information |
| `started_at` | Investigation start timestamp |
| `completed_at` | Investigation completion or failure timestamp |

The `thread_id` is unique and is used to retrieve the corresponding LangGraph checkpoint.

### 2. InvestigationIncident

**Location:** `src/devops_agent/database/models/investigation.py`

The `investigation_incidents` table associates investigations with incidents.

It uses a composite primary key:

- `investigation_id`
- `incident_id`

This supports investigations involving multiple related incidents.

### 3. Incident

**Location:** `src/devops_agent/database/models/incident.py`

The `incidents` table maintains the incident lifecycle independently of the investigation lifecycle.

Relevant fields:

| Field | Purpose |
|---|---|
| `status` | open or resolved |
| `investigation_status` | pending, running, completed, or failed |
| `investigation_thread_id` | Associated investigation thread |
| `last_investigated_at` | Timestamp of the last completed investigation |

An incident can remain open after its investigation completes. Investigation completion does not imply incident resolution.

## Database migration

**Migration:** `0f6a087619f0_add_investigation_recovery_fields.py`

**Previous revision:** `c8d4a21f9b60`

The migration adds two columns to `investigations`:

```python
op.add_column(
    'investigations',
    sa.Column('alertmanager_payload', sa.JSON(), nullable=True),
)

op.add_column(
    'investigations',
    sa.Column(
        'recovery_attempts',
        sa.Integer(),
        server_default='0',
        nullable=False,
    ),
)
```

The original Alertmanager payload is retained so the application can reconstruct the investigation input if its LangGraph checkpoint is missing.

## Recovery implementation

### 1. Startup recovery

**Location:** `src/devops_agent/api/alerts.py`

The main recovery entry point is:

```python
recover_running_investigations(coordinator, checkpointer)
```

It retrieves investigations whose database status is `running` and processes them individually.

The original `thread_id` is preserved throughout recovery.

### 2. Checkpoint inspection

The application first checks whether a checkpoint exists:

```python
checkpoint_tuple = await checkpointer.aget_tuple(config)
```

There are two possible outcomes.

#### A. No checkpoint exists

The application:

1. Loads the saved Alertmanager payload.
2. Validates the payload.
3. Filters alerts using the investigation's associated fingerprints.
4. Keeps eligible firing alerts.
5. Reconstructs the original coordinator input.
6. Reserves a recovery attempt.
7. Invokes the coordinator using the original `thread_id`.

This reconstructs execution when the investigation record exists but its LangGraph checkpoint is unavailable.

#### B. Checkpoint exists

The application retrieves the graph state:

```python
snapshot = await coordinator.aget_state(config)
```

The `snapshot.next` field determines whether execution is unfinished.

**If `snapshot.next` is non-empty:**

The graph has pending nodes. The application reserves a recovery attempt and resumes execution:

```python
await coordinator.ainvoke(None, config=config)
```

It then retrieves the updated state and verifies that no pending nodes remain.

**If `snapshot.next` is empty:**

The graph has completed.

The application validates the final report and finalizes the investigation using the checkpointed state.

Specialist agents are not invoked again.

### 3. Recovery-attempt management

**Locations:**

- `src/devops_agent/database/services/incident_service.py`
- `src/devops_agent/database/repositories/investigation_repository.py`

The maximum number of recovery attempts is:

```python
MAX_RECOVERY_ATTEMPTS = 2
```

The initial investigation execution does not count as a recovery attempt.

| Execution | Recovery attempts |
|---|---:|
| Initial investigation | 0 |
| First startup recovery | 1 |
| Second startup recovery | 2 |
| Next startup after exhausting attempts | No further recovery |

The repository uses an atomic SQL update to increment the attempt counter only when:

- The investigation is still running.
- Its current attempt count is below the configured maximum.

If the limit has already been reached, the investigation is marked `failed` and its associated running incidents receive `investigation_status = failed`.

Specialist failures do not consume recovery attempts independently.

### 4. Recovery failure handling

A failed recovery attempt does not immediately mark the investigation as failed.

Instead:

- The investigation remains `running`.
- Its recovery attempt remains recorded.
- Another startup can attempt recovery, provided the limit has not been reached.

There are exceptions for invalid or unreconstructable input. For example, when no checkpoint exists and the stored Alertmanager payload cannot be validated or contains no eligible firing alerts, the investigation is marked failed.

One investigation's recovery failure must not prevent other running investigations from being processed.

### 5. Investigation finalization

The existing finalization path is reused:

```python
_finalize_investigation(...)
```

It:

1. Extracts the final coordinator report.
2. Extracts specialist tool evidence.
3. Extracts specialist failures.
4. Validates and sanitizes the output.
5. Persists the final report and evidence.
6. Updates the linked incidents' investigation status.
7. Marks the investigation completed.

Database finalization errors leave the investigation running so that recovery can retry finalization from the completed LangGraph checkpoint.

## Telegram notification behavior

Telegram notification delivery remains separate from investigation finalization.

The current implementation attempts to send the report after the investigation has been persisted as completed.

Notification failures are logged and do not change the investigation status.

**Known limitation:** Startup recovery currently runs before `start_telegram_bot()` in `main.py`. Consequently, a report generated during startup recovery can be skipped because the Telegram bot is not yet running.

Durable notification delivery, retries, and duplicate protection are outside this milestone and belong to the subsequent notification/outbox milestone.

## Application lifecycle

**Location:** `src/devops_agent/main.py`

The current startup sequence is:

1. Initialize the PostgreSQL checkpointer.
2. Create the coordinator using that checkpointer.
3. Run startup investigation recovery.
4. Start the Telegram bot.
5. Enter the FastAPI application lifespan.
6. Stop the Telegram bot during shutdown.

The checkpointer remains available throughout the application lifespan.

## Verification

The recovery milestone was verified using the existing application, PostgreSQL database, LangGraph checkpoints, and a simulated Telegram failure.

The following checks were performed.

| # | Test | Expected result | Result |
|---|---|---|---|
| 1 | Static validation | Application compiles and imports | Passed |
| 2 | Recovery correctness review | Resume behavior, missing payload handling, and attempt accounting reviewed | Passed |
| 3 | Normal investigation | Investigation completes and report is delivered | Passed |
| 4 | Interrupted investigation | Unfinished checkpoint resumes after restart | Passed |
| 5 | Completed checkpoint | Finalization occurs without rerunning specialists | Passed |
| 6 | Missing checkpoint | Input is reconstructed from the saved Alertmanager payload | Passed |
| 7 | Exhausted recovery | Third recovery is rejected; investigation and linked running incidents are marked failed | Passed |
| 8 | Telegram failure | Simulated delivery exception is caught; investigation remains completed | Passed |

### Test 3 — Normal investigation

Investigation ID:

```text
0b8f2e13-d7e5-4c3f-ac68-807c4460c172
```

Incident ID:

```text
08b3799b-8404-4417-95ff-df60150a9e9a
```

Verified:

- Investigation completed.
- Recovery attempts remained zero.
- Linked incident remained open.
- Linked incident investigation status became completed.
- Telegram report was delivered.

### Test 4 — Interrupted investigation

Investigation ID:

```text
9f0b08e0-a398-413a-af5e-5da6432cce16
```

The application was stopped while the investigation was running and restarted.

Verified that recovery completed the investigation using the persisted checkpoint.

### Test 5 — Completed checkpoint

The investigation was reset to `running` while retaining its completed LangGraph checkpoint.

After restart:

- Investigation was finalized as completed.
- Recovery attempt count became 2.
- Linked incident investigation status became completed.

The completed graph was finalized without rerunning specialists.

### Test 6 — Missing checkpoint

The checkpoint rows for the investigation's thread were removed from:

- `checkpoints`
- `checkpoint_blobs`
- `checkpoint_writes`

The investigation was reset to `running`, with its saved Alertmanager payload retained.

After restart:

- The original input was reconstructed.
- The coordinator executed using the original thread ID.
- The investigation completed.
- Recovery attempts became 1.

### Test 7 — Recovery exhaustion

The investigation was reset to:

```text
status = running
recovery_attempts = 2
```

After application restart:

Investigation:

```text
status = failed
recovery_attempts = 2
```

Linked incident:

```text
status = open
investigation_status = failed
```

No third recovery was permitted.

### Test 8 — Telegram failure

A mock Telegram sender raised:

```text
RuntimeError: Simulated Telegram API failure
```

The error was logged and caught. The script completed without an uncaught exception.

The database was independently checked to confirm that the normal investigation remained completed and its linked incident remained open with `investigation_status = completed`.

## Useful database verification queries

### Running investigations

```sql
SELECT
    id,
    thread_id,
    status,
    recovery_attempts,
    started_at
FROM investigations
WHERE status = 'running'
ORDER BY started_at;
```

### Investigation recovery history

```sql
SELECT
    id,
    thread_id,
    status,
    recovery_attempts,
    completed_at,
    error
FROM investigations
ORDER BY started_at DESC;
```

### Investigation and associated incidents

```sql
SELECT
    i.id AS investigation_id,
    i.thread_id,
    i.status AS investigation_status,
    i.recovery_attempts,
    inc.id AS incident_id,
    inc.status AS incident_status,
    inc.investigation_status
FROM investigations i
JOIN investigation_incidents ii
    ON ii.investigation_id = i.id
JOIN incidents inc
    ON inc.id = ii.incident_id
ORDER BY i.started_at DESC;
```

## Running the application

From the project root:

```bash
uv run uvicorn devops_agent.main:app \
    --host 0.0.0.0 \
    --port 8888 \
    --reload
```

Health check:

```bash
curl http://localhost:8888/health
```

## Scope and limitations

Included:

- Persisted original Alertmanager payload.
- LangGraph checkpoint inspection.
- Resume unfinished graph execution.
- Reconstruct missing checkpoint input.
- Finalize completed checkpoints without rerunning specialists.
- Bounded recovery attempts.
- Recovery failure handling.
- Investigation and incident state synchronization.
- Verification of Telegram failure isolation.

Not included:

- Durable notification delivery.
- Notification retries.
- Notification outbox.
- Exactly-once Telegram delivery.
- A separate notification dispatcher.
- Re-execution of failed investigations beyond the bounded recovery mechanism.

These are separate concerns and should be implemented in the next notification milestone.

## Milestone result

The bounded investigation recovery implementation has passed its agreed eight-test verification sequence.

The application can recover interrupted investigations, reconstruct missing checkpoint input, finalize completed graph states, and enforce a maximum of two recovery attempts without coupling Telegram delivery failures to investigation status.