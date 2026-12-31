# Cluster Setup

This document describes the Kubernetes environment defined in [`k8s/`](../k8s/): what runs in it, how it differs from the upstream projects it is built from, how to deploy it, and how to verify it.

The manifests target a **single-node Docker Desktop Kubernetes cluster**. They are not a production topology. The reasoning is recorded in [ADR-0004](decisions/0004-local-docker-desktop-cluster-profile.md), and the resulting limits are listed in [Limitations](limitations.md).

The DevOps Agent application runs inside the cluster in the `devops-agent` namespace. The observability stack, PostgreSQL and MCP servers run in the `monitoring` namespace. Application configuration is documented in [Configuration](configuration.md).

## 1. Topology

```mermaid
flowchart LR
    subgraph K8S["Docker Desktop Kubernetes"]
        subgraph MONITORING["Namespace: monitoring"]
            PODS["Workload pods"] --> ALLOY["Alloy"]
            ALLOY -->|"logs and events"| LOKI["Loki"]
            GRAF["Grafana"] -->|"queries"| PROM["Prometheus"]
            GRAF -->|"queries"| LOKI
            PROM -->|"alerts"| AM["Alertmanager"]
            LOKI -->|"ruler alerts"| AM
            GMCP["Grafana MCP<br/>ClusterIP :8000"] --> GRAF
            KMCP["Kubernetes MCP<br/>ClusterIP :8080"] --> API["Kubernetes API"]
            PG[("PostgreSQL")]
        end

        subgraph DEVOPS["Namespace: devops-agent"]
            APP["DevOps Agent<br/>FastAPI :8888"]
        end
    end

    AM -->|"webhook, severity=critical"| APP
    APP -->|"MCP"| GMCP
    APP -->|"MCP"| KMCP
    APP -->|"SQL"| PG
```

Data paths:

- **Logs:** Alloy reads container logs through the Kubernetes API and forwards them, with Kubernetes Events, to Loki.
- **Metrics:** Prometheus scrapes the cluster through the kube-prometheus ServiceMonitors.
- **Alerts:** Prometheus and the Loki ruler send alerts to Alertmanager. Alertmanager forwards `severity = critical` alerts to the application Service at `http://devops-agent.devops-agent.svc.cluster.local:8888/api/v1/alerts`.
- **Investigation:** The application reaches Prometheus and Loki only through the Grafana MCP server, and reaches the Kubernetes API only through the Kubernetes MCP server.
- **Database:** The application connects to PostgreSQL through its Kubernetes Service in the `monitoring` namespace.

## 2. Components

Versions are taken from the `app.kubernetes.io/version` labels, Helm chart labels and image tags in the manifests.

| Component | Version | Origin | Exposure |
| --- | --- | --- | --- |
| Prometheus | 3.15.0 | kube-prometheus | ClusterIP |
| Alertmanager | 0.34.1 | kube-prometheus | ClusterIP |
| Grafana | 13.2.4 | kube-prometheus | ClusterIP |
| Prometheus Operator | 0.94.1 | kube-prometheus | ClusterIP |
| kube-state-metrics | 2.20.0 | kube-prometheus | ClusterIP |
| node-exporter | 1.12.1 | kube-prometheus | ClusterIP |
| Loki | 3.7.10 (chart `loki-21.3.1`) | Helm chart | ClusterIP |
| Alloy | v1.22.0 (chart `alloy-1.16.0`) | Helm chart | ClusterIP |
| Grafana MCP server | `grafana/mcp-grafana:2.0.2` | Plain manifest | ClusterIP, port 8000 |
| Kubernetes MCP server | `quay.io/containers/kubernetes_mcp_server:v0.2.0` | Plain manifest | ClusterIP, port 8080 |
| PostgreSQL | `postgres:17.11-bookworm` | Plain manifest (StatefulSet, 1 GiB PVC) | ClusterIP |
| Ollama | `ollama/ollama:0.40.16` (chart `ollama-1.96.0`) | Helm chart | ClusterIP |
| DevOps Agent | `devops-agent:0.1.0` | Plain manifest | ClusterIP, port 8888 |

Ollama is deployed but is not used by the default model providers.

### Network access from the host

| Service | How the host reaches it |
| --- | --- |
| Grafana MCP server | ClusterIP only. Use `kubectl port-forward -n monitoring svc/grafana-mcp 30081:8000`, then access `http://localhost:30081/mcp`. Health endpoint `/healthz` is on container port 8081. |
| Kubernetes MCP server | ClusterIP only. Use `kubectl port-forward -n monitoring svc/k8s-mcp-server 30082:8080`, then access `http://localhost:30082/mcp`. |
| PostgreSQL | ClusterIP only. For host-side access, forward the port: `kubectl port-forward -n monitoring svc/postgres 5432:5432`. Confirm the service name with `kubectl get svc -n monitoring`. The in-cluster application connects through `postgres.monitoring.svc.cluster.local:5432`. |
| Grafana, Prometheus, Alertmanager, Loki | ClusterIP only. Use `kubectl port-forward` when you need the UI or API. |
| Ollama | ClusterIP only. The default `OLLAMA_HOST` is `http://localhost:31434`, which requires a port-forward to container port 11434. |
| DevOps Agent | ClusterIP only. It is reached inside the cluster through `devops-agent.devops-agent.svc.cluster.local:8888`. |

Alertmanager reaches the application through its Kubernetes Service. The application no longer runs on the host and does not use `host.docker.internal`.

## 3. Prerequisites

- Docker Desktop with Kubernetes enabled (single node, `hostpath` storage class).
- `kubectl`. Kustomize support is built in (`kubectl apply -k`).
- Helm, only when regenerating the Helm-based manifests.
- A token generator for the shared secrets in section 4.

## 4. Secrets to create manually

Create these before the workloads that mount them. Pods that reference a missing Secret volume stay in `ContainerCreating`.

| Secret | Namespace | Keys | Used by |
| --- | --- | --- | --- |
| `devops-agent-webhook` | `monitoring` | `token` | Alertmanager. Mounted at `/etc/alertmanager/secrets/devops-agent-webhook/token` and sent as the bearer token to the webhook. Must equal `ALERTMANAGER_WEBHOOK_TOKEN` in the application environment. |
| `grafana-mcp-credentials` | `monitoring` | `MCP_GRAFANA_SERVER_TOKEN`, `GRAFANA_SERVICE_ACCOUNT_TOKEN` | Grafana MCP server. `MCP_GRAFANA_SERVER_TOKEN` authenticates clients and must equal `GRAFANA_MCP_SERVER_TOKEN` in the application environment. `GRAFANA_SERVICE_ACCOUNT_TOKEN` is the token of a Grafana service account used to query the data sources. |
| `postgres-secret` | `monitoring` | `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | PostgreSQL. Defined in `k8s/database/postgres.yaml` with development values (`dev_user`, `dev_password`, `dev_db`). Change them for anything other than local development. |
| `devops-agent-env` | `devops-agent` | Application environment variables; see `k8s/devops-agent/secret.example.yaml` | DevOps Agent. Includes the PostgreSQL connection URL, webhook token, Grafana MCP token, Telegram credentials and model-provider API keys. The optional LangSmith API key is also documented in the example. |

Example commands for the two manually created monitoring secrets (substitute your own values):

```bash
kubectl create secret generic devops-agent-webhook \
  --namespace monitoring \
  --from-literal=token='<webhook-token>'

kubectl create secret generic grafana-mcp-credentials \
  --namespace monitoring \
  --from-literal=MCP_GRAFANA_SERVER_TOKEN='<mcp-server-token>' \
  --from-literal=GRAFANA_SERVICE_ACCOUNT_TOKEN='<grafana-service-account-token>'
```

Create the application Secret in the `devops-agent` namespace. First ensure that the namespace exists, then replace the placeholder values in `k8s/devops-agent/secret.example.yaml` and apply the completed file:

```bash
kubectl create namespace devops-agent \
  --dry-run=client -o yaml | kubectl apply -f -

# Replace all placeholder values before applying the example.
kubectl apply -f k8s/devops-agent/secret.example.yaml
```

The application's `POSTGRES_DATABASE_URL` must use the in-cluster PostgreSQL Service address `postgres.monitoring.svc.cluster.local:5432`, not `localhost`.

The webhook token in the application Secret must match the `token` in `devops-agent-webhook`. The application's `GRAFANA_MCP_SERVER_TOKEN` must match `MCP_GRAFANA_SERVER_TOKEN` in `grafana-mcp-credentials`.

The Grafana service-account token can only be created after Grafana is running (section 5, step 4). Create the service account in the Grafana UI and give it access to read the Prometheus and Loki data sources.

## 5. Deployment order

1. **CRDs and namespace.**

   ```bash
   kubectl apply --server-side -f k8s/kube-prometheus/manifests/setup
   kubectl wait --for condition=Established --all CustomResourceDefinition --namespace=monitoring
   ```

2. **Alertmanager webhook Secret** (`devops-agent-webhook`, section 4). The Alertmanager resource mounts it.

3. **kube-prometheus stack with the local patches.**

   ```bash
   kubectl apply -k k8s/kube-prometheus
   kubectl get pods -n monitoring
   ```

4. **Grafana service account and `grafana-mcp-credentials`.** Port-forward Grafana (`kubectl port-forward -n monitoring svc/grafana 3000:3000`), create the service account and token in the UI, then create the Secret from section 4.

5. **Loki and its alert rules.**

   ```bash
   kubectl apply -f k8s/grafana-loki/loki.yaml
   kubectl apply -f k8s/grafana-loki/loki-ruler-rules.yaml
   ```

6. **Alloy.**

   ```bash
   kubectl apply -f k8s/grafana-alloy/alloy.yaml
   ```

7. **PostgreSQL.**

   ```bash
   kubectl apply -f k8s/database/postgres.yaml
   ```

8. **MCP servers.**

   ```bash
   kubectl apply -f k8s/grafana-mcp-server/grafana-mcp.yaml
   kubectl apply -f k8s/k8s-mcp-server/k8s-mcp-server.yaml
   ```

9. **Optional: Ollama** (`k8s/ollama/ollama.yaml`). Not needed for the default providers.

10. **DevOps Agent application.**

    Ensure the `devops-agent` namespace and `devops-agent-env` Secret exist as described in section 4. Then apply the application manifests:

    ```bash
    kubectl apply -k k8s/devops-agent
    kubectl rollout status deployment/devops-agent -n devops-agent
    ```

    The Deployment's init container runs `alembic upgrade head` before the application container starts.

## 6. Verification

Run these after deployment. Port-forwards are started in a separate terminal.

| Check | Command | Expected result |
| --- | --- | --- |
| Monitoring pods healthy | `kubectl get pods -n monitoring` | Every pod `Running` and ready |
| DevOps Agent pod healthy | `kubectl get pods -n devops-agent` | Agent pod `Running` and ready |
| DevOps Agent Service | `kubectl get svc -n devops-agent` | Service `devops-agent` exposes port 8888 |
| DevOps Agent health | `kubectl port-forward -n devops-agent svc/devops-agent 8888:8888`, then `curl -i localhost:8888/health` | Successful HTTP response |
| Prometheus ready | `kubectl port-forward -n monitoring svc/prometheus-k8s 9090:9090`, then `curl -s localhost:9090/-/ready` | Ready response |
| Prometheus targets | `curl -s localhost:9090/api/v1/targets` | Active targets with `health: up` |
| Alertmanager ready | `kubectl port-forward -n monitoring svc/alertmanager-main 9093:9093`, then `curl -s localhost:9093/-/ready` | Ready response |
| Alertmanager routing | Alertmanager UI, Status page | Receiver `DevOpsAgent` with the in-cluster webhook URL, and a route for `severity = critical` |
| Loki ready | `kubectl port-forward -n monitoring svc/loki 3100:3100`, then `curl -s localhost:3100/ready` | `ready` |
| Logs arriving | `curl -sG localhost:3100/loki/api/v1/query_range --data-urlencode 'query={namespace="monitoring"}' --data-urlencode 'limit=5'` | Recent log entries |
| Alloy healthy | `kubectl port-forward -n monitoring deploy/alloy 12345:12345`, then `curl -s localhost:12345/-/healthy` | Healthy response |
| Grafana data sources | Grafana UI, Connections, Data sources | `prometheus` and `Loki` present |
| Grafana MCP healthy | `kubectl port-forward -n monitoring deploy/grafana-mcp 8081:8081`, then `curl -s localhost:8081/healthz` | Healthy response |
| MCP tool lists | The application lists the allowed tools at startup. If a server exposes none of the expected tools, initialization fails with an explicit error. | No tool-list error in the application log on the first investigation |
| End to end | Send a test alert as described in [Alertmanager Integration](alertmanager-integration.md) | HTTP `202`, then an investigation and a Telegram report |

The Loki endpoints need no tenant header, because `auth_enabled` is `false`.

## 7. Local changes to kube-prometheus

The files in `k8s/kube-prometheus/manifests/` are based on upstream kube-prometheus output. Local changes are applied through `k8s/kube-prometheus/kustomization.yaml` or made directly in the manifests, as indicated below.

| Change | Where | Reason |
| --- | --- | --- |
| Prometheus `replicas` set to 1 | Patch on `Prometheus/k8s`; the source manifest retains `replicas: 2` with a comment indicating the local change | Reduce resource consumption for the single-node Docker Desktop cluster. |
| Alertmanager `replicas` set to 1 | Direct edit in `alertmanager-alertmanager.yaml` (`#prev 3`); also enforced by the `Alertmanager/main` Kustomize patch | Reduce resource consumption for the single-node cluster. |
| Alertmanager mounts the `devops-agent-webhook` Secret | Direct edit in `alertmanager-alertmanager.yaml` (`secrets:`, `#prev empty`) | Provide the bearer token used to authenticate webhook requests to the application. |
| Receiver `DevOpsAgent` added; route `severity = critical` sends alerts to it (previously `Critical`) | Direct edit in `alertmanager-secret.yaml` (`ADDED`, `CHANGED` comments) | Forward critical alerts to the DevOps Assistant application. |
| Alertmanager ingress allowed from Loki pods on port 9093 | Patch on `NetworkPolicy/alertmanager-main` | Allow the Loki ruler to send alerts to Alertmanager. |
| Prometheus NetworkPolicy ingress rule for `prometheus-adapter` removed | Patch on `NetworkPolicy/prometheus-k8s` | Prometheus Adapter is not deployed, so this ingress permission is unnecessary. |
| `mountPropagation` removed from node-exporter volume mounts 0 and 1 | Patch on `DaemonSet/node-exporter` | Avoid the unsupported mount-propagation settings in Docker Desktop while preserving the existing `/sys` and `/` host mounts. |
| Grafana data sources replaced with `prometheus` and `Loki` | Patch on `Secret/grafana-datasources` | Provision both metrics and log data sources in Grafana. |
| Grafana resources increased: requests 250m CPU and 512Mi, limits 500m CPU and 1Gi | Patch on `Deployment/grafana` | Provide more resources for Grafana stability. |
| Grafana `emptyDir` replaced by PVC `grafana-pvc` (2 GiB, `hostpath`) | Patch on `Deployment/grafana`; `manifests/grafana-pvc.yaml` added | Persist Grafana data instead of losing it when the Pod is recreated. |
| `KubeSchedulerDown` and `KubeControllerManagerDown` rules removed | First rule removed from groups 7 and 8 of `PrometheusRule/kubernetes-monitoring-rules` | Avoid alerts for control-plane targets that Docker Desktop does not expose in this environment. |
| `CPUThrottlingHigh` expression replaced | Rule 7 of group 1 in `PrometheusRule/kubernetes-monitoring-rules` | cAdvisor metrics lack Kubernetes labels in this environment. The replacement joins them with `kube_pod_container_info` using container IDs to recover the namespace, pod and container labels while retaining the 25% throttling threshold. |

**Index-based patches.** Some local changes target specific entries inside upstream YAML arrays, such as NetworkPolicy ingress rules, volume mounts and Prometheus rule groups. The patches use array positions to make focused modifications without replacing entire upstream resources. This keeps the local changes small, but makes them dependent on the upstream array ordering.
The Kustomize patches target specific positions in upstream YAML arrays: `ingress/1`, node-exporter `volumeMounts/0` and `/1`, Grafana `volumes/0`, and Prometheus rule entries `groups/8/rules/0`, `groups/7/rules/0` and `groups/1/rules/7`. These positions depend on upstream array ordering. After regenerating or upgrading kube-prometheus, verify that each patch still targets the intended entry. Changes in array ordering could cause a patch to fail or modify the wrong entry.

### Alertmanager routing

The root route groups by `namespace` (`group_wait` 30s, `group_interval` 4m, `repeat_interval` 12h) and uses the `Default` receiver. Only `severity = critical` alerts go to `DevOpsAgent`. The `Default`, `Watchdog`, `Critical` and `null` receivers have no delivery configuration, so other alerts are visible only in the Alertmanager and Grafana UIs.

### Alert rules from Loki

`k8s/grafana-loki/loki-ruler-rules.yaml` (ConfigMap `loki-single-binary-rules-fake`) defines four rules:

| Alert | Severity | Sent to the agent |
| --- | --- | --- |
| `LokiServiceErrors` | warning | No |
| `LokiDependencyFailures` | warning | No |
| `LokiCriticalErrors` | critical | Yes |
| `LokiHighHTTP5xxRate` | critical | Yes |

The Loki ruler sends alerts to `http://alertmanager-main.monitoring.svc.cluster.local:9093`.

## 8. Regenerating Helm-based components

`loki.yaml`, `alloy.yaml` and `ollama.yaml` are rendered Helm charts. The chart version is stored in each file's `helm.sh/chart` label. The Loki chart is the Grafana community chart.

| Component | Chart | Values file | Rendered file |
| --- | --- | --- | --- |
| Loki | `loki-21.3.1` | `grafana-loki/loki-values.yaml` | `grafana-loki/loki.yaml` |
| Alloy | `alloy-1.16.0` | `grafana-alloy/alloy-values.yaml` | `grafana-alloy/alloy.yaml` |
| Ollama | `ollama-1.96.0` | `ollama/ollama-values.yaml` | `ollama/ollama.yaml` |

**Local adjustments.** The Helm-rendered manifests were reviewed and adjusted for this project's requirements. Unnecessary chart components were excluded rather than deployed. For example, optional components such as Mimir are not needed in the current setup.

The committed manifests and values files represent the intended deployment. Re-rendering the charts may produce additional resources or differences from the committed files. Review the generated output before replacing the existing manifests.

## 9. Data retention

| Store | Retention | Consequence |
| --- | --- | --- |
| Loki | 24 hours (`retention_period: 24h`, Compactor retention enabled) | Logs older than a day are eligible for deletion. The Compactor removes expired data asynchronously, so late investigations may find no logs. |
| Prometheus | Not explicitly configured in the manifests | The effective value is the Prometheus Operator default. Check it with `kubectl get prometheus k8s -n monitoring -o jsonpath='{.spec.retention}'`; an empty result means the default applies. |
| PostgreSQL | No cleanup job | Investigations, reports, notifications and LangGraph checkpoints are kept indefinitely. See [Limitations](limitations.md). |

### Storage configuration

- **Loki:** Single-binary deployment with a 3 GiB PVC (`storage-loki-0`), `hostpath` storage class and filesystem backend.
- **Prometheus:** No persistent volume claim is configured. The Prometheus Operator uses `emptyDir` by default, so TSDB data does not survive Pod recreation.
- **Capacity:** Monitor storage usage and available bytes. Loki does not automatically delete data based on free disk space; its Compactor applies the configured retention policy.

## 10. Operational notes

- **Application deployment.** The application Deployment is in the `devops-agent` namespace and uses the `devops-agent` ClusterIP Service on port 8888. It currently has one replica and uses the `Recreate` strategy.
- **Database migrations.** The application Deployment has an init container that runs `alembic upgrade head` before the application container starts. The migration and application containers use the same `devops-agent:0.1.0` image.
- **Application image.** Both application containers use `imagePullPolicy: IfNotPresent`. The image referenced by the manifest must therefore be available to the Docker Desktop Kubernetes node.
- **Application configuration.** The Deployment imports `devops-agent-config` first and `devops-agent-env` second. When the same environment variable appears in both, the value from the Secret takes precedence.
- **Configuration changes.** Updating a ConfigMap or Secret does not update environment variables in an already running container. Restart the Deployment after changing application environment values.
- **Application NetworkPolicy.** Ingress to the application is allowed from Alertmanager pods in the `monitoring` namespace on TCP port 8888. Egress permits DNS, PostgreSQL on port 5432, Grafana MCP on port 8000, Kubernetes MCP on port 8080, and external HTTPS on port 443.
- **Health probes.** The application `/health` endpoint is used by the startup, readiness and liveness probes. It confirms that the application responds; it does not check the availability of PostgreSQL or MCP dependencies.
- **MCP allowed hosts.** The Grafana MCP server starts with `--allowed-hosts` listing `localhost:30081`, `127.0.0.1:30081`, `grafana-mcp.monitoring.svc:8000` and the fully qualified service name. The localhost entries are used for access through port-forwarding. Changing the port-forward address or the service name requires updating the corresponding allowed-host entry.
- **MCP server access control.** The Grafana MCP server requires a shared bearer token (`MCP_GRAFANA_SERVER_TOKEN`) over plain HTTP. The Kubernetes MCP server has no authentication configured. Both Services are ClusterIP and are not exposed through NodePorts.
- **Read-only access.** The Grafana MCP server starts with `--disable-write` and enables only the `search`, `datasource`, `prometheus` and `loki` tools. The Kubernetes MCP server runs with `read_only = true`, the `core` toolset, and denies `Secret` and `ConfigMap` resources. Its ClusterRole `k8s-mcp-server-readonly` grants no Secret or ConfigMap access either.
- **Alloy permissions.** Alloy has read-only (`get`, `list`, `watch`) access to the resources it discovers and no access to Secrets or ConfigMaps.
- **Development credentials.** `k8s/database/postgres.yaml` contains development credentials.

## 11. Moving to a real cluster

Treat the following as changes to make, not as a complete production guide:

- Run Prometheus, Alertmanager, Loki and PostgreSQL with appropriate replication..
- Replace `hostpath` storage with a real storage class, and Loki filesystem storage with object storage.
- Set explicit retention for Loki and Prometheus.
- Put authentication and TLS in front of both MCP servers (an OIDC-based token is one option).
- Remove the Docker Desktop patches (node-exporter `mountPropagation`, control-plane alert removal, `CPUThrottlingHigh` rewrite) and re-evaluate the other patches.
- Replace the development database credentials and manage secrets outside the repository.
- Replace the current single-replica application deployment with a multi-replica-safe design before scaling the agent.
- Add backup and recovery mechanisms when needed, including storage versioning, replication, deletion protection and tested restore procedures.

## 12. Troubleshooting

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Alertmanager pod stays in `ContainerCreating` | Secret `devops-agent-webhook` does not exist | Create it (section 4) |
| Alerts reach Alertmanager but not the application | Wrong Service URL, port or token | Check that the receiver URL is `http://devops-agent.devops-agent.svc.cluster.local:8888/api/v1/alerts` and that the Secret value equals `ALERTMANAGER_WEBHOOK_TOKEN`. The webhook returns `401` for a wrong or missing token. |
| No logs in Loki or Grafana | Alloy cannot reach Loki or lacks permissions | Check the Alloy logs and the push URL `http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/push` |
| Logs for an older incident are missing | Loki retention is 24 hours | Expected behavior (section 9) |
| Grafana MCP server rejects requests after a port or name change | `--allowed-hosts` does not include the new address | Update the argument in `grafana-mcp.yaml` |
| Application cannot connect to the database | PostgreSQL is unavailable, the Service address is wrong, or the application NetworkPolicy blocks the connection | Check PostgreSQL pod and Service status in `monitoring`, confirm the application uses `postgres.monitoring.svc.cluster.local:5432`, and inspect the application NetworkPolicy. |
| Application migration init container fails | Database is unavailable, the connection URL is wrong, or a migration fails | Inspect the pod events and the init container logs. |
| Application reports no expected MCP tools | The server is reachable but exposes none of the allowed tools | Check the MCP server version and the tool allowlists |

## Related documents

- [Architecture](architecture.md)
- [Alertmanager Integration](alertmanager-integration.md)
- [Operations Runbook](operations-runbook.md)
- [Security Model](security-model.md)
- [Limitations](limitations.md)