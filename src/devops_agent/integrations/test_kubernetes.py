from devops_agent.integrations.kubernetes_client import get_core_v1_api


def main() -> None:
    api = get_core_v1_api()
    nodes = api.list_node()

    for node in nodes.items:
        print(node.metadata.name, node.status.conditions[-1].type)


if __name__ == "__main__":
    main()