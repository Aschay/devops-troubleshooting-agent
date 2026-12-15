
"""Read-only Kubernetes resource operations.

Resource identification uses Kubernetes-native api_version and kind
rather than requiring the LLM to guess internal resource IDs.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any

from kubernetes_asyncio import config
from kubernetes_asyncio.client import ApiClient, CoreV1Api
from kubernetes_asyncio.dynamic import DynamicClient
from kubernetes_asyncio.dynamic.exceptions import ResourceNotFoundError

logger = logging.getLogger(__name__)


# Built-in resources that the specialist is allowed to inspect.
# Secrets and ConfigMaps are deliberately excluded.
ALLOWED_RESOURCES: set[tuple[str, str]] = {
    ("v1", "Pod"),
    ("v1", "Service"),
    ("v1", "Namespace"),
    ("v1", "Node"),
    ("v1", "PersistentVolume"),
    ("v1", "PersistentVolumeClaim"),
    ("v1", "Event"),
    ("v1", "ServiceAccount"),
    ("apps/v1", "Deployment"),
    ("apps/v1", "ReplicaSet"),
    ("apps/v1", "StatefulSet"),
    ("apps/v1", "DaemonSet"),
    ("batch/v1", "Job"),
    ("batch/v1", "CronJob"),
    ("networking.k8s.io/v1", "Ingress"),
    ("networking.k8s.io/v1", "NetworkPolicy"),
    ("autoscaling/v2", "HorizontalPodAutoscaler"),
    ("policy/v1", "PodDisruptionBudget"),
}

DENIED_KINDS = {
    "Secret",
    "ConfigMap",
}

MAX_LIST_LIMIT = 100
MAX_LOG_LINES = 500
MAX_WATCH_TIMEOUT = 30
MAX_RESOURCE_OUTPUT_CHARS = 50_000


def _custom_resource_allowlist() -> set[tuple[str, str]]:
    """Load explicitly allowed custom resources from configuration."""
    configured = os.getenv("KUBERNETES_ALLOWED_CUSTOM_RESOURCES", "")
    resources: set[tuple[str, str]] = set()

    for entry in configured.split(","):
        entry = entry.strip()

        if not entry or ":" not in entry:
            continue

        api_version, kind = entry.split(":", maxsplit=1)
        api_version = api_version.strip()
        kind = kind.strip()

        if api_version and kind and kind not in DENIED_KINDS:
            resources.add((api_version, kind))

    return resources


def _is_allowed_resource(api_version: str, kind: str) -> bool:
    if kind in DENIED_KINDS:
        return False

    return (
        (api_version, kind) in ALLOWED_RESOURCES
        or (api_version, kind) in _custom_resource_allowlist()
    )


def _redact_value(value: Any) -> Any:
    """Recursively redact values under sensitive keys."""
    sensitive_keys = {
        "password",
        "token",
        "access_token",
        "refresh_token",
        "client_secret",
        "secret",
        "authorization",
        "private_key",
        "api_key",
    }

    if isinstance(value, dict):
        result = {}

        for key, item in value.items():
            if str(key).lower() in sensitive_keys:
                result[key] = "[REDACTED]"
            else:
                result[key] = _redact_value(item)

        return result

    if isinstance(value, list):
        return [_redact_value(item) for item in value]

    return value


def _serialize(resource: Any) -> dict[str, Any]:
    """Convert Kubernetes objects into compact JSON-compatible dictionaries."""
    if hasattr(resource, "to_dict"):
        result = resource.to_dict()
    elif isinstance(resource, dict):
        result = resource.copy()
    else:
        result = {"value": str(resource)}

    metadata = result.get("metadata", {})

    if isinstance(metadata, dict):
        metadata.pop("managed_fields", None)

        annotations = metadata.get("annotations")
        if isinstance(annotations, dict):
            annotations.pop(
                "kubectl.kubernetes.io/last-applied-configuration",
                None,
            )

    return _redact_value(result)


def _serialized_size(data: dict[str, Any]) -> int:
    """Return the serialized character count used by the output limit."""
    return len(json.dumps(data, default=str, separators=(",", ":")))


def _bounded_resource_output(data: dict[str, Any]) -> dict[str, Any]:
    """Bound one resource while retaining its identity and useful metadata."""
    if _serialized_size(data) <= MAX_RESOURCE_OUTPUT_CHARS:
        return data

    metadata = data.get("metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}

    compact_metadata = {
        key: metadata[key]
        for key in (
            "name",
            "namespace",
            "uid",
            "creation_timestamp",
            "resource_version",
            "labels",
            "owner_references",
        )
        if key in metadata
    }

    result: dict[str, Any] = {
        "api_version": data.get("api_version"),
        "kind": data.get("kind"),
        "metadata": compact_metadata,
        "truncated": True,
        "truncation_reason": (
            f"Resource output exceeded {MAX_RESOURCE_OUTPUT_CHARS} characters; "
            "spec and other large fields were omitted."
        ),
    }

    status = data.get("status")
    if isinstance(status, dict) and "conditions" in status:
        result["status"] = {"conditions": status["conditions"]}

    if _serialized_size(result) <= MAX_RESOURCE_OUTPUT_CHARS:
        return result

    minimal_metadata = {
        key: metadata[key]
        for key in (
            "name",
            "namespace",
            "uid",
            "creation_timestamp",
            "resource_version",
        )
        if key in metadata
    }

    return {
        "api_version": data.get("api_version"),
        "kind": data.get("kind"),
        "metadata": minimal_metadata,
        "truncated": True,
        "truncation_reason": (
            f"Resource output exceeded {MAX_RESOURCE_OUTPUT_CHARS} characters; "
            "only resource identity was retained."
        ),
    }


def _bounded_list_output(
    api_version: str,
    kind: str,
    items: list[Any],
) -> dict[str, Any]:
    """Bound the aggregate serialized output of a resource list."""
    serialized_items = [
        _bounded_resource_output(_serialize(item))
        for item in items
    ]

    result: dict[str, Any] = {
        "api_version": api_version,
        "kind": kind,
        "count": len(items),
        "items": [],
        "truncated": False,
        "omitted_items": 0,
    }

    for index, item in enumerate(serialized_items):
        candidate = {
            **result,
            "items": [*result["items"], item],
        }

        if _serialized_size(candidate) > MAX_RESOURCE_OUTPUT_CHARS:
            result["truncated"] = True
            result["omitted_items"] = len(serialized_items) - index
            break

        result["items"].append(item)

        if item.get("truncated"):
            result["truncated"] = True

    if result["omitted_items"]:
        result["truncation_reason"] = (
            "Some resources were omitted because the list output exceeded "
            f"{MAX_RESOURCE_OUTPUT_CHARS} characters."
        )

    if _serialized_size(result) > MAX_RESOURCE_OUTPUT_CHARS:
        result["items"] = []
        result["truncated"] = True
        result["omitted_items"] = len(serialized_items)
        result["truncation_reason"] = (
            f"List output exceeded {MAX_RESOURCE_OUTPUT_CHARS} characters."
        )

    return result


def _safe_error(error: Exception) -> str:
    """Return an error message without exposing arbitrary credentials."""
    message = str(error)

    message = re.sub(
        r"(?i)(token|password|secret|authorization)=\S+",
        r"\1=[REDACTED]",
        message,
    )

    return message[:1000]


class KubernetesService:
    """Read-only Kubernetes API service."""

    def __init__(
        self,
        api_client: ApiClient,
        dynamic_client: DynamicClient,
    ):
        self.api_client = api_client
        self.dynamic_client = dynamic_client
        self._closed = False

    @classmethod
    async def create(cls) -> "KubernetesService":
        """Create and initialize a service using Kubernetes configuration."""
        context = os.getenv("KUBERNETES_CONTEXT")

        try:
            await config.load_kube_config(context=context or None)
        except config.ConfigException:
            await config.load_incluster_config()

        api_client = ApiClient()

        try:
            dynamic_client = await DynamicClient(api_client)

            return cls(
                api_client=api_client,
                dynamic_client=dynamic_client,
            )

        except Exception:
            await api_client.close()
            raise

    async def close(self) -> None:
        """Close the underlying Kubernetes API client."""
        if self._closed:
            return

        self._closed = True
        await self.api_client.close()

    async def _resolve_resource(
        self,
        api_version: str,
        kind: str,
    ) -> Any:
        """Resolve Kubernetes apiVersion and kind to a dynamic resource."""
        if not _is_allowed_resource(api_version, kind):
            raise PermissionError(
                f"Access to Kubernetes resource "
                f"{api_version}/{kind} is not permitted."
            )

        try:
            return await self.dynamic_client.resources.get(
                api_version=api_version,
                kind=kind,
            )
        except ResourceNotFoundError as exc:
            raise LookupError(
                f"Kubernetes resource kind '{kind}' was not found "
                f"for apiVersion '{api_version}'."
            ) from exc

    async def discover_resources(self) -> list[dict[str, str]]:
        """Return the resources permitted by the configured allowlist."""
        discovered = []

        for api_version, kind in sorted(
            ALLOWED_RESOURCES | _custom_resource_allowlist()
        ):
            try:
                resource = await self.dynamic_client.resources.get(
                    api_version=api_version,
                    kind=kind,
                )

                discovered.append(
                    {
                        "api_version": api_version,
                        "kind": kind,
                        "resource": resource.name,
                        "namespaced": str(resource.namespaced),
                    }
                )

            except Exception as exc:
                logger.debug(
                    "Could not discover %s/%s: %s",
                    api_version,
                    kind,
                    _safe_error(exc),
                )

        return discovered

    async def get_resource(
        self,
        api_version: str,
        kind: str,
        name: str,
        namespace: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve one Kubernetes resource with bounded output."""
        if not name.strip():
            raise ValueError("Resource name must not be empty.")

        resource = await self._resolve_resource(api_version, kind)

        if resource.namespaced:
            if not namespace:
                raise ValueError(
                    f"Namespace is required for namespaced resource {kind}."
                )

            result = await resource.get(
                name=name,
                namespace=namespace,
            )
        else:
            result = await resource.get(name=name)

        return _bounded_resource_output(_serialize(result))

    async def list_resources(
        self,
        api_version: str,
        kind: str,
        namespace: str | None = None,
        label_selector: str | None = None,
        field_selector: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List resources with bounded item count and serialized output."""
        resource = await self._resolve_resource(api_version, kind)
        limit = max(1, min(limit, MAX_LIST_LIMIT))

        kwargs: dict[str, Any] = {"limit": limit}

        if resource.namespaced and namespace:
            kwargs["namespace"] = namespace

        if label_selector:
            kwargs["label_selector"] = label_selector

        if field_selector:
            kwargs["field_selector"] = field_selector

        result = await resource.get(**kwargs)
        items = getattr(result, "items", [])

        return _bounded_list_output(api_version, kind, items)

    async def get_events(
        self,
        namespace: str,
        involved_object_name: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Retrieve namespace events, optionally filtered by object name."""
        if not namespace:
            raise ValueError("Namespace is required.")

        resource = await self._resolve_resource("v1", "Event")

        kwargs: dict[str, Any] = {
            "namespace": namespace,
            "limit": max(1, min(limit, MAX_LIST_LIMIT)),
        }

        if involved_object_name:
            kwargs["field_selector"] = (
                f"involvedObject.name={involved_object_name}"
            )

        result = await resource.get(**kwargs)
        items = getattr(result, "items", [])

        return {
            "namespace": namespace,
            "count": len(items),
            "events": [_serialize(item) for item in items],
        }

    async def get_pod_logs(
        self,
        namespace: str,
        pod_name: str,
        container: str | None = None,
        tail_lines: int = 100,
        previous: bool = False,
    ) -> dict[str, Any]:
        """Retrieve bounded logs from a pod container."""
        if not namespace or not pod_name:
            raise ValueError("Namespace and pod name are required.")

        tail_lines = max(1, min(tail_lines, MAX_LOG_LINES))
        core_api = CoreV1Api(self.api_client)

        try:
            logs = await core_api.read_namespaced_pod_log(
                name=pod_name,
                namespace=namespace,
                container=container,
                tail_lines=tail_lines,
                previous=previous,
                timestamps=True,
            )

            return {
                "namespace": namespace,
                "pod": pod_name,
                "container": container,
                "previous": previous,
                "logs": logs,
            }

        except Exception as exc:
            logger.warning(
                "Failed to retrieve logs for pod %s/%s: %s",
                namespace,
                pod_name,
                _safe_error(exc),
            )

            raise RuntimeError(
                f"Unable to retrieve logs for pod '{pod_name}': "
                f"{_safe_error(exc)}"
            ) from exc

    async def get_resource_relationships(
        self,
        api_version: str,
        kind: str,
        name: str,
        namespace: str | None = None,
    ) -> dict[str, Any]:
        """Return bounded relationships inferred from resource metadata."""
        resource = await self.get_resource(
            api_version=api_version,
            kind=kind,
            name=name,
            namespace=namespace,
        )

        metadata = resource.get("metadata", {})
        relationships: list[dict[str, Any]] = []

        for owner in metadata.get("owner_references", []):
            relationships.append(
                {
                    "relationship": "owned_by",
                    "kind": owner.get("kind"),
                    "name": owner.get("name"),
                    "api_version": owner.get("api_version"),
                }
            )

        return {
            "resource": {
                "api_version": api_version,
                "kind": kind,
                "name": name,
                "namespace": namespace,
            },
            "relationships": relationships,
        }

    async def watch_resources(
        self,
        api_version: str,
        kind: str,
        namespace: str | None = None,
        timeout_seconds: int = 15,
    ) -> dict[str, Any]:
        """Watch resource changes for a strictly bounded duration."""
        resource = await self._resolve_resource(api_version, kind)

        timeout_seconds = max(
            1,
            min(timeout_seconds, MAX_WATCH_TIMEOUT),
        )

        if resource.namespaced and not namespace:
            raise ValueError(
                f"Namespace is required when watching {kind}."
            )

        kwargs: dict[str, Any] = {
            "timeout_seconds": timeout_seconds,
        }

        if resource.namespaced:
            kwargs["namespace"] = namespace

        events: list[dict[str, Any]] = []

        async def collect() -> None:
            async for event in resource.watch(**kwargs):
                events.append(
                    {
                        "type": getattr(event, "type", None),
                        "object": _serialize(
                            getattr(event, "object", event)
                        ),
                    }
                )

                if len(events) >= MAX_LIST_LIMIT:
                    break

        try:
            await asyncio.wait_for(
                collect(),
                timeout=timeout_seconds + 2,
            )
        except asyncio.TimeoutError:
            pass

        return {
            "api_version": api_version,
            "kind": kind,
            "namespace": namespace,
            "events": events,
            "count": len(events),
        }
