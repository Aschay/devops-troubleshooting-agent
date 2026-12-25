# ADR-0001: PostgreSQL for application state and LangGraph checkpoints

- **Status:** Accepted (current architecture)
- **Date:** 2026-12-25

## Context

DevOps Assistant needs durable records for alert identity, incident lifecycle, investigation input and output, recovery metadata, and notification delivery. The LangGraph coordinator also needs persisted graph state so an interrupted investigation can be resumed or finalized after a process restart.

These records have different ownership and lifecycle requirements. Application entities are defined by the project and migrated through Alembic. LangGraph checkpoint state is managed by the LangGraph checkpointer.

## Decision

Use PostgreSQL for both application workflow persistence and LangGraph checkpoint persistence, while keeping their schemas and lifecycle management separate.

- Application records are stored in SQLAlchemy models and repositories and are managed through Alembic.
- Coordinator graph state is persisted using `AsyncPostgresSaver`.
- The checkpointer initializes its tables through `checkpointer.setup()` during application startup.
- Investigations store a unique LangGraph thread ID and the original Alertmanager payload/fingerprints needed to associate business state with checkpoint state.

## Consequences

### Positive

- Application workflow records and coordinator checkpoints use the same database service.
- Investigation and notification state can be queried and updated transactionally through application repositories.
- LangGraph can resume graph execution using the persisted thread ID and checkpoint state.
- The application does not need a separate checkpoint database service.

### Trade-offs and constraints

- PostgreSQL availability is required for both business workflow persistence and graph checkpointing.
- Application migrations and LangGraph checkpoint schema initialization remain separate responsibilities.
- Database backups and access controls must cover both application tables and checkpoint tables.
- Persisted webhook payloads, evidence and checkpoints may contain sensitive operational information and require appropriate access and retention controls.

## Alternatives considered

Separate databases or storage services could isolate application records from graph checkpoints, but would add another persistence dependency and operational boundary. The current implementation instead uses PostgreSQL for both while preserving separate schema ownership.

## Implementation references

- `src/devops_agent/agent/persistence/checkpointer.py`
- `src/devops_agent/database/models/`
- `src/devops_agent/database/repositories/`
- `src/devops_agent/database/services/incident_service.py`
