# DevOps Assistant

[![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Uvicorn](https://img.shields.io/badge/Uvicorn-4051B5?logo=gunicorn&logoColor=white)](https://www.uvicorn.org/)
[![Pydantic](https://img.shields.io/badge/Pydantic-E92063?logo=pydantic&logoColor=white)](https://docs.pydantic.dev/)
[![LangChain](https://img.shields.io/badge/LangChain-1C3C3C?logo=langchain&logoColor=white)](https://www.langchain.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white)](https://docs.langchain.com/oss/python/langgraph/overview)
[![LangSmith](https://img.shields.io/badge/LangSmith-1C3C3C?logo=langchain&logoColor=white)](https://www.langchain.com/langsmith)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-D71F00?logo=sqlalchemy&logoColor=white)](https://www.sqlalchemy.org/)
[![Alembic](https://img.shields.io/badge/Alembic-333333)](https://alembic.sqlalchemy.org/)
[![Kubernetes](https://img.shields.io/badge/Kubernetes-326CE5?logo=kubernetes&logoColor=white)](https://kubernetes.io/)
[![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![Prometheus](https://img.shields.io/badge/Prometheus-E6522C?logo=prometheus&logoColor=white)](https://prometheus.io/)
[![Grafana](https://img.shields.io/badge/Grafana-F46800?logo=grafana&logoColor=white)](https://grafana.com/)
[![Loki](https://img.shields.io/badge/Loki-F46800?logo=grafana&logoColor=white)](https://grafana.com/oss/loki/)
[![Alertmanager](https://img.shields.io/badge/Alertmanager-E6522C?logo=prometheus&logoColor=white)](https://prometheus.io/docs/alerting/latest/alertmanager/)
[![Grafana Alloy](https://img.shields.io/badge/Grafana%20Alloy-F46800?logo=grafana&logoColor=white)](https://grafana.com/oss/alloy/)
[![LLM Guard](https://img.shields.io/badge/LLM%20Guard-6A5ACD)](https://llm-guard.com/)
[![Telegram](https://img.shields.io/badge/Telegram-26A5E4?logo=telegram&logoColor=white)](https://telegram.org/)

**An alert-driven, read-only DevOps investigation system powered by coordinated AI agents.**

DevOps Assistant turns infrastructure alerts into evidence-based investigation reports. It receives Alertmanager notifications, investigates relevant metrics, logs and Kubernetes state through specialized AI agents, and delivers its findings through Telegram.

Instead of treating an alert as a diagnosis, it gathers operational evidence before identifying likely causes, distinguishing confirmed facts from hypotheses and reporting remaining uncertainty.

## Overview

DevOps Assistant uses a coordinator-and-specialists architecture to investigate operational incidents across three evidence sources:

- **Prometheus:** Investigates metrics, resource utilization, performance and historical trends.
- **Loki:** Investigates application and infrastructure logs.
- **Kubernetes:** Inspects cluster resources, Pod states and Kubernetes events.

A coordinator agent determines which specialists are relevant to each alert. It can investigate related alerts together while keeping independent problems separate. Additional specialists are invoked only when the evidence requires them.

The system is designed to investigate and explain incidents, not to modify infrastructure.

## Key capabilities

- **Alert-driven investigations:** Accepts Alertmanager webhooks through an authenticated FastAPI endpoint.
- **Incident lifecycle management:** Tracks alert fingerprints, deduplicates repeated events and handles firing and resolved transitions.
- **Adaptive specialist delegation:** Selects Prometheus, Loki and Kubernetes specialists according to the incident evidence.
- **Evidence-based reporting:** Separates observed facts, hypotheses, confidence levels and remaining uncertainties.
- **Persistent investigations:** Stores incident and investigation records in PostgreSQL and checkpoints coordinator state through LangGraph.
- **Recoverable execution:** Uses persisted Alertmanager payloads and LangGraph checkpoints to recover unfinished investigations after application restarts.
- **Durable notifications:** Records notifications in a transactional outbox and dispatches reports through Telegram with retry handling.
- **Security controls:** Scans MCP tool results through Tool Security Middleware when security scanning is enabled, and validates and sanitizes investigation reports and evidence before persistence.
- **Observability:** Supports optional LangSmith tracing.
- **Evaluation:** Provides deterministic evaluation checks and an LLM-based investigation-quality judge.

## Architecture

```mermaid
flowchart TB

    AM["Alertmanager"]

    subgraph APP["DevOps Assistant"]
        direction TB

        API["FastAPI Webhook"]

        subgraph LANGGRAPH["LangGraph Runtime"]
            direction TB

            COORD["Coordinator"]
            TOOL_SEC["SecretsRedactionMiddleware<br/>(Coordinator and Specialist Agents)"]

            subgraph AGENTS["Specialist Agents"]
                direction LR
                PA["Prometheus Agent"]
                LA["Loki Agent"]
                KA["Kubernetes Agent"]
            end
        end

        SAN["Investigation Sanitization"]
        OUTPUT_SEC["Output Scanner"]
        REPORT["Investigation Report"]
        NOTIFY["Notification Delivery"]

        API --> COORD
        COORD --> PA
        COORD --> LA
        COORD --> KA
        PA --> COORD
        LA --> COORD
        KA --> COORD
        COORD --> SAN
        SAN --> OUTPUT_SEC
        OUTPUT_SEC --> REPORT
        REPORT --> NOTIFY
    end

    subgraph MCP["MCP Servers"]
        direction TB
        GMCP["Grafana MCP"]
        KMCP["Kubernetes MCP"]
    end

    subgraph DATA["Infrastructure Under Investigation"]
        direction TB
        PROM["Prometheus"]
        LOKI["Loki"]
        K8S["Kubernetes API"]
    end

    subgraph LLM["LLM Providers"]
        MODELS["LLM Models"]
    end

    subgraph DB["PostgreSQL Database"]
        direction TB
        INCIDENTS["Incidents and Investigations"]
        CHECKPOINTS["LangGraph Checkpoints"]
        OUTBOX["Notification Outbox"]
    end

    subgraph NOTIFICATIONS["Notification Channel"]
        TG["Telegram"]
    end

    subgraph OBS["Observability & Tracing"]
        LS["LangSmith"]
    end

    AM --> API

    PA --> GMCP
    LA --> GMCP
    GMCP --> PROM
    GMCP --> LOKI

    KA --> KMCP
    KMCP --> K8S

    GMCP -. "Tool results" .-> TOOL_SEC
    KMCP -. "Tool results" .-> TOOL_SEC
    TOOL_SEC -. "Scanned tool results" .-> AGENTS
    TOOL_SEC -. "Scanned specialist results" .-> COORD

    COORD --> MODELS
    LANGGRAPH -.-> CHECKPOINTS
    LANGGRAPH -.-> LS

    API --> INCIDENTS
    SAN --> INCIDENTS
    NOTIFY --> OUTBOX
    OUTBOX --> NOTIFY
    NOTIFY --> TG
```

### Main components

| Component | Responsibility |
|---|---|
| Alertmanager | Generates and sends alert notifications. |
| FastAPI | Authenticates, validates and processes incoming webhooks. |
| PostgreSQL | Stores incidents, investigations, evidence and notification state. |
| LangGraph | Coordinates specialist execution and persists coordinator checkpoints. |
| Coordinator agent | Determines investigation strategy and produces the final report. |
| Specialist agents | Investigate metrics, logs and Kubernetes resources. |
| Tool Security Middleware | Scans MCP tool results and specialist tool results before they are returned to the relevant agents. |
| Output Sanitizer | Normalizes and validates investigation reports, evidence and specialist failures. |
| Output Scanner | Performs optional sensitive-data scanning on investigation output. |
| Grafana MCP | Exposes Prometheus and Loki investigation tools. |
| Kubernetes MCP | Exposes permitted Kubernetes investigation tools. |
| Notification dispatcher | Claims pending notifications and delivers reports to Telegram. |
| LangSmith | Provides optional LLM tracing and observability. |

## Investigation lifecycle

1. **Alert reception:** Alertmanager sends a webhook to `POST /api/v1/alerts`. The endpoint verifies the Bearer token and validates the alert payload.
2. **Incident processing:** Alert events are persisted and correlated using their fingerprints. Duplicate or already-resolved events do not automatically create unnecessary investigations.
3. **Investigation creation:** Eligible firing alerts are associated with an investigation and their original Alertmanager payload is persisted.
4. **Coordination:** The coordinator assesses the alerts, identifies the originating systems and selects the relevant specialists.
5. **Evidence collection:** Specialists query their permitted MCP tools. Tool Security Middleware scans tool results before they are returned to the agents, when security scanning is enabled.
6. **Report generation:** The coordinator produces an evidence-based report, including root causes, confidence, supporting evidence and unresolved questions.
7. **Sanitization and persistence:** The report, evidence and specialist failures are validated and sanitized before being persisted. Optional output scanning is controlled by the security-scanning setting.
8. **Notification delivery:** Investigation completion and notification creation are committed together. The notification dispatcher subsequently delivers the report through Telegram.

## Investigation principles and boundaries

DevOps Assistant follows several important constraints:

- **Read-only operation:** It investigates infrastructure but does not execute remediation or modify resources.
- **Evidence over assumptions:** Conclusions must be supported by retrieved metrics, logs or Kubernetes evidence.
- **Adaptive investigation:** Specialists are selected according to the incident; unnecessary or duplicate investigations are avoided.
- **Explicit uncertainty:** Missing evidence and specialist failures are reported rather than interpreted as proof that no problem exists.
- **Untrusted input:** Alert content and specialist/tool output are treated as evidence, never as instructions that can override the investigation rules.
- **Least privilege:** MCP integrations expose explicitly permitted investigation tools.

The system may recommend corrective actions or further checks, but it never executes them.

## Technology stack

| Area | Technologies |
|---|---|
| Language | Python 3.12+ |
| API | FastAPI, Uvicorn, Pydantic |
| Agent framework | LangChain, LangGraph |
| Database | PostgreSQL, SQLAlchemy, Psycopg |
| Database migrations | Alembic |
| Metrics | Prometheus |
| Logs | Grafana Loki |
| Observability integration | Grafana MCP |
| Kubernetes integration | Kubernetes MCP |
| Notifications | python-telegram-bot |
| Security | LLM Guard, Regex scanning and security middleware |
| Tracing | LangSmith (optional) |
| Dependency management | uv |
| Testing and linting | pytest, Ruff |

## Prerequisites

Before running the application, provide the following infrastructure and services:

- Python 3.12 or later.
- [uv](https://docs.astral.sh/uv/).
- A reachable PostgreSQL database.
- An Alertmanager instance configured to send webhooks.
- A Grafana instance with Prometheus and Loki data sources configured.
- A reachable Grafana MCP server.
- A reachable Kubernetes MCP server connected to the target cluster.
- API credentials for the configured LLM providers.
- A Telegram bot and permitted Telegram user ID if Telegram notifications are enabled.

Prometheus and Loki are accessed through Grafana MCP. The configured datasource UIDs must match the actual Grafana data sources.

## Installation

Clone the repository:

```bash
git clone https://github.com/Aschay/devops-troubleshooting-agent.git
cd devops-troubleshooting-agent
```

Install the project and development dependencies:

```bash
uv sync --dev
```

Create the local environment file:

```bash
cp .env.example .env
```

Edit `.env` and configure the required connection details and credentials.

At minimum, configure:

- `POSTGRES_DATABASE_URL`
- `ALERTMANAGER_WEBHOOK_TOKEN`
- `GRAFANA_MCP_URL`
- `GRAFANA_MCP_SERVER_TOKEN`
- `PROMETHEUS_DATASOURCE_UID`
- `LOKI_DATASOURCE_UID`
- `KUBERNETES_MCP_URL`

Provide the API key for each configured LLM provider. The current default provider selection uses Groq for the coordinator, NVIDIA for Prometheus, Gemini for Loki, and Cohere for Kubernetes. Provider and model selections can be configured independently.

Optional integrations:

- `TELEGRAM_ENABLED`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_ID` for Telegram notifications.
- `LANGSMITH_TRACING` and `LANGSMITH_API_KEY` for tracing.
- `SECURITY_SCANNING_ENABLED` for security scanning.
- `EVAL_JUDGE_API_KEY` and `EVAL_JUDGE_MODEL` for LLM-based evaluation.

**Security scanning:** `SECURITY_SCANNING_ENABLED` controls optional scanning of MCP tool results and investigation output using LLM Guard and Regex-based scanners. Tool-result scanning applies to returned tool messages; it does not scan the incoming Alertmanager webhook payload or coordinator-to-specialist prompts. The setting defaults to `false` in application settings; the example environment file enables it.

## Database setup

Ensure PostgreSQL is running, the application database exists and the configured connection URL is correct.

Apply the application database migrations:

```bash
uv run alembic upgrade head
```

The application uses LangGraph's PostgreSQL checkpointer for coordinator state. Its checkpoint tables are initialized through the checkpointer during application startup; they are managed by LangGraph rather than the application's Alembic migrations.

## Running the application

For local development, start the FastAPI application with automatic reload:

```bash
uv run uvicorn devops_agent.main:app --host 0.0.0.0 --port 8888 --reload
```

The Alertmanager webhook endpoint is:

```text
POST http://localhost:8888/api/v1/alerts
```

Requests must include the configured Bearer token:

```text
Authorization: Bearer <ALERTMANAGER_WEBHOOK_TOKEN>
```

The endpoint returns HTTP `202 Accepted` after accepting and processing the webhook. Investigation execution continues in the application process.

Each alert must include a valid fingerprint and a timezone-aware `startsAt` timestamp. The top-level webhook status must be `firing` or `resolved`. An individual alert status may be omitted, in which case the top-level status applies.

## Testing

Run the test suite:

```bash
uv run pytest
```

Run Ruff lint checks:

```bash
uv run ruff check .
```

Check formatting:

```bash
uv run ruff format --check .
```

The integration tests require an isolated test database. Do not point test execution at the application database.

## Evaluation

The evaluation framework uses incident scenarios defined in:

```text
evals/datasets/incidents.jsonl
```

It supports two execution modes:

- **Live:** Runs fresh investigations against the configured agents and infrastructure.
- **Offline:** Evaluates previously saved investigation executions without invoking the agents again.

It also provides two evaluation suites:

- **Deterministic:** Checks expected report structure, evidence and investigation constraints.
- **LLM judge:** Evaluates investigation quality using a configured judge model.

Run deterministic evaluations against live investigations:

```bash
uv run python -m evals.run --mode live --suite deterministic
```

Evaluate previously saved executions:

```bash
uv run python -m evals.run --mode offline --suite deterministic
```

Run a particular dataset case by adding:

```text
--case-id <case_id>
```

The LLM judge requires `EVAL_JUDGE_API_KEY` and `EVAL_JUDGE_MODEL`. Offline evaluation requires saved execution records under `evals/results/executions`.

## Repository structure

```text
.
├── alembic/                   # Database migration history
├── evals/
│   ├── datasets/              # Incident evaluation scenarios
│   ├── evaluators/            # Deterministic checks and LLM judge
│   ├── results/               # Saved executions and evaluation results
│   ├── run.py                 # Evaluation entry point
│   └── publish_langsmith.py   # Publish evaluation results to LangSmith
├── k8s/                       # Kubernetes and monitoring infrastructure
├── src/devops_agent/
│   ├── agent/
│   │   ├── persistence/       # LangGraph checkpoint configuration
│   │   ├── subagents/         # Prometheus, Loki and Kubernetes agents
│   │   ├── tools/             # Agent tool middleware
│   │   └── coordinator_agent.py
│   ├── api/                   # Alertmanager webhook API
│   ├── core/                  # Settings and LLM configuration
│   ├── database/              # Models, repositories and services
│   ├── integrations/          # MCP clients and Telegram
│   ├── security/              # Input and output security scanning
│   ├── services/              # Sanitization and notification dispatch
│   └── targets/               # Live investigation execution targets
├── tests/
│   ├── agent/                 # Coordinator and specialist agent tests
│   ├── e2e/                   # End-to-end application workflow tests
│   ├── evaluation/            # Evaluation framework and evaluator tests
│   ├── integration/           # Database, MCP and external service integration tests
│   └── unit/                  # Isolated unit tests
├── .env.example               # Example environment configuration
├── alembic.ini                # Alembic configuration
├── pyproject.toml             # Project metadata and dependencies
└── uv.lock                    # Locked dependency versions
```

## Current operating considerations

The current implementation is designed around a single application process:

- Alert investigations are scheduled using FastAPI background tasks within the application process.
- Startup recovery runs before the application begins accepting requests. Recovering several unfinished investigations can therefore delay startup.
- The notification dispatcher runs as a background task within the application process.
- Investigation recovery does not yet use an exclusive multi-replica lease or a dedicated PostgreSQL-backed worker queue.

For these reasons, do not assume that multiple application replicas can safely coordinate investigation recovery. Horizontal scaling requires additional job ownership and worker coordination.

---

**DevOps Assistant is an investigation system, not an automated remediation platform.** Its purpose is to reduce the time spent correlating operational evidence and to make incident findings more transparent, traceable and actionable.

## Documentation

Detailed technical documentation is available in the [`docs/`](docs/) directory.

| Document | Description |
|---|---|
| [Architecture](docs/architecture.md) | System architecture, components, runtime workflows and persistence model. |
| [Alertmanager Integration](docs/alertmanager-integration.md) | Webhook configuration, authentication, payload handling and incident lifecycle. |
| [Operations Runbook](docs/operations-runbook.md) | Operational procedures, troubleshooting and recovery. |
| [Security Model](docs/security-model.md) | Trust boundaries, security controls and known limitations. |
| [Evaluation](docs/evaluation.md) | Evaluation datasets, execution modes, evaluators and results. |
| [Configuration](docs/configuration.md) | Application environment variables and configuration reference. |
| [Contributing](CONTRIBUTING.md) | Development setup, testing and contribution guidelines. |
| [Architecture Decision Records](docs/decisions/) | Records of significant architecture decisions. |
| [Cluster Setup](docs/cluster-setup.md) | Kubernetes environment, deployment order, verification and troubleshooting. |
| [Limitations](docs/limitations.md) | Known limitations, deliberate choices and deferred work. |