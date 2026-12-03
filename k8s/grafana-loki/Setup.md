#### Loki Helm Deployment Decisions

Loki is deployed using the Grafana Community Helm chart (`21.3.1`) in **Monolithic mode**, with one single-binary replica.

This is a deliberate architectural choice for the project's local Docker Desktop Kubernetes environment. The objective is to provide the log aggregation and querying capabilities required by the DevOps troubleshooting agent without deploying the additional services, replicas, and infrastructure associated with a distributed Loki architecture.

The configuration retains Loki's core functionality:
- Log ingestion.
- Log querying through LogQL.
- Filesystem-backed storage.
- Index management using TSDB.
- Log retention and compaction.
- Metrics exposed to Prometheus.

Optional components that are not currently required are disabled to reduce resource consumption and operational complexity.

##### 1. Deployment architecture

| Configuration | Decision and rationale |
|---|---|
| `deploymentMode: Monolithic` | Runs Loki as a single-binary deployment. A distributed architecture would introduce multiple services and additional operational overhead without a current need for horizontal scaling. |
| `singleBinary.enabled: true` | Selects the single-binary deployment. |
| `singleBinary.replicas: 1` | One Loki instance is sufficient for the current development workload. High availability is not a requirement for this local environment. |
| `singleBinary.sidecar: false` | Avoids an additional sidecar container when it is not needed. |

##### 2. Storage and retention

| Configuration | Decision and rationale |
|---|---|
| `singleBinary.persistence.enabled: true` | Persistent storage prevents log data from being lost when the Loki pod is recreated. |
| `size: 3Gi` | A deliberately limited storage allocation to control local disk consumption. |
| `storageClass: hostpath` | Uses the local Kubernetes storage class available in Docker Desktop. This is appropriate for development, not a production storage strategy. |
| `whenDeleted: Retain` | Prevents automatic deletion of the persistent volume when the StatefulSet is deleted. |
| `whenScaled: Retain` | Retains the persistent volume when the StatefulSet is scaled down. |
| `loki.storage.type: filesystem` | Uses local filesystem storage instead of introducing an external object-storage service. |
| `store: tsdb`, `schema: v13` | Uses Loki's TSDB index format with schema v13. |
| `replication_factor: 1` | Matches the single-instance deployment. There is no second Loki replica for data replication. |
| `retention_period: 24h` | Retains logs for one day to limit storage consumption in the local environment. |
| `loki.compactor.retention_enabled: true` | Keeps the internal compactor enabled because it is responsible for applying retention and managing compaction. |

##### 3. Disabled optional components

| Configuration | Why it is disabled |
|---|---|
| `gateway.enabled: false` | No separate gateway is required. Internal applications and the agent can access Loki through its Kubernetes ClusterIP service. |
| `lokiCanary.enabled: false` | The synthetic log-writing and verification component is not required for the current development setup. |
| `chunksCache.enabled: false` | Avoids an additional chunk-cache workload and its memory consumption. |
| `resultsCache.enabled: false` | Avoids an additional query-results cache workload. This trades potential query performance for a smaller resource footprint. |
| `memcached.enabled: false` | Prevents deployment of Memcached because the optional cache services are disabled. |
| `test.enabled: false` | Omits the Helm