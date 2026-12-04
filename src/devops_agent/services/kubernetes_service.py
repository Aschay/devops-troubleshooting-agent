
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


def _is_allowed(resource) -> bool:
    return (
        resource.name not in BLOCKED_RESOURCES
        and resource.kind not in BLOCKED_KINDS
    )


def _resource_id(resource) -> str:
    """Build a stable identifier from discovered API metadata."""
    return f"{resource.group_version}/{resource.name}"


async def discover_resources() -> list[dict]:
    """Discover available Kubernetes API resources, including CRDs."""

    async with get_kubernetes_client() as api_client:
        client = await DynamicClient(api_client)
        resources = await client.resources.search()

        discovered = []

        for resource in resources:
            if isinstance(resource, ResourceList):
                continue

            if not _is_allowed(resource):
                continue

            discovered.append({
                "resource_id": _resource_id(resource),
                "name": resource.name,
                "kind": resource.kind,
                "api_version": resource.group_version,
                "namespaced": resource.namespaced,
                "verbs": resource.verbs,
            })

        return discovered


async def _get_resource(
    client: DynamicClient,
    resource_id: str,
    required_verb: str,
):
    """Resolve a resource using its exact discovered identifier."""

    resources = await client.resources.search()

    matches = [
        resource
        for resource in resources
        if not isinstance(resource, ResourceList)
        and _resource_id(resource) == resource_id
    ]

    if not matches:
        raise LookupError(
            f"Kubernetes resource '{resource_id}' was not found. "
            "Call discover_resources() to obtain valid resource IDs."
        )

    if len(matches) != 1:
        raise ValueError(
            f"Resource identifier '{resource_id}' is not unique."
        )

    resource = matches[0]

    if not _is_allowed(resource):
        raise PermissionError(
            f"Access to resource '{resource_id}' is restricted."
        )

    if required_verb not in resource.verbs:
        raise PermissionError(
            f"Operation '{required_verb}' is not supported "
            f"for resource '{resource_id}'."
        )

    return resource


async def list_resources(
    resource_id: str,
    namespace: str | None = None,
) -> dict:
    """List instances of a discovered Kubernetes resource."""

    async with get_kubernetes_client() as api_client:
        client = await DynamicClient(api_client)

        resource = await _get_resource(
            client,
            resource_id,
            "list",
        )

        if resource.namespaced and namespace:
            result = await resource.get(namespace=namespace)
        else:
            result = await resource.get()

        return result.to_dict()


async def get_resource(
    resource_id: str,
    name: str,
    namespace: str | None = None,
) -> dict:
    """Retrieve a specific instance of a discovered resource."""

    async with get_kubernetes_client() as api_client:
        client = await DynamicClient(api_client)

        resource = await _get_resource(
            client,
            resource_id,
            "get",
        )

        if resource.namespaced and not namespace:
            raise ValueError(
                f"Namespace is required for {resource.kind}."
            )

        result = await resource.get(
            name=name,
            namespace=namespace,
        )

        return result.to_dict()


async def watch_resources(
    resource_id: str,
    namespace: str | None = None,
    timeout_seconds: int = 30,
) -> list[dict]:
    """Watch changes to a discovered Kubernetes resource."""

    async with get_kubernetes_client() as api_client:
        client = await DynamicClient(api_client)

        resource = await _get_resource(
            client,
            resource_id,
            "watch",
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
