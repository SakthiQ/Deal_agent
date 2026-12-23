"""Run settings, read from the environment or .env (see .env.example)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent
PROMPTS_DIR = PROJECT_DIR / "agents" / "prompts"
DEFAULT_POLICY = PROJECT_DIR / "policies" / "credit_policy_v1.yaml"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    provider: str = Field(
        default="anthropic", alias="DEAL_PROVIDER"
    )  # anthropic | gemini | groq | openrouter
    google_api_key: SecretStr | None = Field(default=None, alias="GOOGLE_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="DEAL_GEMINI_MODEL")
    groq_api_key: SecretStr | None = Field(default=None, alias="GROQ_API_KEY")
    groq_model: str = Field(default="openai/gpt-oss-120b", alias="DEAL_GROQ_MODEL")
    openrouter_api_key: SecretStr | None = Field(default=None, alias="OPENROUTER_API_KEY")
    openrouter_model: str = Field(
        default="meta-llama/llama-3.3-70b-instruct:free", alias="DEAL_OPENROUTER_MODEL"
    )
    main_model: str = Field(default="claude-sonnet-5-5", alias="DEAL_MAIN_MODEL")
    min_call_interval_s: float = Field(
        default=4.5, alias="DEAL_MIN_CALL_INTERVAL_S"
    )  # Gemini free tier: 15/min
    max_input_tokens_per_min: int = Field(
        default=240_000, alias="DEAL_MAX_INPUT_TOKENS_PER_MIN"
    )  # Gemini only; its free tier allows 250,000. 0 = no limit
    max_llm_retries: int = 4  # inside the gateway (tenacity), never in the graph
    request_timeout_s: float = 120.0

    # Optional: USD per million tokens, to price runs. Left at 0, cost is reported as not configured.
    price_in_per_mtok: float = Field(default=0.0, alias="DEAL_PRICE_IN_PER_MTOK")
    price_out_per_mtok: float = Field(default=0.0, alias="DEAL_PRICE_OUT_PER_MTOK")

    # Reuse a saved answer when the same model gets the same prompt for the same purpose. Off by default:
    # a cached run measures nothing.
    cache_enabled: bool = Field(default=False, alias="DEAL_CACHE_ENABLED")
    second_read: bool = True  # second read of model-judged rules with evidence reversed

    # Set by Vercel. Its functions keep no files or threads between requests, so a review cannot run there.
    on_vercel: bool = Field(default=False, alias="VERCEL")

    # Optional, written by `neon deploy`. Without them reviews stay in runs/ and nobody signs in.
    database_url: SecretStr | None = Field(default=None, alias="DATABASE_URL")
    database_url_unpooled: SecretStr | None = Field(default=None, alias="DATABASE_URL_UNPOOLED")
    neon_auth_base_url: str = Field(default="", alias="NEON_AUTH_BASE_URL")
    neon_auth_jwks_url: str = Field(default="", alias="NEON_AUTH_JWKS_URL")
    neon_realtime_url: str = Field(default="", alias="NEON_REALTIME_URL")
    neon_realtime_secret: SecretStr | None = Field(default=None, alias="NEON_REALTIME_SECRET")

    runs_dir: Path = PROJECT_DIR / "runs"
    checkpoint_db: Path = PROJECT_DIR / "runs" / "checkpoints.sqlite"

    @property
    def auth_on(self) -> bool:
        return bool(self.neon_auth_base_url and self.neon_auth_jwks_url)

    @property
    def store_on(self) -> bool:
        """Reviews go to Postgres only when people sign in, because each one belongs to somebody."""
        return bool(self.database_url and self.auth_on)

    @property
    def live_on(self) -> bool:
        return bool(self.store_on and self.neon_realtime_url and self.neon_realtime_secret)


def get_settings() -> Settings:
    return Settings()
