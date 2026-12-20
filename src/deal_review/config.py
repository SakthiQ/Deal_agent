"""Run settings, read from the environment or .env (see .env.example)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent.parent
PROMPTS_DIR = PACKAGE_DIR / "prompts"
DEFAULT_POLICY = PROJECT_DIR / "policies" / "credit_policy_v1.yaml"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    main_model: str = Field(default="claude-sonnet-5-5", alias="DEAL_MAIN_MODEL")
    repair_model: str = Field(default="claude-haiku-5-5", alias="DEAL_REPAIR_MODEL")
    temperature: float = 0.0
    max_llm_retries: int = 3  # inside the gateway (tenacity), never in the graph
    request_timeout_s: float = 120.0

    langsmith_enabled: bool = Field(default=False, alias="DEAL_LANGSMITH_ENABLED")
    cache_enabled: bool = Field(default=False, alias="DEAL_CACHE_ENABLED")
    human_review_pause: bool = False  # interrupt() before assembly; off by default
    second_read: bool = True  # second read of model-judged rules with evidence reversed

    runs_dir: Path = PROJECT_DIR / "runs"
    checkpoint_db: Path = PROJECT_DIR / "runs" / "checkpoints.sqlite"


def get_settings() -> Settings:
    return Settings()
