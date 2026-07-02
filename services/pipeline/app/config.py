"""Runtime configuration, loaded from environment (see .env.example)."""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Providers
    text_provider: str = "mock"
    image_provider: str = "mock"
    anthropic_api_key: str = ""
    mock_latency_ms: int = 150
    mock_fail_rate: float = 0.0
    mock_fail_mode: str = "transient"  # transient | ratelimit | permanent

    # Datastores
    redis_url: str = "redis://redis:6379/0"
    database_url: str = "postgresql://factory:factory@postgres:5432/factory"
    mongo_url: str = "mongodb://root:root@mongo:27017"
    mongo_db: str = "factory"

    # Queue / reliability
    worker_concurrency: int = 4
    max_retries: int = 5  # retries AFTER the first attempt; total attempts = max_retries + 1
    backoff_base_ms: int = 500
    max_backoff_ms: int = 30_000
    backoff_jitter_pct: float = 0.2
    claim_idle_ms: int = 30_000
    queue_snapshot_interval_s: int = 10

    # Webhooks
    webhook_max_retries: int = 4
    webhook_timeout_ms: int = 5_000
    webhook_timestamp_tolerance_s: int = 300
    default_webhook_secret: str = "change-me-in-real-deployments"

    # Redis key names (single source of truth)
    stream_ready: str = "tasks:ready"
    zset_delayed: str = "tasks:delayed"
    stream_dlq: str = "tasks:dlq"
    consumer_group: str = "workers"


@lru_cache
def get_settings() -> Settings:
    return Settings()
