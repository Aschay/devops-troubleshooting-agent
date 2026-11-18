
from kubernetes_asyncio.dynamic import DynamicClient
from kubernetes_asyncio import watch
from kubernetes_asyncio.dynamic.resource import ResourceList

from devops_agent.integrations.kubernetes_client import (
    get_kubernetes_client,
)


# Resources excluded from agent access.
BLOCKED_RESOURCES = {
    "secrets",
    "configmaps",
}

BLOCKED_KINDS = {
    "Secret",
    "ConfigMap",
}


async def discover_resources() -> list[dict]:
    """Discover available Kubernetes API resources, including CRDs."""

    async with get_kubernetes_client() as api_client:
        client = await DynamicClient(api_client)
        resources = await client.resources.search()

        discovered = []

        for resource in resources:
            if isinstance(resource, ResourceList):
                continue

            if (
                resource.name in BLOCKED_RESOURCES
                or resource.kind in BLOCKED_KINDS
            ):
                continue

            discovered.append({
                "name": resource.name,
                "kind": resource.kind,
                "api_version": resource.group_version,
                "namespaced": resource.namespaced,
                "verbs": resource.verbs,
            })

        return discovered

async def _get_resource(client, api_version: str, kind: str):
    """Resolve a resource and enforce resource exclusions."""

    resource = await client.resources.get(
        api_version=api_version,
        kind=kind,
    )

    if (
        resource.name in BLOCKED_RESOURCES
        or resource.kind in BLOCKED_KINDS
    ):
        raise PermissionError(
            f"Access to resource kind '{kind}' is restricted."
        )

    return resource


async def list_resources(
    api_version: str,
    kind: str,
    namespace: str | None = None,
) -> dict:
    """List instances of a Kubernetes resource."""

    async with get_kubernetes_client() as api_client:
        client = await DynamicClient(api_client)

        resource = await _get_resource(
            client, api_version, kind
        )

        if resource.namespaced and namespace:
            result = await resource.get(namespace=namespace)
        else:
            result = await resource.get()

        return result.to_dict()


async def get_resource(
    api_version: str,
    kind: str,
    name: str,
    namespace: str | None = None,
) -> dict:
    """Retrieve a specific Kubernetes resource."""

    async with get_kubernetes_client() as api_client:
        client = await DynamicClient(api_client)

        resource = await _get_resource(
            client, api_version, kind
        )

        if resource.namespaced and not namespace:
            raise ValueError(
                f"Namespace is required for {kind}."
            )

        result = await resource.get(
            name=name,
            namespace=namespace,
        )

        return result.to_dict()
async def watch_resources(
    api_version: str,
    kind: str,
    namespace: str | None = None,
    timeout_seconds: int = 30,
) -> list[dict]:
    """Watch Kubernetes resource changes for a limited period."""

    async with get_kubernetes_client() as api_client:
        client = await DynamicClient(api_client)

        resource = await _get_resource(
            client, api_version, kind
        )

        watcher = watch.Watch()
        events = []

        kwargs = {
            "timeout_seconds": timeout_seconds,
            "serialize": False,
        }

        if resource.namespaced and namespace:
            kwargs["namespace"] = namespace

        try:
            async for event in watcher.stream(
                resource.get,
                **kwargs,
            ):
                events.append({
                    "type": event["type"],
                    "object": event["object"],
                })
        finally:
            watcher.stop()
            await watcher.close()

        return events