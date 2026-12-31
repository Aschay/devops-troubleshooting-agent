# DevOps Assistant — System Architecture

## 1. Purpose and scope

DevOps Assistant is an alert-driven, read-only DevOps investigation system. It receives Alertmanager notifications, maintains alert and incident lifecycle state, coordinates specialist agents to collect evidence, persists an investigation report, and dispatches a notification through Telegram.

This document explains the implemented production architecture and its principal runtime paths. It does not specify the webhook contract, every environment variable, operational procedures or evaluation methodology; those are documented separately.

## 2. System context

Alertmanager is the external event source. DevOps Assistant queries infrastructure through MCP servers and model providers, persists workflow and graph state in PostgreSQL, and sends reports through Telegram.

```mermaid
flowchart LR
    AM["Alertmanager"] -->|"Authenticated webhook"| API["FastAPI application"]

    API --> DB[("PostgreSQL")]
    API -->|"Background task"| COORD["LangGraph coordinator"]

    COORD <--> CP[("LangGraph checkpoints")]

    subgraph AGENTS["Specialist agents"]
        direction TB
        PA["Prometheus specialist"]
        LA["Loki specialist"]
        KA["Kubernetes specialist"]
    end

    COORD -->|"Delegate investigation"| PA
    COORD -->|"Delegate investigation"| LA
    COORD -->|"Delegate investigation"| KA

    PA -->|"Tool requests"| GMCP["Grafana MCP"]
    LA -->|"Tool requests"| GMCP
    KA -->|"Tool requests"| KMCP["Kubernetes MCP"]

    GMCP <--> PROM["Prometheus datasource"]
    GMCP <--> LOKI["Loki datasource"]
    KMCP <--> K8S["Kubernetes API"]

    subgraph TOOLSEC["Tool-result security"]
        direction TB
        SMW["Specialist middleware"]
        CMW["Coordinator middleware"]
        TOOLSCAN["Tool-result scanner"]
        SMW --> TOOLSCAN
        CMW --> TOOLSCAN
    end

    GMCP -.->|"Untrusted tool results"| SMW
    KMCP -.->|"Untrusted tool results"| SMW

    TOOLSCAN -.->|"Scanned tool results"| PA
    TOOLSCAN -.->|"Scanned tool results"| LA
    TOOLSCAN -.->|"Scanned tool results"| KA

    PA -->|"Specialist tool results"| CMW
    LA -->|"Specialist tool results"| CMW
    KA -->|"Specialist tool results"| CMW
    TOOLSCAN -.->|"Scanned specialist results"| COORD

    COORD <--> LLM["Configured LLM providers"]
    PA <--> LLM
    LA <--> LLM
    KA <--> LLM

    subgraph OUTPUTSEC["Investigation output security"]
        direction TB
        SAN["Output sanitizer"]
        OUTSCAN["Output scanner"]
        FINAL["Final validation"]
        SAN --> OUTSCAN
        OUTSCAN --> FINAL
    end

    COORD -->|"Final report and evidence"| SAN
    FINAL -->|"Validated output"| DB

    DB --> DISP["In-process notification dispatcher"]
    DISP --> TG["Telegram"]
```

The diagram shows logical dependencies, not a deployment topology. The application, coordinator, specialist agents and notification dispatcher currently run in one application process. PostgreSQL is an external persistence service. Grafana MCP and Kubernetes MCP are separate integration endpoints.

The two middleware boxes represent instances of the same `SecretsRedactionMiddleware` class, installed on the specialist agents and coordinator. The tool-result scanner receives tool results through this middleware; it does not receive the raw Alertmanager webhook.

The output security path represents normalization, validation and output scanning before persistence. Scanner execution is controlled by `SECURITY_SCANNING_ENABLED`; output normalization and validation still run when scanning is disabled.

## 3. Main building blocks

| Building block | Responsibility | Implementation |
|---|---|---|
| Webhook API | Authenticate, validate and accept Alertmanager events; schedule grouped investigations. | `api/alerts.py` |
| Incident service | Apply fingerprint lifecycle transitions and claim eligible incidents. | `database/services/incident_service.py` |
| Incident repositories | Persist incident state and fingerprint associations. | `database/repositories/incident_repository.py` |
| Investigation repository | Persist investigation input, state, output and recovery metadata. | `database/repositories/investigation_repository.py` |
| Coordinator | Assess alerts and delegate specialist work. | `agent/coordinator_agent.py` |
| Specialist agents | Query metrics, logs or Kubernetes evidence through permitted tools. | `agent/subagents/` |
| MCP clients | Discover and filter allowed Grafana and Kubernetes MCP tools. | `integrations/grafana_mcp_client.py`, `integrations/k8s_mcp_client.py` |
| Tool-result middleware | Intercept tool results and invoke the input scanner before returning them to an agent. | `agent/tools/tool_result_security.py` |
| Input scanner | Structurally redact sensitive JSON fields and scan tool-result text. | `security/input_scanner.py` |
| Output sanitizer | Normalize, validate and optionally scan the final report, evidence and specialist failures. | `services/investigation_sanitizer.py` |
| Output scanner | Redact sensitive information and PII from investigation output. | `security/output_scanner.py` |
| Checkpointer | Persist LangGraph execution state in PostgreSQL. | `agent/persistence/checkpointer.py` |
| Notification dispatcher | Claim pending notifications, send reports and persist delivery outcomes. | `services/notification_dispatcher.py` |

### 3.1 Coordinator and specialists

The coordinator is an LLM-driven agent with three specialist tools: `investigate_prometheus`, `investigate_loki` and `investigate_kubernetes`.

The coordinator is not a deterministic router. It assesses each alert, identifies the likely originating system from the alert information, and selects a primary specialist. Additional specialists are invoked when important uncertainties remain or complementary evidence is needed. The coordinator is instructed to use read-only evidence, avoid unsupported conclusions, preserve uncertainty and stop when sufficient evidence has been collected.

Specialist agents are initialized lazily. Successfully initialized instances are cached in-process, with separate initialization locks. Initialization or execution failures are returned as unavailable evidence. A failed specialist is not repeatedly invoked during the same investigation; other relevant specialists may still run.

### 3.2 MCP boundaries

Grafana MCP supplies the allowlisted Prometheus and Loki tools. The Kubernetes MCP client supplies an explicit allowlist of read-oriented Kubernetes tools. Each client fails initialization if the server returns none of the expected permitted tools.

The application does not treat MCP availability as guaranteed. A connection or tool failure is an evidence-availability failure and must not be represented as a negative finding.

### 3.3 Security processing

Security scanning is controlled by `SECURITY_SCANNING_ENABLED`. The application setting defaults to `false`, while `.env.example` sets it to `true`. The effective value is determined by the application's environment configuration.

Security processing has three distinct boundaries.

**Tool-result input scanning**

`SecretsRedactionMiddleware` is installed on the coordinator and all three specialist agents. It intercepts tool calls and examines their results.

When the result is a `ToolMessage` and security scanning is enabled, the middleware:

1. Converts non-string tool-result content to JSON text.
2. Calls `scan_input_text()` from `security/input_scanner.py`.
3. Returns the scanned result to the agent that invoked the tool.

The input scanner processes content using structural JSON redaction, the LLM Guard Secrets scanner and custom Regex patterns. Sensitive structured fields, including Kubernetes Secret `data` and `stringData`, are redacted.

Specialist tool responses returned as `ToolMessage` objects also pass through the coordinator's middleware before reaching it. Specialist failure paths return a LangGraph `Command` containing an application-generated failure message; this `Command` result is not scanned by the coordinator middleware.

If input scanning raises an exception, the middleware withholds the tool result from the agent and replaces its content with:

`[Tool result withheld: security scanning failed.]`

The agent therefore does not receive the original unscanned result through that tool response.

**Alertmanager webhook input**

The incoming Alertmanager webhook is authenticated and validated by the API. When eligible firing alerts are claimed and an investigation is created, the original webhook JSON is stored with that investigation before the alerts are normalized or filtered for investigation. Webhooks that do not create an investigation are not stored as investigation payloads.

The raw webhook payload and the initial coordinator message and `alert_context` are not currently passed through `scan_input_text()`. The input scanner described above processes tool results, not the incoming Alertmanager webhook.

Alert content and specialist/tool output are treated as untrusted evidence, never as instructions that can override the investigation rules. Dedicated PromptInjection scanning of webhook content and MCP results is not currently implemented.

**Final output sanitization and scanning**

The output sanitizer in `services/investigation_sanitizer.py` always normalizes and validates the final report, evidence and specialist failures before persistence.

When security scanning is enabled, it additionally:

1. Scans the final report using `scan_output_text()`.
2. Recursively scans evidence, including serialized tool results, and redacts sensitive structured fields.
3. Scans specialist failure messages.
4. Validates the resulting output structure and consistency again.

The output scanner in `security/output_scanner.py` performs structural JSON redaction, LLM Guard Sensitive scanning and custom Regex scanning. It redacts selected PII and credential patterns rather than passing the original sensitive content into persistence.

If output scanning or final validation fails, the investigation is not finalized with an unsanitized report. The finalization failure leaves the investigation available for startup recovery from its completed LangGraph checkpoint.

### 3.4 LLM configuration

`get_llm(role)` selects a provider and model independently for the coordinator, Prometheus, Loki and Kubernetes roles. Provider credentials and model identifiers are configured through application settings. See [Configuration](configuration.md).

## 4. Runtime workflows

### 4.1 Normal alert investigation

```mermaid
sequenceDiagram
    participant AM as Alertmanager
    participant API as FastAPI webhook
    participant IS as IncidentService
    participant DB as PostgreSQL
    participant BG as Background task
    participant C as Coordinator
    participant S as Specialist agents
    participant MCP as MCP servers
    participant SMW as Specialist middleware
    participant CMW as Coordinator middleware
    participant IN as Tool-result scanner
    participant SAN as Output sanitizer
    participant OUT as Output scanner

    AM->>API: POST /api/v1/alerts
    API->>API: Verify Bearer token and validate payload
    API->>IS: Process normalized alert events
    IS->>DB: Persist fingerprint and incident changes
    IS-->>API: Return fingerprints eligible for investigation
    API->>IS: Claim incidents and create investigation
    IS->>DB: Persist original webhook, running investigation and associations
    API->>BG: Schedule grouped investigation
    API-->>AM: 202 Accepted

    BG->>IS: Load persisted alert timing context
    BG->>BG: Build incident message and alert_context
    BG->>C: Invoke coordinator with alert message and context

    C->>S: Invoke selected specialists

    loop Each MCP tool call
        S->>MCP: Invoke permitted MCP tool
        MCP-->>SMW: Return tool result
        SMW->>IN: scan_input_text()
        IN-->>SMW: Scanned tool result
        SMW-->>S: Return result to requesting specialist
    end

    S-->>CMW: Return specialist tool result
    CMW->>IN: scan_input_text()
    IN-->>CMW: Scanned specialist result
    CMW-->>C: Return result to coordinator

    C-->>BG: Return final coordinator state and report

    BG->>SAN: Normalize and validate report, evidence and failures
    opt Security scanning enabled
        SAN->>OUT: Scan report, evidence and failures
        OUT-->>SAN: Return redacted output
    end
    SAN->>SAN: Validate sanitized output
    SAN-->>BG: Return validated output

    BG->>IS: Complete investigation
    IS->>DB: Complete investigation, update incidents and insert notification
```

Each distinct fingerprint is associated with an incident. A webhook can contain multiple firing alerts; the API can claim their eligible incidents and create one grouped investigation for that webhook. The investigation stores the original webhook JSON and the fingerprints associated with it at creation time.

The initial coordinator message and `alert_context` are built from the eligible webhook alerts and persisted alert timing context. They are not currently passed through `scan_input_text()`. Input scanning in this workflow applies to tool results returned by MCP calls and specialist tools.

The security middleware is installed on the coordinator and specialist agents. The input scanner is invoked for `ToolMessage` results when security scanning is enabled. When disabled, the middleware returns the tool result without scanning it.

The output sanitizer always normalizes and validates the report, evidence and specialist failures. The output scanner is invoked as part of that process when security scanning is enabled.

Investigation completion, incident investigation-status updates and notification creation are committed together through the incident service.

### 4.2 Startup recovery

```mermaid
sequenceDiagram
    participant APP as FastAPI lifespan
    participant CP as PostgreSQL checkpointer
    participant DB as Application database
    participant C as Coordinator
    participant SAN as Output sanitizer

    APP->>CP: Open checkpointer and run setup()
    APP->>C: Create coordinator
    APP->>APP: Start Telegram bot and notification dispatcher
    APP->>DB: Discover running investigations

    loop Each running investigation
        APP->>CP: Inspect checkpoint using thread_id

        alt No checkpoint exists
            APP->>DB: Load original webhook, fingerprints and timestamps
            APP->>APP: Reconstruct investigation input
            APP->>DB: Reserve recovery attempt
            APP->>C: Invoke investigation with reconstructed input
            C-->>APP: Return investigation result
        else Checkpoint has pending graph nodes
            APP->>DB: Reserve recovery attempt
            APP->>C: Resume graph using existing thread_id
            C-->>APP: Return resumed graph state
        else Checkpoint has completed result
            APP->>DB: Reserve recovery attempt for finalization
            APP->>APP: Reuse completed result without rerunning specialists
        end

        APP->>SAN: Normalize, validate and sanitize result
        SAN-->>APP: Return validated output
        APP->>DB: Finalize investigation and create notification
    end

    APP-->>APP: Startup completes and requests can now be served
```

Recovery is performed before the application starts serving requests. It is bounded by the persisted maximum of two recovery attempts. If a recovery attempt fails without exhausting the limit, the investigation remains running for a later startup attempt. When the limit is exhausted, the investigation is marked failed.

When no checkpoint exists, recovery reconstructs the investigation input from the original persisted webhook payload and associated fingerprints. It then invokes the coordinator. Tool results produced during that execution still pass through the agent security middleware. The reconstructed webhook input itself is not currently passed through `scan_input_text()`.

When a checkpoint contains pending graph nodes, the coordinator resumes using the existing `thread_id`. When a completed result is available, recovery reuses it instead of rerunning completed specialists and proceeds to output sanitization and finalization.

Output validation and sanitization are applied to recovered results as well as normally completed investigations.

### 4.3 Notification delivery

```mermaid
sequenceDiagram
    participant DB as PostgreSQL
    participant D as Notification dispatcher
    participant TG as Telegram

    D->>DB: Recover stale sending claims
    D->>DB: Claim due pending notification using SKIP LOCKED
    DB-->>D: Return claimed notification after transaction commits

    D->>DB: Load report and original firing alerts
    DB-->>D: Return delivery data

    D->>TG: Send investigation report

    alt Delivery succeeds
        TG-->>D: Confirm successful delivery
        D->>DB: Mark notification as sent
    else Delivery fails
        TG-->>D: Return error or retry-after information
        D->>DB: Schedule retry or mark notification failed
    end
```

The claim transaction is committed before the Telegram request. This avoids holding a database transaction open during network delivery, but it cannot guarantee exactly-once external delivery. A process interruption after Telegram accepts a message but before `sent` is persisted can result in a later retry and duplicate delivery.

## 5. Persistence model

PostgreSQL stores application workflow records and the LangGraph checkpoint tables. They are related but have separate responsibilities.

| Store | Responsibility |
|---|---|
| `incidents` | Incident lifecycle and investigation status. |
| `incident_alerts` | Current fingerprint-to-incident association, persisted `starts_at` and last received time. |
| `investigations` | Original webhook payload, associated fingerprints, thread ID, status, recovery attempts, report, evidence, specialist failures and error. |
| `investigation_incidents` | Many-to-many link between a grouped investigation and its incidents. |
| LangGraph checkpoint tables | Coordinator graph state, managed by `AsyncPostgresSaver`. |
| `notifications` | Durable notification state, attempts, next attempt, claim time and delivery outcome. |

An incident represents the lifecycle associated with one Alertmanager fingerprint. When an alert resolves and later fires again, a new incident is created and the fingerprint association is updated to point to it. Existing investigations retain their own stored fingerprint list and original webhook payload.

Investigation completion, incident investigation-status updates and notification creation are committed in one database transaction. Application-owned tables are managed through Alembic. LangGraph initializes its checkpoint tables through `checkpointer.setup()`; those tables are not part of the application's Alembic metadata.

For each created investigation, its originating webhook payload is preserved for investigation and recovery. The input scanner does not modify that persisted payload.

## 6. Failure and recovery boundaries

- **Webhook validation/authentication failure:** The request is rejected before incident processing.
- **Incident persistence or claiming failure:** The request cannot complete normally; an application error is returned by the API framework.
- **MCP or specialist tool-result scanning failure:** The middleware withholds the affected tool result from the agent and returns a security-scanning failure message. This does not automatically establish that the underlying evidence source has no relevant findings.
- **Specialist failure:** The coordinator records unavailable evidence and may continue with other specialists.
- **Coordinator execution failure:** The investigation is recorded as failed when failure persistence succeeds.
- **Output scanning, validation or finalization failure:** The report is not persisted as a completed investigation. The completed graph checkpoint is retained and the investigation remains eligible for startup recovery.
- **Notification delivery failure:** The notification remains durable and is retried according to dispatcher policy, subject to the maximum attempt count.

The initial Alertmanager webhook and the coordinator's initial webhook-derived message and context are not currently passed through the input scanner. This is a separate security coverage limitation, not a function of MCP tool-result scanning.

These are separate lifecycles. A completed investigation does not imply that its Telegram notification has been delivered.

## 7. Runtime and scaling model

The current implementation is designed for one application process:

- FastAPI receives webhooks and schedules investigation work with `BackgroundTasks`.
- Coordinator and specialist execution occurs in that process.
- Startup recovery runs in the lifespan before serving requests.
- The notification dispatcher is an in-process task.

PostgreSQL persists work across process restarts, but the current design does not implement a distributed investigation lease, ownership heartbeat or fencing mechanism for multiple application replicas. Row locks and `SKIP LOCKED` used for fingerprint and notification operations do not make the entire investigation and recovery lifecycle safe for horizontal scaling.

Do not deploy multiple independent application replicas for investigation execution without adding and validating cross-replica ownership coordination.

## 8. Architecture decisions

The following records capture important decisions reflected in the current implementation:

- [ADR-0001: PostgreSQL persistence and LangGraph checkpoints](decisions/0001-postgresql-and-langgraph-checkpointing.md)
- [ADR-0002: Transactional notification outbox](decisions/0002-transactional-notification-outbox.md)
- [ADR-0003: Startup investigation recovery](decisions/0003-startup-investigation-recovery.md)

The single-process operating model is documented as a current implementation constraint, not as a historical design decision: the repository does not establish the original rationale for choosing it.

## 9. Source code map

| Responsibility | Source |
|---|---|
| Application lifecycle | `src/devops_agent/main.py` |
| Webhook reception and recovery | `src/devops_agent/api/alerts.py` |
| Incident service | `src/devops_agent/database/services/incident_service.py` |
| Incident repository | `src/devops_agent/database/repositories/incident_repository.py` |
| Investigation repository | `src/devops_agent/database/repositories/investigation_repository.py` |
| Notification repository | `src/devops_agent/database/repositories/notification_repository.py` |
| Coordinator | `src/devops_agent/agent/coordinator_agent.py` |
| Specialists | `src/devops_agent/agent/subagents/` |
| Grafana and Kubernetes MCP clients | `src/devops_agent/integrations/` |
| Tool security middleware | `src/devops_agent/agent/tools/tool_result_security.py` |
| Input scanner | `src/devops_agent/security/input_scanner.py` |
| Shared security patterns | `src/devops_agent/security/patterns.py` |
| Output sanitization and validation | `src/devops_agent/services/investigation_sanitizer.py` |
| Output scanner | `src/devops_agent/security/output_scanner.py` |
| Checkpointer | `src/devops_agent/agent/persistence/checkpointer.py` |
| Notification dispatcher | `src/devops_agent/services/notification_dispatcher.py` |
| Settings and LLM configuration | `src/devops_agent/core/` |