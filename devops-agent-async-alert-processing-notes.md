# DevOps Agent — Asynchronous Alert Processing (Follow-up Topic)

Status: **Discussion deferred — design and implementation not yet decided.**

## Current flow

The current conceptual flow is:

```text
Alertmanager → FastAPI → LangGraph investigation → Response
```

FastAPI waits while the investigation runs. Since investigations may take seconds or minutes, concurrent alerts can keep requests open and tie processing to the API request lifecycle.

## Proposed asynchronous flow

```text
Alertmanager
    |
    v
FastAPI alert receiver
    |  validate and normalize alert
    |  create/persist investigation job
    v
Durable queue
    |
    v
Python background worker(s)
    |
    v
LangGraph coordinator
    |
    +--> Prometheus agent
    +--> Loki agent
    +--> Kubernetes agent
    |
    v
Persist investigation result and status
```

FastAPI enqueues the job and returns `HTTP 202 Accepted`. A separate worker consumes the job and runs the existing LangGraph investigation.

## What each component does

- **FastAPI:** receives the Alertmanager webhook, validates the payload, handles deduplication/idempotency, creates a job, and enqueues it.
- **Queue:** stores pending jobs and delivers them to workers. It does not execute the investigation.
- **Worker:** a separate Python process that consumes jobs, invokes LangGraph, saves the result, and acknowledges successful processing.
- **LangGraph:** performs the actual investigation using the coordinator and specialist agents.
- **Database:** stores alert lifecycle, investigation status, attempts, timestamps, and results. Queue state and durable investigation history are separate concerns.

A worker is not a special product: it can be the project's Python code running as a separate process or Kubernetes Deployment. Multiple worker replicas can process independent investigations concurrently.

## Queue technology options

| Technology | Relevant characteristics |
|---|---|
| Redis Streams | Streams, consumer groups, pending-message tracking; DLQ/retry workflow is generally application-managed |
| RabbitMQ | Message queues, acknowledgements, routing, dead-letter exchanges |
| Kafka | Partitioned event log, consumer groups, offset tracking, replay while retained |
| AWS SQS | Managed queue, visibility timeout, retries and native DLQ configuration |

These are alternatives. No queue technology has been selected yet.

## Delivery reliability concepts

- **Acknowledgement:** mark a job complete only after its result has been safely persisted.
- **Retry:** retry transient failures, with a bounded attempt count and backoff.
- **Dead Letter Queue (DLQ):** isolate jobs that exhaust their retry attempts. Inspect the failure, fix the cause, then optionally replay the job.
- **Idempotency:** tolerate duplicate webhook deliveries and job retries without creating duplicate investigations or duplicate side effects.
- **Deduplication:** use a stable alert fingerprint and track alert lifecycle/status. A repeated notification is not necessarily a new incident.

A queue usually provides at-least-once delivery, not exactly-once execution. The application must tolerate duplicate processing.

## Example failure path

```text
Queue → Worker → LangGraph → Loki MCP error
                    |
                    v
               Retry with backoff
                    |
             retries exhausted
                    |
                    v
                   DLQ
```

The DLQ does not mean the alert is deleted. It means automatic processing has stopped and the failed job needs inspection.

## Topics to revisit

- [ ] Choose the queue technology: Redis Streams, RabbitMQ, Kafka, or SQS.
- [ ] Define the job payload and stable job/alert identifiers.
- [ ] Define alert deduplication and firing/resolved lifecycle handling.
- [ ] Define retryable vs non-retryable failures, backoff, and maximum attempts.
- [ ] Define DLQ handling and manual replay.
- [ ] Decide how workers are deployed and scaled.
- [ ] Define job status tracking and investigation result persistence.
- [ ] Ensure the API only returns `202 Accepted` after the job has been durably accepted.

**Important:** This is a proposed design for later discussion, not a description of functionality already implemented in the DevOps agent.
