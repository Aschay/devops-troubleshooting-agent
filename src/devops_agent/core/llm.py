
from langchain_cohere import ChatCohere
from langchain_groq import ChatGroq
from langchain_nvidia_ai_endpoints import ChatNVIDIA
from langchain_ollama import ChatOllama
from langchain_openrouter import ChatOpenRouter
from langchain_google_genai import ChatGoogleGenerativeAI

from devops_agent.core.config import settings


def get_llm(role: str):
    """Return the configured LLM for an agent role."""

    providers = {
        "coordinator": settings.coordinator_provider,
        "prometheus": settings.prometheus_provider,
        "loki": settings.loki_provider,
        "kubernetes": settings.kubernetes_provider,
    }

    models = {
        "coordinator": settings.coordinator_model,
        "prometheus": settings.prometheus_model,
        "loki": settings.loki_model,
        "kubernetes": settings.kubernetes_model,
    }

    if role not in providers:
        raise ValueError(f"Unknown LLM role: {role}")

    provider = providers[role]
    model = models[role]

    if provider == "groq":
        return ChatGroq(
            model=model,
            api_key=settings.groq_api_key,
            temperature=0,
        )

    if provider == "nvidia":
        return ChatNVIDIA(
            model=model,
            api_key=settings.nvidia_api_key,
            temperature=0,
            #max_tokens=4096,
            #reasoning_budget=2048,
            chat_template_kwargs={"enable_thinking": True},
        )

    if provider == "openrouter":
        return ChatOpenRouter(
            model=model,
            api_key=settings.openrouter_api_key,
            temperature=0,
            #max_tokens=4096,
            #reasoning={"effort": "high"},
            #max_retries=2,
        )

    if provider == "cohere":
        return ChatCohere(
            model=model,
            cohere_api_key=settings.cohere_api_key,
            temperature=0,
        )

    if provider == "ollama":
        return ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_host,
            temperature=0,
        )
        
    if provider == "gemini":
        return ChatGoogleGenerativeAI(
            model=model,
            api_key=settings.gemini_api_key,
            temperature=0,
    )
    raise ValueError(
        f"Unsupported LLM provider '{provider}' for role '{role}'"
    )
