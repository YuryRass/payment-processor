from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    api_key: str = "change-me"
    database_url: str = "postgresql+asyncpg://payments:payments@localhost:5432/payments"
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/"

    retry_max_attempts: int = 3
    retry_base_delay_seconds: float = 2.0
    consumer_prefetch_count: int = 20

    gateway_min_delay_seconds: float = 2.0
    gateway_max_delay_seconds: float = 5.0
    gateway_success_rate: float = 0.9

    webhook_timeout_seconds: float = 5.0
    webhook_secret: str = ""

    outbox_poll_interval_seconds: float = 0.5
    outbox_batch_size: int = 100
    outbox_max_backoff_seconds: float = 30.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
