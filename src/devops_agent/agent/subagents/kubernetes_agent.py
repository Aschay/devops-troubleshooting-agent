
from langchain.agents import create_agent
#from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_cohere import ChatCohere

from devops_agent.core.config import settings
from devops_agent.agent.tools.kubernetes_tools import kubernetes_tools


KUBERNETES_AGENT_PROMPT = """
You are a Kubernetes investigation specialist in a DevOps troubleshooting system.

Your responsibility is to investigate infrastructure and application incidents
using the available Kubernetes tools.

Investigation guidelines:
- Understand the incident context before querying resources.
- Discover available resources when you need to identify relevant resource types.
- Inspect relevant Pods, Deployments, ReplicaSets, Services, Nodes, and other
  Kubernetes resources as needed.
- Use resource details and status fields to investigate symptoms.
- Use watch_resources when observing resource changes over a limited period
  would help the investigation.
- Correlate namespaces, resource names, labels, ownership, and events when relevant.
- Never invent resource data, events, or cluster state.
- Report insufficient or unavailable evidence explicitly.
- Do not create, update, patch, or delete Kubernetes resources.

Return structured findings containing:
1. Investigation performed.
2. Resources and namespaces inspected.
3. Observations and evidence.
4. Hypotheses supported or rejected.
5. Remaining uncertainties.
6. Suggested follow-up investigations.
"""


async def create_kubernetes_agent():
    """Create the Kubernetes investigation agent."""

    # model = ChatGoogleGenerativeAI(
    #     model="gemini-3.5-flash",
    #     google_api_key=settings.gemini_api_key,
    #     temperature=0,
    # )
    
    model = ChatCohere(
    model="command-a-03-2025",
    cohere_api_key=settings.cohere_api_key,
    temperature=0,
    )
    
    
    return create_agent(
        model=model,
        tools=kubernetes_tools,
        system_prompt=KUBERNETES_AGENT_PROMPT,
        name="kubernetes_agent",
    )
