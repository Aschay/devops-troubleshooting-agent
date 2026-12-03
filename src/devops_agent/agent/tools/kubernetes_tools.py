
from langchain.tools import tool

from devops_agent.services.kubernetes_service import (
    discover_resources as discover_kubernetes_resources,
    list_resources as list_kubernetes_resources,
    get_resource as get_kubernetes_resource,
    watch_resources as watch_kubernetes_resources,
)


@tool
async def discover_resources() -> list[dict]:
    """Discover available Kubernetes API resources, including CRDs."""

    return await discover_kubernetes_resources()


@tool
async def list_resources(
    api_version: str,
    kind: str,
    namespace: str | None = None,
) -> dict:
    """List Kubernetes resources by API version and kind."""

    return await list_kubernetes_resources(
        api_version=api_version,
        kind=kind,
        namespace=namespace,
    )


@tool
async def get_resource(
    api_version: str,
    kind: str,
    name: str,
    namespace: str | None = None,
) -> dict:
    """Retrieve a Kubernetes resource by API version, kind, and name."""

    return await get_kubernetes_resource(
        api_version=api_version,
        kind=kind,
        name=name,
        namespace=namespace,
    )


@tool
async def watch_resources(
    api_version: str,
    kind: str,
    namespace: str | None = None,
    timeout_seconds: int = 30,
) -> list[dict]:
    """Watch Kubernetes resource changes for a limited time."""

    return await watch_kubernetes_resources(
        api_version=api_version,
        kind=kind,
        namespace=namespace,
        timeout_seconds=timeout_seconds,
    )


kubernetes_tools = [
    discover_resources,
    list_resources,
    get_resource,
    #watch_resources,
]
