
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from kubernetes_asyncio import client, config
from kubernetes_asyncio.config import ConfigException

from devops_agent.core.config import settings


@asynccontextmanager
async def get_kubernetes_client() -> AsyncGenerator[client.ApiClient, None]:
    """Load Kubernetes configuration and provide an async API client."""
    try:
        await config.load_kube_config(context=settings.kubernetes_context)
    except ConfigException:
        await config.load_incluster_config()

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
