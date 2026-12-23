
from pydantic_settings import BaseSettings, SettingsConfigDict
import os

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    debug: bool = True
    environment: str = "development"
    reload: bool = True

    # LLM providers
    groq_api_key: str | None = None
    gemini_api_key: str | None = None
    cohere_api_key: str | None = None
    openrouter_api_key: str | None = None
    nvidia_api_key: str | None = None
    #remote LLM models used
    coordinator_model: str = "openai/gpt-oss-20b"
    prometheus_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    #loki_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    #loki_model: str = "z-ai/glm-5.3:free"
    loki_model: str ="nvidia/nemotron-3.5-lightning:free"
    kubernetes_model: str = "command-a-03-2025"
    # LLM providers per agent
    coordinator_provider: str = "groq"
    prometheus_provider: str = "nvidia"
    #loki_provider: str = "nvidia"
    loki_provider: str = "openrouter"
    kubernetes_provider: str = "cohere"

    # Local LLM
    ollama_model: str = "qwen3:4b"
    ollama_timeout: int = 300
    ollama_host: str = "http://localhost:31434"
    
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
    loki_url: str = "http://localhost:3100"
    kubernetes_context: str | None = None
    
    # Grafana MCP
    grafana_mcp_url: str = "http://localhost:30081/mcp"
    grafana_mcp_server_token: str
    
    #grafana config datasources
    prometheus_datasource_uid: str
    loki_datasource_uid: str
    
    #kubernetes MCP 
    kubernetes_mcp_url: str = "http://localhost:30082/mcp"
    
    # Alertmanager webhook
    alertmanager_webhook_token: str
    
    # security scanning with LLM guard and other 
    security_scanning_enabled: bool = False
    
    # Evaluation judge
    eval_judge_api_key: str | None = None
    eval_judge_model: str | None = None
    
    
settings = Settings()

## langsmith tracing 

os.environ["LANGSMITH_TRACING"] = str(settings.langsmith_tracing).lower()
if settings.langsmith_api_key:
    os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
if settings.langsmith_endpoint:
    os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
    
    
    
