
"""Read-only Kubernetes resource operations.

Resource identification uses Kubernetes-native api_version and kind.
Output limits preserve diagnostic evidence wherever possible.
"""

from __future__ import annotations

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

DENIED_KINDS = {"Secret", "ConfigMap"}

MAX_LIST_LIMIT = 100
MAX_LOG_LINES = 500

MAX_RESOURCE_OUTPUT_CHARS = 50_000
MAX_EVENTS_OUTPUT_CHARS = 50_000
MAX_LOG_OUTPUT_CHARS = 50_000


def _custom_resource_allowlist() -> set[tuple[str, str]]:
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
        return {
            key: (
                "[REDACTED]"
                if str(key).lower() in sensitive_keys
                else _redact_value(item)
            )
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [_redact_value(item) for item in value]

    return value


def _serialize(resource: Any) -> dict[str, Any]:
    if hasattr(resource, "to_dict"):
        result = resource.to_dict()
    elif isinstance(resource, dict):
        result = resource.copy()
    else:
        result = {"value": str(resource)}

    metadata = result.get("metadata")

    if isinstance(metadata, dict):
        metadata.pop("managedFields", None)
        metadata.pop("managed_fields", None)

        annotations = metadata.get("annotations")

        if isinstance(annotations, dict):
            annotations.pop(
                "kubectl.kubernetes.io/last-applied-configuration",
                None,
            )

            if not annotations:
                metadata.pop("annotations", None)

    return _redact_value(result)


def _serialized_size(data: Any) -> int:
    return len(
        json.dumps(
            data,
            default=str,
            separators=(",", ":"),
        )
    )


def _compact_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "name",
        "namespace",
        "uid",
        "creationTimestamp",
        "resourceVersion",
        "labels",
        "ownerReferences",
    )

    return {
        key: metadata[key]
        for key in keys
        if key in metadata and metadata[key] not in (None, {}, [])
    }


def _compact_resource(data: dict[str, Any]) -> dict[str, Any]:
    """Retain resource identity and broadly useful diagnostic evidence."""
    metadata = data.get("metadata", {})

    if not isinstance(metadata, dict):
        metadata = {}

    result: dict[str, Any] = {
        "apiVersion": data.get("apiVersion"),
        "kind": data.get("kind"),
        "metadata": _compact_metadata(metadata),
    }

    status = data.get("status")

    if isinstance(status, dict):
        # Preserve status evidence across different Kubernetes resource kinds.
        status_keys = (
            "phase",
            "reason",
            "message",
            "conditions",
            "containerStatuses",
            "initContainerStatuses",
            "readyReplicas",
            "availableReplicas",
            "replicas",
            "observedGeneration",
            "failed",
            "succeeded",
            "active",
            "capacity",
            "allocatable",
            "loadBalancer",
            "podIP",
            "hostIP",
            "claimRef",
            "accessModes",
        )

        compact_status = {
            key: status[key]
            for key in status_keys
            if key in status and status[key] not in (None, {}, [])
        }

        if compact_status:
            result["status"] = compact_status

    spec = data.get("spec")
    kind = data.get("kind")

    if isinstance(spec, dict):
        if kind == "Pod":
            spec_keys = (
                "nodeName",
                "serviceAccountName",
                "restartPolicy",
                "containers",
                "initContainers",
                "ephemeralContainers",
                "volumes",
                "imagePullSecrets",
                "affinity",
                "tolerations",
                "securityContext",
            )
        else:
            spec_keys = (
                "replicas",
                "selector",
                "template",
                "serviceName",
                "schedule",
                "suspend",
                "parallelism",
                "completions",
                "volumeName",
                "storageClassName",
                "accessModes",
                "resources",
                "type",
                "ports",
                "clusterIP",
                "clusterIPs",
                "externalName",
                "loadBalancerSourceRanges",
                "ingressClassName",
                "rules",
                "tls",
                "podSelector",
                "policyTypes",
                "minAvailable",
                "maxUnavailable",
                "scaleTargetRef",
                "metrics",
                "behavior",
            )

        compact_spec = {
            key: spec[key]
            for key in spec_keys
            if key in spec and spec[key] not in (None, {}, [])
        }

        if compact_spec:
            result["spec"] = compact_spec

    return {
        key: value
        for key, value in result.items()
        if value is not None
    }


def _bounded_resource_output(data: dict[str, Any]) -> dict[str, Any]:
    """Bound resource output without immediately discarding diagnostic fields."""
    if _serialized_size(data) <= MAX_RESOURCE_OUTPUT_CHARS:
        return data

    result = _compact_resource(data)

    result["truncated"] = True
    result["truncation_reason"] = (
        f"Resource output exceeded {MAX_RESOURCE_OUTPUT_CHARS} characters. "
        "Large fields were omitted; identity and diagnostic fields were retained."
    )

    if _serialized_size(result) <= MAX_RESOURCE_OUTPUT_CHARS:
        return result

    status = result.get("status")

    if isinstance(status, dict):
        for key in (
            "containerStatuses",
            "initContainerStatuses",
            "conditions",
        ):
            status.pop(key, None)

            if _serialized_size(result) <= MAX_RESOURCE_OUTPUT_CHARS:
                return result

    spec = result.get("spec")

    if isinstance(spec, dict):
        for key in (
            "volumes",
            "template",
            "containers",
            "initContainers",
            "ephemeralContainers",
        ):
            spec.pop(key, None)

            if _serialized_size(result) <= MAX_RESOURCE_OUTPUT_CHARS:
                return result

    metadata = result.get("metadata", {})

    if isinstance(metadata, dict):
        metadata.pop("labels", None)

    if _serialized_size(result) <= MAX_RESOURCE_OUTPUT_CHARS:
        return result

    original_metadata = data.get("metadata", {})

    if not isinstance(original_metadata, dict):
        original_metadata = {}

    return {
        "apiVersion": data.get("apiVersion"),
        "kind": data.get("kind"),
        "metadata": {
            key: original_metadata[key]
            for key in (
                "name",
                "namespace",
                "uid",
                "resourceVersion",
            )
            if key in original_metadata
        },
        "truncated": True,
        "truncation_reason": (
            "Resource was too large to retain its diagnostic fields. "
            "Only resource identity was retained."
        ),
    }


def _bounded_list_output(
    api_version: str,
    kind: str,
    items: list[Any],
) -> dict[str, Any]:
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
            "Some resources were omitted because the aggregate list output "
            f"exceeded {MAX_RESOURCE_OUTPUT_CHARS} characters."
        )

    return result


def _event_timestamp(event: dict[str, Any]) -> str:
    """Get a sortable timestamp from common Kubernetes event fields."""
    for key in (
        "eventTime",
        "lastTimestamp",
        "series",
        "firstTimestamp",
    ):
        value = event.get(key)

        if isinstance(value, dict):
            value = value.get("lastObservedTime")

        if value:
            return str(value)

    metadata = event.get("metadata", {})

    if isinstance(metadata, dict):
        return str(metadata.get("creationTimestamp", ""))

    return ""


def _event_priority(event: dict[str, Any]) -> tuple[int, str]:
    """Warnings first, then newest events."""
    warning = 0 if event.get("type") == "Warning" else 1
    return warning, _event_timestamp(event)


def _compact_event(event: dict[str, Any]) -> dict[str, Any]:
    metadata = event.get("metadata", {})

    compact: dict[str, Any] = {
        "type": event.get("type"),
        "reason": event.get("reason"),
        "message": event.get("message"),
        "involvedObject": event.get("involvedObject"),
        "source": event.get("source"),
        "reportingComponent": event.get("reportingComponent"),
        "reportingInstance": event.get("reportingInstance"),
        "firstTimestamp": event.get("firstTimestamp"),
        "lastTimestamp": event.get("lastTimestamp"),
        "eventTime": event.get("eventTime"),
        "series": event.get("series"),
        "count": event.get("count"),
    }

    if isinstance(metadata, dict):
        compact["metadata"] = {
            key: metadata[key]
            for key in (
                "name",
                "namespace",
                "creationTimestamp",
            )
            if key in metadata
        }

    return {
        key: value
        for key, value in compact.items()
        if value is not None
    }


def _bounded_events_output(
    namespace: str,
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Bound event output while prioritizing warnings and recent events."""
    ordered = sorted(events, key=_event_priority)

    result: dict[str, Any] = {
        "namespace": namespace,
        "count": len(events),
        "events": [],
        "truncated": False,
        "omitted_events": 0,
    }

    for index, event in enumerate(ordered):
        candidate = {
            **result,
            "events": [*result["events"], event],
        }

        candidate_event = event

        if _serialized_size(candidate) > MAX_EVENTS_OUTPUT_CHARS:
            candidate_event = _compact_event(event)
            candidate = {
                **result,
                "events": [*result["events"], candidate_event],
            }

        if _serialized_size(candidate) > MAX_EVENTS_OUTPUT_CHARS:
            result["truncated"] = True
            result["omitted_events"] = len(ordered) - index
            break

        result["events"].append(candidate_event)

    if result["omitted_events"]:
        result["truncation_reason"] = (
            "Some events were omitted because the aggregate output exceeded "
            f"{MAX_EVENTS_OUTPUT_CHARS} characters. Warning events and recent "
            "events were prioritized."
        )

    return result


def _bounded_log_output(logs: str) -> dict[str, Any]:
    """Keep the newest log content within both line and character limits."""
    lines = logs.splitlines()

    omitted_lines = max(0, len(lines) - MAX_LOG_LINES)
    lines = lines[-MAX_LOG_LINES:]

    bounded = "\n".join(lines)
    omitted_characters = 0

    if len(bounded) > MAX_LOG_OUTPUT_CHARS:
        omitted_characters = len(bounded) - MAX_LOG_OUTPUT_CHARS
        bounded = bounded[-MAX_LOG_OUTPUT_CHARS:]

        newline_index = bounded.find("\n")

        if newline_index >= 0:
            bounded = bounded[newline_index + 1:]

    return {
        "logs": bounded,
        "truncated": bool(omitted_lines or omitted_characters),
        "omitted_lines": omitted_lines,
        "omitted_characters": omitted_characters,
    }


def _safe_error(error: Exception) -> str:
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
        context = os.getenv("KUBERNETES_CONTEXT")

        try:
            await config.load_kube_config(context=context or None)
        except config.ConfigException:
            await config.load_incluster_config()

        api_client = ApiClient()

        try:
            dynamic_client = await DynamicClient(api_client)
            return cls(api_client, dynamic_client)
        except Exception:
            await api_client.close()
            raise

    async def close(self) -> None:
        if self._closed:
            return

        self._closed = True
        await self.api_client.close()

    async def _resolve_resource(
        self,
        api_version: str,
        kind: str,
    ) -> Any:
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
        discovered = []

        for api_version, kind in sorted(
            ALLOWED_RESOURCES | _custom_resource_allowlist()
        ):
            try:
                resource = await self.dynamic_client.resources.get(
                    api_version=api_version,
                    kind=kind,
                )

                discovered.append({
                    "api_version": api_version,
                    "kind": kind,
                    "resource": resource.name,
                    "namespaced": str(resource.namespaced),
                })

            except Exception as exc:
                logger.warning(
                    "Kubernetes resource discovery failed for %s/%s: %s",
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
        if not name.strip():
            raise ValueError("Resource name must not be empty.")

        resource = await self._resolve_resource(api_version, kind)

        if resource.namespaced:
            if not namespace:
                raise ValueError(
                    f"Namespace is required for namespaced resource {kind}."
                )

            result = await resource.get(name=name, namespace=namespace)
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
        events = [_serialize(item) for item in items]

        return _bounded_events_output(namespace, events)

    async def get_pod_logs(
        self,
        namespace: str,
        pod_name: str,
        container: str | None = None,
        tail_lines: int = 100,
        previous: bool = False,
    ) -> dict[str, Any]:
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

            bounded = _bounded_log_output(logs or "")

            return {
                "namespace": namespace,
                "pod": pod_name,
                "container": container,
                "previous": previous,
                **bounded,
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
        resource = await self.get_resource(
            api_version=api_version,
            kind=kind,
            name=name,
            namespace=namespace,
        )

        metadata = resource.get("metadata", {})
        relationships = []

        for owner in metadata.get("ownerReferences", []):
            relationships.append({
                "relationship": "owned_by",
                "kind": owner.get("kind"),
                "name": owner.get("name"),
                "api_version": owner.get("apiVersion"),
            })

        return {
            "resource": {
                "api_version": api_version,
                "kind": kind,
                "name": name,
                "namespace": namespace,
            },
            "relationships": relationships,
        }
