from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки сервера из переменных окружения или файла .env."""

    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / '.env', extra='ignore')

    # postgresql+psycopg://пользователь:пароль@хост:5432/planner
    database_url: str | None = None
    ai_service_url: str | None = None
    ai_service_token: SecretStr = SecretStr('')


@lru_cache
def get_settings() -> Settings:
    return Settings()
