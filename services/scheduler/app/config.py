from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "ai-orchestrator-scheduler"
    log_level: str = "INFO"

    database_url: str = Field(
        default="postgresql+asyncpg://ai_orchestrator:secret@localhost:5432/ai_orchestrator"
    )
    redis_url: str = Field(default="redis://localhost:6379/0")

    # Seconds between scheduler ticks
    scheduler_interval: int = Field(default=5)

    # Which launcher implementation to use
    launcher_type: str = Field(default="local_docker")  # or "kubernetes"

    # URL workers use to POST heartbeats back to the API
    api_url: str = Field(default="http://api:8000")

    # Fallback Docker image when a job has no image_uri
    default_worker_image: str = Field(default="ai-orchestrator/generic-python-worker:latest")

    # Kubernetes namespace for worker Jobs
    k8s_namespace: str = Field(default="ai-orchestrator")


settings = Settings()
