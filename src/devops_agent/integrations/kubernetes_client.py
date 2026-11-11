from kubernetes import client, config
from kubernetes.config.config_exception import ConfigException

from devops_agent.core.config import settings


def get_kubernetes_client() -> client.ApiClient:
    """Load Kubernetes configuration and return an API client."""
    try:
        config.load_kube_config(context=settings.kubernetes_context)
    except ConfigException:
        config.load_incluster_config()

    return client.ApiClient()


def get_core_v1_api() -> client.CoreV1Api:
    return client.CoreV1Api(get_kubernetes_client())


def get_apps_v1_api() -> client.AppsV1Api:
    return client.AppsV1Api(get_kubernetes_client())