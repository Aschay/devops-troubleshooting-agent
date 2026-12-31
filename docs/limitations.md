# Limitations

This document lists the known limitations of the project in one place, with their impact, the available mitigation, and their status.

**Maturity.** The project is a working prototype for a single user and a single application process. It is not hardened for multi-tenant or high-availability production use.

**Status values**

| Status | Meaning |
| --- | --- |
| Choice | A deliberate decision by the maintainer. |
| Deferred | Acknowledged, with the work postponed. |

Related documents: [Security Model](security-model.md), [Cluster Setup](cluster-setup.md), [Evaluation](evaluation.md), [Architecture decision records](decisions/).

## 1. Deliberate choices

| Limitation | Impact | Mitigation | Status |
| --- | --- | --- | --- |
| A failed investigation does not generate a Telegram failure notification. | If an investigation fails, for example because a model provider is unavailable, no failure notification is sent to Telegram. | Inspect failed investigations using: `select thread_id, error, completed_at from investigations where status = 'failed' order by completed_at desc;`. | Choice |
| Notification delivery is at-least-once. | After a partial failure, retries resend earlier message chunks, so duplicate Telegram messages are possible. | None. Duplicates are preferred over missing reports. | Choice |
| Alert identity is the Alertmanager fingerprint only. | A fingerprint that fires again after resolving starts a new incident and a new investigation. There is no cooldown, so a flapping alert starts one investigation per cycle. A still-open incident is never investigated twice. | None. See [Alertmanager Integration](alertmanager-integration.md). | Choice |
| Security scanning is off by default in application settings (`SECURITY_SCANNING_ENABLED`). `.env.example` enables it, and the Kubernetes ConfigMap also enables it. | With scanning off, tool results (logs, Kubernetes output) are sent to the model providers and stored in checkpoints without redaction. | Set `SECURITY_SCANNING_ENABLED=true`. | Choice |

## 2. Deferred work

| Limitation | Impact | Mitigation | Status |
| --- | --- | --- | --- |
| Startup recovery runs before the server accepts requests. | The application cannot receive webhooks until recovery finishes. If the application is containerized with a liveness probe, a long recovery could trigger a restart. | Recovery attempts are capped at two per investigation. See [ADR-0003](decisions/0003-startup-investigation-recovery.md). | Deferred |
| Investigations run inside the application process (FastAPI background tasks). There is no work queue, no concurrency cap, and no application-level timeout or recursion limit. | A burst of alerts starts investigations in parallel. A hung model or tool call is not interrupted by the application. | None. A queue for alert webhooks is a possible later change. | Deferred |
| One application process is supported. | There is no distributed ownership of investigations, so several replicas can compete during recovery. | Run a single instance. | Deferred |
| The MCP servers do not use OIDC or another identity-based authentication mechanism. The Kubernetes MCP server has no authentication, and the Grafana MCP server uses a shared bearer token over plain HTTP. | The current configuration does not provide identity-based authentication for MCP connections. | Introduce an appropriate authentication mechanism, such as OIDC, to secure MCP access. | Deferred |
| There is no data retention or cleanup job. | Investigations, reports, notifications and LangGraph checkpoints grow without bound. Checkpoints hold the graph state of each investigation, which includes tool results. | Delete old rows manually. A scheduled cleanup is a possible later change. | Deferred |
| Runtime scanner warmup has not been evaluated. | Models are downloaded and cached during image construction, but build-time warmup does not keep models loaded in the running application process. Cold-start latency and runtime memory impact remain to be measured. | Investigate runtime initialization, first-investigation latency, startup duration and memory usage before deciding whether runtime warmup is needed. | Deferred |
| The LLM Guard dependency is archived. The repository was archived on 9 July 2026, and the locked version `0.3.16` is its last release. | It is used for secret redaction (`Secrets`) and PII redaction (`Sensitive`). It receives no fixes, and it pulls in a large machine-learning dependency set (`torch` and `transformers`). | Evaluate replacement options and verify equivalent secret and PII redaction coverage before replacing it. Existing structural redaction and custom regex patterns remain in use. | Deferred |
| There is no dedicated prompt-injection classifier. | Log lines, alert annotations and Kubernetes fields can contain text that tries to steer the model. | Retain existing mitigations: read-only MCP tools, explicit tool allowlists, a role without Secret access, and an "untrusted data" section in every agent prompt. Evaluate dedicated detection if the project scope expands. See [Security Model](security-model.md). | Deferred |

## 3. Evaluation

| Limitation | Impact | Status |
| --- | --- | --- |
| The dataset has three cases so far, and each case runs once. | Scores are noisy, and the evaluation says little about quality across varied incidents. | Deferred |
| The configured budget limits (100 tool calls, 10,000 seconds, 11,000,000 tokens) are too generous in the starting baseline. | They allow unnecessarily expensive or long evaluation runs to remain within the configured limits. | Deferred |
| Only an LLM-based judge is supported, and it is not calibrated against human labels. | Judge scores are an indicator, not a verified measure. | Deferred |