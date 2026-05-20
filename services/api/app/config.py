from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "ai-orchestrator-api"
    version: str = "0.1.0"
    debug: bool = False
    log_level: str = "INFO"

    # Database (async URL — postgresql+asyncpg://...)
    database_url: str = Field(
        default="postgresql+asyncpg://ai_orchestrator:secret@localhost:5432/ai_orchestrator"
    )

    # Redis
    redis_url: str = Field(default="redis://localhost:6379/0")

    # API routing
    api_v1_prefix: str = "/api/v1"


settings = Settings()
