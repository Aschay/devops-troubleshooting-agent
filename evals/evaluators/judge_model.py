from langchain_cohere import ChatCohere

from devops_agent.core.config import settings


def create_judge_model() -> ChatCohere | None:
    """Create the independently configured evaluation judge."""

    api_key = settings.eval_judge_api_key
    model = settings.eval_judge_model

    if not api_key or not model:
        return None

    return ChatCohere(
        model=model,
        cohere_api_key=api_key,
        temperature=0,
    )
