
import asyncio

from devops_agent.agent.tools.kubernetes_tools import kubernetes_tools


async def main():
    for tool in kubernetes_tools:
        print(f"{tool.name}: {tool.description.splitlines()[0]}")

    print("\n--- Discover Kubernetes resources ---")

    result = await kubernetes_tools[0].ainvoke({})

    for resource in result[:20]:
        print(
            f"{resource['kind']} | "
            f"{resource['api_version']} | "
            f"{resource['name']}"
        )

    print(f"\nTotal discovered resources: {len(result)}")
    
    print("\n--- List Pods ---")

    result = await kubernetes_tools[1].ainvoke({
    "api_version": "v1",
    "kind": "Pod",
    "namespace": "devops-agent",
    })

    for pod in result.get("items", []):
      metadata = pod.get("metadata", {})
      print(metadata.get("name"))
    
    print("\n--- Get Pod ---")

    result = await kubernetes_tools[2].ainvoke({
    "api_version": "v1",
    "kind": "Pod",
    "name": "prometheus-5b64579cdd-pk295",
    "namespace": "devops-agent",
    })

    print("Name:", result["metadata"]["name"])
    print("Phase:", result["status"]["phase"])
    
    
    print("\n--- Watch Pods ---")

    result = await kubernetes_tools[3].ainvoke({
    "api_version": "v1",
    "kind": "Pod",
    "namespace": "devops-agent",
    "timeout_seconds": 3,
    })

    print(f"Events received: {len(result)}")

    for event in result:
      print(
        f"Type: {event['type']} | "
        f"Pod: {event['object']['metadata']['name']}"
       )


if __name__ == "__main__":
    asyncio.run(main())
