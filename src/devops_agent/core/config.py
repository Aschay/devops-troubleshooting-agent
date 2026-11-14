
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    debug: bool = True
    environment: str = "development"

    # LLM providers
    groq_api_key: str | None = None
    gemini_api_key: str | None = None
    cohere_api_key: str | None = None
    openrouter_api_key: str | None = None

    # Local LLM
    ollama_model: str = "llama3.2:1b"
    ollama_timeout: int = 300
    ollama_host: str = "http://localhost:11434"

    # Observability
    langsmith_api_key: str | None = None
    langsmith_tracing: bool = False
    langsmith_endpoint: str | None = None

   

    # Telegram
    telegram_enabled: bool = False
    telegram_bot_token: str | None = None
    telegram_allowed_user_id: int | None = None

    # Infrastructure
    postgres_database_url: str
    prometheus_url: str = "http://localhost:9090"
    prometheus_mcp_url: str = "http://localhost:8080/mcp"
    loki_url: str = "http://localhost:3100"
    kubernetes_context: str | None = None

settings = Settings()
