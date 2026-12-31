# Configuration Reference

## 1. Configuration loading

Application settings are defined in `src/devops_agent/core/config.py` using Pydantic Settings. The application reads a UTF-8 `.env` file and environment variables. Unknown entries are ignored (`extra="ignore"`). Environment variables override values from the `.env` file.

Use `.env.example` as a starting point, but treat `Settings` in `config.py` as the authoritative list of declared settings and defaults. A variable appearing in `.env.example` is not necessarily read by the application.


## 2. Application settings

| Environment variable | Default | Notes |
|---|---|---|
| `DEBUG` | `true` | Declared application setting. It is not currently used to control runtime behavior. |
| `ENVIRONMENT` | `development` | Declared application environment label. It is not currently used to select runtime behavior. |
| `RELOAD` | `true` | Passed to the Uvicorn entry point when using `devops-agent`/`main()`. When invoking Uvicorn directly, the command-line `--reload` flag controls reload behavior. |

## 3. LLM providers and roles

The application configures providers and model names independently for four roles. Each role's provider and model can be overridden through its uppercase environment variable.

| Role | Provider setting default | Model setting default |
|---|---|---|
| Coordinator | `COORDINATOR_PROVIDER=groq` | `COORDINATOR_MODEL=openai/gpt-oss-20b` |
| Prometheus | `PROMETHEUS_PROVIDER=nvidia` | `PROMETHEUS_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b` |
| Loki | `LOKI_PROVIDER=gemini` | `LOKI_MODEL=gemini-3.5-flash-lite` |
| Kubernetes | `KUBERNETES_PROVIDER=cohere` | `KUBERNETES_MODEL=command-a-03-2025` |

Supported provider identifiers in `get_llm()` are `groq`, `nvidia`, `openrouter`, `cohere`, `ollama` and `gemini`.

### Provider credentials

| Environment variable | Required when |
|---|---|
| `GROQ_API_KEY` | Any role uses `groq`. |
| `NVIDIA_API_KEY` | Any role uses `nvidia`. |
| `OPENROUTER_API_KEY` | Any role uses `openrouter`. |
| `COHERE_API_KEY` | Any role uses `cohere`. |
| `GEMINI_API_KEY` | Any role uses `gemini`. |

Only configure credentials for providers selected by the roles you use. The provider must support the configured model identifier.

### Ollama

| Environment variable | Default | Notes |
|---|---|---|
| `OLLAMA_MODEL` | `qwen3:4b` | Model used when a role selects the `ollama` provider. |
| `OLLAMA_HOST` | `http://localhost:31434` | Base URL passed to `ChatOllama`. |
| `OLLAMA_TIMEOUT` | `300` | Declared in settings; the current `get_llm()` factory does not pass this value into the `ChatOllama` constructor. Do not assume it changes request timeout behavior without verifying the integration. |

## 4. PostgreSQL and infrastructure

| Environment variable | Default | Required / use |
|---|---|---|
| `POSTGRES_DATABASE_URL` | None | Required SQLAlchemy connection URL for application persistence. |
| `PROMETHEUS_URL` | `http://localhost:9090` | Declared infrastructure setting. Prometheus specialist tools are obtained through Grafana MCP in the current integration; this URL is not used by that integration. |
| `LOKI_URL` | `http://localhost:3100` | Declared infrastructure setting. Loki specialist tools are obtained through Grafana MCP in the current integration; this URL is not used by that integration. |
| `KUBERNETES_CONTEXT` | None | Optional declared Kubernetes context setting. The current Kubernetes MCP client connects using `KUBERNETES_MCP_URL`; this setting is not used by that client. |

### Grafana MCP

| Environment variable | Default | Required / use |
|---|---|---|
| `GRAFANA_MCP_URL` | `http://localhost:30081/mcp` | Grafana MCP endpoint. The localhost address is used for host-based development with port-forwarding. |
| `GRAFANA_MCP_SERVER_TOKEN` | None | Required authentication token for Grafana MCP. |
| `PROMETHEUS_DATASOURCE_UID` | None | Required configured Prometheus datasource UID. |
| `LOKI_DATASOURCE_UID` | None | Required configured Loki datasource UID. |

The datasource UIDs must match the data sources configured in Grafana.

The Kubernetes deployment overrides `GRAFANA_MCP_URL` with:

`http://grafana-mcp.monitoring.svc.cluster.local:8000/mcp`

### Kubernetes MCP

| Environment variable | Default | Required / use |
|---|---|---|
| `KUBERNETES_MCP_URL` | `http://localhost:30082/mcp` | Kubernetes MCP endpoint. The localhost address is used for host-based development with port-forwarding. |

The Kubernetes deployment overrides `KUBERNETES_MCP_URL` with:

`http://k8s-mcp-server.monitoring.svc.cluster.local:8080/mcp`

The Kubernetes MCP server must itself have the required connection and read permissions for the target cluster.

## 5. Alertmanager webhook

| Environment variable | Default | Required / use |
|---|---|---|
| `ALERTMANAGER_WEBHOOK_TOKEN` | None | Required shared Bearer token accepted by `POST /api/v1/alerts`. |

The same secret must be configured on Alertmanager's webhook client. See [Alertmanager integration](alertmanager-integration.md).

## 6. Security scanning

| Environment variable | Default in `Settings` | Notes |
|---|---:|---|
| `SECURITY_SCANNING_ENABLED` | `false` | Enables tool-result secret scanning and output scanning/redaction. |

The checked-in `.env.example` sets this value to `true`, so an environment copied from that file will enable scanning unless overridden. The application default when no value is supplied is `false`.

Tool-result scanning applies to MCP and specialist `ToolMessage` results. It does not scan the incoming Alertmanager webhook payload or coordinator-to-specialist prompts. Output scanning is conditional on this setting; output structure validation and sanitization remain part of normal report processing.

See [Security model](security-model.md) for the exact scanning paths and limitations.

## 7. Telegram notifications

| Environment variable | Default | Required / use |
|---|---|---|
| `TELEGRAM_ENABLED` | `false` | Enables Telegram bot startup and notification delivery. |
| `TELEGRAM_BOT_TOKEN` | None | Required when Telegram is enabled. |
| `TELEGRAM_ALLOWED_USER_ID` | None | Required recipient restriction when Telegram is enabled. |

The current Kubernetes ConfigMap sets `TELEGRAM_ENABLED=true`, so Telegram notifications are enabled in the deployed application. The `.env.example` keeps Telegram disabled by default; set it to `true` when using Telegram in a local environment.

When an investigation completes, a notification record is created in PostgreSQL. If Telegram is disabled, the dispatcher does not claim pending notification records, and the Telegram bot is not started. Pending notifications remain persisted and can be delivered after Telegram is enabled.

## 8. LangSmith tracing

| Environment variable | Default | Required / use |
|---|---|---|
| `LANGSMITH_API_KEY` | None | Optional tracing credential. |
| `LANGSMITH_TRACING` | `false` | Enables/disables tracing. |
| `LANGSMITH_ENDPOINT` | None | Optional LangSmith API endpoint. |

The application copies these settings into the corresponding LangSmith environment variables during settings initialization. Review the data-handling implications before enabling tracing in an environment with sensitive operational data.

## 9. Evaluation judge

| Environment variable | Default | Required / use |
|---|---|---|
| `EVAL_JUDGE_API_KEY` | None | Required for the configured evaluation judge. |
| `EVAL_JUDGE_MODEL` | None | Required model identifier for the judge. |

The current judge factory uses Cohere. These settings are not required for deterministic-only evaluation.

## 10. Example configuration checklist

Before starting the application, verify the effective values for:

- `POSTGRES_DATABASE_URL`
- `ALERTMANAGER_WEBHOOK_TOKEN`
- `GRAFANA_MCP_URL`
- `GRAFANA_MCP_SERVER_TOKEN`
- `PROMETHEUS_DATASOURCE_UID`
- `LOKI_DATASOURCE_UID`
- `KUBERNETES_MCP_URL`
- Provider API keys required by the selected role providers
- `TELEGRAM_ENABLED`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_ID` when Telegram is used
- `SECURITY_SCANNING_ENABLED`

A value in `.env.example` may be a placeholder rather than a usable credential. Replace all placeholders before running the service.