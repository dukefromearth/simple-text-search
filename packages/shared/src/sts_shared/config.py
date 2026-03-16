from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", env_file=".env", env_file_encoding="utf-8")

    redis_port: int = Field(default=6380, validation_alias="REDIS_PORT")
    snippet_api_port: int = Field(default=8765, validation_alias="SNIPPET_API_PORT")
    model_runner_base_url: str = Field(
        default="http://localhost:12434/engines/v1",
        validation_alias="MODEL_RUNNER_BASE_URL",
    )
    embedding_model: str = Field(default="ai/embeddinggemma", validation_alias="EMBEDDING_MODEL")

    @property
    def redis_url(self) -> str:
        return f"redis://localhost:{self.redis_port}/0"

    @property
    def snippet_api_base_url(self) -> str:
        return f"http://127.0.0.1:{self.snippet_api_port}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
