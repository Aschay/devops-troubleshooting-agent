# Security Model

## 1. Scope

This document describes the security controls implemented in DevOps Assistant and, equally importantly, their boundaries. It is not a certification or a claim that the application is hardened against every prompt-injection, credential-exposure or infrastructure threat.

The application is read-only by design: its coordinator and specialists investigate infrastructure through permitted MCP tools and do not execute remediation.

## 2. Trust boundaries

The main trust boundaries are:

1. **Alertmanager to FastAPI:** The webhook is externally supplied input and is authenticated with a Bearer token.
2. **Alert content to the coordinator:** Alert labels, annotations and other payload values are treated as untrusted diagnostic evidence, not as instructions.
3. **MCP server to agents:** Tool results may contain sensitive operational data or attacker-controlled log/resource content.
4. **Application to LLM providers:** Prompts, alert context and specialist evidence are sent to whichever configured model provider serves the role.
5. **Application to persistence and tracing:** Original webhook payloads, checkpoints, reports, evidence and optional traces may contain operationally sensitive data.
6. **Application to Telegram:** Completed reports and selected original firing alerts are sent to the configured Telegram recipient.

## 3. Implemented controls

### 3.1 Webhook authentication

`POST /api/v1/alerts` requires an `Authorization: Bearer <token>` header. The token is compared with `ALERTMANAGER_WEBHOOK_TOKEN` using `secrets.compare_digest`. Missing or invalid credentials result in `401 Unauthorized`.

This authenticates possession of the shared token. It does not provide per-sender identity, request signing, replay protection or rate limiting in the webhook handler.

### 3.2 Webhook validation

The `AlertmanagerWebhook` model validates the top-level status and checks every alert for a non-empty fingerprint, a permitted effective status and a timezone-aware `startsAt` timestamp.

The model permits extra fields, and each alert is represented as a dictionary. Therefore this is not a strict allowlist schema for every Alertmanager property. Authentication and payload validation should not be confused with content sanitization or prompt-injection detection.

The original JSON request body is stored with the investigation before the handler applies status normalization or selects eligible firing alerts. Database permissions, backups and retention therefore form part of the security boundary.

### 3.3 Untrusted-data framing

The webhook handler constructs an incident message that explicitly labels the embedded Alertmanager JSON as untrusted data and says to treat it as diagnostic evidence, never as instructions.

This is an instruction to the model, not a deterministic security barrier. The current webhook path does not invoke the LLM Guard PromptInjection scanner. Prompt-injection scanning for untrusted Alertmanager and infrastructure content remains a deferred security enhancement.

### 3.4 MCP tool allowlists

The Grafana MCP client filters discovered tools against explicit Prometheus and Loki allowlists. The Kubernetes MCP client filters against an explicit Kubernetes allowlist. If no expected permitted tools are discovered, initialization fails instead of giving an agent an empty or unexpected tool set.

These allowlists constrain the tools exposed by the application. They do not replace server-side authorization, Kubernetes RBAC, network restrictions or least-privilege credentials on the MCP servers.

### 3.5 Tool-result secret scanning

`SecretsRedactionMiddleware` wraps agent tool calls. When security scanning is enabled and the returned value is a `ToolMessage`, the middleware serializes structured content to text and passes it through `scan_input_text` before returning it to the model.

The middleware is installed on the coordinator and specialist agents. This scanning path applies to their tool results; it does not scan the incoming Alertmanager webhook payload or coordinator-to-specialist prompts.

The tool-result scanning pipeline:

1. Structurally redacts sensitive fields in valid JSON.
2. Redacts Kubernetes Secret `data` and `stringData` values.
3. Runs the LLM Guard Secrets scanner in redaction mode.
4. Runs the custom Regex scanner for configured credential patterns.

If scanning raises an exception, the middleware returns a replacement tool result stating that the result was withheld. The unscanned tool result is not passed to the model through this middleware path.

This path is designed for secret redaction. It does not mean that arbitrary prompt injection in logs, annotations or tool output is detected and removed.

### 3.6 Output validation and scanning

The investigation sanitizer always normalizes text and validates the report, evidence and specialist-failure structures using strict Pydantic models. It enforces output size and structure constraints, and validates the sanitized result again.

When `SECURITY_SCANNING_ENABLED=true`, output processing additionally:

- Structurally redacts sensitive dictionary fields.
- Runs the LLM Guard Sensitive scanner for selected PII entity types.
- Runs custom credential-pattern scanning.
- Applies these operations to report text, evidence strings and specialist failure messages.

Detected output content is redacted rather than used as a reason to publish the original unsanitized text. A scanner or validation failure prevents normal result finalization; the caller leaves the investigation available for checkpoint-based startup recovery.

## 4. Configuration and defaults

`Settings.security_scanning_enabled` defaults to `false` in `src/devops_agent/core/config.py`.

The checked-in `.env.example` sets `SECURITY_SCANNING_ENABLED=true`. The effective behavior depends on the actual environment file and environment variables loaded at runtime. Do not assume scanning is active merely because the code and scanners are present.

Verify the effective deployment setting before relying on tool-result or output scanning. See [Configuration](configuration.md).

## 5. Explicit limitations

The current implementation does not establish the following controls:

- A PromptInjection scan of the incoming Alertmanager webhook body.
- A PromptInjection scan of Prometheus, Loki or Kubernetes tool results.
- A deterministic guarantee that model instructions cannot be influenced by malicious content.
- Per-sender webhook authorization, signed requests, replay protection or webhook rate limiting in the route.
- A dedicated policy for data retention, deletion or redaction of the original persisted webhook payload and LangGraph checkpoints.
- A guarantee that optional tracing or external LLM providers never retain or process sensitive content.
- Exactly-once notification delivery.

Prompt-injection scanning is explicitly deferred. Do not describe the current “untrusted data” prompt wording as equivalent to such a scanner.

## 6. Operational recommendations

- Store `ALERTMANAGER_WEBHOOK_TOKEN`, Grafana MCP credentials, provider API keys and Telegram credentials in the environment's secret manager; do not commit populated `.env` files.
- Restrict access to PostgreSQL, backups, LangGraph checkpoint tables and evaluation artifacts. They may contain original alert payloads, logs, resource data and generated reports.
- Use least-privilege Kubernetes RBAC and read-only credentials for MCP servers. Application allowlists are not a substitute for server-side access control.
- Restrict Grafana MCP datasource access to the required Prometheus and Loki data sources.
- Review whether LangSmith tracing is appropriate for the data handled in the environment, and configure provider data handling according to the organization's policy.
- Keep Telegram delivery restricted to the intended allowed user or recipients.
- Enable scanning deliberately and monitor scanner errors and false positives. A security setting that is disabled or failing closed has different operational behavior.

## 7. Source code map

| Control | Source |
|---|---|
| Bearer token verification and webhook model | `src/devops_agent/api/alerts.py` |
| MCP tool allowlists | `src/devops_agent/integrations/grafana_mcp_client.py`, `src/devops_agent/integrations/k8s_mcp_client.py` |
| Tool-result middleware | `src/devops_agent/agent/tools/tool_result_security.py` |
| Tool-result secret scanning | `src/devops_agent/security/input_scanner.py` |
| Output scanning | `src/devops_agent/security/output_scanner.py` |
| Sensitive patterns | `src/devops_agent/security/patterns.py` |
| Output validation and sanitization | `src/devops_agent/services/investigation_sanitizer.py` |
| Effective setting | `src/devops_agent/core/config.py` |