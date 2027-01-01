from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "企鉴 API"
    environment: str = "production"
    app_password: str = ""
    database_url: str = "sqlite:///./data/qijian.db"
    redis_url: str = "redis://127.0.0.1:6379/0"
    cors_origins: str = "http://localhost:5173"
    job_timeout_seconds: int = 900
    result_ttl_seconds: int = 86400
    legacy_path: str = str(Path(__file__).resolve().parents[1] / "legacy_engine")
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
