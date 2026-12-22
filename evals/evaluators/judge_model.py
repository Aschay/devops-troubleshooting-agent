import os

from langchain_openai import ChatOpenAI
from langchain_cohere import ChatCohere

def create_judge_model() -> ChatCohere | None:
    """Create the independently configured evaluation judge."""

    api_key = os.getenv("EVAL_JUDGE_API_KEY")
    model = os.getenv("EVAL_JUDGE_MODEL")

    if not api_key or not model:
        return None

    # return ChatOpenAI(
    #     model=model,
    #     api_key=api_key,
    #     temperature=0,
    # )
    return ChatCohere(
                model=model,
                api_key=api_key,
                temperature=0,
    )
    