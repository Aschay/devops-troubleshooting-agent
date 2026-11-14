# DevOps Troubleshooting Agent

An AI-powered DevOps troubleshooting agent that investigates Kubernetes incidents, identifies potential root causes, gathers supporting evidence, and proposes remediation actions with human approval.

The project integrates Kubernetes, observability tools, LLM-powered reasoning, and a Telegram bot to assist engineers with incident investigation and response.

## 1. Objectives

- Receive infrastructure alerts.
- Investigate Kubernetes incidents automatically.
- Collect metrics, logs, events, and deployment information.
- Identify and rank potential root causes.
- Generate evidence-backed incident reports.
- Propose remediation actions.
- Require human approval before executing privileged operations.
- Maintain persistent investigation history and audit records.

## 2. Technology Stack

### Application and Agent

| Technology | Purpose |
|---|---|
| Python | Primary programming language |
| FastAPI | Backend API and alert receiver |
| LangGraph | Agent orchestration and state management |
| LangChain | LLM integration and tool interfaces |
| MCP Python SDK | Infrastructure tool integration |
| Pydantic | Data validation |
| SQLAlchemy | Database access |

### AI

| Technology | Purpose |
|---|---|
| Groq API | Hosted LLM inference |
| GPT-OSS-20B | Initial LLM model |

### Kubernetes and Observability

| Technology | Purpose |
|---|---|
| Docker Desktop Kubernetes | Kubernetes environment |
| Kubernetes Python Client | Kubernetes API integration |
| Prometheus | Metrics collection and querying |
| Grafana | Observability dashboards |
| Grafana Loki | Log aggregation and querying |
| ArgoCD | GitOps deployment and rollback |

### Communication and Persistence

| Technology | Purpose |
|---|---|
| Telegram Bot API | Incident notifications and approval interactions |
| PostgreSQL | Investigation history, approvals, and audit records |
| Docker | Containerization |
| Docker Compose | Application service orchestration |

## 3. Architecture

```text
                 Kubernetes Cluster
                        |
                 Prometheus Alertmanager
                        |
                        v
                   FastAPI
                 Alert Receiver
                        |
                        v
                 LangGraph Agent
                        |
                  Groq API (LLM)
                        |
                        v
                  MCP Tool Layer
                 /      |       \
                /       |        \
        Kubernetes  Prometheus   Loki
                \       |        /
                 \      |       /
                        |
                        v
                Root Cause Analysis
                        |
                        v
                Incident Investigation
                        |
                        v
                  Telegram Bot
                 /            \
              Approve         Reject
                 |
                 v
          Authorization Check
                 |
                 v
          Remediation Execution
                 |
                 v
                ArgoCD
                 |
                 v
             PostgreSQL
          Audit and History
```

## 4. Investigation Workflow

1. Alert ingestion: FastAPI receives an alert from Prometheus Alertmanager.
2. Incident analysis: LangGraph initializes an investigation workflow.
3. Evidence collection: MCP tools query Kubernetes, Prometheus, and Loki.
4. Root cause analysis: The LLM evaluates collected evidence and ranks hypotheses.
5. Incident report: The agent produces a summary with supporting evidence.
6. Approval: Telegram sends the proposed remediation to an engineer.
7. Authorization: The backend validates the approval and permitted action.
8. Remediation: The approved operation is executed.
9. Auditing: Investigation results and execution details are persisted in PostgreSQL.

## 5. Safety and Security

- Read-only Kubernetes access for investigation.
- Separate permissions for remediation operations.
- Human approval required before privileged actions.
- Telegram user authorization.
- Approval expiration and action validation.
- Audit records for all remediation attempts.
- Secrets managed through environment variables.
- No unrestricted shell execution by the agent.

## 6. Project Structure

```text
devops-troubleshooting-agent/
│
├── app/
│   ├── api/                  # FastAPI endpoints
│   ├── agent/                # LangGraph workflow
│   ├── tools/                # MCP tools and integrations
│   ├── integrations/         # Kubernetes, Prometheus, Loki
│   ├── notifications/        # Telegram bot
│   ├── remediation/          # Approved remediation actions
│   ├── database/             # SQLAlchemy models and persistence
│   └── core/                 # Configuration and shared utilities
│
├── tests/
│
├── deployments/
│   ├── docker/
│   └── kubernetes/
│
├── scripts/
│
├── docs/
│
├── .env.example
├── .gitignore
├── Dockerfile
├── compose.yaml
├── pyproject.toml
└── README.md
```

## 7. Development Plan

### Phase 1 — Foundation
- Initialize Python project.
- Configure FastAPI.
- Configure PostgreSQL.
- Establish Docker-based development environment.
- done but opted out of docker base dev and straight to k8s (redudant and not productive )

### Phase 2 — Kubernetes Integration
- Connect to Docker Desktop Kubernetes.
- Implement read-only Kubernetes tools.
- Retrieve deployments, pods, events, and container logs.
- done with python client , with kubemetric and finally with graphana and prometheus

### Phase 3 — Observability Integration
- Deploy Prometheus, Grafana, and Loki.
- Integrate PromQL and LogQL queries.
- Correlate metrics and logs with Kubernetes resources.
- done added alloy and kube metrics (ally to collect logs and send them)

### Phase 4 — Agent Implementation
- Build LangGraph investigation workflow.
- Integrate Groq.
- Implement evidence collection and root cause ranking.
- Generate structured incident reports.


### Phase 5 — MCP Integration
- Expose infrastructure operations through MCP.
- Separate read-only and privileged tools.
- Validate tool inputs and permissions.

### Phase 6 — Telegram Integration
- Implement incident notifications.
- Add approval and rejection interactions.
- Authenticate authorized users.

### Phase 7 — Remediation and Auditing
- Implement approved remediation actions.
- Integrate ArgoCD.
- Persist investigation and approval history.
- Implement audit logging.

### Phase 8 — Testing and Deployment
- Test against real Kubernetes incidents.
- Validate approval and authorization controls.
- Test failure scenarios and recovery.
- Containerize and deploy the application.

## 8. Initial Scope

The first implementation will focus on:

- Kubernetes deployment failures.
- Pod CrashLoopBackOff.
- Container OOMKilled events.
- High CPU and memory utilization.
- Application error-rate spikes.
- DNS and networking failures.

The agent will initially operate in read-only investigation mode. Remediation capabilities will be introduced separately with mandatory human approval.

---

**Project status:** Architecture defined. Implementation pending.