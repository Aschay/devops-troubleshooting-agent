
"""LangChain tools for read-only Kubernetes investigation."""

from __future__ import annotations

from typing import Any

from langchain.tools import tool

from devops_agent.services.kubernetes_service import KubernetesService


async def _get_service() -> KubernetesService:
    """Create a Kubernetes service instance."""
    return await KubernetesService.create()


@tool
async def discover_resources() -> dict[str, Any]:
    """Discover the Kubernetes resource types permitted for investigation.

    Call this when you need to identify supported Kubernetes resource
    kinds and their API versions.
    """
    service = await _get_service()

    try:
        resources = await service.discover_resources()
        return {
            "success": True,
            "resources": resources,
        }
    except Exception as exc:
        return {
            "success": False,
            "error": str(exc),
        }
    finally:
        await service.close()


@tool
async def get_resource(
    api_version: str,
    kind: str,
    name: str,
    namespace: str = "",
) -> dict[str, Any]:
    """Retrieve one Kubernetes resource.

    Args:
        api_version: Kubernetes API version, e.g. v1 or apps/v1.
        kind: Kubernetes resource kind, e.g. Pod or Deployment.
        name: Exact resource name.
        namespace: Namespace for namespaced resources.
    """
    service = await _get_service()

    try:
        result = await service.get_resource(
            api_version=api_version,
            kind=kind,
            name=name,
            namespace=namespace or None,
        )

        return {
            "success": True,
            "resource": result,
        }
    except Exception as exc:
        return {
            "success": False,
            "error": str(exc),
        }
    finally:
        await service.close()


@tool
async def list_resources(
    api_version: str,
    kind: str,
    namespace: str = "",
    label_selector: str = "",
    field_selector: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """List Kubernetes resources with optional selectors.

    Args:
        api_version: Kubernetes API version, e.g. v1 or apps/v1.
        kind: Kubernetes resource kind, e.g. Pod or Deployment.
        namespace: Namespace to restrict the listing. Empty means all
            namespaces for namespaced resources.
        label_selector: Optional Kubernetes label selector.
        field_selector: Optional Kubernetes field selector.
        limit: Maximum number of returned resources, capped by the service.
    """
    service = await _get_service()

    try:
        result = await service.list_resources(
            api_version=api_version,
            kind=kind,
            namespace=namespace or None,
            label_selector=label_selector or None,
            field_selector=field_selector or None,
            limit=limit,
        )

        return {
            "success": True,
            **result,
        }
    except Exception as exc:
        return {
            "success": False,
            "error": str(exc),
        }
    finally:
        await service.close()


@tool
async def get_events(
    namespace: str,
    involved_object_name: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """Retrieve Kubernetes events from a namespace.

    Optionally restrict events to a specific involved object name.
    """
    service = await _get_service()

    try:
        result = await service.get_events(
            namespace=namespace,
            involved_object_name=involved_object_name or None,
            limit=limit,
        )

        return {
            "success": True,
            **result,
        }
    except Exception as exc:
        return {
            "success": False,
            "error": str(exc),
        }
    finally:
        await service.close()


@tool
async def get_pod_logs(
    namespace: str,
    pod_name: str,
    container: str = "",
    tail_lines: int = 100,
    previous: bool = False,
) -> dict[str, Any]:
    """Retrieve recent logs from a Kubernetes pod container.

    Args:
        namespace: Pod namespace.
        pod_name: Exact pod name.
        container: Container name. Leave empty for the default container.
        tail_lines: Maximum number of trailing log lines.
        previous: Retrieve logs from the previous terminated container.
    """
    service = await _get_service()

    try:
        result = await service.get_pod_logs(
            namespace=namespace,
            pod_name=pod_name,
            container=container or None,
            tail_lines=tail_lines,
            previous=previous,
        )

        return {
            "success": True,
            **result,
        }
    except Exception as exc:
        return {
            "success": False,
            "error": str(exc),
        }
    finally:
        await service.close()


@tool
async def get_resource_relationships(
    api_version: str,
    kind: str,
    name: str,
    namespace: str = "",
) -> dict[str, Any]:
    """Inspect owner references for a Kubernetes resource.

    Use this to identify the controller or owner associated with a resource.
    """
    service = await _get_service()

    try:
        result = await service.get_resource_relationships(
            api_version=api_version,
            kind=kind,
            name=name,
            namespace=namespace or None,
        )

        return {
            "success": True,
            **result,
        }
    except Exception as exc:
        return {
            "success": False,
            "error": str(exc),
        }
    finally:
        await service.close()


@tool
async def watch_resources(
    api_version: str,
    kind: str,
    namespace: str = "",
    timeout_seconds: int = 15,
) -> dict[str, Any]:
    """Observe Kubernetes resource changes for a short bounded period.

    Use only when a short observation window is necessary to investigate
    a changing resource. This is not a persistent watch.
    """
    service = await _get_service()

    try:
        result = await service.watch_resources(
            api_version=api_version,
            kind=kind,
            namespace=namespace or None,
            timeout_seconds=timeout_seconds,
        )

        return {
            "success": True,
            **result,
        }
    except Exception as exc:
        return {
            "success": False,
            "error": str(exc),
        }
    finally:
        await service.close()


KUBERNETES_TOOLS = [
    discover_resources,
    get_resource,
    list_resources,
    get_events,
    get_pod_logs,
    get_resource_relationships,
    # Keep watch_resources out of the default agent toolset.
    # It can be enabled explicitly if short-lived observation is needed.
]
kubernetes_tools = [
      discover_resources,
        get_resource,
        list_resources,
        get_events,
        get_pod_logs,
        get_resource_relationships,
        # Keep watch_resources out of the default agent toolset.
        # It can be enabled explicitly if short-lived observation is needed.
]