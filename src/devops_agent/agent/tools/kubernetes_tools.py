
from langchain.tools import tool

from devops_agent.services.kubernetes_service import (
    discover_resources as discover_kubernetes_resources,
    list_resources as list_kubernetes_resources,
    get_resource as get_kubernetes_resource,
    watch_resources as watch_kubernetes_resources,
)


@tool
async def discover_resources() -> list[dict]:
    """Discover available Kubernetes API resources, including CRDs.

    Returns resource_id values that must be used by the other
    Kubernetes resource tools.
    """

    return await discover_kubernetes_resources()


@tool
async def list_resources(
    resource_id: str,
    namespace: str | None = None,
) -> dict:
    """List instances of a Kubernetes resource.

    Use an exact resource_id returned by discover_resources().
    """

    return await list_kubernetes_resources(
        resource_id=resource_id,
        namespace=namespace,
    )


@tool
async def get_resource(
    resource_id: str,
    name: str,
    namespace: str | None = None,
) -> dict:
    """Retrieve a Kubernetes resource by name.

    Use an exact resource_id returned by discover_resources().
    """

    return await get_kubernetes_resource(
        resource_id=resource_id,
        name=name,
        namespace=namespace,
    )


@tool
async def watch_resources(
    resource_id: str,
    namespace: str | None = None,
    timeout_seconds: int = 30,
) -> list[dict]:
    """Watch a Kubernetes resource.

    Use an exact resource_id returned by discover_resources().
    """

    return await watch_kubernetes_resources(
        resource_id=resource_id,
        namespace=namespace,
        timeout_seconds=timeout_seconds,
    )


kubernetes_tools = [
    discover_resources,
    list_resources,
    get_resource,
    # watch_resources,
]
