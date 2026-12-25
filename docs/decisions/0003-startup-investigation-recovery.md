# ADR-0003: Startup recovery of unfinished investigations

- **Status:** Accepted (current architecture)
- **Date:** 2026-12-25

## Context

Investigation execution occurs in the application process. A process interruption can occur after an investigation is persisted as running and after LangGraph has written one or more checkpoints. A restart must distinguish work that never checkpointed, work with pending graph nodes and work whose graph execution completed but whose business result was not finalized.

The original Alertmanager payload and associated fingerprints are persisted with each investigation so that an investigation without a checkpoint can be reconstructed.

## Decision

Run recovery during FastAPI lifespan initialization, before the application begins accepting requests. Discover persisted investigations in the `running` state and inspect each investigation's LangGraph checkpoint using its thread ID.

Recovery follows three paths:

1. **No checkpoint:** Reconstruct the incident message and alert context from the persisted webhook payload, fingerprint list and persisted alert timing data, then invoke the coordinator with the original thread ID.
2. **Checkpoint with pending graph nodes:** Resume graph execution using the existing checkpoint and thread ID.
3. **Checkpoint with no pending graph nodes:** Reuse the completed graph state and finalize the report without rerunning completed specialist work.

Persist recovery attempts and cap them at two. When the limit is exhausted, mark the investigation failed. A failure during a reserved recovery attempt leaves the investigation running when attempts remain. A payload reconstruction or validation failure is recorded as an investigation failure before another recovery attempt is reserved.

## Consequences

### Positive

- Unfinished investigations can survive application restarts.
- The original payload and fingerprint list allow reconstruction when no checkpoint exists.
- Completed specialist work can be reused when the checkpoint contains a completed result.
- Recovery attempts are bounded rather than retried indefinitely on every restart.

### Trade-offs and constraints

- Startup recovery delays the application from serving requests until the recovery pass completes.
- A large backlog or slow dependency can increase startup time.
- Recovery is performed by the application process and does not use a distributed worker queue or exclusive multi-replica investigation lease.
- Running multiple application replicas can cause competing recovery behavior; the current design does not provide the distributed ownership protocol needed to make that safe.
- Reconstructing from a missing checkpoint requires re-invoking the coordinator and may repeat tool work that occurred before the checkpoint was written.

## Implementation references

- `src/devops_agent/main.py`
- `src/devops_agent/api/alerts.py`
- `src/devops_agent/database/services/incident_service.py`
- `src/devops_agent/database/repositories/investigation_repository.py`
- `src/devops_agent/agent/persistence/checkpointer.py`
