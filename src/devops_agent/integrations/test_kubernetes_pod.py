
import asyncio

from devops_agent.integrations.kubernetes_client import get_core_v1_api


async def main() -> None:
    async with get_core_v1_api() as api:
        pods = await api.list_pod_for_all_namespaces()

        for pod in pods.items:
            print(
                f"{pod.metadata.namespace:<20} "
                f"{pod.metadata.name:<40} "
                f"{pod.status.phase}"
            )


if __name__ == "__main__":
    asyncio.run(main())
