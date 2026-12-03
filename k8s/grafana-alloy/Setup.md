## Grafana Alloy – Configuration Decisions

Grafana Alloy is deployed to collect Kubernetes container logs and cluster Events and forward them to Loki.

The configuration deliberately favors a lightweight, restricted, and maintainable deployment over a more complex production-oriented setup. The choices below reflect the requirements and resource constraints of the local Docker Desktop Kubernetes cluster.

### 1. Deployment instead of DaemonSet

Alloy runs as a single-replica Deployment.

A DaemonSet would run one Alloy instance on every Kubernetes node. That is useful when agents need direct access to each node's local log files.

However, this setup collects container logs through the Kubernetes API using `loki.source.kubernetes`. It does not require an Alloy agent on every node.

A single Deployment therefore provides the required cluster-wide collection while avoiding:

- Multiple Alloy instances consuming resources.
- Unnecessary per-node configuration.
- Additional operational complexity.

The trade-off is that Alloy is a single point of collection. This is acceptable for the current single-node development environment, but a highly available or multi-node production deployment would require reconsidering the architecture.

### 2. Kubernetes API-based log collection

Container logs are collected using `loki.source.kubernetes` rather than mounting host log directories.

This choice avoids direct access to the host filesystem and eliminates the need for host log directory mounts.

It also allows Alloy to run with a restricted container security context instead of requiring additional host-level access.

The `varlog` and `dockercontainers` mounts are disabled because the current configuration does not read logs from those host paths.

The trade-off is that log collection depends on Kubernetes API availability and the permissions granted to Alloy.

### 3. Kubernetes discovery

The configuration defines discovery components for:

- Pods
- Nodes
- Services
- Endpoints
- EndpointSlices
- Ingresses

This provides Kubernetes discovery capabilities without introducing additional monitoring agents.

Pod discovery is currently used by the logging pipeline. The other discovery components are retained to support the configured discovery scope and potential future integrations; they do not independently collect logs.

### 4. Metadata and relabeling

The pod log pipeline attaches the following labels:

- `namespace`
- `pod`
- `container`
- `app`
- `job`

Both the legacy `app` label and the standard `app.kubernetes.io/name` label are supported.

The standard Kubernetes application label takes precedence when both are present.

This provides consistent labels for querying and correlating logs in Grafana, even when workloads use different labeling conventions.

### 5. Kubernetes Events

Kubernetes Events are collected using `loki.source.kubernetes_events`.

This is important because not every operational problem produces useful application logs.

Events provide additional context for situations such as:

- ImagePullBackOff.
- Failed scheduling.
- Container restarts.
- Pod lifecycle problems.

Events are forwarded to Loki with a dedicated `kubernetes_cluster_events=job` label, keeping them distinguishable from container logs.

### 6. Single Loki destination

All collected logs and Events are forwarded to the existing Loki service:

`http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/push`

There is no need for an additional logging backend or intermediary service. Alloy handles collection and forwarding, while Loki handles storage and querying.

The static `cluster=docker-desktop` label identifies the source cluster and makes filtering straightforward.

### 7. Resource limits

The resource configuration is intentionally modest:

| Resource | Request | Limit |
|---|---:|---:|
| CPU | 50m | Not set |
| Memory | 128Mi | 512Mi |

The requests are sufficient as an initial reservation for this lightweight collection workload.

A memory limit prevents Alloy from consuming an uncontrolled amount of memory. A CPU limit is intentionally omitted to avoid unnecessary CPU throttling during collection bursts.

These values can be adjusted based on actual workload and resource consumption.

### 8. Restricted RBAC

Alloy uses a dedicated ServiceAccount and a ClusterRole with only the permissions required for discovery and collection.

The granted verbs are exclusively:

- `get`
- `list`
- `watch`

The permissions cover the required Pods, pod logs, Namespaces, Events, Nodes, Services, Endpoints, EndpointSlices, and Ingresses.

No write permissions are granted. The role also does not grant access to Secrets or ConfigMaps.

Cluster-wide scope is necessary because Alloy collects information across namespaces. Using a dedicated ServiceAccount ensures that these permissions are assigned specifically to Alloy rather than a general-purpose account.

The ServiceAccount token is automatically mounted because Alloy needs Kubernetes API authentication. Disabling token automounting would prevent the current Kubernetes discovery and collection components from authenticating unless an alternative authentication mechanism were configured.

### 9. Container security hardening

The main Alloy container runs with the following restrictions:

- `allowPrivilegeEscalation: false`
- All Linux capabilities dropped.
- `readOnlyRootFilesystem: true`
- `runAsNonRoot: true`
- Dedicated non-root UID/GID `473`.
- `seccompProfile: RuntimeDefault`

These settings reduce the privileges available to the Alloy process and limit filesystem modifications.

The config-reloader sidecar also uses a restricted security context, including non-root execution, dropped capabilities, disabled privilege escalation, a read-only root filesystem, and the RuntimeDefault seccomp profile.

### 10. Writable storage without a writable root filesystem

Alloy uses `/tmp/alloy` as its storage path.

Because the root filesystem is read-only, this directory is mounted from a dedicated `emptyDir` volume.

The pod uses `fsGroup: 473` to provide the required group access to the mounted storage.

This preserves Alloy's ability to write its internal state without making the container's root filesystem writable.

An `emptyDir` is sufficient for the current environment because persistent Alloy state is not a requirement. The volume is recreated when the pod is replaced.

### Note

This configuration targets a local development cluster, not a highly available production environment. Its single-replica architecture and ephemeral storage are intentional trade-offs rather than production availability guarantees.