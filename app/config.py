from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from IOPS_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="IOPS_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://inference:inference@localhost:5432/inference"
    broker_url: str = "redis://localhost:6379/0"
    fault_redis_url: str = "redis://localhost:6379/1"
    log_level: str = "INFO"

    # Predictor
    predictor_version: str = "v1"
    feature_dim: int = 16
    inference_hidden_dim: int = 256
    inference_depth: int = 4

    # Task execution
    task_max_retries: int = 3
    task_retry_backoff: int = 1
    task_retry_backoff_max: int = 8
    visibility_timeout: int = 30

    faults_enabled: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
