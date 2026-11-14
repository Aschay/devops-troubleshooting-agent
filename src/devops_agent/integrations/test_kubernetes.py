
import asyncio

from devops_agent.integrations.kubernetes_client import get_core_v1_api


async def main() -> None:
    async with get_core_v1_api() as api:
        nodes = await api.list_node()

        for node in nodes.items:
            print(node.metadata.name, node.status.conditions[-1].type)


if __name__ == "__main__":
    asyncio.run(main())
