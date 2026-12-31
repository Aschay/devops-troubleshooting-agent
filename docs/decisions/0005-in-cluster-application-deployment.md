# ADR-0005: In-cluster DevOps Assistant application deployment

- **Status:** Accepted (current deployment architecture)
- **Date:** 2026-12-31

## Context

The original local Kubernetes profile ran the DevOps Assistant application on the host machine.

Alertmanager reached the application through the Docker Desktop host address. The application reached PostgreSQL through a port-forward and accessed MCP servers through NodePorts.

This arrangement required host-specific networking and did not represent the application as a Kubernetes workload.

The repository now contains a dedicated application Deployment, Service, ConfigMap, Secret template and NetworkPolicy in `k8s/devops-agent/`.

The observability stack, PostgreSQL and MCP servers remain in the `monitoring` namespace.

## Decision

Deploy the application inside Kubernetes in a dedicated `devops-agent` namespace.

### Namespace separation

The application runs in:

```text
devops-agent
```

The monitoring and integration services remain in:

```text
monitoring
```

The application reaches those services using Kubernetes DNS.

### Internal service access

The application uses:

- PostgreSQL: `postgres.monitoring.svc.cluster.local:5432`
- Grafana MCP: `grafana-mcp.monitoring.svc.cluster.local:8000`
- Kubernetes MCP: `k8s-mcp-server.monitoring.svc.cluster.local:8080`

Alertmanager reaches the application through:

```text
devops-agent.devops-agent.svc.cluster.local:8888
```

The application Service is ClusterIP.

### Configuration and secrets

Non-secret settings are supplied by the `devops-agent-config` ConfigMap.

Credentials are supplied by the `devops-agent-env` Secret.

The Deployment imports the ConfigMap before the Secret. If the same environment variable exists in both resources, the later Secret value takes precedence.

The Secret is not included in the Kustomize resources. It is created separately from the checked-in example template.

### Database migrations

The Deployment uses an init container to run:

```bash
alembic upgrade head
```

The init container and main application container use the same Docker image version.

This ensures that database migrations execute using the application environment packaged in the image.

### Single-process deployment

The Deployment uses:

- One replica.
- `Recreate` strategy.
- One Uvicorn worker.
- In-process investigation execution.
- In-process startup recovery.
- An in-process notification dispatcher.

The current design does not implement distributed investigation ownership. Running multiple independent application replicas is therefore not an approved scaling strategy.

### Network policy

The application NetworkPolicy permits ingress from Alertmanager Pods in the `monitoring` namespace on TCP port 8888.

Application egress is permitted to:

- Cluster DNS.
- PostgreSQL.
- Grafana MCP.
- Kubernetes MCP.
- External HTTPS endpoints.

External HTTPS egress is broad and is not an endpoint-specific allowlist.

## Consequences

### Positive

- Alertmanager communicates with the application through stable Kubernetes Service DNS.
- The application reaches PostgreSQL and MCP services without host port-forwarding.
- Application configuration and credentials are represented as Kubernetes resources.
- The application Deployment and its NetworkPolicy are maintained together.
- Database migrations run before the application container starts.
- The application can be restarted and inspected using Kubernetes workload operations.

### Trade-offs and constraints

- The deployment remains a single-replica, single-process architecture.
- Startup recovery runs before the application begins accepting requests.
- The current health endpoint does not verify dependency health.
- The local image must be accessible to the Docker Desktop Kubernetes runtime.
- The application Secret must be created separately.
- The NetworkPolicy allows broad external HTTPS egress.
- Docker Desktop-specific storage and observability-stack constraints remain.
- The current architecture does not provide distributed investigation leases, ownership heartbeats or fencing for multiple application replicas.

## Alternatives considered

### Continue running the application on the host

This was the original local development model. It was retained as a historical decision in ADR-0004, but the current application is deployed inside Kubernetes.

### Expose the application using a NodePort

This would provide host access but is unnecessary for the in-cluster Alertmanager integration. The application uses an internal ClusterIP Service.

### Deploy multiple application replicas

This was not selected because investigation ownership and startup recovery are not coordinated across replicas.

Horizontal scaling requires a separate design and validation effort.

## Implementation references

- `k8s/devops-agent/namespace.yaml`
- `k8s/devops-agent/deployment.yaml`
- `k8s/devops-agent/service.yaml`
- `k8s/devops-agent/configmap.yaml`
- `k8s/devops-agent/secret.example.yaml`
- `k8s/devops-agent/network-policy.yaml`
- `k8s/devops-agent/kustomization.yaml`
- `k8s/kube-prometheus/manifests/alertmanager-secret.yaml`
- `src/devops_agent/main.py`
- `src/devops_agent/agent/persistence/checkpointer.py`