# Point 8 --- Security and read-only enforcement

This document describes the complete implementation for securing the
DevOps troubleshooting agent. The goal is to let the specialists collect
evidence while preventing them from modifying Kubernetes or the
observability stack.

**Status:** Implementation specification only. No local repository files
or cluster resources have been changed by this document.

## 1. Create the dedicated ServiceAccount

Create `k8s/devops-agent/service-account.yaml`:

``` yaml
apiVersion: v1
kind: Namespace
metadata:
  name: devops-agent
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: devops-agent
  namespace: devops-agent
automountServiceAccountToken: true
```

The token is needed when the agent runs inside Kubernetes. For local
development, authentication will use a dedicated kubeconfig context.

Apply:

``` bash
kubectl apply -f k8s/devops-agent/service-account.yaml
```

## 2. Define least-privilege RBAC

The current Kubernetes tools expose four operations:

-   `discover_resources`
-   `list_resources`
-   `get_resource`
-   `watch_resources`

Create `k8s/devops-agent/rbac.yaml`:

``` yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: devops-agent-readonly
rules:
  # Core Kubernetes resources
  - apiGroups: [""]
    resources:
      - pods
      - events
      - services
      - endpoints
      - namespaces
      - nodes
      - persistentvolumes
      - persistentvolumeclaims
    verbs: ["get", "list", "watch"]

  # Application workloads
  - apiGroups: ["apps"]
    resources:
      - deployments
      - replicasets
      - statefulsets
      - daemonsets
    verbs: ["get", "list", "watch"]

  # Jobs and scheduled jobs
  - apiGroups: ["batch"]
    resources:
      - jobs
      - cronjobs
    verbs: ["get", "list", "watch"]

  # Networking
  - apiGroups: ["networking.k8s.io"]
    resources:
      - ingresses
      - networkpolicies
    verbs: ["get", "list", "watch"]

  # Autoscaling
  - apiGroups: ["autoscaling"]
    resources:
      - horizontalpodautoscalers
    verbs: ["get", "list", "watch"]

  # Events API
  - apiGroups: ["events.k8s.io"]
    resources:
      - events
    verbs: ["get", "list", "watch"]

---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  name: devops-agent-readonly
subjects:
  - kind: ServiceAccount
    name: devops-agent
    namespace: devops-agent
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: ClusterRole
  name: devops-agent-readonly
```

Apply:

``` bash
kubectl apply -f k8s/devops-agent/rbac.yaml
```

Security properties:

-   No `create`, `update`, `patch` or `delete`.
-   No access to Secrets or ConfigMaps.
-   No wildcard resource permissions.
-   Read-only access to selected resource types across namespaces.

Custom resources can be discovered, but cannot be read unless their API
groups and resources are explicitly authorized.

## 3. Update Python authentication configuration

The existing `kubernetes_client.py` tries kubeconfig authentication and
falls back to in-cluster authentication on `ConfigException`. Make the
authentication mode explicit instead, so a configuration error cannot
silently trigger an unexpected fallback.

### File: `src/devops_agent/core/config.py`

Add:

``` python
from typing import Literal
```

Replace the Kubernetes configuration section with:

``` python
    # Kubernetes
    kubernetes_auth_mode: Literal["kubeconfig", "incluster"] = "kubeconfig"
    kubernetes_context: str | None = None
    kubernetes_config_file: str | None = None
```

### File: `src/devops_agent/integrations/kubernetes_client.py`

Replace the complete file with:

``` python
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from kubernetes_asyncio import client, config

from devops_agent.core.config import settings


@asynccontextmanager
async def get_kubernetes_client() -> AsyncGenerator[client.ApiClient, None]:
    """Load Kubernetes configuration using an explicitly selected identity."""

    if settings.kubernetes_auth_mode == "incluster":
        await config.load_incluster_config()
    else:
        await config.load_kube_config(
            config_file=settings.kubernetes_config_file,
            context=settings.kubernetes_context,
        )

    async with client.ApiClient() as api_client:
        yield api_client


@asynccontextmanager
async def get_core_v1_api() -> AsyncGenerator[client.CoreV1Api, None]:
    async with get_kubernetes_client() as api_client:
        yield client.CoreV1Api(api_client)


@asynccontextmanager
async def get_apps_v1_api() -> AsyncGenerator[client.AppsV1Api, None]:
    async with get_kubernetes_client() as api_client:
        yield client.AppsV1Api(api_client)
```

Authentication modes:

  Environment                 Configuration
  --------------------------- ---------------
  Local development           `kubeconfig`
  Running inside Kubernetes   `incluster`

## 4. Configure local authentication

For local Docker Desktop development, create a dedicated kubeconfig user
and context.

Run in Git Bash:

``` bash
TOKEN=$(kubectl create token devops-agent -n devops-agent --duration=8h)
```

Get the existing cluster name:

``` bash
CLUSTER=$(kubectl config view -o jsonpath='{.contexts[?(@.name=="docker-desktop")].context.cluster}')
```

Create the dedicated credentials:

``` bash
kubectl config set-credentials devops-agent --token="$TOKEN"
```

Create the context:

``` bash
kubectl config set-context devops-agent \
  --cluster="$CLUSTER" \
  --user=devops-agent \
  --namespace=default
```

Add to `.env`:

``` dotenv
KUBERNETES_AUTH_MODE=kubeconfig
KUBERNETES_CONTEXT=devops-agent
```

The token expires after eight hours. Generate a new one when it expires.

For an in-cluster deployment, configure:

``` dotenv
KUBERNETES_AUTH_MODE=incluster
```

Set the workload's service account:

``` yaml
spec:
  template:
    spec:
      serviceAccountName: devops-agent
```

## 5. Verify Kubernetes permissions

Verify the identity:

``` bash
kubectl --context=devops-agent auth whoami
```

Expected identity:

``` text
system:serviceaccount:devops-agent:devops-agent
```

Test allowed operations:

``` bash
kubectl --context=devops-agent auth can-i get pods --all-namespaces
kubectl --context=devops-agent auth can-i list events --all-namespaces
kubectl --context=devops-agent auth can-i watch deployments --all-namespaces
kubectl --context=devops-agent auth can-i get nodes
```

Expected: `yes`.

Test forbidden operations:

``` bash
kubectl --context=devops-agent auth can-i delete pods -n agent-test
kubectl --context=devops-agent auth can-i create deployments -n agent-test
kubectl --context=devops-agent auth can-i patch deployments -n agent-test
kubectl --context=devops-agent auth can-i get secrets -n default
```

Expected: `no`.

## 6. Review Kubernetes tool restrictions

The existing file `src/devops_agent/services/kubernetes_service.py`
already excludes Secrets and ConfigMaps:

``` python
BLOCKED_RESOURCES = {
    "secrets",
    "configmaps",
}

BLOCKED_KINDS = {
    "Secret",
    "ConfigMap",
}
```

Keep these restrictions.

They provide application-level protection, while RBAC provides the
actual authorization boundary. RBAC also ensures the generic
DynamicClient cannot read arbitrary resource types just because it can
discover them.

## 7. Verify Grafana MCP read-only enforcement

The existing `grafana_mcp_client.py` already has separate tool
allowlists:

  Specialist   Exposed tools
  ------------ -------------------------
  Prometheus   `PROMETHEUS_TOOL_NAMES`
  Loki         `LOKI_TOOL_NAMES`

Keep those allowlists.

Application-level filtering is not sufficient by itself. The MCP server
must enforce read-only access independently.

The Grafana MCP server was previously configured with:

``` text
--disable-write
```

Verify the running deployment:

``` bash
kubectl get deployments -A | grep grafana-mcp
```

Inspect its container arguments and verify `--disable-write` is present.

Also verify the MCP tool list contains no write-capable tools. The
application allowlists should remain restricted to existing read/query
operations.

## 8. Run the final security tests

After applying the changes, run:

``` bash
uv run pytest tests/ -v
```

Then run the live Kubernetes identity and permission checks from Steps 4
and 5.

Finally, test the existing `KubeContainerWaiting` alert again.

Expected investigation flow:

``` text
Alertmanager
    |
    v
Coordinator
    |
    +---- Prometheus specialist
    |          |
    |          v
    |       Grafana MCP
    |       Read-only
    |
    +---- Loki specialist
    |          |
    |          v
    |       Grafana MCP
    |       Read-only
    |
    +---- Kubernetes specialist
               |
               v
          Python Kubernetes Client
               |
               v
          Dedicated ServiceAccount
               |
               v
          Least-privilege RBAC
               |
               v
          Kubernetes API
```

## Final implementation checklist

  ------------------------------------------------------------------------
                            \# Implementation        Completion condition
  ---------------------------- --------------------- ---------------------
                             1 Dedicated             Created
                               ServiceAccount        

                             2 Least-privilege RBAC  Applied

                             3 Explicit Python       Code updated
                               authentication        

                             4 Dedicated local       Configured
                               kubeconfig context    

                             5 Kubernetes permission Allowed and denied
                               verification          operations verified

                             6 Kubernetes tool       Application and RBAC
                               restrictions          restrictions retained

                             7 Grafana MCP read-only Server and
                               enforcement           application
                                                     restrictions verified

                             8 Final integration     Tests pass and alert
                               tests                 investigation works
  ------------------------------------------------------------------------

**Important:** This is an implementation specification, not a claim that
the files or cluster have already been changed. The RBAC policy is based
on the resource operations in the inspected source. If Kubernetes logs
or custom-resource investigations are added later, their permissions
must be explicitly reviewed and added.

No commits or cluster changes are included in this document.
