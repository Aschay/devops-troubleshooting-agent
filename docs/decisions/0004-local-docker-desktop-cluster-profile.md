# ADR-0004: Local single-node Kubernetes profile for the observability stack

- **Status:** Accepted (current architecture)
- **Date:** 2026-12-26

## Context

The agent investigates alerts by querying metrics, logs and Kubernetes resources through MCP servers. It needs a Prometheus and Alertmanager stack for metrics and alerting, Loki for logs, and read-only access to the Kubernetes API.

The project is developed and run on a single machine with Docker Desktop Kubernetes. A production-style topology (replicated components, object storage, per-node log collectors, long retention) would add operational overhead and resource consumption without a current need for scale or availability.

The application itself runs on the host rather than in the cluster.

## Decision

Run the stack as a deliberately small, single-node profile.

1. **One namespace, host-based application.** All components run in the `monitoring` namespace. Alertmanager reaches the application through `host.docker.internal:8888`. The two MCP servers are exposed as NodePorts (30081 and 30082) so that the host application can reach them. The Grafana MCP manifest records the intention to return that service to ClusterIP.

2. **Patch upstream kube-prometheus instead of forking it.** The upstream manifests are kept and changed through `kustomization.yaml`:
   - single replicas for Prometheus and Alertmanager;
   - Docker Desktop compatibility (node-exporter `mountPropagation`, control-plane "Down" alerts, `CPUThrottlingHigh` expression);
   - Grafana persistence, more resources and a Loki data source;
   - network access from the Loki ruler to Alertmanager;
   - removal of the `prometheus-adapter` ingress rule, because `prometheus-adapter` is not deployed.

   Two files are edited directly: the Alertmanager resource (secret mount) and the Alertmanager configuration (webhook receiver and critical route). The full list is in [Cluster Setup](../cluster-setup.md).

3. **Loki in monolithic mode.** The Grafana community Helm chart (`loki-21.3.1`) is deployed as one single-binary replica with filesystem storage, TSDB index and schema `v13`, replication factor 1, and a 3 GiB `hostpath` volume. Retention is 24 hours, applied by the compactor. The gateway, the canary and the chunk and result caches are disabled to save resources; the agent reaches Loki through its ClusterIP service. A distributed deployment was rejected because it adds services and operations without a current need for horizontal scaling.

4. **Alloy as a single Deployment using the Kubernetes API.** Alloy (`alloy-1.16.0`) runs as one replica instead of a per-node DaemonSet:
   - container logs are collected with `loki.source.kubernetes` through the Kubernetes API, so no host log directories are mounted (the `varlog` and `dockercontainers` mounts are disabled);
   - Kubernetes Events are collected with `loki.source.kubernetes_events` and carry the label `kubernetes_cluster_events="job"`, which separates them from container logs. Events matter because some failures, such as image pull errors or scheduling failures, produce no application log;
   - pod logs get the labels `namespace`, `pod`, `container`, `app` and `job`, and every entry gets `cluster="docker-desktop"`;
   - everything is pushed to the single Loki endpoint `http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/push`;
   - resources are modest: a CPU request of 50m, a memory request of 128Mi and a memory limit of 512Mi, with no CPU limit so that collection bursts are not throttled;
   - the ClusterRole grants only `get`, `list` and `watch`, and no access to Secrets or ConfigMaps.

5. **Read-only investigation access.** The Grafana MCP server runs with `--disable-write` and only the `search`, `datasource`, `prometheus` and `loki` tools. The Kubernetes MCP server runs with `read_only = true`, the `core` toolset, and explicit denial of `Secret` and `ConfigMap` resources. Its ClusterRole grants only `get`, `list` and `watch` (and `get` on pod logs).

## Consequences

### Positive

- The whole environment runs on one developer machine and can be rebuilt from the repository.
- Upstream kube-prometheus updates stay possible, because the changes are patches plus two marked file edits.
- The agent can observe metrics, logs, events and Kubernetes resources, but cannot change anything or read Secrets and ConfigMaps.

### Trade-offs and constraints

- **No high availability.** Prometheus, Alertmanager, Loki, Alloy and PostgreSQL each run as a single replica, and Alloy is a single point of log collection.
- **Local storage only.** `hostpath` volumes have no replication or backup.
- **Short log retention.** Loki keeps 24 hours of logs, so investigations of older incidents have no logs. Log collection also depends on the Kubernetes API and the permissions granted to Alloy.
- **Fragile patches.** Several kustomize patches address array positions. After a kube-prometheus upgrade they must be re-checked, because a position can point to a different element without raising an error.
- **Reduced alert coverage.** Control-plane "Down" alerts are removed, and `CPUThrottlingHigh` uses a rewritten expression.
- **Limited access control.** The Kubernetes MCP server has no authentication, and the Grafana MCP server uses a shared bearer token over plain HTTP. Both are exposed through NodePorts. Both are acceptable only for local development.
- **Environment coupling.** The setup depends on Docker Desktop behavior (`host.docker.internal`, the `hostpath` storage class, `localhost` NodePort access).
- **Development credentials.** PostgreSQL uses development credentials stored in the repository.

### Moving to a real cluster

At minimum, add replication and backups, real storage and object storage for Loki, explicit retention, authentication and TLS for both MCP servers, removal of the Docker Desktop patches, managed secrets, and an in-cluster deployment of the application. See "Moving to a real cluster" in [Cluster Setup](../cluster-setup.md).

## Implementation references

- `k8s/kube-prometheus/kustomization.yaml`
- `k8s/kube-prometheus/manifests/alertmanager-alertmanager.yaml`
- `k8s/kube-prometheus/manifests/alertmanager-secret.yaml`
- `k8s/grafana-loki/loki-values.yaml`
- `k8s/grafana-loki/loki-ruler-rules.yaml`
- `k8s/grafana-alloy/alloy-values.yaml`
- `k8s/grafana-mcp-server/grafana-mcp.yaml`
- `k8s/k8s-mcp-server/k8s-mcp-server.yaml`
